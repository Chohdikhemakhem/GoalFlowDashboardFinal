from datetime import date
from io import BytesIO
import os
from pathlib import Path
import sys
from zipfile import ZipFile

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ["ENVIRONMENT"] = "development"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "MissionOrderTestSecretKey2026"
# Prefer the paths injected by Docker, while keeping host execution portable.
os.environ.setdefault("MISSION_ORDER_TEMPLATE_PATH", str(ROOT_DIR / "Ordre de mission V4.docx"))
os.environ.setdefault("AGENT_MATRICULE_PATH", str(ROOT_DIR / "agent-mat.xlsx"))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from docx import Document

from app import models  # noqa: F401
from app.api.deps import get_current_user, get_db
from app.api.v1.mission_orders import router as mission_orders_router
from app.api.v1.planning import router as planning_router
from app.core.config import get_settings
from app.db.base import Base
from app.models.entities import Agency, Agent, User
from app.models.enums import UserRole
from app.models.planning_entities import AgentMatricule, MissionOrder, MissionOrderLine, PlanningAction, PlanningItem, ReferenceDelegation, ReferenceGovernorate
from app.services.mission_orders import generate_mission_order_document, reconcile_agent_matricules


get_settings.cache_clear()


def _assert_standalone_docx(data: bytes) -> None:
    with ZipFile(BytesIO(data)) as archive:
        package_text = "\n".join(
            archive.read(name).decode("utf-8", errors="ignore")
            for name in archive.namelist()
            if name.endswith((".xml", ".rels"))
        )
    for forbidden in ("mailMerge", "MERGEFIELD", "Feuil1$", "Microsoft.ACE.OLEDB", ".xlsx"):
        assert forbidden.lower() not in package_text.lower()
    assert 'TargetMode="External"' not in package_text


def _item(agent: Agent, agency: Agency, contract: str = "C-1") -> PlanningItem:
    return PlanningItem(
        snapshot_date=date(2026, 10, 12), contract_no=contract, client_id=contract,
        client_name="Client Test", agency_name=agency.name, agent_name=agent.name, region="NORD" if "ARIANA" in agency.name else "SUD",
        priority="P1", final_score=10, recommended_action="Visite", status="TODO",
    )


def _client_setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        agency_a = Agency(name="AGENCE ARIANA")
        agency_b = Agency(name="AGENCE SFAX")
        db.add_all([agency_a, agency_b]); db.flush()
        db.add_all([
            ReferenceGovernorate(code=2, label="ARIANA", source_version="test"),
            ReferenceDelegation(code=1, governorate_code=2, label="ARIANA", source_version="test"),
        ])
        agent_a = Agent(name="Dao.Nord", agency_id=agency_a.id)
        agent_b = Agent(name="Dao.Sud", agency_id=agency_b.id)
        db.add_all([agent_a, agent_b]); db.flush()
        db.add_all([
            AgentMatricule(agent_id=agent_a.id, agent_name=agent_a.name, normalized_name="DAO.NORD", matricule="1001", status="MATCHED"),
            AgentMatricule(agent_id=agent_b.id, agent_name=agent_b.name, normalized_name="DAO.SUD", matricule="1002", status="MATCHED"),
        ])
        user_a = User(email="gp@example.test", full_name="Dao Nord", hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=agency_a.id, agent_id=agent_a.id)
        manager_a = User(email="manager@example.test", full_name="Manager A", hashed_password="x", role=UserRole.AGENCY_MANAGER, agency_id=agency_a.id)
        manager_b = User(email="manager-b@example.test", full_name="Manager B", hashed_password="x", role=UserRole.AGENCY_MANAGER, agency_id=agency_b.id)
        db.add_all([user_a, manager_a, manager_b]); db.flush()
        db.add_all([_item(agent_a, agency_a), _item(agent_b, agency_b, "C-2")]); db.commit()
        return engine, factory, user_a, manager_a, manager_b, agent_a, agent_b, agency_a, agency_b


def _app(factory, current):
    app = FastAPI()
    app.include_router(planning_router)
    app.include_router(mission_orders_router)
    def get_test_db():
        with factory() as db:
            yield db
    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    return app


def test_all_action_types_apply_mission_order_trigger_rules_and_idempotency():
    engine, factory, user, manager_a, manager_b, agent_a, agent_b, agency_a, agency_b = _client_setup()
    current = {"user": user}
    client = TestClient(_app(factory, current))
    rules = client.get("/planning/action-rules")
    assert rules.status_code == 200
    assert rules.json()["mission_visit_reasons"] == [
        "Recouvrement",
        "Visite évaluation",
        "Visite de contrôle",
        "Visite de rappel",
        "Visite post décaissement",
        "Prospection",
        "Évaluation",
    ]
    base = {"contract_no": "C-1", "snapshot_date": "2026-10-12", "action_date": "2026-10-14"}
    non_mission_types = [
        ("CONTACTE", {}),
        ("NON_CONTACTE", {}),
        ("PROMESSE_DE_PAIEMENT", {"promise_flag": True, "promise_amount": 25, "promise_date": "2026-10-15"}),
        ("PAIEMENT_EFFECTUE", {}),
        ("CLIENT_INJOIGNABLE", {}),
        ("DIFFICULTE_IDENTIFIEE", {}),
        ("ESCALADE", {}),
    ]
    for action_type, extra in non_mission_types:
        response = client.post("/planning/actions", json={**base, "action_type": action_type, **extra})
        assert response.status_code == 200, response.text
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(MissionOrderLine)) == 0

    for action_type, key, action_date in (
        ("VISITE_EFFECTUEE", "test-visite-submit-001", "2026-10-14"),
        ("DEPLACEMENT", "test-deplacement-submit-001", "2026-10-21"),
    ):
        missing = client.post("/planning/actions", json={**base, "action_date": action_date, "action_type": action_type})
        assert missing.status_code == 422, missing.text
        valid = client.post("/planning/actions", json={
            **base,
            "action_date": action_date,
            "action_type": action_type,
                "governorate_code": 2,
                "delegation_code": 1,
                "client_phone": "01234567",
                "visit_reason": "Visite de contrôle",
                "travel_address": f"Rue du {action_type}",
            "result": "Visite de suivi",
            "idempotency_key": key,
        })
        assert valid.status_code == 200, valid.text
        repeated = client.post("/planning/actions", json={
            **base,
            "action_date": action_date,
            "action_type": action_type,
            "travel_address": f"Rue du {action_type}",
            "result": "Visite de suivi",
            "idempotency_key": key,
        })
        assert repeated.status_code == 200 and repeated.json()["id"] == valid.json()["id"]

    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanningAction)) == 9
        assert db.scalar(select(func.count()).select_from(MissionOrder)) == 2
        assert db.scalar(select(func.count()).select_from(MissionOrderLine)) == 2
        orders = db.scalars(select(MissionOrder).order_by(MissionOrder.week_start)).all()
        assert [order.week_start.isoformat() for order in orders] == ["2026-10-12", "2026-10-19"]
        assert all(order.agent_id == agent_a.id and order.agency_id == agency_a.id for order in orders)
        lines = db.scalars(select(MissionOrderLine).order_by(MissionOrderLine.id)).all()
        actions = {db.get(PlanningAction, line.planning_action_id).action_type: db.get(PlanningAction, line.planning_action_id) for line in lines}
        assert set(actions) == {"VISITE_EFFECTUEE", "DEPLACEMENT"}
        assert all(action.travel_address for action in actions.values())
        assert {action.travel_address for action in actions.values()} == {"Rue du VISITE_EFFECTUEE", "Rue du DEPLACEMENT"}
        assert all(action.client_phone == "01234567" for action in actions.values())
        assert {action.visit_reason for action in actions.values()} == {"Visite de contrôle"}

    visible = client.get("/mission-orders")
    assert visible.status_code == 200, visible.text
    assert len(visible.json()["items"]) == 2
    assert all(len(item["lines"]) == 1 for item in visible.json()["items"])
    assert {line["client_name"] for item in visible.json()["items"] for line in item["lines"]} == {"Client Test"}
    assert {line["visit_reason"] for line in visible.json()["items"][0]["lines"]} == {"Visite de contrôle"}


def test_gp_and_agency_manager_scopes_are_enforced_for_list_and_download(tmp_path, monkeypatch):
    monkeypatch.setenv("MISSION_ORDER_STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    engine, factory, user, manager_a, manager_b, agent_a, agent_b, agency_a, agency_b = _client_setup()
    with factory() as db:
        action = PlanningAction(contract_no="C-1", snapshot_date=date(2026, 10, 12), agent_name=agent_a.name, agency_name=agency_a.name, action_date=date(2026, 10, 14), action_type="DEPLACEMENT", travel_address="ARIANA, ARIANA", governorate_code=2, delegation_code=1, client_phone="01234567", client_name="Client A", result="Visite", created_by_user_id=user.id)
        db.add(action); db.flush()
        order_a = MissionOrder(agent_id=agent_a.id, agency_id=agency_a.id, gp_name=agent_a.name, normalized_gp_name="DAO.NORD", agency_name=agency_a.name, week_start=date(2026, 10, 12))
        db.add(order_a); db.flush()
        db.add(MissionOrderLine(mission_order_id=order_a.id, planning_action_id=action.id, travel_date=date(2026, 10, 14), client_name="Client A", travel_address="ARIANA, ARIANA", governorate_code=2, delegation_code=1, client_phone="01234567", visit_reason="Visite"))
        action_b = PlanningAction(contract_no="C-2", snapshot_date=date(2026, 10, 12), agent_name=agent_b.name, agency_name=agency_b.name, action_date=date(2026, 10, 14), action_type="DEPLACEMENT", travel_address="ARIANA, ARIANA", governorate_code=2, delegation_code=1, client_phone="01234567", client_name="Client B", result="Visite", created_by_user_id=user.id)
        db.add(action_b); db.flush()
        order = MissionOrder(agent_id=agent_b.id, agency_id=agency_b.id, gp_name=agent_b.name, normalized_gp_name="DAO.SUD", agency_name=agency_b.name, week_start=date(2026, 10, 12))
        db.add(order); db.flush()
        db.add(MissionOrderLine(mission_order_id=order.id, planning_action_id=action_b.id, travel_date=date(2026, 10, 14), client_name="Client B", travel_address="ARIANA, ARIANA", governorate_code=2, delegation_code=1, client_phone="01234567", visit_reason="Visite"))
        db.commit()
    current = {"user": user}; client = TestClient(_app(factory, current))
    listed = client.get("/mission-orders")
    assert listed.status_code == 200 and [row["agency_name"] for row in listed.json()["items"]] == [agency_a.name]
    assert client.get("/mission-orders/matricules/report").status_code == 200
    own_download = client.get("/mission-orders/1/download.docx")
    assert own_download.status_code == 409
    current["user"] = manager_a
    approved = client.post("/mission-orders/1/lines/1/validation", json={"status": "APPROVED"})
    assert approved.status_code == 200, approved.text
    current["user"] = user
    own_download = client.get("/mission-orders/1/download.docx")
    assert own_download.status_code == 200 and own_download.content[:2] == b"PK"
    _assert_standalone_docx(own_download.content)
    assert "Ordres_Mission_Semaine_2026-10-12" in own_download.headers.get("content-disposition", "")
    assert client.get("/mission-orders/2").status_code == 404
    assert client.get("/mission-orders/2/download.docx").status_code == 404
    current["user"] = manager_a
    assert [row["agency_name"] for row in client.get("/mission-orders").json()["items"]] == [agency_a.name]
    assert client.get("/mission-orders/1/download.docx").status_code == 200
    current["user"] = manager_b
    assert [row["agency_name"] for row in client.get("/mission-orders").json()["items"]] == [agency_b.name]
    assert client.get("/mission-orders/1/download.docx").status_code == 404
    second_line_id = client.get("/mission-orders/2").json()["lines"][0]["id"]
    assert client.post(f"/mission-orders/2/lines/{second_line_id}/validation", json={"status": "APPROVED"}).status_code == 200
    assert client.get("/mission-orders/2/download.docx").status_code == 200


def test_structured_location_and_client_phone_are_validated_server_side():
    engine, factory, user, *_ = _client_setup()
    client = TestClient(_app(factory, {"user": user}))
    geography = client.get("/planning/geography")
    assert geography.status_code == 200
    assert {row["code"] for row in geography.json()["governorates"]} == {2}
    assert geography.json()["delegations"][0]["governorate_code"] == 2
    base = {"contract_no": "C-1", "snapshot_date": "2026-10-12", "action_date": "2026-10-14", "action_type": "DEPLACEMENT"}
    missing_address = client.post("/planning/actions", json={**base, "governorate_code": 2, "delegation_code": 1, "client_phone": "01234567", "visit_reason": "Visite de contrôle"})
    assert missing_address.status_code == 422 and missing_address.json()["detail"]["code"] == "invalid_mission_address"
    invalid_relation = client.post("/planning/actions", json={**base, "governorate_code": 2, "delegation_code": 999, "client_phone": "01234567"})
    assert invalid_relation.status_code == 422
    invalid_phone = client.post("/planning/actions", json={**base, "governorate_code": 2, "delegation_code": 1, "client_phone": "01AB4567"})
    assert invalid_phone.status_code == 422
    short_phone = client.post("/planning/actions", json={**base, "governorate_code": 2, "delegation_code": 1, "client_phone": "1234567"})
    assert short_phone.status_code == 422


def test_incomplete_draft_can_be_completed_without_overwriting_known_data():
    engine, factory, user, _manager_a, manager_b, agent_a, _agent_b, agency_a, _agency_b = _client_setup()
    with factory() as db:
        action = PlanningAction(
            contract_no="C-1", snapshot_date=date(2026, 10, 12), agent_name=agent_a.name,
            agency_name=agency_a.name, action_date=date(2026, 10, 14), action_type="DEPLACEMENT",
            travel_address="", client_name="Client A", created_by_user_id=user.id,
        )
        db.add(action); db.flush()
        order = MissionOrder(agent_id=agent_a.id, agency_id=agency_a.id, gp_name=agent_a.name,
                             normalized_gp_name="DAO.NORD", agency_name=agency_a.name, week_start=date(2026, 10, 12))
        db.add(order); db.flush()
        line = MissionOrderLine(mission_order_id=order.id, planning_action_id=action.id,
                                travel_date=date(2026, 10, 14), client_name="Client A", travel_address="",
                                visit_reason="")
        db.add(line); db.commit()
        order_id, line_id, action_id = order.id, line.id, action.id

    current = {"user": user}
    client = TestClient(_app(factory, current))
    blocked = client.patch(f"/mission-orders/{order_id}/complete", json={"lines": [{"id": line_id, "travel_address": "Rue du test", "governorate_code": 2, "delegation_code": 1, "client_phone": "01234567", "visit_reason": "Visite de contrôle"}]})
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["complete"] is True
    with factory() as db:
        assert db.get(PlanningAction, action_id).travel_address == "Rue du test"
        assert db.get(MissionOrderLine, line_id).client_phone == "01234567"

    current["user"] = manager_b
    assert client.patch(f"/mission-orders/{order_id}/complete", json={"lines": [{"id": line_id}]}).status_code == 404


def test_reconcile_uses_real_excel_and_generation_blocks_missing_mapping():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        agency = Agency(name="AGENCE TEST")
        db.add(agency); db.flush()
        matched = Agent(name="WAAD.AMDOUNI", agency_id=agency.id)
        missing = Agent(name="NOUHA.LOURIMI", agency_id=agency.id)
        db.add_all([matched, missing]); db.flush()
        report = reconcile_agent_matricules(db)
        db.commit()
        assert report["matched"] == 1 and report["pending"] == 1
        assert all(not item["normalized_name"].isdigit() for item in report["unknown_source_names"])
        assert db.scalar(select(AgentMatricule).where(AgentMatricule.agent_id == matched.id)).matricule == "1042"
        assert db.scalar(select(AgentMatricule).where(AgentMatricule.agent_id == missing.id)).status == "MISSING"
        second_report = reconcile_agent_matricules(db)
        db.commit()
        assert second_report["matched"] == 1 and second_report["pending"] == 1
        assert db.scalar(select(func.count()).select_from(AgentMatricule)) == 2


def test_docx_uses_official_template_and_paginates_beyond_25_lines():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        agency = Agency(name="AGENCE TEST"); db.add(agency); db.flush()
        db.add_all([
            ReferenceGovernorate(code=2, label="ARIANA", source_version="test"),
            ReferenceDelegation(code=1, governorate_code=2, label="ARIANA", source_version="test"),
        ])
        agent = Agent(name="Dao.Test", agency_id=agency.id); db.add(agent); db.flush()
        db.add(AgentMatricule(agent_id=agent.id, agent_name=agent.name, normalized_name="DAO.TEST", matricule="1234", status="MATCHED")); db.flush()
        order = MissionOrder(agent_id=agent.id, agency_id=agency.id, gp_name=agent.name, normalized_gp_name="DAO.TEST", agency_name=agency.name, week_start=date(2026, 10, 12)); db.add(order); db.flush()
        for index in range(26):
            action = PlanningAction(contract_no=f"C-{index}", snapshot_date=date(2026, 10, 12), agent_name=agent.name, agency_name=agency.name, action_date=date(2026, 10, 12), action_type="DEPLACEMENT", travel_address="Commentaire libre à exclure", governorate_code=2, delegation_code=1, client_phone="01234567", client_name=f"Client {index}", result="Visite", created_by_user_id=1)
            db.add(action); db.flush()
            db.add(MissionOrderLine(mission_order_id=order.id, planning_action_id=action.id, travel_date=date(2026, 10, 12), client_name=f"Client {index}", travel_address="ARIANA, ARIANA", governorate_code=2, delegation_code=1, client_phone="01234567", visit_reason="Visite de contrôle"))
        db.commit()
        data, _, _ = generate_mission_order_document(db, order)
        doc = Document(BytesIO(data))
        assert data[:2] == b"PK"
        assert ["".join(node.text or "" for node in doc.tables[0].cell(2, column).paragraphs[0]._p.xpath(".//w:t")) for column in (1, 3, 5)] == ["AGENCE TEST", "Dao.Test", "1234"]
        assert len(doc.tables[1].rows) >= 27
        assert doc.tables[1].rows[1].cells[1].text == "Client 0"
        assert doc.tables[1].rows[1].cells[2].text == "Adresse : ARIANA, ARIANA\nDélégation : ARIANA\nGouvernorat : ARIANA"
        assert doc.tables[1].rows[1].cells[3].text == "Visite de contrôle"
        assert doc.tables[1].rows[26].cells[1].text == "Client 25"
        assert "Date_déplacement_" not in "".join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)


def test_action_creation_permissions_match_operational_roles():
    _engine, factory, gp, manager_a, _manager_b, _agent_a, _agent_b, _agency_a, _agency_b = _client_setup()
    with factory() as db:
        admin = User(email="admin@example.test", full_name="Admin", hashed_password="x", role=UserRole.ADMIN)
        regional = User(email="regional@example.test", full_name="Regional", hashed_password="x", role=UserRole.REGIONAL_MANAGER_NORD)
        committee = User(email="committee@example.test", full_name="Committee", hashed_password="x", role=UserRole.COMMITTEE_MEMBER)
        support = User(email="support@example.test", full_name="Support", hashed_password="x", role=UserRole.SUPPORT)
        db.add_all([admin, regional, committee, support]); db.commit()
    current = {"user": gp}
    client = TestClient(_app(factory, current))
    payload = {"contract_no": "C-1", "snapshot_date": "2026-10-12", "action_date": "2026-10-14", "action_type": "CONTACTE"}
    for allowed_user in (gp, admin, regional, manager_a):
        current["user"] = allowed_user
        response = client.post("/planning/actions", json=payload)
        assert response.status_code == 200, (allowed_user.role, response.text)
    for denied_user in (committee, support):
        current["user"] = denied_user
        response = client.post("/planning/actions", json=payload)
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "forbidden"


def test_action_update_keeps_one_line_requires_validation_and_regenerates_latest_word(tmp_path, monkeypatch):
    monkeypatch.setenv("MISSION_ORDER_STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    _engine, factory, gp, manager_a, *_ = _client_setup()
    current = {"user": gp}
    client = TestClient(_app(factory, current))
    created = client.post("/planning/actions", json={
        "contract_no": "C-1", "snapshot_date": "2026-10-12", "action_date": "2026-10-14",
        "action_type": "DEPLACEMENT", "travel_address": "Ancienne adresse", "governorate_code": 2,
        "delegation_code": 1, "client_phone": "01234567", "visit_reason": "Visite de contrôle",
    })
    assert created.status_code == 200, created.text
    action_id = created.json()["id"]
    updated = client.patch(f"/planning/actions/{action_id}", json={
        "travel_address": "Nouvelle adresse", "result": "Informations actualisées",
        "governorate_code": 2, "delegation_code": 1, "client_phone": "01234567",
        "visit_reason": "Visite de rappel",
    })
    assert updated.status_code == 200, updated.text
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(MissionOrderLine).where(MissionOrderLine.planning_action_id == action_id)) == 1
        line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == action_id))
        assert line.travel_address == "Nouvelle adresse"
        assert line.visit_reason == "Visite de rappel"
        order_id = line.mission_order_id
    downloaded = client.get(f"/mission-orders/{order_id}/download.docx")
    assert downloaded.status_code == 409
    current["user"] = manager_a
    assert client.post(f"/mission-orders/{order_id}/lines/{line.id}/validation", json={"status": "APPROVED"}).status_code == 200
    current["user"] = gp
    downloaded = client.get(f"/mission-orders/{order_id}/download.docx")
    assert downloaded.status_code == 200, downloaded.text
    _assert_standalone_docx(downloaded.content)
    doc = Document(BytesIO(downloaded.content))
    assert "Adresse : Nouvelle adresse" in doc.tables[1].rows[1].cells[2].text
    assert doc.tables[1].rows[1].cells[3].text == "Motif : DEPLACEMENT"


def test_gp_prospection_is_idempotent_editable_and_in_mission_order(tmp_path, monkeypatch):
    monkeypatch.setenv("MISSION_ORDER_STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    _engine, factory, gp, manager_a, *_ = _client_setup()
    current = {"user": gp}
    client = TestClient(_app(factory, current))
    payload = {
        "action_date": "2026-10-14", "action_type": "VISITER", "visit_type": "PROSPECTION",
        "prospect_name": "Contact Marché", "prospect_phone": None, "prospect_activity": "Commerce",
        "object": "Prospection marché", "description": "Identifier de nouveaux clients",
        "travel_address": "Marché central", "governorate_code": 2, "delegation_code": 1,
        "observations": "Prévoir des supports", "idempotency_key": "prospection-test-001",
    }
    invalid_type = client.post("/planning/prospections", json={**payload, "action_type": "DEPLACEMENT", "idempotency_key": "prospection-invalid-001"})
    assert invalid_type.status_code == 422
    contract_bypass = client.post("/planning/actions", json={
        "contract_no": "C-1", "snapshot_date": "2026-10-12", "action_date": "2026-10-14",
        "action_type": "DEPLACEMENT", "visit_reason": "Prospection", "travel_address": "Marché central",
        "governorate_code": 2, "delegation_code": 1, "client_phone": "01234567",
    })
    assert contract_bypass.status_code == 422
    assert contract_bypass.json()["detail"]["code"] == "dedicated_prospection_endpoint"
    created = client.post("/planning/prospections", json=payload)
    assert created.status_code == 200, created.text
    repeated = client.post("/planning/prospections", json=payload)
    assert repeated.status_code == 200 and repeated.json()["id"] == created.json()["id"]
    action_id = created.json()["id"]
    with factory() as db:
        row = db.get(PlanningAction, action_id)
        assert row.contract_no is None and row.planning_item_id is None and row.week_item_id is None
        assert row.client_phone is None
        assert db.scalar(select(func.count()).select_from(PlanningAction).where(PlanningAction.visit_reason == "Prospection")) == 1
        assert db.scalar(select(func.count()).select_from(MissionOrderLine).where(MissionOrderLine.planning_action_id == action_id)) == 1
    order_id = created.json()["mission_order"]["id"]
    listed_order = client.get("/mission-orders").json()["items"][0]
    listed_line = next(line for line in listed_order["lines"] if line["planning_action_id"] == action_id)
    assert listed_line["travel_address"] == "Marché central"
    assert listed_line["governorate_code"] == 2
    assert listed_line["delegation_code"] == 1
    assert listed_line["visit_reason"] == "Prospection"
    assert listed_line["action_type"] == "VISITER"
    assert listed_line["visit_type"] == "PROSPECTION"
    initial_download = client.get(f"/mission-orders/{order_id}/download.docx")
    assert initial_download.status_code == 409
    current["user"] = manager_a
    assert client.post(f"/mission-orders/{order_id}/lines/{listed_line['id']}/validation", json={"status": "APPROVED"}).status_code == 200
    current["user"] = gp
    initial_download = client.get(f"/mission-orders/{order_id}/download.docx")
    assert initial_download.status_code == 200, initial_download.text
    initial_doc = Document(BytesIO(initial_download.content))
    assert initial_doc.tables[1].rows[1].cells[2].text == (
        "Adresse : Marché central\nDélégation : ARIANA\nGouvernorat : ARIANA"
    )
    assert initial_doc.tables[1].rows[1].cells[3].text == "Motif : VISITER\nType de visite : PROSPECTION"

    classic = client.post("/planning/actions", json={
        "contract_no": "C-1", "snapshot_date": "2026-10-12", "action_date": "2026-10-14",
        "action_type": "CONTACTE", "result": "Appel classique", "idempotency_key": "classic-action-001",
    })
    assert classic.status_code == 200, classic.text
    listing = client.get("/planning/actions", params={"visit_reason": "Prospection", "without_contract": True, "governorate_code": 2, "delegation_code": 1})
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["id"] == action_id
    assert listing.json()["items"][0]["mission_order"]["id"] == created.json()["mission_order"]["id"]
    assert client.get("/planning/actions", params={"visit_reason": "Prospection", "action_type": "CONTACTE"}).json()["total"] == 0

    with factory() as db:
        db.add(ReferenceGovernorate(code=3, label="SFAX", source_version="test"))
        db.add(ReferenceDelegation(code=2, governorate_code=3, label="SFAX", source_version="test"))
        db.commit()
    updated = client.patch(f"/planning/prospections/{action_id}", json={
        "action_date": "2026-10-21", "action_type": "VISITER", "visit_type": "EVALUATION", "object": "Prospection commerçants",
        "travel_address": "Avenue principale", "governorate_code": 3, "delegation_code": 2,
        "prospect_activity": "Commerce de proximité", "description": "Présenter les produits", "observations": "Retour positif",
    })
    assert updated.status_code == 200, updated.text
    with factory() as db:
        line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == action_id))
        assert db.scalar(select(func.count()).select_from(MissionOrderLine).where(MissionOrderLine.planning_action_id == action_id)) == 1
        assert line.travel_date == date(2026, 10, 21)
        assert line.travel_address == "Avenue principale"
        assert line.governorate_code == 3 and line.delegation_code == 2
        assert line.visit_reason == "Évaluation"
        assert line.visit_type == "EVALUATION"
        order_id = line.mission_order_id
        assert db.get(MissionOrder, order_id).week_start == date(2026, 10, 19)
    updated_order = client.get("/mission-orders").json()["items"]
    updated_line = next(line for order in updated_order for line in order["lines"] if line["planning_action_id"] == action_id)
    assert updated_line["travel_address"] == "Avenue principale"
    assert updated_line["governorate_code"] == 3
    assert updated_line["delegation_code"] == 2
    assert updated_line["visit_reason"] == "Évaluation"
    downloaded = client.get(f"/mission-orders/{order_id}/download.docx")
    assert downloaded.status_code == 409
    current["user"] = manager_a
    assert client.post(f"/mission-orders/{order_id}/lines/{updated_line['id']}/validation", json={"status": "APPROVED"}).status_code == 200
    current["user"] = gp
    downloaded = client.get(f"/mission-orders/{order_id}/download.docx")
    assert downloaded.status_code == 200, downloaded.text
    _assert_standalone_docx(downloaded.content)
    doc = Document(BytesIO(downloaded.content))
    assert doc.tables[1].rows[1].cells[1].text == "Contact Marché"
    assert doc.tables[1].rows[1].cells[3].text == "Motif : VISITER\nType de visite : EVALUATION"
    address_cell = doc.tables[1].rows[1].cells[2].text
    assert address_cell == "Adresse : Avenue principale\nDélégation : SFAX\nGouvernorat : SFAX"

    current["user"] = manager_a
    scoped_listing = client.get("/planning/actions", params={"prospection_visits": True, "without_contract": True})
    assert scoped_listing.status_code == 200 and scoped_listing.json()["total"] == 1
    assert client.post("/planning/prospections", json={**payload, "idempotency_key": "prospection-manager-001"}).status_code == 403

    current["user"] = gp
    cancelled = client.post(f"/planning/actions/{action_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED"
    assert client.patch(f"/planning/prospections/{action_id}", json={"observations": "Modification tardive"}).status_code == 409
    with factory() as db:
        row = db.get(PlanningAction, action_id)
        line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == action_id))
        assert row.status == "CANCELLED"
        assert line.status == "CANCELLED"
        assert db.scalar(select(func.count()).select_from(MissionOrderLine).where(MissionOrderLine.planning_action_id == action_id)) == 1


def test_individual_validation_permissions_edit_reset_and_persistent_audit():
    _engine, factory, gp, manager_a, manager_b, *_ = _client_setup()
    current = {"user": gp}
    client = TestClient(_app(factory, current))
    created = client.post("/planning/prospections", json={
        "action_date": "2026-10-14", "action_type": "VISITER", "visit_type": "EVALUATION",
        "prospect_name": "Candidate", "object": "Évaluation", "travel_address": "Adresse initiale",
        "governorate_code": 2, "delegation_code": 1,
        "idempotency_key": "evaluation-audit-001",
    })
    assert created.status_code == 200, created.text
    order_id = created.json()["mission_order"]["id"]
    line_id = created.json()["mission_order"]["line_id"]
    assert client.post(f"/mission-orders/{order_id}/lines/{line_id}/validation", json={"status": "APPROVED"}).status_code == 403
    current["user"] = manager_b
    assert client.post(f"/mission-orders/{order_id}/lines/{line_id}/validation", json={"status": "APPROVED"}).status_code == 404
    current["user"] = manager_a
    approved = client.post(f"/mission-orders/{order_id}/lines/{line_id}/validation", json={"status": "APPROVED", "comment": "Conforme"})
    assert approved.status_code == 200 and approved.json()["all_lines_approved"] is True
    current["user"] = gp
    edited = client.patch(f"/mission-orders/{order_id}/lines/{line_id}", json={"travel_address": "Adresse corrigée"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["lines"][0]["validation_status"] == "PENDING"
    assert client.get(f"/mission-orders/{order_id}/download.docx").status_code == 409
    audit = client.get(f"/mission-orders/{order_id}/lines/{line_id}/audit")
    assert audit.status_code == 200
    events = audit.json()["items"]
    assert any(row["event_type"] == "VALIDATION" for row in events)
    assert any(row["event_type"] == "EDIT" and row["field_name"] == "travel_address" for row in events)
    assert any(row["event_type"] == "VALIDATION_RESET" for row in events)

    contacted = client.post("/planning/prospections", json={
        "action_date": "2026-10-15", "action_type": "CONTACTER", "visit_type": "PROSPECTION",
        "object": "Premier contact", "travel_address": "Zone cible", "governorate_code": 2,
        "delegation_code": 1, "idempotency_key": "contact-only-001",
    })
    assert contacted.status_code == 200 and "mission_order" not in contacted.json()
