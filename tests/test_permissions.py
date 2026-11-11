"""Autenticação e permissões de cada rota, usando login e tokens de verdade (sem substituir a autenticação)."""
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
from api.models import Base, ProjectResponsible, User
from api import security

PASSWORD = "senha-forte-12345"
# Hash com poucas iterações só para acelerar os testes (a verificação lê as iterações do próprio hash).
_original_iterations = security.PASSWORD_ITERATIONS
security.PASSWORD_ITERATIONS = 1000
PASSWORD_HASH = security.hash_password(PASSWORD)
security.PASSWORD_ITERATIONS = _original_iterations


@compiles(JSONB, "sqlite")
def _jsonb_as_json(type_, compiler, **kw):
    return "JSON"


@pytest.fixture()
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    users = [
        ("adm", "admin", True, True), ("adm2", "admin", True, True),
        ("ana", "user", True, True),      # responsável pelo P1
        ("bia", "user", True, True),      # sem vínculo
        ("cris", "user", True, True),     # criador do P2 (sem ser responsável explícito depois de removida)
        ("pend", "user", False, True),    # cadastro pendente
        ("inat", "user", True, False),    # conta inativa
    ]
    with Session() as db:
        for uid, role, approved, active in users:
            db.add(User(id=uid, email=f"{uid}@example.com", full_name=uid.title(), password_hash=PASSWORD_HASH,
                        role=role, approved=approved, active=active))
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
    client.tokens = {}

    def token(uid):
        if uid not in client.tokens:
            response = client.post("/api/auth/login", json={"email": f"{uid}@example.com", "password": PASSWORD})
            assert response.status_code == 200, (uid, response.text)
            client.tokens[uid] = response.json()["access_token"]
        return {"Authorization": f"Bearer {client.tokens[uid]}"}

    client.login_as = token
    # Dados: P1 criado pelo admin com a Ana como responsável; P2 criado pela Cris.
    assert client.post("/api/projects", headers=token("adm"), json={"id": "P1", "nome": "Um", "responsible_ids": ["ana"]}).status_code == 201
    assert client.post("/api/projects", headers=token("cris"), json={"id": "P2", "nome": "Dois", "responsible_ids": []}).status_code == 201
    return client


def activity(pid="P1", **extra):
    return {"projeto_id": pid, "data_evento": "2026-11-04", "descricao": "Feito", **extra}


# --- sem login ---------------------------------------------------------------------------------------------------

PROTECTED = [
    ("get", "/api/auth/me"), ("post", "/api/auth/password"), ("get", "/api/projects"), ("get", "/api/history"),
    ("get", "/api/reports/consolidated"), ("get", "/api/units"), ("post", "/api/projects"), ("put", "/api/projects/P1"),
    ("delete", "/api/projects/P1"), ("post", "/api/history"), ("put", "/api/history/1"), ("delete", "/api/history/1"),
    ("get", "/api/profiles"), ("patch", "/api/profiles/ana"), ("get", "/api/project-responsibles"),
    ("get", "/api/project-views"), ("post", "/api/project-views"), ("get", "/api/audit-log"),
    ("get", "/api/audit-log/latest"), ("get", "/api/audit-log/filters"), ("get", "/api/audit-log/unseen"),
    ("post", "/api/audit-log/seen"), ("post", "/api/project-responsibles"), ("delete", "/api/project-responsibles"),
    ("post", "/api/units"), ("patch", "/api/units/HMR"), ("get", "/api/admin/users"), ("post", "/api/admin/users/actions"),
]


@pytest.mark.parametrize("method,path", PROTECTED)
def test_routes_require_login(env, method, path):
    assert env.request(method.upper(), path).status_code == 401


@pytest.mark.parametrize("headers", [{"Authorization": "Bearer lixo"}, {"Authorization": "Basic abc"}])
def test_invalid_tokens_are_refused(env, headers):
    assert env.get("/api/projects", headers=headers).status_code == 401


@pytest.mark.parametrize("uid,expected", [("pend", 403), ("inat", 403)])
def test_pending_and_inactive_accounts_cannot_log_in(env, uid, expected):
    response = env.post("/api/auth/login", json={"email": f"{uid}@example.com", "password": PASSWORD})
    assert response.status_code == expected


def test_token_of_account_inactivated_later_stops_working(env):
    headers = env.login_as("bia")
    assert env.get("/api/projects", headers=headers).status_code == 200
    env.post("/api/admin/users/actions", headers=env.login_as("adm"), json={"action": "deactivate", "id": "bia"})
    assert env.get("/api/projects", headers=headers).status_code in (401, 403)


# --- rotas só de administrador ------------------------------------------------------------------------------------

ADMIN_ONLY = [
    ("delete", "/api/projects/P1", None), ("patch", "/api/profiles/bia", {"approved": False}),
    ("post", "/api/project-responsibles", [{"project_id": "P1", "user_id": "bia"}]),
    ("delete", "/api/project-responsibles?project_id=P1&user_id=ana", None),
    ("post", "/api/units", {"name": "NOVA"}), ("patch", "/api/units/HMR", {"name": "X"}),
    ("get", "/api/admin/users", None), ("post", "/api/admin/users/actions", {"action": "approve", "id": "pend"}),
]


@pytest.mark.parametrize("method,path,body", ADMIN_ONLY)
@pytest.mark.parametrize("uid", ["ana", "bia", "cris"])
def test_admin_only_routes_refuse_regular_users(env, method, path, body, uid):
    kwargs = {"json": body} if body is not None else {}
    assert getattr(env, method)(path, headers=env.login_as(uid), **kwargs).status_code == 403


def test_project_still_exists_after_refused_delete(env):
    env.delete("/api/projects/P1", headers=env.login_as("ana"))
    assert any(p["id"] == "P1" for p in env.get("/api/projects", headers=env.login_as("bia")).json())


# --- quem pode editar projeto e atividades -------------------------------------------------------------------------

def test_everyone_logged_in_can_read(env):
    for uid in ("adm", "ana", "bia", "cris"):
        assert env.get("/api/projects", headers=env.login_as(uid)).status_code == 200
        assert env.get("/api/history", headers=env.login_as(uid)).status_code == 200


def test_unrelated_user_cannot_edit_project_or_activities(env):
    hid = env.post("/api/history", headers=env.login_as("ana"), json=activity()).json()["id"]
    bia = env.login_as("bia")
    assert env.put("/api/projects/P1", headers=bia, json={"id": "P1", "nome": "Invadido"}).status_code == 403
    assert env.post("/api/history", headers=bia, json=activity()).status_code == 403
    assert env.put(f"/api/history/{hid}", headers=bia, json=activity(descricao="x")).status_code == 403
    assert env.delete(f"/api/history/{hid}", headers=bia).status_code == 403


def test_responsible_creator_and_admin_can_work_on_the_project(env):
    assert env.post("/api/history", headers=env.login_as("ana"), json=activity("P1")).status_code == 201      # responsável
    assert env.post("/api/history", headers=env.login_as("cris"), json=activity("P2")).status_code == 201     # criadora
    assert env.post("/api/history", headers=env.login_as("adm"), json=activity("P2")).status_code == 201      # admin
    assert env.put("/api/projects/P1", headers=env.login_as("ana"), json={"id": "P1", "nome": "Um editado"}).status_code == 200


def test_creator_who_is_not_responsible_anymore_keeps_access_but_stranger_does_not(env):
    env.delete("/api/project-responsibles?project_id=P2&user_id=cris", headers=env.login_as("adm"))
    assert env.post("/api/history", headers=env.login_as("cris"), json=activity("P2")).status_code == 201
    assert env.post("/api/history", headers=env.login_as("ana"), json=activity("P2")).status_code == 403


def test_responsible_of_one_project_cannot_touch_another(env):
    assert env.post("/api/history", headers=env.login_as("ana"), json=activity("P2")).status_code == 403


def test_activity_cannot_be_moved_to_another_project(env):
    hid = env.post("/api/history", headers=env.login_as("ana"), json=activity("P1")).json()["id"]
    assert env.put(f"/api/history/{hid}", headers=env.login_as("adm"), json=activity("P2")).status_code == 422


def test_duplicate_project_id_is_refused(env):
    assert env.post("/api/projects", headers=env.login_as("bia"), json={"id": "P1", "nome": "Outro"}).status_code == 409


# --- cadastro, aprovação e contas ----------------------------------------------------------------------------------

def test_signup_approval_and_first_login(env):
    assert env.post("/api/auth/signup", json={"email": "Nova@Example.com", "password": PASSWORD}).status_code == 201
    assert env.post("/api/auth/login", json={"email": "nova@example.com", "password": PASSWORD}).status_code == 403
    with env.session_factory() as db:
        new_id = db.query(User).filter_by(email="nova@example.com").one().id
    assert env.post("/api/admin/users/actions", headers=env.login_as("adm"), json={"action": "approve", "id": new_id}).status_code == 200
    assert env.post("/api/auth/login", json={"email": "nova@example.com", "password": PASSWORD}).status_code == 200


def test_signup_validations(env):
    assert env.post("/api/auth/signup", json={"email": "curta@example.com", "password": "curta"}).status_code == 422
    assert env.post("/api/auth/signup", json={"email": "semarroba", "password": PASSWORD}).status_code == 422
    assert env.post("/api/auth/signup", json={"email": "ana@example.com", "password": PASSWORD}).status_code == 409


def test_login_errors_do_not_reveal_whether_the_account_exists(env):
    unknown = env.post("/api/auth/login", json={"email": "ninguem@example.com", "password": "qualquer-coisa-1"})
    wrong = env.post("/api/auth/login", json={"email": "bia@example.com", "password": "qualquer-coisa-1"})
    assert unknown.status_code == wrong.status_code == 401 and unknown.json() == wrong.json()


def test_cannot_remove_or_demote_the_last_admin(env):
    admin = env.login_as("adm")
    env.post("/api/admin/users/actions", headers=admin, json={"action": "deactivate", "id": "adm2"})
    # adm2 está inativo: adm é o último administrador ativo
    last = env.post("/api/admin/users/actions", headers=env.login_as("adm"), json={"action": "update", "id": "adm", "role": "user"})
    assert last.status_code in (409, 422, 400)


def test_admin_cannot_delete_or_inactivate_own_account(env):
    admin = env.login_as("adm")
    assert env.post("/api/admin/users/actions", headers=admin, json={"action": "delete", "id": "adm"}).status_code == 409
    assert env.post("/api/admin/users/actions", headers=admin, json={"action": "deactivate", "id": "adm"}).status_code == 409


def test_unknown_admin_action_and_user(env):
    admin = env.login_as("adm")
    assert env.post("/api/admin/users/actions", headers=admin, json={"action": "explodir", "id": "ana"}).status_code in (404, 422)
    assert env.post("/api/admin/users/actions", headers=admin, json={"action": "approve", "id": "naoexiste"}).status_code == 404


def test_deleting_a_user_removes_their_assignments(env):
    env.post("/api/admin/users/actions", headers=env.login_as("adm"), json={"action": "delete", "id": "ana"})
    with env.session_factory() as db:
        assert db.get(ProjectResponsible, ("P1", "ana")) is None


# --- redefinição de senha --------------------------------------------------------------------------------------------

def test_reset_confirm_with_unknown_token_is_refused(env):
    response = env.post("/api/auth/password-reset/confirm", json={"token": "inexistente", "password": PASSWORD})
    assert response.status_code == 400


def test_password_reset_request_never_reveals_accounts(env, monkeypatch):
    monkeypatch.setattr(routes, "send_password_email", lambda *a, **k: None)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("APP_PUBLIC_URL", "http://localhost")
    a = env.post("/api/auth/password-reset", json={"email": "ana@example.com"})
    b = env.post("/api/auth/password-reset", json={"email": "ninguem@example.com"})
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
