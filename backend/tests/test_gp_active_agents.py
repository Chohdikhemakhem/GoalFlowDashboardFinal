import sys
from datetime import date
from io import BytesIO
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import models  # noqa: F401
from app.api.deps import get_current_user
from app.api.v1.users import router as users_router
from app.db.base import Base
from app.db.session import get_db
from app.models.entities import Agent, Agency, DailyMetric, User
from app.models.enums import UserRole
from app.models.planning_entities import AgentMatricule
from app.services.gp_active_agents import list_active_gp_agents


def _setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        ariana = Agency(name="ARIANA")
        sfax = Agency(name="SFAX")
        db.add_all([ariana, sfax])
        db.flush()
        alice = Agent(name="Alice.Active", agency_id=ariana.id, is_active=True)
        retired = Agent(name="Bob.Historique", agency_id=sfax.id, is_active=False)
        db.add_all([alice, retired])
        db.flush()
        db.add(DailyMetric(agency_id=ariana.id, agent_id=alice.id, date=date(2026, 10, 28)))
        mapping = AgentMatricule(agent_id=alice.id, agent_name=alice.name, normalized_name="ALICE.ACTIVE", matricule="A-100", status="MATCHED")
        retired_mapping = AgentMatricule(agent_id=retired.id, agent_name=retired.name, normalized_name="BOB.HISTORIQUE", matricule="B-200", status="MATCHED")
        db.add_all([mapping, retired_mapping])
        super_admin = User(email="super@example.test", full_name="Super", hashed_password="x", role=UserRole.SUPER_ADMIN, is_active=True)
        support = User(email="support@example.test", full_name="Support", hashed_password="x", role=UserRole.SUPPORT, is_active=True)
        login = User(email="alice@example.test", full_name="Alice", hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=ariana.id, agent_id=alice.id, is_active=True)
        db.add_all([super_admin, support, login])
        db.commit()
        return engine, factory, {"alice": alice, "retired": retired, "ariana": ariana, "sfax": sfax, "super": super_admin, "support": support}


def _client(factory, actor):
    app = FastAPI()
    app.include_router(users_router)

    def test_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_current_user] = lambda: actor
    return TestClient(app)


def test_active_list_searches_and_excludes_retired_rows():
    engine, factory, seeded = _setup()
    try:
        with factory() as db:
            page = list_active_gp_agents(db, query_text="alice", limit=10)
            assert page["total"] == 1
            assert page["items"][0]["matricule"] == "A-100"
            assert page["items"][0]["logins"] == ["alice@example.test"]
            assert list_active_gp_agents(db, query_text="Bob", limit=10)["total"] == 0
    finally:
        engine.dispose()


def test_super_admin_can_add_edit_and_deactivate_without_deleting_history_mapping_or_account():
    engine, factory, seeded = _setup()
    client = _client(factory, seeded["super"])
    try:
        created = client.post("/users/gp-active", json={"agent_name": "  Carla.New  ", "agency_id": seeded["ariana"].id, "matricule": "C-300"})
        assert created.status_code == 200, created.text
        agent_id = created.json()["agent_id"]
        duplicate = client.post("/users/gp-active", json={"agent_name": "Carla.New", "agency_id": seeded["ariana"].id, "matricule": "C-301"})
        assert duplicate.status_code == 409
        changed = client.put(f"/users/gp-active/{agent_id}", json={"agent_name": "Carla.Renamed", "agency_id": seeded["sfax"].id, "matricule": "C-301"})
        assert changed.status_code == 200, changed.text
        mismatch = client.put(f"/users/gp-active/{seeded['alice'].id}", json={"agent_name": "Alice.Active", "agency_id": seeded["sfax"].id, "matricule": "A-100"})
        assert mismatch.status_code == 409
        retired = client.post(f"/users/gp-active/{seeded['alice'].id}/deactivate", json={"confirmation": "DESACTIVER LE GP"})
        assert retired.status_code == 200, retired.text
        with factory() as db:
            stored = db.get(Agent, seeded["alice"].id)
            assert stored is not None and stored.is_active is False
            assert db.query(AgentMatricule).filter(AgentMatricule.agent_id == seeded["alice"].id).count() == 1
            assert db.query(User).filter(User.agent_id == seeded["alice"].id, User.is_active.is_(True)).count() == 1
            assert db.query(DailyMetric).filter(DailyMetric.agent_id == seeded["alice"].id).count() == 1

        inactive = client.get("/users/gp-active?is_active=false&limit=10")
        assert inactive.status_code == 200, inactive.text
        assert [item["agent_id"] for item in inactive.json()["items"]] == [seeded["alice"].id, seeded["retired"].id]
        reactivated = client.post(
            f"/users/gp-active/{seeded['alice'].id}/reactivate",
            json={"confirmation": "REACTIVER LE GP"},
        )
        assert reactivated.status_code == 200, reactivated.text
        with factory() as db:
            stored = db.get(Agent, seeded["alice"].id)
            assert stored is not None and stored.is_active is True
            assert stored.retired_at is None
            assert stored.retired_by_user_id is None
            assert db.query(DailyMetric).filter(DailyMetric.agent_id == seeded["alice"].id).count() == 1
    finally:
        client.close()
        engine.dispose()


def test_active_gp_excel_export_is_complete_filtered_and_excludes_inactive_rows():
    engine, factory, seeded = _setup()
    client = _client(factory, seeded["super"])
    try:
        response = client.get("/users/gp-active/export.xlsx")
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        assert "Liste_GP_Actifs_" in response.headers["content-disposition"]
        workbook = load_workbook(BytesIO(response.content), read_only=False)
        sheet = workbook["Rapport"]
        headers = [sheet.cell(row=5, column=index).value for index in range(1, sheet.max_column + 1)]
        assert headers[:4] == ["IDENTIFIANT AGENT", "MATRICULE", "NOM COMPLET", "AGENCE"]
        values = [sheet.cell(row=row_index, column=3).value for row_index in range(6, sheet.max_row + 1)]
        assert "Alice.Active" in values
        assert "Bob.Historique" not in values
        assert sheet.auto_filter.ref == f"A5:H{sheet.max_row}"
        filtered = client.get(f"/users/gp-active/export.xlsx?agency_id={seeded['sfax'].id}")
        assert filtered.status_code == 200
        filtered_sheet = load_workbook(BytesIO(filtered.content))["Rapport"]
        filtered_values = [filtered_sheet.cell(row=row_index, column=3).value for row_index in range(6, filtered_sheet.max_row + 1)]
        assert filtered_values == []
        with factory() as db:
            assert db.get(Agent, seeded["alice"].id).is_active is True
    finally:
        client.close()
        engine.dispose()


def test_duplicate_matricule_and_non_super_admin_mutation_are_rejected():
    engine, factory, seeded = _setup()
    client = _client(factory, seeded["super"])
    support_client = _client(factory, seeded["support"])
    try:
        duplicate = client.post("/users/gp-active", json={"agent_name": "Another.Agent", "agency_id": seeded["ariana"].id, "matricule": "A-100"})
        assert duplicate.status_code == 409
        listed = support_client.get("/users/gp-active?limit=10")
        assert listed.status_code == 200
        support_export = support_client.get("/users/gp-active/export.xlsx")
        assert support_export.status_code == 200
        forbidden = support_client.post("/users/gp-active", json={"agent_name": "Nope.Agent", "agency_id": seeded["ariana"].id, "matricule": "N-1"})
        assert forbidden.status_code == 403
    finally:
        client.close()
        support_client.close()
        engine.dispose()
