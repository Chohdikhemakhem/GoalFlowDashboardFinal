from datetime import datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_old_database_url = os.environ.get("DATABASE_URL")
_old_jwt_secret = os.environ.get("JWT_SECRET_KEY")
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "PlanningMonthlyTestSecret!2026"

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.api.deps import get_current_user, get_db
from app.api.v1.planning import router
from app.db.base import Base
from app.models.entities import Agency, Agent, ImportBatch, LoanRaw, User
from app.models.enums import ImportBatchType, UserRole
from app.models.planning_entities import PlanningAction, PlanningItem, PlanningWeek, PlanningWeekItem
from app.services.planning.generator import generate_planning
from app.services.planning.weekly import TUNIS, week_item_from_planning_item, week_start_for

if _old_database_url is None:
    os.environ.pop("DATABASE_URL", None)
else:
    os.environ["DATABASE_URL"] = _old_database_url
if _old_jwt_secret is None:
    os.environ.pop("JWT_SECRET_KEY", None)
else:
    os.environ["JWT_SECRET_KEY"] = _old_jwt_secret


def test_monthly_reference_views_and_week_selection_are_exclusive_and_idempotent():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    today = datetime.now(TUNIS).date()
    if today.weekday() > 4:
        import pytest
        pytest.skip("La sélection hebdomadaire est fermée après la semaine ouvrée")
    snapshot = week_start_for(today) - timedelta(days=2)
    assert snapshot.month == today.month

    with factory() as db:
        agency = Agency(name="AGENCE TEST")
        db.add(agency)
        db.flush()
        agent = Agent(name="GP.Test", agency_id=agency.id)
        db.add(agent)
        db.flush()
        gp = User(
            email="gp.month@example.test", full_name=agent.name, hashed_password="x",
            role=UserRole.PORTFOLIO_MANAGER, agency_id=agency.id, agent_id=agent.id, is_active=True,
        )
        admin = User(
            email="admin.month@example.test", full_name="Admin", hashed_password="x",
            role=UserRole.ADMIN, is_active=True,
        )
        db.add_all([gp, admin])
        previous_snapshot = today.replace(day=1) - timedelta(days=1)
        previous_batch = ImportBatch(
            batch_type=ImportBatchType.SNAPSHOT,
            snapshot_date=previous_snapshot,
            file_name="previous-month.xlsx",
            imported_at=datetime.now() - timedelta(days=10),
        )
        db.add(previous_batch)
        db.flush()
        db.add(LoanRaw(
            contract_no="MONTH-HISTORY", client_id="CLIENT-HISTORY", agency_name=agency.name,
            agent_name=agent.name, principal_outstanding=Decimal("900"),
            principal_due=Decimal("90"), total_scheduled_amount=Decimal("180"),
            total_scheduled_amount_provided=True, days_overdue=15, total_due=Decimal("180"),
            disbursement_amount=Decimal("1000"), disbursement_date=previous_snapshot - timedelta(days=30),
            snapshot_date=previous_snapshot, import_batch_id=previous_batch.id,
        ))
        db.flush()
        generate_planning(db, previous_snapshot)
        early_snapshot = today.replace(day=1)
        early_batch = ImportBatch(
            batch_type=ImportBatchType.SNAPSHOT,
            snapshot_date=early_snapshot,
            file_name="early-month.xlsx",
            imported_at=datetime.now() - timedelta(days=5),
        )
        db.add(early_batch)
        db.flush()
        db.add(LoanRaw(
            contract_no="MONTH-ABSENT", client_id="CLIENT-ABSENT", agency_name=agency.name,
            agent_name=agent.name, principal_outstanding=Decimal("700"),
            principal_due=Decimal("70"), total_scheduled_amount=Decimal("140"),
            total_scheduled_amount_provided=True, days_overdue=25, total_due=Decimal("140"),
            disbursement_amount=Decimal("800"), disbursement_date=early_snapshot - timedelta(days=30),
            snapshot_date=early_snapshot, import_batch_id=early_batch.id,
        ))
        db.flush()
        generate_planning(db, early_snapshot)
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=snapshot,
            file_name="monthly.xlsx",
            imported_at=datetime.now(),
        )
        db.add(batch)
        db.flush()
        for index, contract in enumerate(("MONTH-TODO", "MONTH-PARTIAL", "MONTH-DONE"), start=1):
            db.add(LoanRaw(
                contract_no=contract, client_id=f"CLIENT-{index}", agency_name=agency.name,
                agent_name=agent.name, principal_outstanding=Decimal("1000"),
                principal_due=Decimal("100"), total_scheduled_amount=Decimal("200"),
                total_scheduled_amount_provided=True, days_overdue=30 + index,
                total_due=Decimal("300"), disbursement_amount=Decimal("1200"),
                disbursement_date=snapshot - timedelta(days=30), snapshot_date=snapshot,
                import_batch_id=batch.id,
            ))
        db.flush()
        generate_planning(db, snapshot)
        # Replaying the same validated MCR updates the existing rows instead of
        # creating a second monthly action source.
        generate_planning(db, snapshot)
        db.flush()
        planning_items = {
            row.contract_no: row
            for row in db.scalars(select(PlanningItem).where(PlanningItem.snapshot_date == snapshot)).all()
        }
        assert len(planning_items) == 3
        planning_items["MONTH-TODO"].source_data = {
            **(planning_items["MONTH-TODO"].source_data or {}),
            "next_schedule_date": today.replace(day=5).isoformat(),
        }
        planning_items["MONTH-PARTIAL"].source_data = {
            **(planning_items["MONTH-PARTIAL"].source_data or {}),
            "next_schedule_date": today.replace(day=20).isoformat(),
        }
        absent_item = db.scalar(select(PlanningItem).where(
            PlanningItem.snapshot_date == early_snapshot,
            PlanningItem.contract_no == "MONTH-ABSENT",
        ))
        previous_week_start = week_start_for(today) - timedelta(days=7)
        previous_week = PlanningWeek(
            week_start=previous_week_start, week_end=previous_week_start + timedelta(days=4),
            status="CLOSED", baseline_snapshot_date=early_snapshot,
            baseline_requested_date=early_snapshot, baseline_is_exact=True,
            created_trigger="TEST",
        )
        db.add(previous_week)
        db.flush()
        db.add(week_item_from_planning_item(previous_week, absent_item, selected_by_user_id=gp.id))
        db.add_all([
            PlanningAction(
                planning_item_id=planning_items["MONTH-PARTIAL"].id,
                contract_no="MONTH-PARTIAL", snapshot_date=snapshot, agent_name=agent.name,
                agency_name=agency.name, action_date=today, action_type="CONTACTE",
                created_by_user_id=gp.id, status="ACTIVE",
            ),
            PlanningAction(
                planning_item_id=planning_items["MONTH-DONE"].id,
                contract_no="MONTH-DONE", snapshot_date=snapshot, agent_name=agent.name,
                agency_name=agency.name, action_date=today, action_type="PAIEMENT_EFFECTUE",
                created_by_user_id=gp.id, status="ACTIVE",
            ),
        ])
        db.commit()
        gp_id, admin_id = gp.id, admin.id
        todo_item_id = planning_items["MONTH-TODO"].id
        partial_item_id = planning_items["MONTH-PARTIAL"].id
        done_item_id = planning_items["MONTH-DONE"].id
        absent_item_id = absent_item.id

    current = {"user_id": gp_id}
    app = FastAPI()
    app.include_router(router)

    def get_test_db():
        with factory() as session:
            yield session

    def get_test_user():
        with factory() as session:
            return session.get(User, current["user_id"])

    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_current_user] = get_test_user
    client = TestClient(app)
    month = today.strftime("%Y-%m")

    months = client.get("/planning/months")
    assert months.status_code == 200, months.text
    assert {item["month"] for item in months.json()["items"]} >= {month, previous_snapshot.strftime("%Y-%m")}
    history = client.get("/planning/months/current", params={"month": previous_snapshot.strftime("%Y-%m"), "view": "todo"})
    assert history.status_code == 200, history.text
    assert {row["contract_no"] for row in history.json()["items"]} == {"MONTH-HISTORY"}

    todo = client.get("/planning/months/current", params={"month": month, "view": "todo"})
    assert todo.status_code == 200, todo.text
    assert {row["contract_no"] for row in todo.json()["items"]} == {"MONTH-TODO", "MONTH-ABSENT"}
    assert todo.json()["summary"] == {"todo": 2, "with_actions": 2, "partial": 1, "done": 1}
    assert next(row for row in todo.json()["items"] if row["contract_no"] == "MONTH-ABSENT")["absent_from_latest_mcr"] is True

    realized = client.get("/planning/months/current", params={"month": month, "view": "with_actions"})
    assert realized.status_code == 200, realized.text
    states = {row["contract_no"]: row["realization_state"] for row in realized.json()["items"]}
    assert states == {"MONTH-PARTIAL": "PARTIAL", "MONTH-DONE": "DONE"}
    assert not ({row["contract_no"] for row in todo.json()["items"]} & set(states))

    first_half = client.get(
        "/planning/months/current",
        params={"month": month, "view": "todo", "half": "FIRST"},
    )
    assert first_half.status_code == 200, first_half.text
    assert first_half.json()["half"] == "FIRST"
    assert first_half.json()["period_start"] == today.replace(day=1).isoformat()
    assert first_half.json()["period_end"] == today.replace(day=15).isoformat()
    assert "MONTH-TODO" in {row["contract_no"] for row in first_half.json()["items"]}

    second_half = client.get(
        "/planning/months/current",
        params={"month": month, "view": "with_actions", "half": "SECOND"},
    )
    assert second_half.status_code == 200, second_half.text
    assert second_half.json()["half"] == "SECOND"
    assert {row["contract_no"] for row in second_half.json()["items"]} == {"MONTH-PARTIAL"}

    before_actions = None
    with factory() as db:
        before_actions = db.scalar(select(func.count(PlanningAction.id)))
    first = client.post("/planning/months/current/select-week", json={"planning_item_id": todo_item_id, "month": month})
    second = client.post("/planning/months/current/select-week", json={"planning_item_id": todo_item_id, "month": month})
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["item"]["id"] == second.json()["item"]["id"]
    assert second.json()["already_selected"] is True
    with factory() as db:
        assert db.scalar(select(func.count(PlanningAction.id))) == before_actions
        selected = db.scalars(select(PlanningWeekItem).where(PlanningWeekItem.contract_no == "MONTH-TODO")).all()
        assert len(selected) == 1
        assert selected[0].planning_item_id == todo_item_id
        assert selected[0].selected_for_week_at is not None

    calendar = client.get("/planning/calendar", params={"month": month})
    assert calendar.status_code == 200, calendar.text
    assert {row["contract_no"] for row in calendar.json()["unplanned"]} == {"MONTH-ABSENT"}
    assert {row["contract_no"] for row in calendar.json()["selected_unplanned"]} == {"MONTH-TODO"}
    assert len(calendar.json()["unplanned"]) == 1
    assert "MONTH-PARTIAL" not in {row["contract_no"] for row in calendar.json()["unplanned"]}
    assert "MONTH-DONE" not in {row["contract_no"] for row in calendar.json()["unplanned"]}

    replanned = client.post("/planning/months/current/select-week", json={"planning_item_id": absent_item_id, "month": month})
    assert replanned.status_code == 200, replanned.text
    scheduled = client.put("/planning/calendar/schedule", json={
        "week_item_id": replanned.json()["item"]["id"],
        "expected_scheduled_date": None,
        "scheduled_date": today.isoformat(),
    })
    assert scheduled.status_code == 200, scheduled.text
    refreshed_calendar = client.get("/planning/calendar", params={"month": month}).json()
    assert refreshed_calendar["unplanned"] == []
    assert {row["contract_no"] for row in refreshed_calendar["selected_unplanned"]} == {"MONTH-TODO"}
    assert {row["contract_no"] for row in refreshed_calendar["entries"]} == {"MONTH-ABSENT"}

    partial = client.post("/planning/months/current/select-week", json={"planning_item_id": partial_item_id, "month": month})
    assert partial.status_code == 409
    assert partial.json()["detail"]["code"] == "monthly_item_already_realized"

    completed = client.post("/planning/months/current/select-week", json={"planning_item_id": done_item_id, "month": month})
    assert completed.status_code == 409
    assert completed.json()["detail"]["code"] == "monthly_item_already_realized"

    current["user_id"] = admin_id
    forbidden = client.post("/planning/months/current/select-week", json={"planning_item_id": todo_item_id, "month": month})
    assert forbidden.status_code == 403
