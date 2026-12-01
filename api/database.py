import os
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker

from .models import Base, Unit, User


DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://localhost:5432/hcp_monitor")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

DEFAULT_UNITS = (
    "HMR", "HSS", "HMA", "HCP", "UPA IGARASSU", "UPAE PALMARES",
    "UPAE BELO JARDIM", "UPAE CARUARU", "UPAE ARCOVERDE", "TODAS",
)


def initialize_database():
    from .security import hash_password, jwt_secret

    jwt_secret()  # falha na inicialização se a chave não estiver configurada
    if "replace" in DATABASE_URL.lower():
        raise RuntimeError("Substitua o valor ilustrativo de POSTGRES_PASSWORD no arquivo .env")

    Base.metadata.create_all(bind=engine)
    project_columns = {column["name"] for column in inspect(engine).get_columns("projects")}
    project_additions = {
        "created_by": "VARCHAR(36) REFERENCES users(id) ON DELETE SET NULL",
        "objetivo": "TEXT NOT NULL DEFAULT ''",
        "area_solicitante": "VARCHAR(200) NOT NULL DEFAULT ''",
        "solicitante": "VARCHAR(200) NOT NULL DEFAULT ''",
        "fim_previsto": "DATE",
        "fim_real": "DATE",
        "percentual_conclusao": "INTEGER NOT NULL DEFAULT 0",
        "tecnologias": "TEXT NOT NULL DEFAULT ''",
        "dependencias": "TEXT NOT NULL DEFAULT ''",
        "riscos": "TEXT NOT NULL DEFAULT ''",
        "esforco_horas": "DOUBLE PRECISION NOT NULL DEFAULT 0",
        "criticidade": "VARCHAR(40) NOT NULL DEFAULT 'Média'",
        "etapa": "VARCHAR(40) NOT NULL DEFAULT 'Não iniciado'",
    }
    added_fim_previsto = "fim_previsto" not in project_columns
    added_etapa = "etapa" not in project_columns
    with engine.begin() as connection:
        for column, definition in project_additions.items():
            if column not in project_columns:
                connection.execute(text(f"ALTER TABLE projects ADD COLUMN {column} {definition}"))
        if added_fim_previsto:
            connection.execute(text("UPDATE projects SET fim_previsto = fim WHERE fim IS NOT NULL"))
        if added_etapa:
            connection.execute(text("""
                UPDATE projects AS p
                SET etapa = COALESCE(
                    (
                        SELECT h.status_apos FROM history AS h
                        WHERE h.projeto_id = p.id
                          AND h.status_apos IN
                            ('Não iniciado', 'Em andamento', 'Em validação', 'Aguardando terceiro', 'Em espera', 'Bloqueado', 'Concluído')
                        ORDER BY h.data_evento DESC, h.id DESC
                        LIMIT 1
                    ),
                    CASE
                        WHEN p.status IN ('Não iniciado', 'Em andamento', 'Em validação', 'Aguardando terceiro', 'Em espera', 'Bloqueado', 'Concluído')
                            THEN p.status
                        WHEN p.status IN ('No prazo', 'Atrasado') THEN 'Em andamento'
                        WHEN p.status = 'Pausado' THEN 'Em espera'
                        ELSE 'Não iniciado'
                    END
                )
            """))

        # Valores usados por versões antigas da interface ficam traduzidos para a nova lista.
        connection.execute(text("""
            UPDATE projects
            SET status = CASE
                WHEN status IN ('Em espera', 'Aguardando terceiro') THEN 'Pausado'
                WHEN status IN ('Em andamento', 'Em validação') AND fim_previsto < CURRENT_DATE
                    AND percentual_conclusao < 100 THEN 'Atrasado'
                WHEN status IN ('Em andamento', 'Em validação') THEN 'No prazo'
                WHEN status IN ('Não iniciado', 'No prazo', 'Atrasado', 'Pausado', 'Bloqueado', 'Concluído')
                    THEN status
                ELSE 'Não iniciado'
            END
            WHERE status IS NULL OR status NOT IN
                ('Não iniciado', 'No prazo', 'Atrasado', 'Pausado', 'Bloqueado', 'Concluído')
        """))
        connection.execute(text("""
            UPDATE projects SET percentual_conclusao =
                CASE WHEN percentual_conclusao < 0 THEN 0
                     WHEN percentual_conclusao > 100 THEN 100
                     ELSE percentual_conclusao END
            WHERE percentual_conclusao < 0 OR percentual_conclusao > 100
        """))

    project_constraints = {item["name"] for item in inspect(engine).get_check_constraints("projects")}
    with engine.begin() as connection:
        if "ck_projects_status_allowed" not in project_constraints:
            connection.execute(text("""
                ALTER TABLE projects ADD CONSTRAINT ck_projects_status_allowed
                CHECK (status IN ('Não iniciado', 'No prazo', 'Atrasado', 'Pausado', 'Bloqueado', 'Concluído'))
            """))
        if "ck_projects_percentual_conclusao_range" not in project_constraints:
            connection.execute(text("""
                ALTER TABLE projects ADD CONSTRAINT ck_projects_percentual_conclusao_range
                CHECK (percentual_conclusao BETWEEN 0 AND 100)
            """))
        if "ck_projects_etapa_allowed" not in project_constraints:
            connection.execute(text("""
                ALTER TABLE projects ADD CONSTRAINT ck_projects_etapa_allowed
                CHECK (etapa IN ('Não iniciado', 'Em andamento', 'Em validação', 'Aguardando terceiro', 'Em espera', 'Bloqueado', 'Concluído'))
            """))

    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS entregas (
                id SERIAL PRIMARY KEY,
                projeto_id VARCHAR(80) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                descricao TEXT NOT NULL,
                data_prevista DATE,
                data_real DATE,
                status VARCHAR(40) NOT NULL DEFAULT 'Pendente'
                    CHECK (status IN ('Pendente', 'Em andamento', 'Concluído', 'Atrasado')),
                responsavel VARCHAR(200) NOT NULL DEFAULT '',
                criado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
                atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_entregas_projeto_id ON entregas (projeto_id)"
        ))

    history_columns = {column["name"] for column in inspect(engine).get_columns("history")}
    with engine.begin() as connection:
        for column in ("inicio", "fim"):
            if column not in history_columns:
                connection.execute(text(f"ALTER TABLE history ADD COLUMN {column} DATE"))
        if "updated_at" not in history_columns:
            connection.execute(text(
                "ALTER TABLE history ADD COLUMN updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP"
            ))
        else:
            connection.execute(text(
                "UPDATE history SET updated_at = CURRENT_TIMESTAMP WHERE updated_at IS NULL"
            ))
            connection.execute(text(
                "ALTER TABLE history ALTER COLUMN updated_at SET DEFAULT CURRENT_TIMESTAMP"
            ))
            connection.execute(text(
                "ALTER TABLE history ALTER COLUMN updated_at SET NOT NULL"
            ))

    user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
    if "session_version" not in user_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0"))

    view_columns = {column["name"] for column in inspect(engine).get_columns("project_views")}
    if "changes_seen_at" not in view_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE project_views ADD COLUMN changes_seen_at TIMESTAMP WITH TIME ZONE"))

    with SessionLocal() as db:
        for name in DEFAULT_UNITS:
            if db.get(Unit, name) is None:
                db.add(Unit(name=name))

        if db.scalar(select(User.id).where(
            User.role == "admin", User.approved.is_(True), User.active.is_(True)
        )) is None:
            email = os.getenv("ADMIN_EMAIL", "").strip().lower()
            password = os.getenv("ADMIN_PASSWORD", "")
            if not email or "@" not in email or len(password) < 12 or "replace" in password.lower():
                raise RuntimeError("Configure ADMIN_EMAIL e ADMIN_PASSWORD (mínimo 12 caracteres) para inicializar o administrador")
            existing_user = db.query(User).filter_by(email=email).first()
            if existing_user:
                existing_user.full_name = os.getenv("ADMIN_FULL_NAME", "Administrador")
                existing_user.password_hash = hash_password(password)
                existing_user.role = "admin"
                existing_user.approved = True
                existing_user.active = True
            else:
                db.add(User(
                    id=str(uuid4()),
                    email=email,
                    full_name=os.getenv("ADMIN_FULL_NAME", "Administrador"),
                    password_hash=hash_password(password),
                    role="admin",
                    approved=True,
                    active=True,
                    created_at=datetime.now(timezone.utc),
                ))
        db.commit()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
