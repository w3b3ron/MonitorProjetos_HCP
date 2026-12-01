"""Registro do log de alterações dos projetos.

As funções só adicionam registros à sessão; quem chama faz o commit, então o log é gravado na
mesma transação da alteração (ou ambos acontecem, ou nenhum).
"""
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .models import AuditLog, AuditLogViewer, ProjectResponsible, ProjectView, User

# Ações registradas e o texto mostrado nas telas.
ACTION_LABELS = {
    "project_created": "Projeto criado",
    "project_updated": "Projeto alterado",
    "project_deleted": "Projeto excluído",
    "project_deadline_extended": "Fim do projeto ajustado por atividade",
    "activity_created": "Atividade registrada",
    "activity_updated": "Atividade alterada",
    "activity_deleted": "Atividade excluída",
    "responsible_added": "Responsável adicionado",
    "responsible_removed": "Responsável removido",
    "status_changed": "Status atualizado automaticamente",
    "comment_created": "Comentário adicionado",
    "comment_updated": "Comentário editado",
    "comment_deleted": "Comentário removido",
}

PROJECT_FIELDS = (
    ("id", "ID"), ("nome", "Nome"), ("tipo", "Tipo"), ("escopo", "Escopo"), ("unidades", "Unidades"),
    ("beneficios", "Benefícios"), ("responsavel", "Responsável (texto)"), ("objetivo", "Objetivo"),
    ("area_solicitante", "Área solicitante"), ("solicitante", "Solicitante"),
    ("prioridade", "Prioridade"), ("criticidade", "Criticidade"),
    ("inicio", "Início"), ("fim_previsto", "Fim previsto"), ("fim_real", "Fim real"),
    ("percentual_conclusao", "Percentual de conclusão"), ("tecnologias", "Tecnologias"),
    ("dependencias", "Dependências"), ("riscos", "Riscos"), ("esforco_horas", "Esforço (horas)"),
    ("fim", "Fim (legado)"), ("etapa", "Etapa do projeto"), ("status", "Situação do prazo"),
)
ACTIVITY_FIELDS = (
    ("data_evento", "Data do registro"), ("inicio", "Início"), ("fim", "Fim"), ("autor", "Autor"),
    ("descricao", "Descrição"), ("proxima_acao", "Próxima ação"), ("status_apos", "Status após"),
    ("relacao", "Relação"),
)

MAX_VALUE_LENGTH = 300


def format_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    text = str(value).strip()
    return text if len(text) <= MAX_VALUE_LENGTH else text[: MAX_VALUE_LENGTH - 1].rstrip() + "…"


def snapshot(obj: Any, fields: Iterable[tuple[str, str]]) -> dict:
    """Foto dos campos acompanhados, para comparar antes e depois de uma alteração."""
    return {key: getattr(obj, key, None) for key, _ in fields}


def describe_tasks(tasks: Any) -> str:
    items = [t for t in (tasks or []) if isinstance(t, dict) and str(t.get("texto", "")).strip()]
    done = sum(1 for t in items if t.get("concluida"))
    return f"{len(items)} tarefa(s), {done} concluída(s)"


def _task_key(tasks: Any) -> list:
    return [
        (str(t.get("texto", "")).strip(), bool(t.get("concluida")))
        for t in (tasks or []) if isinstance(t, dict) and str(t.get("texto", "")).strip()
    ]


def diff_fields(before: dict, after: dict, fields: Iterable[tuple[str, str]]) -> list[dict]:
    changes = []
    for key, label in fields:
        old, new = format_value(before.get(key)), format_value(after.get(key))
        if old != new:
            changes.append({"campo": label, "antes": old, "depois": new})
    return changes


def diff_tasks(before: Any, after: Any) -> list[dict]:
    if _task_key(before) == _task_key(after):
        return []
    old, new = describe_tasks(before), describe_tasks(after)
    if old == new:
        new += " (itens alterados)"
    return [{"campo": "Tarefas", "antes": old, "depois": new}]


def actor_name_of(user: User | None) -> str:
    if user is None:
        return "Sistema"
    return (user.full_name or "").strip() or user.email


def record_audit(
    db: Session,
    *,
    project_id: str,
    project_name: str,
    action: str,
    actor: User | None,
    entity: str = "project",
    entity_label: str = "",
    changes: list[dict] | None = None,
) -> AuditLog:
    entry = AuditLog(
        project_id=project_id,
        project_name=project_name or "",
        actor_id=actor.id if actor else None,
        actor_name=actor_name_of(actor),
        action=action,
        entity=entity,
        entity_label=format_value(entity_label),
        changes=changes or [],
    )
    db.add(entry)
    return entry


def audit_dict(entry: AuditLog) -> dict:
    return {
        "id": entry.id,
        "created_at": entry.created_at,
        "project_id": entry.project_id,
        "project_name": entry.project_name,
        "actor_id": entry.actor_id,
        "actor_name": entry.actor_name,
        "action": entry.action,
        "action_label": ACTION_LABELS.get(entry.action, entry.action),
        "entity": entry.entity,
        "entity_label": entry.entity_label,
        "changes": entry.changes or [],
    }


# --- Criação de registros -------------------------------------------------------------------------

def creation_changes(obj: Any, fields: Iterable[tuple[str, str]], extra: list[dict] | None = None) -> list[dict]:
    """Resumo de um item recém-criado: cada campo preenchido aparece como "" → valor."""
    changes = diff_fields({}, snapshot(obj, fields), fields)
    return changes + (extra or [])


# --- Visibilidade ---------------------------------------------------------------------------------

def visibility_clause(user: User):
    """Condição SQL do que o usuário pode ver. Administrador: tudo (None). Responsável: só os seus projetos.

    Registros de projetos já excluídos ficam visíveis a quem era responsável na hora da exclusão.
    """
    if user.role == "admin":
        return None
    my_projects = select(ProjectResponsible.project_id).where(ProjectResponsible.user_id == user.id)
    my_deleted = select(AuditLogViewer.audit_id).where(AuditLogViewer.user_id == user.id)
    return or_(AuditLog.project_id.in_(my_projects), AuditLog.id.in_(my_deleted))


def _apply_visibility(query, user: User):
    clause = visibility_clause(user)
    return query if clause is None else query.where(clause)


# --- Consultas ------------------------------------------------------------------------------------

def _day_start_utc(day: date, tz_offset_minutes: int) -> datetime:
    """Início do dia no fuso do navegador, em UTC. tz_offset_minutes = Date.getTimezoneOffset() (UTC-3 → 180)."""
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(minutes=tz_offset_minutes)


def query_audit(
    db: Session,
    user: User,
    *,
    project_id: str | None = None,
    actor_id: str | None = None,
    action: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    tz_offset_minutes: int = 0,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AuditLog], int]:
    query = _apply_visibility(select(AuditLog), user)
    if project_id:
        query = query.where(AuditLog.project_id == project_id)
    if actor_id:
        query = query.where(AuditLog.actor_id == actor_id)
    if action:
        query = query.where(AuditLog.action == action)
    if date_from:
        query = query.where(AuditLog.created_at >= _day_start_utc(date_from, tz_offset_minutes))
    if date_to:
        query = query.where(AuditLog.created_at < _day_start_utc(date_to, tz_offset_minutes) + timedelta(days=1))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).offset(offset)).all()
    return list(items), total


def latest_by_project(db: Session, user: User, limit: int = 15) -> list[AuditLog]:
    """A alteração mais recente de cada projeto, das mais novas para as mais antigas."""
    newest = _apply_visibility(
        select(func.max(AuditLog.id).label("id")).group_by(AuditLog.project_id), user
    ).order_by(func.max(AuditLog.id).desc()).limit(limit).subquery()
    return list(db.scalars(
        select(AuditLog).join(newest, AuditLog.id == newest.c.id).order_by(AuditLog.id.desc())
    ).all())


def filter_options(db: Session, user: User) -> dict:
    actors = _apply_visibility(
        select(AuditLog.actor_id, func.max(AuditLog.actor_name)).where(AuditLog.actor_id.is_not(None)).group_by(AuditLog.actor_id), user
    )
    projects = _apply_visibility(
        select(AuditLog.project_id, func.max(AuditLog.project_name)).group_by(AuditLog.project_id), user
    )
    return {
        "actions": [{"value": key, "label": label} for key, label in ACTION_LABELS.items()],
        "actors": sorted(
            ({"id": row[0], "name": row[1]} for row in db.execute(actors).all()), key=lambda item: item["name"].lower()
        ),
        "projects": sorted(
            ({"id": row[0], "name": row[1]} for row in db.execute(projects).all()), key=lambda item: item["id"]
        ),
    }


# --- Novidades desde a última visita ---------------------------------------------------------------

def unseen_counts(db: Session, user: User) -> dict[str, int]:
    """Alterações de outras pessoas, nos projetos em que o usuário é responsável, desde a última visita.

    Só conta projetos que o usuário já abriu alguma vez; enquanto ele não abre, vale o aviso de projeto novo.
    """
    seen_at = func.coalesce(ProjectView.changes_seen_at, ProjectView.viewed_at)
    rows = db.execute(
        select(AuditLog.project_id, func.count(AuditLog.id))
        .join(ProjectView, and_(ProjectView.project_id == AuditLog.project_id, ProjectView.user_id == user.id))
        .join(ProjectResponsible, and_(ProjectResponsible.project_id == AuditLog.project_id, ProjectResponsible.user_id == user.id))
        .where(AuditLog.created_at > seen_at)
        .where(or_(AuditLog.actor_id.is_(None), AuditLog.actor_id != user.id))
        .group_by(AuditLog.project_id)
    ).all()
    return {project_id: count for project_id, count in rows}


def mark_changes_seen(db: Session, user: User, project_id: str) -> bool:
    """Marca o log do projeto como visto agora. Só vale para quem é responsável pelo projeto."""
    if db.get(ProjectResponsible, (project_id, user.id)) is None:
        return False
    now = datetime.now(timezone.utc)
    view = db.get(ProjectView, (project_id, user.id))
    if view is None:
        db.add(ProjectView(project_id=project_id, user_id=user.id, viewed_at=now, changes_seen_at=now))
    else:
        view.changes_seen_at = now
    return True
