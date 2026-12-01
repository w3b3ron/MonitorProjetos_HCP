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
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False)

    with session_factory() as db:
        db.add(User(id="u1", email="admin@example.com", role="admin", approved=True, active=True))
        db.commit()

    def override_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with session_factory() as db:
            return db.get(User, "u1")

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


def project_payload(**overrides):
    payload = {
        "id": "P1",
        "nome": "Projeto de integração",
        "objetivo": "Integrar o sistema MV",
        "area_solicitante": "TI",
        "solicitante": "Ana",
        "unidades": "HCP",
        "responsavel": "Equipe de sistemas",
        "inicio": "2026-01-01",
        "fim_previsto": "2026-11-30",
        "percentual_conclusao": 35,
        "tecnologias": "MV, PostgreSQL",
        "dependencias": "Acesso ao ambiente de homologação",
        "riscos": "Atraso na liberação de acesso",
        "esforco_horas": 120,
        "prioridade": "Alta",
        "criticidade": "Alta",
    }
    payload.update(overrides)
    return payload


def test_project_status_is_calculated_and_manual_status_is_preserved(client):
    overdue = client.post("/api/projects", json=project_payload())
    assert overdue.status_code == 201
    assert overdue.json()["status"] == "Atrasado"
    assert overdue.json()["fim"] == "2026-11-30"

    on_time = client.post("/api/projects", json=project_payload(
        id="P2", inicio="2026-01-01", fim_previsto="2027-01-01",
    ))
    assert on_time.json()["status"] == "No prazo"

    complete = client.post("/api/projects", json=project_payload(
        id="P3", percentual_conclusao=100,
    ))
    assert complete.json()["status"] == "Concluído"

    paused = client.post("/api/projects", json=project_payload(id="P4", status="Pausado"))
    assert paused.json()["status"] == "Pausado"

    legacy_active = client.post("/api/projects", json=project_payload(
        id="P5", status="Em andamento",
    ))
    assert legacy_active.json()["status"] == "Atrasado"
    assert legacy_active.json()["etapa"] == "Em andamento"

    explicit_stage = client.post("/api/projects", json=project_payload(
        id="P6", etapa="Em validação",
    ))
    assert explicit_stage.status_code == 201
    assert explicit_stage.json()["etapa"] == "Em validação"
    assert explicit_stage.json()["status"] == "Atrasado"

    updated = client.put("/api/projects/P1", json=project_payload(
        percentual_conclusao=100,
    ))
    assert updated.status_code == 200
    assert updated.json()["status"] == "Concluído"


def test_project_tracking_fields_consolidated_report_and_delivery_crud(client):
    created = client.post("/api/projects", json=project_payload())
    assert created.status_code == 201
    project = created.json()
    assert project["objetivo"] == "Integrar o sistema MV"
    assert project["area_solicitante"] == "TI"
    assert project["solicitante"] == "Ana"
    assert project["percentual_conclusao"] == 35
    assert project["tecnologias"] == "MV, PostgreSQL"
    assert project["esforco_horas"] == 120

    delivery = client.post("/api/projects/P1/entregas", json={
        "descricao": "Integração homologada",
        "data_prevista": "2026-11-20",
        "responsavel": "Equipe MV",
    })
    assert delivery.status_code == 201
    delivery_id = delivery.json()["id"]

    listed = client.get("/api/projects/P1/entregas")
    assert [item["id"] for item in listed.json()] == [delivery_id]

    updated = client.put(f"/api/entregas/{delivery_id}", json={
        "descricao": "Integração validada",
        "data_prevista": "2026-11-20",
        "data_real": "2026-11-19",
        "status": "Concluído",
        "responsavel": "Equipe MV",
    })
    assert updated.status_code == 200
    assert updated.json()["status"] == "Concluído"

    report = client.get("/api/reports/consolidated").json()
    row = report["rows"][0]
    assert row["objetivo"] == "Integrar o sistema MV"
    assert row["fim_previsto"] == "2026-11-30"
    assert row["entregas"][0]["descricao"] == "Integração validada"
    assert client.get("/api/reports/consolidated?format=xlsx").status_code == 200

    deleted = client.delete(f"/api/entregas/{delivery_id}")
    assert deleted.status_code == 200
    assert client.get("/api/projects/P1/entregas").json() == []


@pytest.mark.parametrize("invalid", [
    {"status": "Iniciado"},
    {"percentual_conclusao": -1},
    {"percentual_conclusao": 101},
])
def test_project_payload_rejects_invalid_values(client, invalid):
    response = client.post("/api/projects", json=project_payload(**invalid))
    assert response.status_code == 422


def test_legacy_project_end_date_is_mirrored_to_expected_end(client):
    payload = project_payload(id="P7", fim="2027-01-01")
    payload.pop("fim_previsto")
    response = client.post("/api/projects", json=payload)
    assert response.status_code == 201
    assert response.json()["fim_previsto"] == "2027-01-01"


def test_activity_status_updates_project_stage_not_deadline_status(client):
    created = client.post("/api/projects", json=project_payload())
    assert created.status_code == 201
    previous_deadline_status = created.json()["status"]

    activity = client.post("/api/history", json={
        "projeto_id": "P1",
        "data_evento": "2026-11-29",
        "descricao": "Validação técnica",
        "status_apos": "Em validação",
    })
    assert activity.status_code == 201

    project = client.get("/api/projects").json()[0]
    assert project["etapa"] == "Em validação"
    assert project["status"] == previous_deadline_status
