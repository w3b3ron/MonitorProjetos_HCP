"""Senha atual ao trocar a senha e encerramento das sessões abertas."""
import hashlib
from datetime import datetime, timedelta, timezone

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
from api.security import create_access_token, hash_password

OLD = "senha-antiga-123"
NEW = "senha-nova-4567"


@compiles(JSONB, "sqlite")
def _jsonb_as_json(type_, compiler, **kw):
    return "JSON"


@pytest.fixture()
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    with Session() as db:
        db.add(User(id="ana", email="ana@example.com", password_hash=hash_password(OLD), role="user", approved=True, active=True))
        db.add(User(id="adm", email="admin@example.com", password_hash=hash_password(OLD), role="admin", approved=True, active=True))
        db.add(User(id="adm2", email="admin2@example.com", password_hash=hash_password(OLD), role="admin", approved=True, active=True))
        db.commit()

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    client.session_factory = Session
    return client


def login(client, email="ana@example.com", password=OLD):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def me(client, token):
    return client.get("/api/auth/me", headers=auth(token)).status_code


def change(client, token, current=OLD, new=NEW):
    return client.post("/api/auth/password", headers=auth(token), json={"current_password": current, "password": new})


def test_current_password_is_required(env):
    token = login(env)
    assert env.post("/api/auth/password", headers=auth(token), json={"password": NEW}).status_code == 422


def test_wrong_current_password_is_refused_and_nothing_changes(env):
    token = login(env)
    response = change(env, token, current="errada-errada-1")
    assert response.status_code == 400 and "senha atual" in response.json()["detail"]
    assert me(env, token) == 200
    login(env)  # a senha antiga continua valendo


def test_new_password_must_differ_from_current(env):
    assert change(env, login(env), new=OLD).status_code == 422


def test_successful_change_returns_a_working_new_token(env):
    token = login(env)
    response = change(env, token)
    assert response.status_code == 200
    assert me(env, response.json()["access_token"]) == 200
    login(env, password=NEW)
    assert env.post("/api/auth/login", json={"email": "ana@example.com", "password": OLD}).status_code == 401


def test_other_open_sessions_end_after_password_change(env):
    session_a, session_b = login(env), login(env)
    new_token = change(env, session_a).json()["access_token"]
    assert me(env, session_a) == 401
    assert me(env, session_b) == 401
    assert me(env, new_token) == 200


def test_password_reset_link_ends_open_sessions(env):
    token = login(env)
    raw = "token-de-reset"
    with env.session_factory() as db:
        user = db.get(User, "ana")
        user.reset_token_hash = hashlib.sha256(raw.encode()).hexdigest()
        user.reset_token_expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
        db.commit()
    resp = env.post("/api/auth/password-reset/confirm", json={"token": raw, "password": NEW})
    assert resp.status_code == 200
    assert me(env, token) == 401
    login(env, password=NEW)


def test_deactivating_ends_sessions_even_after_reactivation(env):
    token = login(env)
    admin = login(env, "admin@example.com")
    act = lambda action: env.post("/api/admin/users/actions", headers=auth(admin), json={"action": action, "id": "ana"})
    assert act("deactivate").status_code == 200
    assert me(env, token) == 401  # a sessão deixa de valer na hora
    assert act("activate").status_code == 200
    assert me(env, token) == 401  # o token antigo não volta a valer


def test_wrong_current_password_attempts_are_limited(env):
    token = login(env)
    for _ in range(5):
        assert change(env, token, current="errada-errada-1").status_code == 400
    assert change(env, token, current="errada-errada-1").status_code == 429
    assert change(env, token).status_code == 429  # nem a senha certa passa durante o bloqueio


def test_token_without_version_still_works_until_first_change(env):
    # Tokens emitidos antes desta atualização não têm a versão; valem como versão 0.
    assert me(env, create_access_token("ana")) == 200
    token = login(env)
    change(env, token)
    assert me(env, create_access_token("ana")) == 401
