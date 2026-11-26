from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_current_user, get_db
from app.api.v1.mission_orders import router as mission_orders_router
from app.db.base import Base
from app.models.entities import Agency, Agent, CustomAccessProfile, User
from app.models.enums import UserRole
from app.models.planning_entities import AgentMatricule


def _setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        ariana = Agency(name="AGENCE ARIANA")
        sfax = Agency(name="AGENCE SFAX")
        db.add_all([ariana, sfax]); db.flush()
        agent_nord = Agent(name="GP Nord", agency_id=ariana.id)
        agent_sud = Agent(name="GP Sud", agency_id=sfax.id)
        db.add_all([agent_nord, agent_sud]); db.flush()
        db.add_all([
            AgentMatricule(agent_id=agent_nord.id, agent_name=agent_nord.name, normalized_name="GP.NORD", matricule="1001", status="MATCHED"),
            AgentMatricule(agent_id=agent_sud.id, agent_name=agent_sud.name, normalized_name="GP.SUD", matricule="2001", status="MATCHED"),
        ])
        custom = CustomAccessProfile(name="Sfax seulement", is_active=True, agencies=[sfax])
        db.add(custom); db.flush()
        users = {
            "super": User(email="super@example.test", full_name="Super", hashed_password="x", role=UserRole.SUPER_ADMIN),
            "regional": User(email="north@example.test", full_name="Nord", hashed_password="x", role=UserRole.REGIONAL_MANAGER_NORD),
            "manager": User(email="manager@example.test", full_name="Manager", hashed_password="x", role=UserRole.AGENCY_MANAGER, agency_id=ariana.id),
            "gp": User(email="gp@example.test", full_name="GP Nord", hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=ariana.id, agent_id=agent_nord.id),
            "support": User(email="support@example.test", full_name="Support", hashed_password="x", role=UserRole.SUPPORT),
            "custom": User(email="custom@example.test", full_name="Custom", hashed_password="x", role=UserRole.ADMIN, custom_access_profile=custom),
        }
        db.add_all(users.values()); db.commit()
        return factory, users, {"north": agent_nord.id, "south": agent_sud.id}


def _client(factory, current):
    app = FastAPI()
    app.include_router(mission_orders_router)

    def get_test_db():
        with factory() as db:
            yield db

    def get_test_user(db=Depends(get_test_db)):
        return db.get(User, current["user_id"])

    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_current_user] = get_test_user
    return TestClient(app)


def test_matricule_report_respects_role_and_custom_agency_scope():
    factory, users, ids = _setup()
    current = {"user_id": users["super"].id}
    client = _client(factory, current)

    def report_for(user, **params):
        current["user_id"] = user.id
        return client.get("/mission-orders/matricules/report", params=params)

    super_report = report_for(users["super"]).json()
    assert {item["agent_id"] for item in super_report["items"]} == {ids["north"], ids["south"]}
    assert {item["agent_id"] for item in report_for(users["regional"]).json()["items"]} == {ids["north"]}
    assert {item["agent_id"] for item in report_for(users["manager"]).json()["items"]} == {ids["north"]}
    assert {item["agent_id"] for item in report_for(users["gp"]).json()["items"]} == {ids["north"]}
    # Unknown query parameters cannot broaden the server-side custom profile.
    assert {item["agent_id"] for item in report_for(users["custom"], agency_id=ids["north"]).json()["items"]} == {ids["south"]}
    north_mapping_id = next(item["id"] for item in super_report["items"] if item["agent_id"] == ids["north"])
    current["user_id"] = users["custom"].id
    assert client.put(f"/mission-orders/matricules/{north_mapping_id}", json={"matricule": "9999"}).status_code == 404
    with factory() as db:
        assert db.get(AgentMatricule, north_mapping_id).matricule == "1001"
    assert report_for(users["support"]).status_code == 403
