"""Bloqueio temporário após tentativas de senha repetidas no login, e limite de cadastros por IP."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api import routes
from api.database import get_db
from api.models import AuthAttempt, Base, User
from api.security import hash_password


@compiles(JSONB, "sqlite")
def _jsonb_as_json(type_, compiler, **kw):
    return "JSON"


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    with Session() as db:
        for uid, email in (("a", "ana@example.com"), ("b", "bia@example.com")):
            db.add(User(id=uid, email=email, password_hash=hash_password("senha-correta-123"), role="user", approved=True, active=True))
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
    c = TestClient(app)
    c.session_factory = Session
    return c


def login(client, email="ana@example.com", password="senha-errada-123", headers=None):
    return client.post("/api/auth/login", json={"email": email, "password": password}, headers=headers)


def test_fifth_failure_still_401_and_sixth_attempt_is_blocked(client):
    assert [login(client).status_code for _ in range(5)] == [401] * 5
    blocked = login(client)
    assert blocked.status_code == 429
    assert "Aguarde" in blocked.json()["detail"] and blocked.headers["retry-after"] == "900"


def test_correct_password_is_also_blocked_during_lock(client):
    for _ in range(5):
        login(client)
    assert login(client, password="senha-correta-123").status_code == 429


def test_lock_ends_after_the_window(client):
    for _ in range(5):
        login(client)
    with client.session_factory() as db:
        db.execute(update(AuthAttempt).values(created_at=datetime.now(timezone.utc) - timedelta(minutes=16)))
        db.commit()
    assert login(client, password="senha-correta-123").status_code == 200


def test_success_clears_previous_failures(client):
    for _ in range(4):
        login(client)
    assert login(client, password="senha-correta-123").status_code == 200
    assert [login(client).status_code for _ in range(5)] == [401] * 5


def test_lock_is_per_email(client):
    for _ in range(5):
        login(client)
    assert login(client, "bia@example.com", "senha-correta-123").status_code == 200


def test_unknown_email_is_throttled_the_same_way(client):
    codes = [login(client, "ninguem@example.com").status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_email_case_and_spaces_do_not_bypass_the_lock(client):
    for variant in ("ana@example.com", " ANA@example.com", "Ana@Example.com ", "ana@example.com", "ANA@EXAMPLE.COM"):
        login(client, variant)
    assert login(client, "ana@example.com", "senha-correta-123").status_code == 429


def test_ip_limit_blocks_many_different_emails(client, monkeypatch):
    monkeypatch.setenv("LOGIN_MAX_FAILURES_PER_IP", "4")
    for i in range(4):
        assert login(client, f"x{i}@example.com").status_code == 401
    assert login(client, "bia@example.com", "senha-correta-123").status_code == 429


def test_forwarded_header_is_ignored_unless_proxy_is_trusted(client, monkeypatch):
    monkeypatch.setenv("LOGIN_MAX_FAILURES_PER_IP", "3")
    for i in range(3):
        login(client, f"x{i}@example.com", headers={"X-Forwarded-For": f"10.0.0.{i}"})
    assert login(client, "bia@example.com", "senha-correta-123", headers={"X-Forwarded-For": "10.9.9.9"}).status_code == 429


def test_trusted_proxy_uses_the_forwarded_address(client, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("LOGIN_MAX_FAILURES_PER_IP", "3")
    for i in range(3):
        login(client, f"x{i}@example.com", headers={"X-Forwarded-For": "10.0.0.5"})
    assert login(client, "bia@example.com", "senha-correta-123", headers={"X-Forwarded-For": "10.0.0.5"}).status_code == 429
    assert login(client, "bia@example.com", "senha-correta-123", headers={"X-Forwarded-For": "10.0.0.6"}).status_code == 200


def test_signup_limit_per_ip(client, monkeypatch):
    monkeypatch.setenv("SIGNUP_MAX_PER_IP_PER_HOUR", "3")
    codes = [client.post("/api/auth/signup", json={"email": f"n{i}@example.com", "password": "uma-senha-longa-1"}).status_code for i in range(4)]
    assert codes == [201, 201, 201, 429]


def test_old_attempts_do_not_count_and_are_cleaned_up(client):
    with client.session_factory() as db:
        db.add(AuthAttempt(kind="login_failed", email="ana@example.com", ip="testclient", created_at=datetime.now(timezone.utc) - timedelta(days=2)))
        db.commit()
    assert login(client).status_code == 401
    with client.session_factory() as db:
        assert db.query(AuthAttempt).filter(AuthAttempt.created_at < datetime.now(timezone.utc) - timedelta(days=1)).count() == 0
