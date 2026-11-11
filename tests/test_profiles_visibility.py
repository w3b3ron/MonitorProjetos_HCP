"""/profiles: administrador vê tudo; os demais só id e nome dos outros usuários."""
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
    state = {"user": "adm"}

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
    return client


def test_admin_sees_full_profiles(env):
    rows = {r["id"]: r for r in env.get("/api/profiles").json()}
    assert rows["ana"]["email"] == "ana@example.com" and rows["ana"]["role"] == "user" and "approved" in rows["ana"]


def test_regular_user_sees_only_id_and_name_of_others(env):
    env.as_user("ana")
    rows = {r["id"]: r for r in env.get("/api/profiles").json()}
    assert set(rows) == {"adm", "ana", "bia"}
    for other in ("adm", "bia"):
        assert set(rows[other]) == {"id", "full_name"}
    assert rows["adm"]["full_name"] == "Admin"
    assert rows["bia"]["full_name"] == "bia"  # sem nome cadastrado: usa a parte antes do @, nunca o e-mail inteiro
    assert "@" not in str(rows["adm"]) + str(rows["bia"])


def test_regular_user_still_sees_own_full_profile(env):
    env.as_user("ana")
    own = env.get("/api/profiles", params={"id": "ana"}).json()[0]
    assert own["email"] == "ana@example.com" and own["role"] == "user"


def test_filters_still_work_for_regular_user(env):
    env.as_user("ana")
    assert [r["id"] for r in env.get("/api/profiles", params={"active": "true"}).json()] == ["adm", "ana", "bia"]


def test_only_admin_can_change_profiles(env):
    env.as_user("ana")
    assert env.patch("/api/profiles/bia", json={"approved": False}).status_code == 403
