from datetime import date
from decimal import Decimal
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine, select, update, delete
from sqlalchemy.orm import Session

from app.db.base import Base
from app import models  # noqa: F401 - register all FK target tables
from app.models.entities import LoanRaw, RestructuredScheduleRow
from app.models.planning_entities import PlanningAction, PlanningItem
from app.services.planning.generator import generate_planning


def test_generation_is_idempotent_and_preserves_action_and_status():
    engine=create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(LoanRaw(contract_no="C-1",client_id="CL-1",agency_name="Agence test",agent_name="Dao.Test",principal_outstanding=Decimal("10000"),principal_due=Decimal("500"),total_scheduled_amount=Decimal("500"),total_scheduled_amount_provided=True,days_overdue=35,total_due=Decimal("650"),disbursement_amount=Decimal("12000"),disbursement_date=date(2026,1,1),snapshot_date=date(2026,3,1)))
        db.flush()
        first=generate_planning(db,date(2026,3,1))
        item=db.scalar(select(PlanningItem).where(PlanningItem.contract_no=="C-1"))
        item_id=item.id
        item.status="IN_PROGRESS"
        db.add(PlanningAction(planning_item_id=item.id,contract_no=item.contract_no,snapshot_date=item.snapshot_date,agent_name=item.agent_name,agency_name=item.agency_name,action_date=date(2026,3,1),action_type="CONTACTE",created_by_user_id=1))
        db.flush()
        second=generate_planning(db,date(2026,3,1))
        rows=db.scalars(select(PlanningItem).where(PlanningItem.snapshot_date==date(2026,3,1))).all()
        assert first.id != second.id
        assert len(rows)==1
        assert rows[0].id==item_id
        assert rows[0].status=="IN_PROGRESS"
        assert db.scalar(select(PlanningAction.id)) is not None
        assert rows[0].priority=="P3"
        db.execute(update(PlanningAction).values(planning_item_id=None))
        db.execute(delete(PlanningItem).where(PlanningItem.id==item_id))
        db.flush()
        generate_planning(db,date(2026,3,1))
        restored=db.scalar(select(PlanningItem).where(PlanningItem.contract_no=="C-1"))
        action=db.scalar(select(PlanningAction))
        assert restored.status=="IN_PROGRESS"
        assert action.planning_item_id==restored.id


def test_schedule_due_today_is_p1_and_exposed_as_alert_signal():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    snapshot = date(2026, 3, 1)
    with Session(engine) as db:
        db.add(LoanRaw(
            contract_no="DUE-TODAY", client_id="CLIENT-DUE", agency_name="Agence test", agent_name="Dao.Test",
            principal_outstanding=Decimal("1000"), principal_due=Decimal("100"),
            days_overdue=80, total_due=Decimal("500"), disbursement_amount=Decimal("1500"),
            disbursement_date=date(2025, 12, 1), snapshot_date=snapshot,
        ))
        db.add(RestructuredScheduleRow(
            account_number="DUE-TODAY", installment_no=3, due_date=snapshot,
            principal_due=Decimal("100"), interest_due=Decimal("10"),
            principal_paid=Decimal("0"), interest_paid=Decimal("0"),
        ))
        db.flush()

        generate_planning(db, snapshot)
        item = db.scalar(select(PlanningItem).where(PlanningItem.contract_no == "DUE-TODAY"))

        assert item.priority == "P1"
        assert "SCHEDULE_DUE_TODAY" in item.signals
        assert item.score_breakdown["schedule_remaining"] == 110


def test_fully_unpaid_overdue_schedule_is_included_in_remaining_amount():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    snapshot = date(2026, 3, 10)
    with Session(engine) as db:
        db.add(LoanRaw(
            contract_no="UNPAID-OVERDUE", client_id="CLIENT-UNPAID", agency_name="Agence test", agent_name="Dao.Test",
            principal_outstanding=Decimal("1000"), principal_due=Decimal("100"),
            days_overdue=80, total_due=Decimal("500"), disbursement_amount=Decimal("1500"),
            disbursement_date=date(2025, 12, 1), snapshot_date=snapshot,
        ))
        db.add(RestructuredScheduleRow(
            account_number="UNPAID-OVERDUE", installment_no=2, due_date=date(2026, 3, 9),
            principal_due=Decimal("600"), interest_due=Decimal("25"),
            principal_paid=Decimal("0"), interest_paid=Decimal("0"),
        ))
        db.flush()

        generate_planning(db, snapshot)
        item = db.scalar(select(PlanningItem).where(PlanningItem.contract_no == "UNPAID-OVERDUE"))

        assert item.score_breakdown["schedule_remaining"] == 625
        assert item.priority == "P2"
