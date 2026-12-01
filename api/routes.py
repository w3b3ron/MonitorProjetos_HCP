import hashlib
import json
import os
import re
import secrets
import smtplib
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select, update, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import Literal

import copy

from .audit import (
    ACTIVITY_FIELDS, PROJECT_FIELDS, audit_dict, creation_changes, diff_fields, diff_tasks, filter_options,
    format_value, latest_by_project, mark_changes_seen, query_audit, record_audit, snapshot, unseen_counts,
    actor_name_of, describe_tasks,
)
from .database import get_db
from .models import AuditLog, AuditLogViewer, Entrega, History, Project, ProjectComment, ProjectResponsible, ProjectView, Unit, User
from .throttle import client_ip, clear_login_failures, ensure_login_allowed, record_login_failure, register_signup_attempt
from .version import APP_RELEASED, APP_VERSION
from .security import create_access_token, get_current_user, hash_password, require_admin, verify_password

router = APIRouter()


class SignupPayload(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=256)


class LoginPayload(BaseModel):
    email: str
    password: str


class PasswordPayload(BaseModel):
    password: str = Field(min_length=12, max_length=256)


class ChangePasswordPayload(PasswordPayload):
    current_password: str = Field(min_length=1, max_length=256)


class ProjectPayload(BaseModel):
    id: str
    nome: str
    tipo: str = "Outros"
    escopo: str = ""
    unidades: str = ""
    beneficios: str = ""
    responsavel: str = ""
    objetivo: str = ""
    area_solicitante: str = ""
    solicitante: str = ""
    prioridade: str = "Média"
    criticidade: str = "Média"
    inicio: date | None = None
    fim: date | None = None
    fim_previsto: date | None = None
    fim_real: date | None = None
    percentual_conclusao: int = Field(default=0, ge=0, le=100)
    tecnologias: str = ""
    dependencias: str = ""
    riscos: str = ""
    esforco_horas: float = Field(default=0, ge=0)
    status: Literal["Não iniciado", "No prazo", "Atrasado", "Pausado", "Bloqueado", "Concluído"] | None = None
    etapa: Literal[
        "Não iniciado", "Em andamento", "Em validação", "Aguardando terceiro",
        "Em espera", "Bloqueado", "Concluído",
    ] = "Não iniciado"
    responsible_ids: list[str] = Field(default_factory=list)
    expected_updated_at: datetime | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_status(cls, values):
        if not isinstance(values, dict):
            return values
        values = values.copy()
        legacy_status = values.get("status")
        legacy_stages = (
            "Não iniciado", "Em andamento", "Em validação", "Aguardando terceiro",
            "Em espera", "Bloqueado", "Concluído",
        )
        if legacy_status in legacy_stages and "etapa" not in values:
            values["etapa"] = legacy_status
            values["status"] = None
        return values


class EntregaPayload(BaseModel):
    descricao: str = Field(min_length=1)
    data_prevista: date | None = None
    data_real: date | None = None
    status: Literal["Pendente", "Em andamento", "Concluído", "Atrasado"] = "Pendente"
    responsavel: str = ""


class HistoryPayload(BaseModel):
    projeto_id: str
    data_evento: date
    inicio: date | None = None
    fim: date | None = None
    autor: str = ""  # ignorado: o servidor grava quem está logado
    expected_updated_at: datetime | None = None
    descricao: str
    proxima_acao: str = ""
    status_apos: Literal[
        "Não iniciado", "Em andamento", "Em validação", "Aguardando terceiro",
        "Em espera", "Bloqueado", "Concluído",
    ] = "Não iniciado"
    relacao: str = ""
    tarefas: list[dict] = Field(default_factory=list)
    # Confirmação do usuário para estender o fim do projeto quando a atividade termina depois dele.
    atualizar_fim_projeto: bool = False

    @model_validator(mode="after")
    def validate_activity_period(self):
        if (self.inicio is None) != (self.fim is None):
            raise ValueError("Informe a data de início e a data de fim da atividade (ou deixe ambas em branco)")
        if self.inicio and self.fim and self.fim < self.inicio:
            raise ValueError("A data de fim da atividade não pode ser anterior ao início")
        return self


def apply_activity_deadline(project: Project, payload: HistoryPayload) -> bool:
    """Garante que o fim da atividade caiba no projeto.

    Se a atividade termina depois do fim do projeto, só aceita quando o usuário confirmou
    (`atualizar_fim_projeto`); nesse caso o fim do projeto passa a ser o da atividade.
    Retorna True quando o fim do projeto foi alterado.
    """
    if payload.fim is None or project.fim is None or payload.fim <= project.fim:
        return False
    if not payload.atualizar_fim_projeto:
        raise HTTPException(
            status_code=422,
            detail=(
                f"O fim da atividade ({payload.fim.strftime('%d/%m/%Y')}) é posterior ao fim do projeto "
                f"({project.fim.strftime('%d/%m/%Y')}). Ajuste a data da atividade ou confirme a atualização do projeto."
            ),
        )
    project.fim = payload.fim
    project.fim_previsto = payload.fim
    return True


class UnitPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class UserActionPayload(BaseModel):
    action: str
    id: str | None = None
    email: str | None = None
    full_name: str | None = None
    role: str | None = None


def user_dict(user: User) -> dict:
    return {"id": user.id, "email": user.email, "full_name": user.full_name,
            "role": user.role, "approved": user.approved, "active": user.active}


def user_public_dict(user: User) -> dict:
    name = (user.full_name or "").strip() or user.email.split("@", 1)[0]
    return {"id": user.id, "full_name": name}


def project_dict(project: Project) -> dict:
    return {key: getattr(project, key) for key in (
        "id", "nome", "tipo", "escopo", "unidades", "beneficios", "responsavel",
        "objetivo", "area_solicitante", "solicitante", "prioridade", "criticidade",
        "inicio", "fim", "fim_previsto", "fim_real", "percentual_conclusao",
        "tecnologias", "dependencias", "riscos", "esforco_horas", "status", "etapa",
        "created_by", "created_at", "updated_at")} | {
            "entregas": [entrega_dict(entrega) for entrega in project.entregas]
        }


def entrega_dict(entrega: Entrega) -> dict:
    return {key: getattr(entrega, key) for key in (
        "id", "projeto_id", "descricao", "data_prevista", "data_real", "status",
        "responsavel", "criado_em", "atualizado_em")}


def calc_status_project(project: Project) -> str:
    if project.percentual_conclusao == 100:
        return "Concluído"
    if project.fim_previsto is None or project.inicio is None:
        return "Não iniciado"
    if date.today() > project.fim_previsto and project.percentual_conclusao < 100:
        return "Atrasado"
    return "No prazo"


def project_payload_values(payload: ProjectPayload, *, creating: bool = False) -> dict:
    values = payload.model_dump(exclude={"expected_updated_at", "responsible_ids", "status"})
    new_fields = {
        "objetivo", "area_solicitante", "solicitante", "fim_previsto", "fim_real",
        "percentual_conclusao", "tecnologias", "dependencias", "riscos", "esforco_horas",
        "criticidade", "etapa",
    }
    if not creating:
        for field in new_fields - payload.model_fields_set:
            values.pop(field, None)

    if "fim_previsto" in payload.model_fields_set:
        values["fim"] = payload.fim_previsto
        values["fim_previsto"] = payload.fim_previsto
    elif "fim" in payload.model_fields_set:
        values["fim_previsto"] = payload.fim
    elif creating:
        values["fim_previsto"] = payload.fim
    else:
        values.pop("fim", None)
        values.pop("fim_previsto", None)
    return values


def project_status_from_payload(payload: ProjectPayload, values: dict, existing: Project | None = None) -> str:
    if payload.status is not None:
        return payload.status
    if existing is not None:
        existing_values = {key: getattr(existing, key) for key in Project.__table__.columns.keys()}
        existing_values.update(values)
        project = Project(**existing_values)
    else:
        project = Project(**values)
    return calc_status_project(project)


def history_dict(item: History) -> dict:
    return {key: getattr(item, key) for key in (
        "id", "projeto_id", "data_evento", "inicio", "fim", "autor", "descricao", "proxima_acao",
        "status_apos", "relacao", "tarefas", "updated_at")}


def require_project_editor(db: Session, user: User, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projeto não encontrado")
    if user.role != "admin" and project.created_by != user.id and db.get(ProjectResponsible, (project_id, user.id)) is None:
        raise HTTPException(status_code=403, detail="Somente o criador, responsáveis ou administradores podem atualizar o projeto")
    return project


def sync_project_status(db: Session, project: Project) -> None:
    latest_status = db.scalar(
        select(History.status_apos)
        .where(History.projeto_id == project.id)
        .order_by(History.data_evento.desc(), History.id.desc())
        .limit(1)
    )
    project.etapa = latest_status or "Não iniciado"
    project.status = calc_status_project(project)


def sync_project_status_logged(db: Session, project: Project, cause: str) -> None:
    """sync_project_status + registro no log quando o status do projeto muda por consequência de uma atividade."""
    old_status = project.status
    old_stage = project.etapa
    sync_project_status(db, project)
    changes = []
    if project.etapa != old_stage:
        changes.append({"campo": "Etapa", "antes": format_value(old_stage), "depois": format_value(project.etapa)})
    if project.status != old_status:
        changes.append({"campo": "Status", "antes": format_value(old_status), "depois": format_value(project.status)})
    if changes:
        record_audit(
            db, project_id=project.id, project_name=project.nome, action="status_changed", actor=None,
            entity="project", entity_label=cause,
            changes=changes,
        )


def activity_label(item: History) -> str:
    return (item.descricao or "").strip() or f"Atividade de {format_value(item.data_evento)}"


def activity_changes_on_create(item: History) -> list[dict]:
    return creation_changes(item, ACTIVITY_FIELDS, extra=(
        [{"campo": "Tarefas", "antes": "", "depois": describe_tasks(item.tarefas)}] if item.tarefas else []
    ))


def record_deadline_extension(db: Session, project: Project, old_end, user: User, item: History) -> None:
    record_audit(
        db, project_id=project.id, project_name=project.nome, action="project_deadline_extended", actor=user,
        entity="project", entity_label=f"Pela atividade: {activity_label(item)}",
        changes=[{"campo": "Fim", "antes": format_value(old_end), "depois": format_value(project.fim)}],
    )


def ensure_another_admin(db: Session, user: User) -> None:
    if user.role != "admin" or not user.active or not user.approved:
        return
    other_admin = db.scalar(select(User.id).where(
        User.role == "admin", User.active.is_(True), User.approved.is_(True), User.id != user.id
    ).limit(1))
    if other_admin is None:
        raise HTTPException(status_code=409, detail="Não é possível remover o último administrador ativo")


RESET_TOKEN_TTL = timedelta(minutes=30)
RESET_EMAIL_COOLDOWN = timedelta(seconds=60)


def issue_reset_token(user: User) -> str:
    token = secrets.token_urlsafe(32)
    user.reset_token_hash = hashlib.sha256(token.encode()).hexdigest()
    user.reset_token_expires_at = datetime.now(timezone.utc) + RESET_TOKEN_TTL
    return token


def reset_email_recently_sent(user: User) -> bool:
    """True quando um link foi gerado há menos de RESET_EMAIL_COOLDOWN.

    O momento do envio é deduzido da expiração do token (expira = envio + TTL), sem coluna nova.
    Evita e-mails duplicados por cliques repetidos e o uso do endpoint para lotar a caixa de alguém.
    """
    expires_at = user.reset_token_expires_at
    if user.reset_token_hash is None or expires_at is None:
        return False
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    issued_at = expires_at - RESET_TOKEN_TTL
    return datetime.now(timezone.utc) - issued_at < RESET_EMAIL_COOLDOWN


def send_password_email(email: str, token: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    public_url = os.getenv("APP_PUBLIC_URL", "").strip().rstrip("/")
    if not host or not public_url:
        raise HTTPException(status_code=503, detail="Configure SMTP_HOST e APP_PUBLIC_URL para envio de e-mail")
    message = EmailMessage()
    message["Subject"] = "Acesso ao Monitor de Projetos"
    message["From"] = os.getenv("SMTP_FROM", os.getenv("SMTP_USER", ""))
    message["To"] = email
    message.set_content(f"Defina sua senha pelo link abaixo (expira em 30 minutos):\n\n{public_url}/?reset_token={token}\n")
    host_port = int(os.getenv("SMTP_PORT", "587"))
    if host_port == 465:
        with smtplib.SMTP_SSL(host, host_port, timeout=15) as server:
            if os.getenv("SMTP_USER"):
                server.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
            server.send_message(message)
    else:
        with smtplib.SMTP(host, host_port, timeout=15) as server:
            server.starttls()
            if os.getenv("SMTP_USER"):
                server.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
            server.send_message(message)


@router.post("/auth/signup", status_code=status.HTTP_201_CREATED)
def signup(payload: SignupPayload, request: Request, db: Session = Depends(get_db)):
    register_signup_attempt(db, client_ip(request))
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=422, detail="Informe um e-mail válido")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado")
    db.add(User(id=str(uuid4()), email=email, full_name=email.split("@", 1)[0],
                password_hash=hash_password(payload.password), role="user", approved=False, active=True))
    db.commit()
    return {"message": "Cadastro recebido. Aguarde a aprovação do administrador."}


@router.post("/auth/login")
def login(payload: LoginPayload, request: Request, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    ip = client_ip(request)
    ensure_login_allowed(db, email, ip)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        record_login_failure(db, email, ip)
        raise HTTPException(status_code=401, detail="E-mail ou senha inválidos")
    clear_login_failures(db, email)
    if not user.active:
        raise HTTPException(status_code=403, detail="Esta conta está inativa. Solicite a reativação a um administrador.")
    if not user.approved:
        raise HTTPException(status_code=403, detail="Cadastro pendente de aprovação pelo administrador.")
    return {"access_token": create_access_token(user.id, user.session_version), "token_type": "bearer", "user": user_dict(user)}


@router.get("/version")
def get_version():
    """Pública: permite conferir se a API e os arquivos do site estão na mesma versão."""
    return {"version": APP_VERSION, "released": APP_RELEASED}


@router.get("/auth/me")
def get_session(user: User = Depends(get_current_user)):
    return user_dict(user)


@router.post("/auth/password")
def change_password(payload: ChangePasswordPayload, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ip = client_ip(request)
    # Quem está com uma sessão aberta também não pode adivinhar a senha atual sem limite.
    ensure_login_allowed(db, user.email, ip)
    if not verify_password(payload.current_password, user.password_hash):
        record_login_failure(db, user.email, ip)
        raise HTTPException(status_code=400, detail="A senha atual está incorreta")
    if payload.password == payload.current_password:
        raise HTTPException(status_code=422, detail="A nova senha deve ser diferente da senha atual")
    user.password_hash = hash_password(payload.password)
    user.session_version = (user.session_version or 0) + 1  # encerra as outras sessões abertas
    db.commit()
    clear_login_failures(db, user.email)
    # Devolve um token novo para que esta sessão continue ativa.
    return {"message": "Senha alterada com sucesso", "access_token": create_access_token(user.id, user.session_version)}

@router.get("/projects")
def get_projects(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    projects = db.scalars(select(Project).options(
        selectinload(Project.responsibles).selectinload(ProjectResponsible.user),
        selectinload(Project.entregas),
    ).order_by(Project.id)).all()
    result = []
    for project in projects:
        item = project_dict(project)
        names = [assignment.user.full_name or assignment.user.email for assignment in project.responsibles]
        if names:
            item["responsavel"] = ", ".join(names)
        result.append(item)
    return result


@router.get("/projects/{project_id}/entregas")
def get_project_entregas(
    project_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Projeto não encontrado")
    entregas = db.scalars(
        select(Entrega).where(Entrega.projeto_id == project_id).order_by(Entrega.id)
    ).all()
    return [entrega_dict(entrega) for entrega in entregas]


@router.post("/projects/{project_id}/entregas", status_code=status.HTTP_201_CREATED)
def create_entrega(
    project_id: str,
    payload: EntregaPayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_editor(db, user, project_id)
    entrega = Entrega(projeto_id=project_id, **payload.model_dump())
    db.add(entrega)
    db.commit()
    db.refresh(entrega)
    return entrega_dict(entrega)


@router.put("/entregas/{entrega_id}")
def update_entrega(
    entrega_id: int,
    payload: EntregaPayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    entrega = db.get(Entrega, entrega_id)
    if entrega is None:
        raise HTTPException(status_code=404, detail="Entrega não encontrada")
    require_project_editor(db, user, entrega.projeto_id)
    for key, value in payload.model_dump().items():
        setattr(entrega, key, value)
    db.commit()
    db.refresh(entrega)
    return entrega_dict(entrega)


@router.delete("/entregas/{entrega_id}")
def delete_entrega(
    entrega_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    entrega = db.get(Entrega, entrega_id)
    if entrega is None:
        raise HTTPException(status_code=404, detail="Entrega não encontrada")
    require_project_editor(db, user, entrega.projeto_id)
    db.delete(entrega)
    db.commit()
    return {"id": entrega_id}


@router.get("/history")
def get_history(project_id: str | None = None, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    query = select(History).order_by(History.data_evento.desc(), History.id.desc())
    if project_id:
        query = query.where(History.projeto_id == project_id)
    return [history_dict(item) for item in db.scalars(query).all()]
def _consolidated_report_rows(db: Session) -> list[dict]:
    projects = db.scalars(select(Project).options(
        selectinload(Project.responsibles).selectinload(ProjectResponsible.user),
        selectinload(Project.entregas),
    ).order_by(Project.unidades, Project.nome)).all()
    rows: list[dict] = []
    for project in projects:
        item = project_dict(project)
        names = [assignment.user.full_name or assignment.user.email for assignment in project.responsibles]
        item["responsavel"] = ", ".join(names) if names else ""
        rows.append(item)
    return rows


@router.get("/reports/consolidated")
def get_consolidated_report(
    format: str = Query("json", pattern="^(json|xlsx)$"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    rows = _consolidated_report_rows(db)
    if format == "xlsx":
        buffer = BytesIO()
        headers = list(rows[0].keys()) if rows else ["id", "nome"]
        worksheet_rows = [headers] + [[
            json.dumps(row.get(header), ensure_ascii=False, default=str)
            if isinstance(row.get(header), (dict, list)) else row.get(header, "")
            for header in headers
        ] for row in rows]
        xlsx_data = _build_xlsx(worksheet_rows, sheet_name="Consolidado")
        buffer.write(xlsx_data)
        buffer.seek(0)
        filename = f"relatorio_consolidado_{date.today().isoformat()}.xlsx"
        return StreamingResponse(
            buffer,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "total": len(rows), "rows": rows}


def _build_xlsx(rows: list[list], sheet_name: str = "Sheet1") -> bytes:
    try:
        from openpyxl import Workbook
    except ImportError as exc:  # pragma: no cover
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="openpyxl is required for xlsx export") from exc

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    for row in rows:
        sheet.append(row)
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()

@router.get("/units")
def get_units(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return [{"name": name} for name in db.scalars(select(Unit.name).order_by(Unit.name)).all()]


@router.post("/auth/password-reset")
def request_password_reset(payload: dict, db: Session = Depends(get_db)):
    if not os.getenv("SMTP_HOST") or not os.getenv("APP_PUBLIC_URL"):
        raise HTTPException(status_code=503, detail="O envio de e-mail ainda não está configurado")
    email = str(payload.get("email", "")).strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user and user.active and not reset_email_recently_sent(user):
        token = issue_reset_token(user)
        db.commit()
        send_password_email(user.email, token)
    # Mesma resposta com ou sem envio, para não revelar quais e-mails existem nem o intervalo de espera.
    return {"message": "Se a conta estiver cadastrada, será enviado um link de redefinição."}


@router.post("/auth/password-reset/confirm")
def confirm_password_reset(payload: dict, db: Session = Depends(get_db)):
    token = str(payload.get("token", ""))
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    user = db.scalar(select(User).where(User.reset_token_hash == token_hash))
    now = datetime.now(timezone.utc)
    expires_at = user.reset_token_expires_at if user else None
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if user is None or expires_at is None or expires_at < now:
        raise HTTPException(status_code=400, detail="Link de redefinição inválido ou expirado")
    password = str(payload.get("password", ""))
    if len(password) < 12:
        raise HTTPException(status_code=422, detail="A senha deve ter pelo menos 12 caracteres")
    user.password_hash = hash_password(password)
    user.session_version = (user.session_version or 0) + 1
    user.reset_token_hash = None
    user.reset_token_expires_at = None
    db.commit()
    return {"message": "Senha redefinida com sucesso"}


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if db.get(Project, payload.id):
        raise HTTPException(status_code=409, detail="Já existe um projeto com este ID")
    values = project_payload_values(payload, creating=True)
    project = Project(**values)
    project.status = project_status_from_payload(payload, values)
    project.created_by = user.id
    db.add(project)
    db.flush()
    responsible_ids = set(payload.responsible_ids) | {user.id}
    responsible_names = []
    for user_id in responsible_ids:
        responsible = db.get(User, user_id)
        if responsible is None:
            raise HTTPException(status_code=422, detail="Responsável inválido")
        db.add(ProjectResponsible(project_id=project.id, user_id=user_id))
        responsible_names.append(actor_name_of(responsible))
    record_audit(
        db, project_id=project.id, project_name=project.nome, action="project_created", actor=user,
        entity="project", entity_label=project.nome,
        changes=creation_changes(project, PROJECT_FIELDS, extra=[
            {"campo": "Responsáveis", "antes": "", "depois": ", ".join(sorted(responsible_names, key=str.lower))}
        ]),
    )
    db.commit()
    db.refresh(project)
    return project_dict(project)


def ensure_not_stale(current: datetime | None, expected: datetime | None, message: str) -> None:
    """Recusa gravação (409) quando a versão enviada diverge da atual."""
    if not expected or not current:
        return
    if current.tzinfo is None and expected.tzinfo:
        current = current.replace(tzinfo=timezone.utc)
    elif expected.tzinfo is None and current.tzinfo:
        expected = expected.replace(tzinfo=timezone.utc)
    if current != expected:
        raise HTTPException(status_code=409, detail=message)


def ensure_activity_version(current: datetime | None, expected: datetime | None, message: str) -> None:
    if expected is None:
        raise HTTPException(status_code=428, detail="Reabra a atividade para carregar sua versão antes de salvar.")
    if current is None:
        raise HTTPException(status_code=409, detail=message)
    ensure_not_stale(current, expected, message)


# --- Comentários ------------------------------------------------------------------------------------

class CommentPayload(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Escreva o comentário")
        return value


def comment_dict(comment: ProjectComment) -> dict:
    return {
        "id": comment.id,
        "project_id": comment.project_id,
        "author_id": comment.author_id,
        "author_name": comment.author_name or "Usuário removido",
        "body": comment.body,
        "created_at": comment.created_at,
        "edited_at": comment.edited_at,
    }


def require_comment_access(db: Session, user: User, project_id: str) -> Project:
    """Comentários são internos: só administrador, criador ou responsável do projeto leem e escrevem."""
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projeto não encontrado")
    if user.role != "admin" and project.created_by != user.id and db.get(ProjectResponsible, (project_id, user.id)) is None:
        raise HTTPException(status_code=403, detail="Somente o criador, responsáveis ou administradores acessam os comentários do projeto")
    return project


@router.get("/projects/{project_id}/comments")
def list_comments(project_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_comment_access(db, user, project_id)
    rows = db.scalars(select(ProjectComment).where(ProjectComment.project_id == project_id).order_by(ProjectComment.created_at, ProjectComment.id)).all()
    return [comment_dict(row) for row in rows]


@router.post("/projects/{project_id}/comments", status_code=status.HTTP_201_CREATED)
def create_comment(project_id: str, payload: CommentPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = require_comment_access(db, user, project_id)
    comment = ProjectComment(project_id=project_id, author_id=user.id, author_name=actor_name_of(user), body=payload.body)
    db.add(comment)
    record_audit(
        db, project_id=project.id, project_name=project.nome, action="comment_created", actor=user,
        entity="comment", entity_label="Comentário", changes=[{"campo": "Comentário", "antes": "", "depois": payload.body}],
    )
    db.commit()
    db.refresh(comment)
    return comment_dict(comment)


@router.put("/comments/{comment_id}")
def update_comment(comment_id: int, payload: CommentPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    comment = db.get(ProjectComment, comment_id)
    if comment is None:
        raise HTTPException(status_code=404, detail="Comentário não encontrado")
    project = require_comment_access(db, user, comment.project_id)
    if comment.author_id != user.id:
        raise HTTPException(status_code=403, detail="Só o autor pode editar o próprio comentário")
    if payload.body != comment.body:
        before = comment.body
        comment.body = payload.body
        comment.edited_at = datetime.now(timezone.utc)
        record_audit(
            db, project_id=project.id, project_name=project.nome, action="comment_updated", actor=user,
            entity="comment", entity_label="Comentário", changes=[{"campo": "Comentário", "antes": before, "depois": payload.body}],
        )
        db.commit()
        db.refresh(comment)
    return comment_dict(comment)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(comment_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    comment = db.get(ProjectComment, comment_id)
    if comment is None:
        raise HTTPException(status_code=404, detail="Comentário não encontrado")
    project = require_comment_access(db, user, comment.project_id)
    if comment.author_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Só o autor ou um administrador pode remover o comentário")
    record_audit(
        db, project_id=project.id, project_name=project.nome, action="comment_deleted", actor=user,
        entity="comment", entity_label=f"Comentário de {comment.author_name or 'usuário removido'}",
        changes=[{"campo": "Comentário", "antes": comment.body, "depois": ""}],
    )
    db.delete(comment)
    db.commit()


@router.put("/projects/{project_id}")
def update_project(project_id: str, payload: ProjectPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = require_project_editor(db, user, project_id)
    ensure_not_stale(project.updated_at, payload.expected_updated_at, "Este projeto foi alterado desde que você o abriu. Reabra e tente novamente.")

    values = project_payload_values(payload)
    if project_id != payload.id:
        if db.get(Project, payload.id) is not None:
            raise HTTPException(status_code=409, detail="Já existe um projeto com este ID")
        values["created_at"] = project.created_at
        values["created_by"] = project.created_by
        values["status"] = project_status_from_payload(payload, values, project)
        before = snapshot(project, PROJECT_FIELDS)
        replacement = Project(**values)
        db.add(replacement)
        try:
            db.flush()
            db.execute(update(History).where(History.projeto_id == project_id).values(projeto_id=payload.id))
            db.execute(update(Entrega).where(Entrega.projeto_id == project_id).values(projeto_id=payload.id))
            db.execute(update(ProjectResponsible).where(
                ProjectResponsible.project_id == project_id
            ).values(project_id=payload.id))
            db.execute(update(ProjectComment).where(ProjectComment.project_id == project_id).values(project_id=payload.id))
            # O histórico do log acompanha o projeto: só o identificador aponta para o novo ID.
            db.execute(update(AuditLog).where(AuditLog.project_id == project_id).values(project_id=payload.id))
            changes = diff_fields(before, snapshot(replacement, PROJECT_FIELDS), PROJECT_FIELDS)
            if changes:
                record_audit(
                    db, project_id=payload.id, project_name=payload.nome, action="project_updated", actor=user,
                    entity="project", entity_label=payload.nome, changes=changes,
                )
            db.delete(project)
            db.commit()
        except IntegrityError as error:
            db.rollback()
            raise HTTPException(status_code=409, detail="Já existe um projeto com este ID") from error
        db.refresh(replacement)
        return project_dict(replacement)

    before = snapshot(project, PROJECT_FIELDS)
    for key, value in values.items():
        setattr(project, key, value)
    project.status = project_status_from_payload(payload, values, project)
    changes = diff_fields(before, snapshot(project, PROJECT_FIELDS), PROJECT_FIELDS)
    if changes:
        record_audit(
            db, project_id=project.id, project_name=project.nome, action="project_updated", actor=user,
            entity="project", entity_label=project.nome, changes=changes,
        )
    db.commit()
    db.refresh(project)
    return project_dict(project)


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projeto não encontrado")
    responsible_ids = [row.user_id for row in project.responsibles]
    activity_count = db.scalar(select(func.count(History.id)).where(History.projeto_id == project.id)) or 0
    entry = record_audit(
        db, project_id=project.id, project_name=project.nome, action="project_deleted", actor=user,
        entity="project", entity_label=project.nome,
        changes=diff_fields(
            snapshot(project, PROJECT_FIELDS), {},
            [f for f in PROJECT_FIELDS if f[0] in {
                "nome", "status", "inicio", "fim", "fim_previsto", "fim_real", "percentual_conclusao",
            }],
        )
        + [{"campo": "Atividades removidas", "antes": str(activity_count), "depois": "0"}],
    )
    db.flush()
    for responsible_id in responsible_ids:
        db.add(AuditLogViewer(audit_id=entry.id, user_id=responsible_id))
    db.delete(project)
    db.commit()
    return {"id": project_id}


@router.post("/history", status_code=status.HTTP_201_CREATED)
def create_history(payload: HistoryPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = require_project_editor(db, user, payload.projeto_id)
    old_end = project.fim
    extended = apply_activity_deadline(project, payload)
    values = payload.model_dump(exclude={"atualizar_fim_projeto", "expected_updated_at"})
    values["autor"] = actor_name_of(user)  # o autor é sempre quem está logado, nunca o texto enviado
    item = History(**values)
    db.add(item)
    db.flush()
    record_audit(
        db, project_id=project.id, project_name=project.nome, action="activity_created", actor=user,
        entity="activity", entity_label=activity_label(item), changes=activity_changes_on_create(item),
    )
    if extended:
        record_deadline_extension(db, project, old_end, user, item)
    sync_project_status_logged(db, project, f"Atividade registrada: {activity_label(item)}")
    db.commit()
    db.refresh(item)
    return history_dict(item)


@router.put("/history/{history_id}")
def update_history(history_id: int, payload: HistoryPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.scalar(select(History).where(History.id == history_id).with_for_update())
    if item is None:
        raise HTTPException(status_code=404, detail="Atividade não encontrada")
    require_project_editor(db, user, item.projeto_id)
    if item.projeto_id != payload.projeto_id:
        raise HTTPException(status_code=422, detail="O histórico não pode ser movido para outro projeto")
    ensure_activity_version(
        item.updated_at, payload.expected_updated_at,
        "Esta atividade foi alterada por outra pessoa desde que você a abriu. Feche, reabra a atividade e tente novamente.",
    )
    project = db.get(Project, item.projeto_id)
    old_end = project.fim
    extended = apply_activity_deadline(project, payload)
    before, before_tasks = snapshot(item, ACTIVITY_FIELDS), copy.deepcopy(item.tarefas)
    # O autor original é preservado: editar uma atividade não muda quem a registrou.
    for key, value in payload.model_dump(exclude={"atualizar_fim_projeto", "autor", "expected_updated_at"}).items():
        setattr(item, key, value)
    changes = diff_fields(before, snapshot(item, ACTIVITY_FIELDS), ACTIVITY_FIELDS) + diff_tasks(before_tasks, item.tarefas)
    if changes:
        current_version = item.updated_at
        if current_version.tzinfo is None:
            current_version = current_version.replace(tzinfo=timezone.utc)
        item.updated_at = max(
            datetime.now(timezone.utc),
            current_version + timedelta(microseconds=1),
        )
        record_audit(
            db, project_id=project.id, project_name=project.nome, action="activity_updated", actor=user,
            entity="activity", entity_label=activity_label(item), changes=changes,
        )
    if extended:
        record_deadline_extension(db, project, old_end, user, item)
    sync_project_status_logged(db, project, f"Atividade alterada: {activity_label(item)}")
    db.commit()
    db.refresh(item)
    return history_dict(item)


@router.delete("/history/{history_id}")
def delete_history(history_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.get(History, history_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Atividade não encontrada")
    project = require_project_editor(db, user, item.projeto_id)
    label = activity_label(item)
    record_audit(
        db, project_id=project.id, project_name=project.nome, action="activity_deleted", actor=user,
        entity="activity", entity_label=label,
        changes=diff_fields(snapshot(item, ACTIVITY_FIELDS), {}, [f for f in ACTIVITY_FIELDS if f[0] in {"data_evento", "inicio", "fim", "status_apos"}]),
    )
    db.delete(item)
    db.flush()
    sync_project_status_logged(db, project, f"Atividade excluída: {label}")
    db.commit()
    return {"id": history_id}


@router.get("/profiles")
def get_profiles(id: str | None = None, approved: bool | None = None, active: bool | None = None,
                 db: Session = Depends(get_db), viewer: User = Depends(get_current_user)):
    query = select(User).order_by(User.email)
    if id is not None:
        query = query.where(User.id == id)
    if approved is not None:
        query = query.where(User.approved.is_(approved))
    if active is not None:
        query = query.where(User.active.is_(active))
    users = db.scalars(query).all()
    if viewer.role == "admin":
        return [user_dict(user) for user in users]
    # Quem não é administrador vê só o necessário para escolher responsáveis: o próprio cadastro completo
    # e, dos demais, apenas id e nome (sem e-mail, papel ou situação da conta).
    return [user_dict(user) if user.id == viewer.id else user_public_dict(user) for user in users]


@router.patch("/profiles/{user_id}")
def update_profile(user_id: str, payload: dict, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    if "approved" in payload:
        user.approved = bool(payload["approved"])
    db.commit()
    return user_dict(user)


@router.get("/project-responsibles")
def get_project_responsibles(project_id: str | None = None, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    query = select(ProjectResponsible)
    if project_id:
        query = query.where(ProjectResponsible.project_id == project_id)
    return [{"project_id": row.project_id, "user_id": row.user_id} for row in db.scalars(query).all()]


@router.get("/project-views")
def get_project_views(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [row.project_id for row in db.scalars(select(ProjectView).where(ProjectView.user_id == user.id)).all()]


@router.post("/project-views")
def mark_project_view(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project_id = str(payload.get("project_id", ""))
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Projeto não encontrado")
    if project.created_by != user.id and db.get(ProjectResponsible, (project_id, user.id)) is None:
        raise HTTPException(status_code=403, detail="Somente responsáveis podem registrar a visualização")
    key = (project_id, user.id)
    if db.get(ProjectView, key) is None:
        db.add(ProjectView(project_id=project_id, user_id=user.id))
        db.commit()
    return {"project_id": project_id}


# --- Log de alterações (somente leitura: não há rotas para editar ou apagar registros) ---------------

@router.get("/audit-log")
def get_audit_log(
    project_id: str | None = None,
    actor_id: str | None = None,
    action: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    tz_offset: int = Query(0, ge=-900, le=900),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    items, total = query_audit(
        db, user, project_id=project_id, actor_id=actor_id, action=action,
        date_from=date_from, date_to=date_to, tz_offset_minutes=tz_offset, limit=limit, offset=offset,
    )
    return {"items": [audit_dict(item) for item in items], "total": total}


@router.get("/audit-log/latest")
def get_audit_log_latest(limit: int = Query(15, ge=1, le=50), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [audit_dict(item) for item in latest_by_project(db, user, limit)]


@router.get("/audit-log/filters")
def get_audit_log_filters(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return filter_options(db, user)


@router.get("/audit-log/unseen")
def get_audit_log_unseen(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return unseen_counts(db, user)


@router.post("/audit-log/seen")
def mark_audit_log_seen(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project_id = str(payload.get("project_id", ""))
    marked = mark_changes_seen(db, user, project_id)
    db.commit()
    return {"project_id": project_id, "marked": marked}


@router.post("/project-responsibles", status_code=status.HTTP_201_CREATED)
def add_project_responsibles(payload: list[dict], db: Session = Depends(get_db), actor: User = Depends(require_admin)):
    for row in payload:
        project_id = str(row.get("project_id", ""))
        user_id = str(row.get("user_id", ""))
        project, responsible = db.get(Project, project_id), db.get(User, user_id)
        if not project or not responsible:
            raise HTTPException(status_code=422, detail="Projeto ou usuário inválido")
        if db.get(ProjectResponsible, (project_id, user_id)) is None:
            db.add(ProjectResponsible(project_id=project_id, user_id=user_id))
            record_audit(
                db, project_id=project.id, project_name=project.nome, action="responsible_added", actor=actor,
                entity="responsible", entity_label=actor_name_of(responsible),
                changes=[{"campo": "Responsável", "antes": "", "depois": actor_name_of(responsible)}],
            )
    db.commit()
    return payload


@router.delete("/project-responsibles")
def remove_project_responsibles(project_id: str, user_id: list[str] = Query(...), db: Session = Depends(get_db), actor: User = Depends(require_admin)):
    rows = db.scalars(select(ProjectResponsible).where(
        ProjectResponsible.project_id == project_id,
        ProjectResponsible.user_id.in_(user_id),
    )).all()
    project = db.get(Project, project_id)
    for row in rows:
        if project is not None:
            record_audit(
                db, project_id=project.id, project_name=project.nome, action="responsible_removed", actor=actor,
                entity="responsible", entity_label=actor_name_of(row.user),
                changes=[{"campo": "Responsável", "antes": actor_name_of(row.user), "depois": ""}],
            )
        db.delete(row)
    db.commit()
    return {"removed": len(rows)}


@router.post("/units", status_code=status.HTTP_201_CREATED)
def create_unit(payload: UnitPayload, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    name = payload.name.strip().upper()
    if db.get(Unit, name):
        raise HTTPException(status_code=409, detail="Essa unidade já está cadastrada")
    db.add(Unit(name=name))
    db.commit()
    return {"name": name}


@router.patch("/units/{old_name}")
def rename_unit(old_name: str, payload: UnitPayload, db: Session = Depends(get_db), actor: User = Depends(require_admin)):
    unit = db.get(Unit, old_name)
    new_name = payload.name.strip().upper()
    if unit is None:
        raise HTTPException(status_code=404, detail="Unidade não encontrada")
    if new_name != old_name and db.get(Unit, new_name):
        raise HTTPException(status_code=409, detail="Essa unidade já está cadastrada")
    for project in db.scalars(select(Project).where(Project.unidades.is_not(None))).all():
        parts = [part.strip() for part in re.split(r"[,;/]", project.unidades) if part.strip()]
        if old_name in parts:
            old_value = project.unidades
            project.unidades = ", ".join(new_name if part == old_name else part for part in parts)
            if new_name != old_name:
                record_audit(
                    db, project_id=project.id, project_name=project.nome, action="project_updated", actor=actor,
                    entity="project", entity_label=f"Unidade renomeada: {old_name} → {new_name}",
                    changes=[{"campo": "Unidades", "antes": format_value(old_value), "depois": format_value(project.unidades)}],
                )
    db.delete(unit)
    db.flush()
    db.add(Unit(name=new_name))
    db.commit()
    return {"name": new_name}


@router.get("/admin/users")
def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return {"users": [user_dict(user) for user in db.scalars(select(User).order_by(User.email)).all()]}


@router.post("/admin/users/actions")
def manage_user(payload: UserActionPayload, db: Session = Depends(get_db), actor: User = Depends(require_admin)):
    if payload.action == "create":
        email = (payload.email or "").strip().lower()
        full_name = (payload.full_name or "").strip()
        role = payload.role or "user"
        if "@" not in email or not full_name or role not in {"user", "admin"}:
            raise HTTPException(status_code=422, detail="Informe nome, e-mail e papel válidos")
        if db.scalar(select(User.id).where(User.email == email)):
            raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado")
        user = User(id=str(uuid4()), email=email, full_name=full_name, role=role, approved=False, active=True)
        db.add(user)
        db.commit()
        return {"user": user_dict(user)}

    if payload.action == "send_access":
        user = db.scalar(select(User).where(User.email == (payload.email or "").strip().lower()))
        if user is None:
            raise HTTPException(status_code=404, detail="Usuário não encontrado")
        if reset_email_recently_sent(user):
            # Um novo token invalidaria o link do e-mail anterior; o administrador é avisado em vez de reenviar.
            raise HTTPException(
                status_code=429,
                detail="Um link de acesso já foi enviado para este usuário há menos de 1 minuto. Aguarde e use o e-mail mais recente.",
            )
        token = issue_reset_token(user)
        db.commit()
        send_password_email(user.email, token)
        return {"message": "Link de acesso enviado"}

    user = db.get(User, payload.id) if payload.id else None
    if user is None:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    if payload.action == "update":
        email = (payload.email or user.email).strip().lower()
        duplicate = db.scalar(select(User.id).where(User.email == email, User.id != user.id))
        if duplicate:
            raise HTTPException(status_code=409, detail="Este e-mail já está em uso")
        role = payload.role or user.role
        if role not in {"user", "admin"}:
            raise HTTPException(status_code=422, detail="Papel inválido")
        if role != "admin":
            ensure_another_admin(db, user)
        user.email = email
        user.full_name = (payload.full_name or user.full_name).strip()
        user.role = role
    elif payload.action == "approve":
        user.approved = True
    elif payload.action in {"activate", "deactivate"}:
        activating = payload.action == "activate"
        if not activating and user.id == actor.id:
            raise HTTPException(status_code=409, detail="Não é possível inativar sua própria conta")
        if not activating:
            ensure_another_admin(db, user)
        if not activating:
            user.session_version = (user.session_version or 0) + 1
        user.active = activating
    elif payload.action == "delete":
        if user.id == actor.id:
            raise HTTPException(status_code=409, detail="Não é possível excluir sua própria conta")
        ensure_another_admin(db, user)
        for assignment in list(user.project_assignments):
            assigned = db.get(Project, assignment.project_id)
            if assigned is not None:
                record_audit(
                    db, project_id=assigned.id, project_name=assigned.nome, action="responsible_removed", actor=actor,
                    entity="responsible", entity_label=actor_name_of(user),
                    changes=[{"campo": "Responsável", "antes": actor_name_of(user), "depois": ""}],
                )
        db.delete(user)
    else:
        raise HTTPException(status_code=422, detail="Ação de usuário inválida")
    db.commit()
    return {"user": user_dict(user) if payload.action != "delete" else None}
