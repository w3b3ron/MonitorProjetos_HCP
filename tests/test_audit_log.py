"""Log de alterações: registro, visibilidade, somente leitura, filtros e novidades."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api import routes
from api.database import get_db
from api.models import AuditLog, Base, Project, ProjectResponsible, ProjectView, User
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
            User(id="ana", email="ana@example.com", full_name="Ana", role="user", approved=True, active=True),
            User(id="bia", email="bia@example.com", full_name="Bia", role="user", approved=True, active=True),
            User(id="cris", email="cris@example.com", full_name="Cris", role="user", approved=True, active=True),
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
    client.session_factory = Session
    client.state = state
    client.as_user = lambda uid: state.__setitem__("user", uid)
    return client


def project(pid="P1", **overrides):
    data = {"id": pid, "nome": f"Projeto {pid}", "inicio": "2026-11-01", "fim": "2026-11-30", "responsible_ids": ["ana"]}
    data.update(overrides)
    return data


def activity(pid="P1", **overrides):
    data = {"projeto_id": pid, "data_evento": "2026-11-04", "autor": "Ana", "descricao": "Entrega", "status_apos": "Em andamento"}
    data.update(overrides)
    return data


def log(client, **params):
    return client.get("/api/audit-log", params=params).json()


def actions(client, **params):
    return [item["action"] for item in log(client, **params)["items"]]


def test_project_create_update_delete_are_recorded(env):
    assert env.post("/api/projects", json=project()).status_code in (200, 201)
    created = log(env)["items"][0]
    assert created["action"] == "project_created" and created["actor_name"] and created["project_id"] == "P1"

    env.put("/api/projects/P1", json=project(nome="Novo nome", prioridade="Alta"))
    updated = log(env)["items"][0]
    assert updated["action"] == "project_updated"
    campos = {c["campo"]: c for c in updated["changes"]}
    assert campos["Nome"]["antes"] == "Projeto P1" and campos["Nome"]["depois"] == "Novo nome"

    assert env.delete("/api/projects/P1").status_code in (200, 204)
    assert log(env)["items"][0]["action"] == "project_deleted"
    assert log(env)["total"] == 3  # o log sobrevive à exclusão do projeto


def test_unchanged_update_does_not_create_entries(env):
    env.post("/api/projects", json=project())
    before = log(env)["total"]
    env.put("/api/projects/P1", json=project())
    assert log(env)["total"] == before


def test_activities_and_deadline_extension_are_recorded(env):
    env.post("/api/projects", json=project())
    created = env.post("/api/history", json=activity(inicio="2026-11-10", fim="2026-12-15", atualizar_fim_projeto=True))
    assert created.status_code == 201
    got = actions(env)
    assert "activity_created" in got and "project_deadline_extended" in got
    created_activity = created.json()
    hid = created_activity["id"]
    env.put(f"/api/history/{hid}", json=activity(
        descricao="Entrega revisada", inicio="2026-11-10", fim="2026-12-15",
        expected_updated_at=created_activity["updated_at"],
    ))
    env.delete(f"/api/history/{hid}")
    got = actions(env)
    assert "activity_updated" in got and "activity_deleted" in got


def test_status_change_by_activity_is_recorded_as_system_cause(env):
    env.post("/api/projects", json=project())
    env.post("/api/history", json=activity(status_apos="Concluído"))
    entries = [i for i in log(env)["items"] if i["action"] == "status_changed"]
    assert entries and entries[0]["actor_id"] is None and entries[0]["actor_name"] == "Sistema"


def test_responsibles_add_and_remove_are_recorded(env):
    env.post("/api/projects", json=project(responsible_ids=[]))
    env.post("/api/project-responsibles", json=[{"project_id": "P1", "user_id": "bia"}])
    env.post("/api/project-responsibles", json=[{"project_id": "P1", "user_id": "bia"}])  # repetido: não loga de novo
    assert actions(env).count("responsible_added") == 1
    env.delete("/api/project-responsibles", params={"project_id": "P1", "user_id": ["bia"]})
    assert actions(env).count("responsible_removed") == 1


def test_deleting_user_records_responsible_removed(env):
    env.post("/api/projects", json=project())
    resp = env.post("/api/admin/users/actions", json={"action": "delete", "id": "ana"})
    assert resp.status_code == 200
    assert "responsible_removed" in actions(env)


def test_unit_rename_is_recorded_per_project(env):
    env.post("/api/projects", json=project(unidades="HMR, HSS"))
    from api.models import Unit
    with env.session_factory() as db:
        db.add(Unit(name="HMR"))
        db.commit()
    resp = env.patch("/api/units/HMR", json={"name": "HMR-NOVO"})
    assert resp.status_code == 200
    item = log(env, action="project_updated")["items"][0]
    assert item["changes"][0]["campo"] == "Unidades" and "HMR-NOVO" in item["changes"][0]["depois"]


def test_project_id_rename_moves_log_to_new_id(env):
    env.post("/api/projects", json=project())
    env.put("/api/projects/P1", json=project(pid="P9"))
    ids = {i["project_id"] for i in log(env)["items"]}
    assert ids == {"P9"}


def test_visibility_admin_sees_all_responsible_only_own(env):
    env.post("/api/projects", json=project("P1", responsible_ids=["ana"]))
    env.post("/api/projects", json=project("P2", responsible_ids=["bia"]))
    assert {i["project_id"] for i in log(env)["items"]} == {"P1", "P2"}
    env.as_user("ana")
    assert {i["project_id"] for i in log(env)["items"]} == {"P1"}
    env.as_user("cris")
    assert log(env)["total"] == 0
    assert env.get("/api/audit-log/latest").json() == []


def test_responsible_can_read_deleted_project_log_but_others_cannot(env):
    env.post("/api/projects", json=project("P1", responsible_ids=["ana"]))
    env.delete("/api/projects/P1")
    env.as_user("ana")
    assert "project_deleted" in actions(env)
    env.as_user("bia")
    assert log(env)["total"] == 0


def test_log_is_read_only(env):
    env.post("/api/projects", json=project())
    entry_id = log(env)["items"][0]["id"]
    for method in ("put", "patch", "delete"):
        for path in (f"/api/audit-log/{entry_id}", "/api/audit-log"):
            assert getattr(env, method)(path).status_code in (404, 405)
    assert env.post("/api/audit-log", json={}).status_code == 405


def test_filters_and_pagination(env):
    env.post("/api/projects", json=project("P1"))
    env.post("/api/projects", json=project("P2"))
    env.as_user("ana")
    env.post("/api/history", json=activity("P1"))
    env.as_user("adm")
    assert {i["project_id"] for i in log(env, project_id="P2")["items"]} == {"P2"}
    assert actions(env, action="activity_created") == ["activity_created"]
    assert {i["actor_id"] for i in log(env, actor_id="ana")["items"]} == {"ana"}
    page = log(env, limit=2, offset=0)
    assert len(page["items"]) == 2 and page["total"] >= 4
    assert log(env, limit=2, offset=2)["items"] != page["items"]
    assert env.get("/api/audit-log", params={"limit": 999}).status_code == 422


def test_date_filter_respects_browser_timezone(env):
    env.post("/api/projects", json=project())
    with env.session_factory() as db:
        entry = db.scalars(select(AuditLog)).first()
        entry.created_at = datetime(2026, 11, 5, 1, 30, tzinfo=timezone.utc)  # 04/11 22:30 em UTC-3
        db.commit()
    day = {"date_from": "2026-11-04", "date_to": "2026-11-04"}
    assert log(env, **day, tz_offset=180)["total"] == 1
    assert log(env, **day, tz_offset=0)["total"] == 0


def test_latest_by_project_returns_one_row_each(env):
    env.post("/api/projects", json=project("P1"))
    env.post("/api/projects", json=project("P2"))
    env.post("/api/history", json=activity("P1"))
    latest = env.get("/api/audit-log/latest").json()
    assert sorted(i["project_id"] for i in latest) == ["P1", "P2"]
    assert next(i for i in latest if i["project_id"] == "P1")["action"] in ("activity_created", "status_changed")


def test_filter_options_only_include_visible_projects(env):
    env.post("/api/projects", json=project("P1", responsible_ids=["ana"]))
    env.post("/api/projects", json=project("P2", responsible_ids=["bia"]))
    env.as_user("ana")
    options = env.get("/api/audit-log/filters").json()
    assert [p["id"] for p in options["projects"]] == ["P1"]
    assert options["actions"]


def test_unseen_changes_and_mark_seen(env):
    env.post("/api/projects", json=project("P1", responsible_ids=["ana"]))
    with env.session_factory() as db:
        db.add(ProjectView(project_id="P1", user_id="ana", viewed_at=datetime.now(timezone.utc) - timedelta(days=1)))
        db.commit()
    env.post("/api/history", json=activity("P1"))  # feito pelo admin
    env.as_user("ana")
    assert env.get("/api/audit-log/unseen").json().get("P1", 0) >= 1
    assert env.post("/api/audit-log/seen", json={"project_id": "P1"}).json()["marked"] is True
    assert env.get("/api/audit-log/unseen").json() == {}


def test_own_changes_are_not_counted_as_unseen(env):
    env.post("/api/projects", json=project("P1", responsible_ids=["ana"], status="Não iniciado"))
    with env.session_factory() as db:
        db.add(ProjectView(project_id="P1", user_id="ana", viewed_at=datetime.now(timezone.utc)))
        db.commit()
    env.as_user("ana")
    env.post("/api/history", json=activity("P1", status_apos="Não iniciado"))
    assert env.get("/api/audit-log/unseen").json() == {}


def test_non_responsible_cannot_mark_seen(env):
    env.post("/api/projects", json=project("P1", responsible_ids=["ana"]))
    env.as_user("bia")
    assert env.post("/api/audit-log/seen", json={"project_id": "P1"}).json()["marked"] is False
