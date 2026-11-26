from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import LoanRaw
from app.models.planning_entities import PlanningAlertSettings
from app.models.planning_entities import PlanningItem, PlanningWeekItem
from app.services.planning.weekly import TUNIS, ensure_week, week_start_for


def _item(snapshot, contract, *, dpd, glp, priority):
    return PlanningItem(snapshot_date=snapshot, contract_no=contract, client_id=None, client_name=None,
        agency_name="Agence test", agent_name="DAO test", region="NORD", dpd=dpd, glp=Decimal(glp),
        total_due=Decimal("10"), total_scheduled=None, par_level="PAR30", signals=[], risk_score=Decimal("1"),
        final_score=Decimal("25"), score_breakdown={}, priority=priority, risk_reasons=[],
        recommended_action="Appeler", status="TODO", source_data={})


def test_week_baseline_is_frozen_while_current_values_refresh():
    engine=create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    today=datetime.now(TUNIS).date()
    monday=week_start_for(today)
    snap=monday-timedelta(days=2)
    with Session(engine) as db:
        db.add(_item(snap,"C-1",dpd=35,glp="100.00",priority="P2"));db.commit()
        db.add(LoanRaw(contract_no="C-1",client_id="C-1",agency_name="Agence test",agent_name="DAO test",principal_outstanding=Decimal("100"),principal_due=Decimal("0"),days_overdue=35,total_due=Decimal("10"),disbursement_amount=Decimal("100"),disbursement_date=snap,snapshot_date=snap))
        db.commit()
        week=ensure_week(db,snap,trigger="IMPORT")
        db.commit()
        assert week.week_start==monday
        frozen=db.scalar(select(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id))
        assert frozen.priority_planned=="P2" and frozen.start_glp==Decimal("100.00")
        db.add(_item(snap+timedelta(days=1),"C-1",dpd=40,glp="80.00",priority="P1"));db.flush()
        from app.services.planning.weekly import refresh_week
        refresh_week(db,week,snap+timedelta(days=1));db.commit()
        assert frozen.priority_planned=="P2" and frozen.final_score_planned==Decimal("25.00")
        assert frozen.current_dpd==40 and frozen.current_glp==Decimal("80.00")
        assert frozen.dpd_change_since_monday==5 and frozen.glp_change_since_monday==Decimal("-20.00")
        refresh_week(db,week,snap);db.commit()
        assert frozen.current_dpd==40 and frozen.current_glp==Decimal("80.00")
        duplicate=ensure_week(db,snap,trigger="IMPORT")
        assert duplicate.id==week.id


def test_week_waits_until_monday_and_uses_exact_saturday_only(monkeypatch):
    import app.services.planning.weekly as weekly
    class FixedDateTime(datetime):
        current=date(2026,10,4)
        @classmethod
        def now(cls,tz=None):
            value=cls.combine(cls.current,datetime.min.time()).replace(hour=8)
            return value.replace(tzinfo=tz) if tz else value
    monkeypatch.setattr(weekly,"datetime",FixedDateTime)
    engine=create_engine("sqlite:///:memory:");Base.metadata.create_all(engine)
    with Session(engine) as db:
        sunday=date(2026,10,4)
        db.add(_item(sunday,"SUNDAY",dpd=35,glp="100.00",priority="P2"))
        db.add(LoanRaw(contract_no="SUNDAY",client_id="SUNDAY",agency_name="Agence test",agent_name="DAO test",principal_outstanding=Decimal("100"),principal_due=Decimal("0"),days_overdue=35,total_due=Decimal("10"),disbursement_amount=Decimal("100"),disbursement_date=sunday,snapshot_date=sunday))
        db.commit()
        assert ensure_week(db,sunday,trigger="IMPORT") is None
        FixedDateTime.current=date(2026,10,5)
        assert ensure_week(db,trigger="SCHEDULER") is None
        saturday=date(2026,10,3)
        db.add(_item(saturday,"SATURDAY",dpd=40,glp="120.00",priority="P1"))
        db.add(LoanRaw(contract_no="SATURDAY",client_id="SATURDAY",agency_name="Agence test",agent_name="DAO test",principal_outstanding=Decimal("120"),principal_due=Decimal("0"),days_overdue=40,total_due=Decimal("10"),disbursement_amount=Decimal("120"),disbursement_date=saturday,snapshot_date=saturday))
        db.commit()
        week=ensure_week(db,trigger="SCHEDULER")
        assert week.baseline_requested_date==saturday
        assert week.baseline_snapshot_date==saturday and week.baseline_is_exact is True
        assert week.week_end==date(2026,10,9)
        assert {row.contract_no for row in db.scalars(select(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id)).all()}=={"SATURDAY"}


def test_use_latest_before_is_explicit_and_never_uses_later_snapshot(monkeypatch):
    import app.services.planning.weekly as weekly
    class FixedDateTime(datetime):
        @classmethod
        def now(cls,tz=None):
            value=cls(2026,10,5,8)
            return value.replace(tzinfo=tz) if tz else value
    monkeypatch.setattr(weekly,"datetime",FixedDateTime)
    engine=create_engine("sqlite:///:memory:");Base.metadata.create_all(engine)
    with Session(engine) as db:
        friday=date(2026,10,2);sunday=date(2026,10,4)
        settings=PlanningAlertSettings(id=1,config={"baseline_missing_policy":"USE_LATEST_BEFORE"})
        db.add(settings)
        for snapshot,contract in ((friday,"FRIDAY"),(sunday,"SUNDAY")):
            db.add(_item(snapshot,contract,dpd=35,glp="100.00",priority="P2"))
            db.add(LoanRaw(contract_no=contract,client_id=contract,agency_name="Agence test",agent_name="DAO test",principal_outstanding=Decimal("100"),principal_due=Decimal("0"),days_overdue=35,total_due=Decimal("10"),disbursement_amount=Decimal("100"),disbursement_date=snapshot,snapshot_date=snapshot))
        db.commit()
        week=ensure_week(db,trigger="SCHEDULER")
        assert week.baseline_requested_date==date(2026,10,3)
        assert week.baseline_snapshot_date==friday and week.baseline_is_exact is False
        assert {row.contract_no for row in db.scalars(select(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id)).all()}=={"FRIDAY"}
