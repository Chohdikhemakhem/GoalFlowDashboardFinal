from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1 import metrics
from app.db.base import Base
from app.models.entities import Agency, Agent, ImportBatch, LoanRaw, User
from app.models.enums import ImportBatchType, UserRole


def _batch(batch_type: ImportBatchType, snapshot_date: date, *, period: str | None = None) -> ImportBatch:
    return ImportBatch(
        batch_type=batch_type,
        period=period,
        snapshot_date=snapshot_date,
        file_name=f"{batch_type.value}-{snapshot_date.isoformat()}.xlsx",
        imported_at=datetime.combine(snapshot_date, datetime.min.time()),
    )


def _loan(
    batch: ImportBatch,
    agency: Agency,
    agent: Agent,
    contract_no: str,
    disbursement_date: date,
    amount: str,
    principal_outstanding: str = "0",
    principal_due: str = "0",
) -> LoanRaw:
    return LoanRaw(
        import_batch_id=batch.id,
        contract_no=contract_no,
        client_id=f"CLIENT-{contract_no}",
        agency_name=agency.name,
        agent_name=agent.name,
        disbursement_date=disbursement_date,
        disbursement_amount=Decimal(amount),
        principal_outstanding=Decimal(principal_outstanding),
        principal_due=Decimal(principal_due),
        total_scheduled_amount=Decimal("0"),
        total_scheduled_amount_provided=True,
        days_overdue=0,
        total_due=Decimal("0"),
        snapshot_date=batch.snapshot_date,
    )


def test_disbursement_chart_uses_one_snapshot_per_month_and_current_state_only(monkeypatch):
    """Historical imports cannot leak into another month's disbursement flow."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(metrics, "_current_business_date", lambda: date(2026, 11, 17))

    with factory() as db:
        agence_a = Agency(name="AGENCE A")
        agence_b = Agency(name="AGENCE B")
        db.add_all([agence_a, agence_b])
        db.flush()
        agent_a = Agent(name="GP.A", agency_id=agence_a.id)
        agent_b = Agent(name="GP.B", agency_id=agence_b.id)
        user = User(
            email="super-admin@example.test",
            full_name="Super Admin",
            hashed_password="x",
            role=UserRole.SUPER_ADMIN,
            is_active=True,
        )
        db.add_all([agent_a, agent_b, user])
        db.flush()

        september_early = _batch(ImportBatchType.SNAPSHOT, date(2026, 9, 15))
        september_end = _batch(ImportBatchType.HISTORICAL_MONTH, date(2026, 9, 30), period="2026-09")
        october_early = _batch(ImportBatchType.SNAPSHOT, date(2026, 10, 15))
        october_latest = _batch(ImportBatchType.SNAPSHOT, date(2026, 10, 29))
        current = _batch(ImportBatchType.CURRENT_STATE, date(2026, 11, 14))
        # An older as-of date can be re-imported later. It must not replace the
        # 14 November portfolio as the current chart source.
        stale_current_reimport = _batch(ImportBatchType.CURRENT_STATE, date(2026, 11, 11))
        stale_current_reimport.imported_at = datetime(2026, 11, 20)
        db.add_all([
            september_early,
            september_end,
            october_early,
            october_latest,
            current,
            stale_current_reimport,
        ])
        db.flush()

        db.add_all([
            # Earlier September data must lose to the end-of-month snapshot.
            _loan(september_early, agence_a, agent_a, "SEP-EARLY", date(2026, 9, 10), "900"),
            _loan(september_end, agence_a, agent_a, "SEP-1", date(2026, 9, 10), "100"),
            # Excel's trailing .0 is normalised, so this duplicate is counted once.
            _loan(september_end, agence_a, agent_a, "0007.0", date(2026, 9, 12), "200"),
            _loan(september_end, agence_a, agent_a, "0007", date(2026, 9, 12), "400"),
            # It belongs to the snapshot but not to its September flow period.
            _loan(september_end, agence_a, agent_a, "SEP-OUT", date(2026, 10, 1), "999"),
            _loan(october_early, agence_a, agent_a, "OCT-EARLY", date(2026, 10, 8), "800"),
            _loan(october_latest, agence_a, agent_a, "OCT-1", date(2026, 10, 8), "300"),
            _loan(october_latest, agence_a, agent_a, "OCT-OUT", date(2026, 9, 30), "777"),
            _loan(current, agence_a, agent_a, "NOV-A", date(2026, 11, 2), "500"),
            _loan(current, agence_b, agent_b, "NOV-B", date(2026, 11, 17), "600"),
            _loan(current, agence_b, agent_b, "NOV-FUTURE", date(2026, 11, 18), "700"),
            _loan(current, agence_a, agent_a, "NOV-OLD", date(2026, 10, 31), "333"),
            _loan(stale_current_reimport, agence_a, agent_a, "STALE-NOV", date(2026, 11, 10), "9999"),
        ])
        db.commit()

        agency = metrics.disbursement_chart(view="agency", db=db, user=user)
        assert agency.mode == "GLOBAL_BY_AGENCY"
        assert [(point.label, point.disbursement_count, point.disbursement_volume) for point in agency.points] == [
            ("AGENCE A", 1, Decimal("500")),
        ]

        global_chart = metrics.disbursement_chart(view="global", db=db, user=user)
        assert global_chart.mode == "GLOBAL_QUALITY_TREND"
        assert [(point.label, point.disbursement_count, point.disbursement_volume) for point in global_chart.points] == [
            ("2026-09", 2, Decimal("500")),
            ("2026-10", 1, Decimal("300")),
            ("2026-11", 1, Decimal("500")),
        ]
        assert global_chart.points[-1].snapshot_date == date(2026, 11, 14)
        assert global_chart.points[-1].period_start == date(2026, 11, 1)
        assert global_chart.points[-1].period_end == date(2026, 11, 14)
        assert global_chart.points[-1].is_partial_period is True


def test_outstanding_chart_uses_all_snapshot_contracts_without_disbursement_date_filter(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(metrics, "_current_business_date", lambda: date(2026, 11, 17))

    with factory() as db:
        agence_a = Agency(name="AGENCE A")
        agence_b = Agency(name="AGENCE B")
        db.add_all([agence_a, agence_b])
        db.flush()
        agent_a = Agent(name="GP.A", agency_id=agence_a.id)
        agent_b = Agent(name="GP.B", agency_id=agence_b.id)
        user = User(
            email="super-admin-stock@example.test",
            full_name="Super Admin",
            hashed_password="x",
            role=UserRole.SUPER_ADMIN,
            is_active=True,
        )
        db.add_all([agent_a, agent_b, user])
        db.flush()

        september = _batch(ImportBatchType.HISTORICAL_MONTH, date(2026, 9, 30), period="2026-09")
        october_early = _batch(ImportBatchType.SNAPSHOT, date(2026, 10, 15))
        october_latest = _batch(ImportBatchType.SNAPSHOT, date(2026, 10, 29))
        current = _batch(ImportBatchType.CURRENT_STATE, date(2026, 11, 14))
        db.add_all([september, october_early, october_latest, current])
        db.flush()
        db.add_all([
            # A 1999 disbursement is deliberately retained: GLP is stock, not flow.
            _loan(september, agence_a, agent_a, "SEP-OLD", date(1999, 12, 31), "0", "100", "20"),
            # Duplicate contract key; the latest row in this snapshot is retained once.
            _loan(september, agence_a, agent_a, "0007.0", date(2020, 1, 1), "0", "50", "10"),
            _loan(september, agence_a, agent_a, "0007", date(2020, 1, 1), "0", "130", "30"),
            _loan(october_early, agence_a, agent_a, "OCT-EARLY", date(2001, 1, 1), "0", "999", "1"),
            _loan(october_latest, agence_b, agent_b, "OCT-LATEST", date(2001, 1, 1), "0", "200", "40"),
            _loan(current, agence_a, agent_a, "CURRENT-OLD", date(1999, 1, 1), "0", "300", "50"),
            _loan(current, agence_b, agent_b, "CURRENT-NEW", date(2026, 11, 18), "0", "400", "60"),
        ])
        db.commit()

        agency = metrics.outstanding_chart(view="agency", db=db, user=user)
        assert [(point.label, point.disbursement_count, point.outstanding) for point in agency.points] == [
            ("AGENCE B", 1, Decimal("460")),
            ("AGENCE A", 1, Decimal("350")),
        ]

        global_chart = metrics.outstanding_chart(view="global", db=db, user=user)
        assert [(point.label, point.disbursement_count, point.outstanding) for point in global_chart.points] == [
            ("2026-09", 2, Decimal("280")),
            ("2026-10", 1, Decimal("240")),
            ("2026-11", 2, Decimal("810")),
        ]


def test_chart_date_limit_selects_the_snapshot_at_or_before_the_requested_date():
    """The chart source must follow the dashboard date filter, not the default MCR."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    with factory() as db:
        agency = Agency(name="AGENCE A")
        db.add(agency)
        db.flush()
        agent = Agent(name="GP.A", agency_id=agency.id)
        user = User(
            email="super-admin-date-filter@example.test",
            full_name="Super Admin",
            hashed_password="x",
            role=UserRole.SUPER_ADMIN,
            is_active=True,
        )
        db.add_all([agent, user])
        db.flush()

        snapshot_17 = _batch(ImportBatchType.CURRENT_STATE, date(2026, 11, 17))
        snapshot_19 = _batch(ImportBatchType.CURRENT_STATE, date(2026, 11, 19))
        db.add_all([snapshot_17, snapshot_19])
        db.flush()
        db.add_all([
            _loan(snapshot_17, agency, agent, "A.0", date(2026, 11, 2), "100", "10", "2"),
            _loan(snapshot_17, agency, agent, "A", date(2026, 11, 2), "200", "20", "3"),
            _loan(snapshot_17, agency, agent, "FUTURE", date(2026, 11, 18), "300", "30", "4"),
            _loan(snapshot_19, agency, agent, "A", date(2026, 11, 2), "900", "90", "9"),
            _loan(snapshot_19, agency, agent, "B", date(2026, 11, 19), "1000", "40", "5"),
        ])
        db.commit()

        flow_17 = metrics.disbursement_chart(
            view="global", date_from=date(2026, 11, 1), date_to=date(2026, 11, 17), db=db, user=user
        ).points[-1]
        stock_17 = metrics.outstanding_chart(
            view="global", date_from=date(2026, 11, 1), date_to=date(2026, 11, 17), db=db, user=user
        ).points[-1]
        assert (flow_17.snapshot_date, flow_17.period_start, flow_17.period_end) == (
            date(2026, 11, 17), date(2026, 11, 1), date(2026, 11, 17)
        )
        assert (flow_17.disbursement_count, flow_17.disbursement_volume) == (1, Decimal("200"))
        assert (stock_17.snapshot_date, stock_17.disbursement_count, stock_17.outstanding) == (
            date(2026, 11, 17), 2, Decimal("57")
        )

        flow_19 = metrics.disbursement_chart(
            view="global", date_from=date(2026, 11, 1), date_to=date(2026, 11, 19), db=db, user=user
        ).points[-1]
        stock_19 = metrics.outstanding_chart(
            view="global", date_from=date(2026, 11, 1), date_to=date(2026, 11, 19), db=db, user=user
        ).points[-1]
        assert (flow_19.snapshot_date, flow_19.period_start, flow_19.period_end) == (
            date(2026, 11, 19), date(2026, 11, 1), date(2026, 11, 19)
        )
        assert (flow_19.disbursement_count, flow_19.disbursement_volume) == (2, Decimal("1900"))
        assert (stock_19.snapshot_date, stock_19.disbursement_count, stock_19.outstanding) == (
            date(2026, 11, 19), 2, Decimal("144")
        )
