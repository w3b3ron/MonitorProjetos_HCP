"""Comentários dos projetos: permissões, edição, remoção e registro no log."""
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
from api.models import Base, ProjectComment, User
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
        for uid, role in (("adm", "admin"), ("ana", "user"), ("bia", "user"), ("cris", "user")):
            db.add(User(id=uid, email=f"{uid}@example.com", full_name=uid.capitalize(), role=role, approved=True, active=True))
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
    client.session_factory = Session
    client.as_user = lambda uid: state.__setitem__("user", uid)
    client.post("/api/projects", json={"id": "P1", "nome": "Projeto P1", "responsible_ids": ["ana"]})
    return client


def comment(client, text="Aguardando o fornecedor", pid="P1"):
    return client.post(f"/api/projects/{pid}/comments", json={"body": text})


def test_responsible_and_admin_can_comment_and_list_in_order(env):
    env.as_user("ana")
    assert comment(env, "primeiro").status_code == 201
    env.as_user("adm")
    created = comment(env, "segundo").json()
    assert created["author_name"] == "Adm" and created["author_id"] == "adm" and created["edited_at"] is None
    assert [c["body"] for c in env.get("/api/projects/P1/comments").json()] == ["primeiro", "segundo"]


def test_creator_can_comment_but_unrelated_user_cannot_read_or_write(env):
    env.as_user("bia")
    assert comment(env).status_code == 403
    assert env.get("/api/projects/P1/comments").status_code == 403
    env.as_user("cris")
    assert env.post("/api/projects", json={"id": "P2", "nome": "Meu projeto"}).status_code in (200, 201)
    assert comment(env, pid="P2").status_code == 201  # criador


def test_unknown_project_and_blank_text(env):
    assert comment(env, pid="XX").status_code == 404
    assert comment(env, "   ").status_code == 422
    assert comment(env, "x" * 2001).status_code == 422


def test_text_is_trimmed(env):
    assert comment(env, "  com espaços  ").json()["body"] == "com espaços"


def test_only_author_edits_and_it_is_marked(env):
    env.as_user("ana")
    cid = comment(env, "texto").json()["id"]
    edited = env.put(f"/api/comments/{cid}", json={"body": "texto corrigido"}).json()
    assert edited["body"] == "texto corrigido" and edited["edited_at"]
    env.as_user("adm")
    assert env.put(f"/api/comments/{cid}", json={"body": "adm mexeu"}).status_code == 403  # nem o admin reescreve a fala de outro
    env.as_user("bia")
    assert env.put(f"/api/comments/{cid}", json={"body": "x"}).status_code == 403


def test_author_or_admin_delete_others_cannot(env):
    env.as_user("ana")
    first, second = comment(env, "um").json()["id"], comment(env, "dois").json()["id"]
    env.as_user("bia")
    assert env.delete(f"/api/comments/{first}").status_code == 403
    env.as_user("ana")
    assert env.delete(f"/api/comments/{first}").status_code == 204
    env.as_user("adm")
    assert env.delete(f"/api/comments/{second}").status_code == 204
    assert env.get("/api/projects/P1/comments").json() == []
    assert env.delete(f"/api/comments/{second}").status_code == 404


def test_everything_is_logged_in_the_audit_log(env):
    env.as_user("ana")
    cid = comment(env, "texto original").json()["id"]
    env.put(f"/api/comments/{cid}", json={"body": "texto novo"})
    env.put(f"/api/comments/{cid}", json={"body": "texto novo"})  # igual: não loga de novo
    env.delete(f"/api/comments/{cid}")
    actions = [i["action"] for i in env.get("/api/audit-log", params={"project_id": "P1"}).json()["items"]]
    assert [a for a in actions if a.startswith("comment")] == ["comment_deleted", "comment_updated", "comment_created"]
    deleted = env.get("/api/audit-log", params={"action": "comment_deleted"}).json()["items"][0]
    assert deleted["changes"][0]["antes"] == "texto novo"


def test_comment_by_someone_else_counts_as_unseen_for_the_responsible(env):
    from datetime import datetime, timedelta, timezone
    from api.models import ProjectView
    with env.session_factory() as db:
        viewed_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.add(ProjectView(project_id="P1", user_id="ana", viewed_at=viewed_at))
        db.commit()
    comment(env, "olá, Ana")  # admin
    env.as_user("ana")
    assert env.get("/api/audit-log/unseen").json().get("P1", 0) >= 1


def test_deleting_project_removes_comments_and_renaming_keeps_them(env):
    comment(env, "fica")
    env.put("/api/projects/P1", json={"id": "P9", "nome": "Projeto P1", "responsible_ids": ["ana"]})
    assert [c["body"] for c in env.get("/api/projects/P9/comments").json()] == ["fica"]
    env.delete("/api/projects/P9")
    with env.session_factory() as db:
        assert db.query(ProjectComment).count() == 0


def test_author_deleted_keeps_comment(env):
    env.as_user("ana")
    comment(env, "permanece")
    with env.session_factory() as db:
        user = db.get(User, "ana")
        for assignment in list(user.project_assignments):
            db.delete(assignment)
        db.delete(user)
        db.commit()
    env.as_user("adm")
    rows = env.get("/api/projects/P1/comments").json()
    assert rows and rows[0]["body"] == "permanece"
