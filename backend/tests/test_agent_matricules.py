from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401 - register all mapped tables
from app.api.deps import get_current_user
from app.api.v1.users import router as users_router
from app.db.base import Base
from app.db.session import get_db
from app.models.entities import Agency, Agent, User
from app.models.enums import UserRole
from app.models.planning_entities import AgentMatricule
from app.services.agent_matricules import MatriculeError, list_agent_matricules, update_agent_matricule
from app.services.mission_orders import get_matricule


def _setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        ariana = Agency(name="ARIANA")
        sfax = Agency(name="SFAX")
        db.add_all([ariana, sfax]); db.flush()
        mapped = Agent(name="Alice Matricule", agency_id=ariana.id)
        missing = Agent(name="Bob Sans Matricule", agency_id=ariana.id)
        other = Agent(name="Carla Autre", agency_id=sfax.id)
        retired = Agent(name="Dina Historique", agency_id=sfax.id, is_active=False)
        db.add_all([mapped, missing, other, retired]); db.flush()
        db.add_all([
            AgentMatricule(agent_id=mapped.id, agent_name=mapped.name, normalized_name="ALICE.MATRICULE", matricule="A-100", status="MATCHED", source_sheet="Feuil1", source_row=2),
            AgentMatricule(agent_id=other.id, agent_name=other.name, normalized_name="CARLA.AUTRE", matricule="C/200", status="MATCHED", source_sheet="Feuil2", source_row=4),
            AgentMatricule(agent_id=retired.id, agent_name=retired.name, normalized_name="DINA.HISTORIQUE", matricule="D-300", status="MATCHED", source_sheet="Feuil2", source_row=5),
        ])
        admin = User(email="admin@example.test", full_name="Admin", hashed_password="x", role=UserRole.ADMIN)
        support = User(email="support@example.test", full_name="Support", hashed_password="x", role=UserRole.SUPPORT)
        db.add_all([admin, support]); db.commit()
        return engine, factory, {"mapped": mapped, "missing": missing, "other": other, "retired": retired, "admin": admin, "support": support, "ariana": ariana, "sfax": sfax}


def test_list_includes_agents_without_accounts_or_matricules_and_filters():
    engine, factory, seeded = _setup()
    try:
        with factory() as db:
            page = list_agent_matricules(db, limit=10)
            assert page["agents_total"] == 3
            assert page["agents_without_matricule"] == 1
            assert page["total"] == 3
            assert {item["agent_name"] for item in page["items"]} == {"Alice Matricule", "Bob Sans Matricule", "Carla Autre"}
            assert seeded["retired"].id not in [item["agent_id"] for item in page["items"]]
            assert next(item for item in page["items"] if item["agent_name"] == "Bob Sans Matricule")["matricule"] is None

            by_name = list_agent_matricules(db, query_text="alice", limit=10)
            by_matricule = list_agent_matricules(db, query_text="C/200", limit=10)
            by_identifier = list_agent_matricules(db, query_text=str(seeded["missing"].id), limit=10)
            agency_only = list_agent_matricules(db, agency_id=seeded["sfax"].id, limit=10)
            missing_only = list_agent_matricules(db, missing_only=True, limit=10)
            assert [row["agent_id"] for row in by_name["items"]] == [seeded["mapped"].id]
            assert [row["agent_id"] for row in by_matricule["items"]] == [seeded["other"].id]
            assert seeded["missing"].id in [row["agent_id"] for row in by_identifier["items"]]
            assert [row["agent_id"] for row in agency_only["items"]] == [seeded["other"].id]
            assert [row["agent_id"] for row in missing_only["items"]] == [seeded["missing"].id]
    finally:
        engine.dispose()


def test_update_persists_validates_duplicate_and_is_used_by_new_mission_orders():
    engine, factory, seeded = _setup()
    try:
        with factory() as db:
            changed = update_agent_matricule(
                db, agent_id=seeded["missing"].id, matricule="  B-300  ", clear=False,
                expected_updated_at=None, actor=seeded["admin"],
            )
            db.commit()
            assert changed["matricule"] == "B-300"
            assert changed["source"] == "Saisie manuelle"
            assert changed["updated_by_user_id"] == seeded["admin"].id

        with factory() as db:
            stored = get_matricule(db, seeded["missing"].id)
            assert stored is not None and stored.matricule == "B-300" and stored.status == "MATCHED"
            assert stored.updated_by_user_id == seeded["admin"].id
            try:
                update_agent_matricule(db, agent_id=seeded["other"].id, matricule="b-300", clear=False, expected_updated_at=None, actor=seeded["admin"])
            except MatriculeError as exc:
                assert exc.code == "matricule_duplicate"
            else:
                raise AssertionError("A duplicate matricule must be rejected")
            for value, clear, code in (("", False, "matricule_empty_confirmation_required"), ("invalid value", False, "invalid_matricule")):
                try:
                    update_agent_matricule(db, agent_id=seeded["other"].id, matricule=value, clear=clear, expected_updated_at=None, actor=seeded["admin"])
                except MatriculeError as exc:
                    assert exc.code == code
                else:
                    raise AssertionError("Invalid matricule input must be rejected")
            with_missing = get_matricule(db, seeded["missing"].id)
            assert with_missing is not None
            with_missing.updated_at = datetime.now() + timedelta(days=1)
            db.flush()
            try:
                update_agent_matricule(db, agent_id=seeded["missing"].id, matricule="B-301", clear=False, expected_updated_at=datetime(2000, 1, 1), actor=seeded["admin"])
            except MatriculeError as exc:
                assert exc.code == "matricule_concurrent_update"
            else:
                raise AssertionError("Stale updates must be rejected")

            cleared = update_agent_matricule(db, agent_id=seeded["missing"].id, matricule="", clear=True, expected_updated_at=None, actor=seeded["admin"])
            db.commit()
            assert cleared["matricule"] is None and cleared["status"] == "MISSING"

        with factory() as db:
            try:
                update_agent_matricule(db, agent_id=999999, matricule="X-1", clear=False, expected_updated_at=None, actor=seeded["admin"])
            except MatriculeError as exc:
                assert exc.code == "agent_not_found"
            else:
                raise AssertionError("A missing agent must be rejected")
    finally:
        engine.dispose()


def test_api_rejects_unauthorised_role_and_allows_existing_admin_role():
    engine, factory, seeded = _setup()
    current = {"actor": seeded["support"]}
    app = FastAPI()
    app.include_router(users_router)

    def test_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_current_user] = lambda: current["actor"]
    client = TestClient(app)
    try:
        forbidden = client.get("/users/agent-matricules")
        assert forbidden.status_code == 403
        current["actor"] = seeded["admin"]
        listed = client.get("/users/agent-matricules?limit=10")
        assert listed.status_code == 200, listed.text
        saved = client.put(f"/users/agent-matricules/{seeded['missing'].id}", json={"matricule": "B-300"})
        assert saved.status_code == 200, saved.text
        assert saved.json()["matricule"] == "B-300"
    finally:
        engine.dispose()
