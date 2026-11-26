from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.metrics import _par_reduction_coverage, portfolio_performance
from app.db.base import Base
from app.models.entities import Agency, Agent, ImportBatch, LoanRaw, Target, User
from app.models.enums import ImportBatchType, TargetType, UserRole


def test_par_reduction_coverage_uses_m1_reduction_without_clamping():
    cases = [
        ("500000", "200000", "250000", "0.8333"),
        ("500000", "200000", "200000", "1.0000"),
        ("500000", "200000", "150000", "1.1667"),
        ("500000", "200000", "400000", "0.3333"),
        ("500000", "200000", "550000", "-0.1667"),
    ]
    for initial, target, current, expected in cases:
        calculation = _par_reduction_coverage(Decimal(initial), Decimal(target), Decimal(current))
        assert calculation["ratio"] == Decimal(expected)

    for initial, target, current in [("500000", "500000", "500000"), ("400000", "500000", "350000")]:
        calculation = _par_reduction_coverage(Decimal(initial), Decimal(target), Decimal(current))
        assert calculation["ratio"] is None
        assert calculation["status"] == "OBJECTIF_DEJA_ATTEINT"


def test_portfolio_coverage_returns_every_non_zero_target_for_the_scoped_agent():
    engine = create_engine("sqlite://")
    tables = [
        Agency.__table__, Agent.__table__, User.__table__, ImportBatch.__table__,
        LoanRaw.__table__, Target.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)

    with Session(engine) as db:
        agency = Agency(name="AGENCE TEST")
        db.add(agency)
        db.flush()
        agent = Agent(name="GP.TEST", agency_id=agency.id)
        other_agent = Agent(name="GP.HORS.PERIMETRE", agency_id=agency.id)
        db.add_all([agent, other_agent])
        db.flush()
        user = User(
            email="gp@test.local",
            full_name="GP Test",
            hashed_password="x",
            role=UserRole.PORTFOLIO_MANAGER,
            agency_id=agency.id,
            agent_id=agent.id,
        )
        previous_batch = ImportBatch(
            batch_type=ImportBatchType.HISTORICAL_MONTH,
            period="2026-10",
            snapshot_date=date(2026, 10, 31),
            file_name="october.xlsx",
        )
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 11, 19),
            file_name="current.xlsx",
        )
        db.add_all([user, previous_batch, batch])
        db.flush()
        db.add(LoanRaw(
            contract_no="C-1",
            client_id="CL-1",
            agency_name=agency.name,
            agent_name=agent.name,
            disbursement_amount=Decimal("1000"),
            principal_outstanding=Decimal("1000"),
            principal_due=Decimal("0"),
            interest_due_amt=Decimal("0"),
            total_scheduled_amount=Decimal("0"),
            total_scheduled_amount_provided=False,
            teg_rate=Decimal("0"),
            days_overdue=40,
            total_due=Decimal("0"),
            disbursement_date=date(2026, 10, 2),
            snapshot_date=previous_batch.snapshot_date,
            import_batch_id=previous_batch.id,
        ))
        db.add(LoanRaw(
            contract_no="C-1",
            client_id="CL-1",
            agency_name=agency.name,
            agent_name=agent.name,
            disbursement_amount=Decimal("1000"),
            principal_outstanding=Decimal("800"),
            principal_due=Decimal("100"),
            interest_due_amt=Decimal("0"),
            total_scheduled_amount=Decimal("0"),
            total_scheduled_amount_provided=False,
            teg_rate=Decimal("0"),
            days_overdue=40,
            total_due=Decimal("0"),
            disbursement_date=date(2026, 11, 2),
            snapshot_date=batch.snapshot_date,
            import_batch_id=batch.id,
        ))
        db.add(Target(
            target_type=TargetType.AGENT,
            agency_id=agency.id,
            agent_id=agent.id,
            month=11,
            year=2026,
            target_disbursement_count=2,
            target_nb_clients=2,
            target_disbursement=Decimal("2000"),
            target_outstanding=Decimal("100"),
            target_par=Decimal("0.10"),
            target_healthy_outstanding=Decimal("500"),
            target_par_0=Decimal("900"),
            target_par_1_30=Decimal("500"),
            target_par_31_60=Decimal("900"),
            target_par_30=Decimal("450"),
        ))
        db.add(Target(
            target_type=TargetType.AGENT,
            agency_id=agency.id,
            agent_id=other_agent.id,
            month=11,
            year=2026,
            target_nb_clients=999,
        ))
        db.commit()

        payload = portfolio_performance(db=db, user=user)

    details = {detail.label: detail for detail in payload.details}
    assert set(details) == {
        "Nb decaissements", "Nb clients", "Volume decaisse", "Encours", "Encours sain",
        "PAR0", "PAR1-30", "PAR31-60", "PAR30", "PAR30 %",
    }
    assert details["Nb clients"].value_type == "COUNT"
    assert details["Encours"].ratio == Decimal("9.0000")
    assert details["PAR0"].direction == "LOWER_IS_BETTER"
    assert details["PAR0"].baseline_value == Decimal("1000")
    assert details["PAR0"].realized_reduction == Decimal("100")
    assert details["PAR0"].required_reduction == Decimal("100")
    assert details["PAR0"].ratio == Decimal("1.0000")
    assert details["PAR1-30"].ratio == Decimal("0")
    assert details["PAR1-30"].status == "OBJECTIF_DEJA_ATTEINT"
    assert details["PAR31-60"].ratio == Decimal("1.0000")
    assert details["PAR30"].ratio == Decimal("0.1818")
    assert details["PAR30 %"].value_type == "RATIO"
    assert details["PAR30 %"].current_value == Decimal("1.0000")
    assert details["PAR30 %"].target_value == Decimal("0.10")
    assert details["PAR30 %"].ratio == Decimal("0.0000")
    assert payload.coverage_ratio == Decimal("1.4091")
