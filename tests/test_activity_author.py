"""Atividades: o autor é sempre o usuário logado e edições simultâneas são detectadas."""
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
    client.session_factory = Session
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


# --- conflito de edição nas atividades -------------------------------------------------------------------------------

def test_editing_with_current_version_works_and_version_changes(env):
    created = env.post("/api/history", json=activity()).json()
    assert created["updated_at"]
    edited = env.put(f"/api/history/{created['id']}", json=activity(descricao="Segunda", expected_updated_at=created["updated_at"]))
    assert edited.status_code == 200


def test_stale_version_is_refused_with_clear_message(env):
    created = env.post("/api/history", json=activity()).json()
    first = env.put(f"/api/history/{created['id']}", json=activity(descricao="Pessoa A", expected_updated_at=created["updated_at"]))
    assert first.status_code == 200
    # A segunda pessoa abriu a atividade antes e ainda tem a versão antiga
    second = env.put(f"/api/history/{created['id']}", json=activity(descricao="Pessoa B", expected_updated_at=created["updated_at"]))
    assert second.status_code == 409 and "outra pessoa" in second.json()["detail"]
    current = [h for h in env.get("/api/history").json() if h["id"] == created["id"]][0]
    assert current["descricao"] == "Pessoa A"
    retry = env.put(f"/api/history/{created['id']}", json=activity(descricao="Pessoa B", expected_updated_at=current["updated_at"]))
    assert retry.status_code == 200


def test_legacy_activity_without_version_can_be_edited(env):
    from api.models import History
    created = env.post("/api/history", json=activity()).json()
    with env.session_factory() as db:
        db.query(History).filter_by(id=created["id"]).update({"updated_at": None})
        db.commit()
    assert env.put(f"/api/history/{created['id']}", json=activity(descricao="Antiga", expected_updated_at=created["updated_at"])).status_code == 200


def test_request_without_version_still_works(env):
    created = env.post("/api/history", json=activity()).json()
    assert env.put(f"/api/history/{created['id']}", json=activity(descricao="Sem versão")).status_code == 200
