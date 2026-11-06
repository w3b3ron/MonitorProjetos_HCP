"""Pedido de redefinição de senha: sem e-mails duplicados por cliques repetidos."""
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


@compiles(JSONB, "sqlite")
def _jsonb_as_json(type_, compiler, **kw):
    return "JSON"


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("APP_PUBLIC_URL", "http://localhost:8080")

    sent = []
    monkeypatch.setattr(routes, "send_password_email", lambda email, token: sent.append((email, token)))

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    with Session() as db:
        db.add(User(id="u1", email="ana@example.com", role="user", approved=True, active=True))
        db.add(User(id="u2", email="inativo@example.com", role="user", approved=True, active=False))
        db.add(User(id="adm", email="admin@example.com", role="admin", approved=True, active=True))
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

    def override_admin():
        with Session() as db:
            return db.get(User, "adm")

    app.dependency_overrides[routes.require_admin] = override_admin
    client = TestClient(app)
    client.sent = sent
    client.session_factory = Session
    return client


def request_reset(client, email="ana@example.com"):
    return client.post("/api/auth/password-reset", json={"email": email})


def test_first_request_sends_one_email(env):
    assert request_reset(env).status_code == 200
    assert len(env.sent) == 1 and env.sent[0][0] == "ana@example.com"


def test_repeated_clicks_send_only_one_email(env):
    responses = [request_reset(env) for _ in range(8)]
    assert all(r.status_code == 200 for r in responses)
    assert len({r.json()["message"] for r in responses}) == 1
    assert len(env.sent) == 1


def test_first_link_stays_valid_after_repeated_clicks(env):
    """Cliques repetidos não podem trocar o token: o link do primeiro e-mail continua válido."""
    request_reset(env)
    token = env.sent[0][1]
    for _ in range(5):
        request_reset(env)
    with env.session_factory() as db:
        stored_hash = db.query(User).filter_by(id="u1").one().reset_token_hash
    assert stored_hash == hashlib.sha256(token.encode()).hexdigest()


def test_new_email_is_sent_after_the_cooldown(env):
    request_reset(env)
    with env.session_factory() as db:
        user = db.query(User).filter_by(id="u1").one()
        user.reset_token_expires_at = datetime.now(timezone.utc) + routes.RESET_TOKEN_TTL - timedelta(seconds=61)
        db.commit()
    request_reset(env)
    assert len(env.sent) == 2


def test_unknown_and_inactive_accounts_get_same_answer_without_email(env):
    known = request_reset(env).json()
    unknown = request_reset(env, "ninguem@example.com").json()
    inactive = request_reset(env, "inativo@example.com").json()
    assert known == unknown == inactive
    assert [email for email, _ in env.sent] == ["ana@example.com"]


def send_access(client, email="ana@example.com"):
    return client.post("/api/admin/users/actions", json={"action": "send_access", "email": email})


def test_admin_send_access_sends_one_email_and_blocks_repeated_clicks(env):
    first = send_access(env)
    assert first.status_code == 200
    repeated = [send_access(env) for _ in range(7)]
    assert all(r.status_code == 429 for r in repeated)
    assert "há menos de 1 minuto" in repeated[0].json()["detail"]
    assert len(env.sent) == 1


def test_admin_first_link_stays_valid_after_repeated_clicks(env):
    send_access(env)
    token = env.sent[0][1]
    for _ in range(5):
        send_access(env)
    with env.session_factory() as db:
        stored_hash = db.query(User).filter_by(id="u1").one().reset_token_hash
    assert stored_hash == hashlib.sha256(token.encode()).hexdigest()


def test_admin_can_resend_after_cooldown(env):
    send_access(env)
    with env.session_factory() as db:
        user = db.query(User).filter_by(id="u1").one()
        user.reset_token_expires_at = datetime.now(timezone.utc) + routes.RESET_TOKEN_TTL - timedelta(seconds=61)
        db.commit()
    assert send_access(env).status_code == 200
    assert len(env.sent) == 2


def test_admin_send_access_is_independent_per_user(env):
    assert send_access(env, "ana@example.com").status_code == 200
    assert send_access(env, "inativo@example.com").status_code == 200
    assert len(env.sent) == 2


def test_admin_send_access_unknown_user(env):
    assert send_access(env, "ninguem@example.com").status_code == 404
    assert env.sent == []


def test_forgot_password_and_admin_button_share_the_cooldown(env):
    request_reset(env)
    assert send_access(env).status_code == 429
    assert len(env.sent) == 1
