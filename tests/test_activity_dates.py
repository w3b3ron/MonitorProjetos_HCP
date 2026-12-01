"""Datas de início/fim nas atividades e ajuste do fim do projeto.

Usa SQLite em memória; o tipo JSONB do PostgreSQL é compilado como JSON só neste teste.
"""
from datetime import date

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
from api.models import Base, Project, User
from api.security import get_current_user


@compiles(JSONB, "sqlite")
def _jsonb_as_json(type_, compiler, **kw):
    return "JSON"


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)

    with Session() as db:
        db.add(User(id="u1", email="admin@example.com", role="admin", approved=True, active=True))
        db.add(Project(id="P1", nome="Projeto", inicio=date(2026, 11, 1), fim=date(2026, 11, 30)))
        db.add(Project(id="P2", nome="Sem datas"))
        db.commit()

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with Session() as db:
            return db.get(User, "u1")

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    test_client = TestClient(app)
    test_client.session_factory = Session
    return test_client


def activity(**overrides):
    payload = {
        "projeto_id": "P1",
        "data_evento": "2026-11-04",
        "autor": "Weber",
        "descricao": "Entregar VMs",
        "status_apos": "Em andamento",
        "tarefas": [],
    }
    payload.update(overrides)
    return payload


def project_end(client, project_id="P1"):
    with client.session_factory() as db:
        return db.get(Project, project_id).fim


def test_activity_without_dates_still_works(client):
    response = client.post("/api/history", json=activity())
    assert response.status_code == 201
    assert response.json()["inicio"] is None and response.json()["fim"] is None


def test_activity_with_dates_inside_project(client):
    response = client.post("/api/history", json=activity(inicio="2026-11-05", fim="2026-11-20"))
    assert response.status_code == 201
    body = response.json()
    assert (body["inicio"], body["fim"]) == ("2026-11-05", "2026-11-20")
    assert project_end(client) == date(2026, 11, 30)
    listed = client.get("/api/history", params={"project_id": "P1"}).json()
    assert listed[0]["inicio"] == "2026-11-05"


@pytest.mark.parametrize("dates", [
    {"inicio": "2026-11-05"},
    {"fim": "2026-11-05"},
    {"inicio": "2026-11-10", "fim": "2026-11-05"},
])
def test_invalid_period_is_rejected(client, dates):
    response = client.post("/api/history", json=activity(**dates))
    assert response.status_code == 422


def test_end_after_project_requires_confirmation(client):
    response = client.post("/api/history", json=activity(inicio="2026-11-20", fim="2026-12-10"))
    assert response.status_code == 422
    assert "posterior ao fim do projeto" in response.json()["detail"]
    assert project_end(client) == date(2026, 11, 30)
    assert client.get("/api/history", params={"project_id": "P1"}).json() == []


def test_confirmed_extension_updates_project_end_and_saves_activity(client):
    response = client.post(
        "/api/history",
        json=activity(inicio="2026-11-20", fim="2026-12-10", atualizar_fim_projeto=True),
    )
    assert response.status_code == 201
    assert project_end(client) == date(2026, 12, 10)
    assert "atualizar_fim_projeto" not in response.json()


def test_update_follows_same_rule(client):
    created = client.post("/api/history", json=activity(inicio="2026-11-05", fim="2026-11-20")).json()
    url = f"/api/history/{created['id']}"
    version = created["updated_at"]

    refused = client.put(url, json=activity(
        inicio="2026-11-05", fim="2026-12-15", expected_updated_at=version,
    ))
    assert refused.status_code == 422
    assert project_end(client) == date(2026, 11, 30)

    accepted = client.put(url, json=activity(
        inicio="2026-11-05", fim="2026-12-15", atualizar_fim_projeto=True,
        expected_updated_at=version,
    ))
    assert accepted.status_code == 200
    assert accepted.json()["fim"] == "2026-12-15"
    assert project_end(client) == date(2026, 12, 15)


def test_stale_activity_edit_is_rejected_without_overwriting(client):
    created = client.post("/api/history", json=activity()).json()
    url = f"/api/history/{created['id']}"
    original_version = created["updated_at"]

    first_edit = client.put(url, json=activity(
        descricao="Primeira edição", expected_updated_at=original_version,
    ))
    assert first_edit.status_code == 200
    assert first_edit.json()["descricao"] == "Primeira edição"
    assert first_edit.json()["updated_at"] != original_version

    stale_edit = client.put(url, json=activity(
        descricao="Edição desatualizada", expected_updated_at=original_version,
    ))
    assert stale_edit.status_code == 409
    assert "alterada por outra pessoa" in stale_edit.json()["detail"]
    stored = client.get("/api/history", params={"project_id": "P1"}).json()[0]
    assert stored["descricao"] == "Primeira edição"


def test_activity_edit_requires_a_version(client):
    created = client.post("/api/history", json=activity()).json()
    response = client.put(
        f"/api/history/{created['id']}",
        json=activity(descricao="Sem versão"),
    )
    assert response.status_code == 428
    assert "Reabra a atividade" in response.json()["detail"]


def test_project_without_end_date_is_not_blocked(client):
    response = client.post("/api/history", json=activity(projeto_id="P2", inicio="2026-11-05", fim="2027-01-01"))
    assert response.status_code == 201
    assert project_end(client, "P2") is None
