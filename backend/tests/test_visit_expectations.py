from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import LoanRaw
from app.models.planning_entities import PlanningItem, PlanningVisitExpectation, PlanningWeek, PlanningWeekItem
from app.services.mission_orders import MISSION_VISIT_REASONS, validate_visit_reason
from app.services.planning.generator import generate_planning
from app.services.planning.visit_expectations import add_calendar_month, calendar_month_bounds, control_due_dates
from app.services.planning.weekly import attach_post_disbursement_expectations


def test_calendar_month_clamps_end_of_month_and_leap_years():
    assert add_calendar_month(date(2026, 1, 31)) == date(2026, 2, 28)
    assert add_calendar_month(date(2024, 1, 31)) == date(2024, 2, 29)
    assert add_calendar_month(date(2026, 11, 30)) == date(2026, 12, 30)
    assert control_due_dates(date(2026, 1, 31), 3) == [date(2026, 1, 31), date(2026, 3, 31), date(2026, 5, 31)]
    assert calendar_month_bounds(date(2026, 10, 16)) == (date(2026, 10, 1), date(2026, 10, 31))


def test_reasons_are_centralised_and_strict():
    assert list(MISSION_VISIT_REASONS) == [
        "Recouvrement",
        "Visite évaluation",
        "Visite de contrôle",
        "Visite de rappel",
        "Visite post décaissement",
    ]
    assert validate_visit_reason("DEPLACEMENT", "Visite de contrôle") == "Visite de contrôle"
    assert validate_visit_reason("CONTACTE", None) is None


def test_generation_creates_one_post_disbursement_expectation_and_skips_missing_date():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for contract, disbursement in (("C-1", date(2026, 1, 31)), ("C-2", date(1999, 12, 31))):
            db.add(LoanRaw(
                contract_no=contract,
                client_id=f"CL-{contract}",
                agency_name="Agence test",
                agent_name="Dao.Test",
                principal_outstanding=Decimal("10000"),
                principal_due=Decimal("500"),
                total_scheduled_amount=Decimal("500"),
                total_scheduled_amount_provided=True,
                days_overdue=35,
                total_due=Decimal("650"),
                disbursement_amount=Decimal("12000"),
                disbursement_date=disbursement,
                snapshot_date=date(2026, 3, 1),
            ))
        db.flush()
        generate_planning(db, date(2026, 3, 1))
        generate_planning(db, date(2026, 3, 1))
        rows = db.scalars(select(PlanningVisitExpectation)).all()
        assert len(rows) == 1
        assert rows[0].contract_no == "C-1"
        assert rows[0].due_date == date(2026, 2, 28)
        assert db.scalar(select(func.count()).select_from(PlanningItem)) == 2


def test_post_disbursement_is_projected_once_into_the_selected_week():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        week = PlanningWeek(week_start=date(2026, 2, 2), week_end=date(2026, 2, 6), status="OPEN")
        db.add(week)
        db.flush()
        item = PlanningWeekItem(
            week_id=week.id,
            contract_no="C-WEEK",
            client_id="CL-WEEK",
            client_name="Client semaine",
            agency_name="Agence test",
            agent_name="Dao.Test",
            region="NORD",
            start_dpd=10,
            start_glp=Decimal("100"),
            start_total_due=Decimal("20"),
            start_par_level="PREVENTIF",
            current_dpd=10,
            current_glp=Decimal("100"),
            current_total_due=Decimal("20"),
            current_par_level="PREVENTIF",
            current_snapshot_date=date(2026, 1, 31),
            priority_planned="P3",
            final_score_planned=Decimal("10"),
            score_breakdown={},
            risk_reasons=[],
            recommended_action="Appeler",
            status="TODO",
        )
        db.add(item)
        db.add_all([
            PlanningVisitExpectation(
                contract_no="C-WEEK", client_id="CL-WEEK", client_name="Client semaine",
                agency_name="Agence test", agent_name="Dao.Test", region="NORD",
                visit_type="POST_DISBURSEMENT", source_disbursement_date=date(2026, 1, 5),
                due_date=date(2026, 2, 5), status="TO_PLAN",
            ),
            PlanningVisitExpectation(
                contract_no="C-OUT", client_id="CL-OUT", client_name="Client hors semaine",
                agency_name="Agence test", agent_name="Dao.Test", region="NORD",
                visit_type="POST_DISBURSEMENT", source_disbursement_date=date(2026, 1, 8),
                due_date=date(2026, 2, 9), status="TO_PLAN",
            ),
        ])
        db.flush()
        assert attach_post_disbursement_expectations(db, week) is True
        db.flush()
        attached = db.scalar(select(PlanningVisitExpectation).where(PlanningVisitExpectation.contract_no == "C-WEEK"))
        assert item.priority_planned == "P1"
        assert item.expected_visit_type == "POST_DISBURSEMENT"
        assert item.expected_visit_due_date == date(2026, 2, 5)
        assert item.recommended_action == "Visite post décaissement"
        assert attached.planning_week_item_id == item.id
        assert attach_post_disbursement_expectations(db, week) is False
        assert db.scalar(select(PlanningVisitExpectation).where(PlanningVisitExpectation.contract_no == "C-OUT")).planning_week_item_id is None
