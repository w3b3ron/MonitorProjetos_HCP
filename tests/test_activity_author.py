"""O autor da atividade é sempre o usuário logado; o texto enviado pelo navegador é ignorado."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api import routes
from api.database import get_db
from api.models import Base, User
from api.security import get_current_user


@compiles(JSONB, "sqlite")
def _jsonb_as_json(type_, compiler, **kw):
    return "JSON"


@pytest.fixture()
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    with Session() as db:
        db.add_all([
            User(id="adm", email="admin@example.com", full_name="Admin", role="admin", approved=True, active=True),
            User(id="ana", email="ana@example.com", full_name="Ana Souza", role="user", approved=True, active=True),
            User(id="bia", email="bia@example.com", full_name="", role="user", approved=True, active=True),
        ])
        db.commit()
    state = {"user": "ana"}

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with Session() as db:
            return db.get(User, state["user"])

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)
    client.as_user = lambda uid: state.__setitem__("user", uid)
    client.post("/api/projects", json={"id": "P1", "nome": "Projeto", "responsible_ids": ["ana", "bia"]})
    return client


def activity(**overrides):
    data = {"projeto_id": "P1", "data_evento": "2026-11-04", "descricao": "Feito", "autor": "Outra Pessoa"}
    data.update(overrides)
    return data


def test_author_comes_from_the_logged_user_not_from_the_request(env):
    created = env.post("/api/history", json=activity())
    assert created.status_code == 201
    assert created.json()["autor"] == "Ana Souza"


def test_request_without_author_is_accepted(env):
    payload = activity()
    del payload["autor"]
    assert env.post("/api/history", json=payload).json()["autor"] == "Ana Souza"


def test_user_without_name_falls_back_to_email(env):
    env.as_user("bia")
    assert env.post("/api/history", json=activity()).json()["autor"] == "bia@example.com"


def test_editing_keeps_the_original_author(env):
    hid = env.post("/api/history", json=activity()).json()["id"]
    env.as_user("adm")
    edited = env.put(f"/api/history/{hid}", json=activity(descricao="Revisado", autor="Admin"))
    assert edited.status_code == 200
    assert edited.json()["autor"] == "Ana Souza" and edited.json()["descricao"] == "Revisado"
    items = env.get("/api/audit-log", params={"action": "activity_updated"}).json()["items"]
    assert all(change["campo"] != "Autor" for change in items[0]["changes"])
