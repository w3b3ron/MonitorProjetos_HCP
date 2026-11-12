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
    if "created_by" not in project_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE projects ADD COLUMN created_by VARCHAR(36) REFERENCES users(id) ON DELETE SET NULL"))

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
