import argparse
import csv
import json
from datetime import date
from pathlib import Path

from sqlalchemy import select, text

from .database import SessionLocal
from .models import History, Project, ProjectResponsible, Unit, User


def read_rows(folder: Path, filename: str) -> list[dict[str, str]]:
    path = folder / filename
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def parse_date(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


def import_folder(folder: Path) -> dict[str, int]:
    counts = {"users": 0, "projects": 0, "history": 0, "units": 0, "responsibles": 0}
    old_to_new_user_id: dict[str, str] = {}

    with SessionLocal() as db:
        for row in read_rows(folder, "profiles.csv"):
            old_id = row.get("id", "").strip()
            email = row.get("email", "").strip().lower()
            if not old_id or not email:
                continue
            user = db.get(User, old_id) or db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(id=old_id, email=email, full_name=row.get("full_name", ""), password_hash=None)
                db.add(user)
            elif user.email == email:
                user.full_name = row.get("full_name") or user.full_name
            if user.role != "admin":
                user.role = row.get("role") if row.get("role") in {"admin", "user"} else "user"
            user.approved = row.get("approved", "false").lower() == "true"
            user.active = row.get("active", "true").lower() == "true"
            old_to_new_user_id[old_id] = user.id
            counts["users"] += 1

        for row in read_rows(folder, "projects.csv"):
            project_id = row.get("id", "").strip()
            if not project_id:
                continue
            project = db.get(Project, project_id)
            if project is None:
                project = Project(id=project_id, nome=row.get("nome", ""))
                db.add(project)
            for key in ("nome", "tipo", "escopo", "unidades", "beneficios", "responsavel", "prioridade", "status"):
                if key in row and row[key] is not None:
                    setattr(project, key, row[key])
            project.inicio = parse_date(row.get("inicio"))
            project.fim = parse_date(row.get("fim"))
            counts["projects"] += 1

        for row in read_rows(folder, "history.csv"):
            raw_id = row.get("id", "").strip()
            project_id = row.get("projeto_id", "").strip()
            if not project_id or db.get(Project, project_id) is None:
                continue
            history_id = int(raw_id) if raw_id.isdigit() else None
            item = db.get(History, history_id) if history_id else None
            if item is None:
                item = History(projeto_id=project_id, data_evento=parse_date(row.get("data_evento")) or date.today())
                if history_id:
                    item.id = history_id
                db.add(item)
            for key in ("projeto_id", "autor", "descricao", "proxima_acao", "status_apos", "relacao"):
                if key in row:
                    setattr(item, key, row[key] or "")
            item.data_evento = parse_date(row.get("data_evento")) or date.today()
            activity_start, activity_end = parse_date(row.get("inicio")), parse_date(row.get("fim"))
            valid_period = activity_start and activity_end and activity_end >= activity_start
            item.inicio, item.fim = (activity_start, activity_end) if valid_period else (None, None)
            tasks = row.get("tarefas", "")
            item.tarefas = json.loads(tasks) if tasks else []
            counts["history"] += 1

        for row in read_rows(folder, "units.csv"):
            name = (row.get("name") or "").strip()
            if name and db.get(Unit, name) is None:
                db.add(Unit(name=name))
                counts["units"] += 1

        for row in read_rows(folder, "project_responsibles.csv"):
            project_id = (row.get("project_id") or "").strip()
            source_user_id = (row.get("user_id") or "").strip()
            user_id = old_to_new_user_id.get(source_user_id, source_user_id)
            if not db.get(Project, project_id) or not db.get(User, user_id):
                continue
            if db.get(ProjectResponsible, (project_id, user_id)) is None:
                db.add(ProjectResponsible(project_id=project_id, user_id=user_id))
                counts["responsibles"] += 1

            db.execute(text(
                "SELECT setval(pg_get_serial_sequence('history', 'id'), "
                "COALESCE((SELECT MAX(id) FROM history), 1), "
                "EXISTS(SELECT 1 FROM history))"
            ))
        db.commit()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Importa CSVs exportados do Supabase para o PostgreSQL próprio.")
    parser.add_argument("folder", type=Path, help="Pasta com os CSVs exportados")
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error("A pasta informada não existe")
    counts = import_folder(args.folder)
    for name, count in counts.items():
        print(f"{name}: {count}")
    print("Importação concluída. Usuários migrados devem redefinir suas senhas.")


if __name__ == "__main__":
    main()