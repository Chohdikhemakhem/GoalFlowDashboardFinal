from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.entities import ImportBatch, LoanRaw
from app.models.planning_entities import (
    PlanningAction, PlanningAlertSettings, PlanningItem, PlanningWeek,
    PlanningVisitExpectation, PlanningWeekItem,
)
from app.services.planning.config import ensure_default_config, resolve_config

TUNIS = ZoneInfo("Africa/Tunis")
DEFAULT_WEEK_CONFIG = {
    "baseline_offset_days": 2,
    "baseline_missing_policy": "WAIT",
    "working_weekdays": [0, 1, 2, 3, 4],
    "holidays": [],
    "creation_time": "07:00",
    "daily_capacity": 15,
}


def week_config(db: Session) -> dict:
    row = db.get(PlanningAlertSettings, 1)
    return {**DEFAULT_WEEK_CONFIG, **(row.config if row and row.config else {})}


def is_working_day(db: Session, day: date) -> bool:
    config = week_config(db)
    return day.weekday() in config["working_weekdays"] and day.isoformat() not in config["holidays"]


def week_start_for(day: date) -> date:
    return day - timedelta(days=day.weekday())


def week_end_for(db: Session, start: date) -> date:
    end = start + timedelta(days=6)
    while end >= start and not is_working_day(db, end):
        end -= timedelta(days=1)
    return end


def attach_post_disbursement_expectations(db: Session, week: PlanningWeek) -> bool:
    """Project the persisted post-disbursement due date onto the weekly credit row.

    A week already has one row per credit. Reusing that row keeps the weekly
    planner, the action form and the expected-visits view on one business key.
    """
    expectation_query = select(PlanningVisitExpectation).where(
        PlanningVisitExpectation.visit_type == "POST_DISBURSEMENT",
        PlanningVisitExpectation.due_date >= week.week_start,
        PlanningVisitExpectation.due_date <= week.week_end,
        PlanningVisitExpectation.status != "CANCELLED",
    )
    expectations = db.scalars(expectation_query).all()
    by_contract = {row.contract_no: row for row in expectations}
    # Most weekly rows have no post-disbursement expectation.  Restrict the
    # projection to relevant contracts and stale links instead of materialising
    # every row in the week (the output and mutation rules remain unchanged).
    expectation_contracts = expectation_query.with_only_columns(
        PlanningVisitExpectation.contract_no
    ).subquery()
    items = db.scalars(
        select(PlanningWeekItem).where(
            PlanningWeekItem.week_id == week.id,
            or_(
                PlanningWeekItem.visit_expectation_id.is_not(None),
                PlanningWeekItem.contract_no.in_(select(expectation_contracts.c.contract_no)),
            ),
        )
    ).all()
    changed = False
    for item in items:
        expectation = by_contract.get(item.contract_no)
        if expectation is None:
            if item.visit_expectation_id is not None:
                item.visit_expectation_id = None
                item.expected_visit_type = None
                item.expected_visit_due_date = None
                item.expected_visit_deadline_date = None
                item.expected_visit_disbursement_date = None
                item.expected_visit_status = None
                changed = True
            continue
        if (
            item.visit_expectation_id != expectation.id
            or item.expected_visit_type != expectation.visit_type
            or item.expected_visit_due_date != expectation.due_date
            or item.expected_visit_deadline_date != week.week_end
            or item.expected_visit_disbursement_date != expectation.source_disbursement_date
            or item.expected_visit_status != expectation.status
            or item.priority_planned != "P1"
            or item.recommended_action != "Visite post décaissement"
        ):
            item.visit_expectation_id = expectation.id
            item.expected_visit_type = expectation.visit_type
            item.expected_visit_due_date = expectation.due_date
            item.expected_visit_deadline_date = week.week_end
            item.expected_visit_disbursement_date = expectation.source_disbursement_date
            item.expected_visit_status = expectation.status
            item.priority_planned = "P1"
            item.recommended_action = "Visite post décaissement"
            item.signals = list(item.signals or [])
            if "VISITE_POST_DECAISSEMENT" not in item.signals:
                item.signals.append("VISITE_POST_DECAISSEMENT")
            changed = True
        if expectation.planning_week_item_id != item.id:
            expectation.planning_week_item_id = item.id
            changed = True
        if item.scheduled_date != expectation.scheduled_date:
            item.scheduled_date = expectation.scheduled_date
            changed = True
    return changed


def _source_snapshot(db: Session, requested: date, config: dict, explicit: date | None) -> tuple[date | None, bool]:
    if explicit is not None:
        return explicit, explicit == requested
    exact = db.scalar(select(LoanRaw.snapshot_date).where(LoanRaw.snapshot_date == requested).limit(1))
    if exact:
        return requested, True
    if config.get("baseline_missing_policy", "WAIT") == "USE_LATEST_BEFORE":
        fallback = db.scalar(select(LoanRaw.snapshot_date).where(LoanRaw.snapshot_date <= requested).order_by(LoanRaw.snapshot_date.desc()).limit(1))
        return fallback, bool(fallback and fallback == requested)
    return None, False


def week_item_from_planning_item(
    week: PlanningWeek,
    item: PlanningItem,
    *,
    selected_by_user_id: int | None = None,
) -> PlanningWeekItem:
    """Build the weekly projection of a monthly planning item.

    The business action remains the PlanningItem/PlanningAction pair.  This
    row only records that the GP selected the source item for execution in a
    given week.
    """
    stamp = datetime.now(TUNIS).replace(tzinfo=None)
    return PlanningWeekItem(
        week_id=week.id,
        planning_item_id=item.id,
        contract_no=item.contract_no,
        client_id=item.client_id,
        client_name=item.client_name,
        agency_name=item.agency_name,
        agent_name=item.agent_name,
        region=item.region,
        start_dpd=item.dpd,
        start_glp=item.glp,
        start_total_due=item.total_due,
        start_par_level=item.par_level,
        current_dpd=item.dpd,
        current_glp=item.glp,
        current_total_due=item.total_due,
        current_par_level=item.par_level,
        current_snapshot_date=item.snapshot_date,
        last_refreshed_at=stamp,
        signals=item.signals or [],
        priority_planned=item.priority,
        final_score_planned=item.final_score,
        score_breakdown=item.score_breakdown or {},
        risk_reasons=item.risk_reasons or [],
        recommended_action=item.recommended_action,
        priority_current=item.priority,
        status="TODO",
        absent_from_latest_mcr=False,
        selected_for_week_at=stamp if selected_by_user_id is not None else None,
        selected_by_user_id=selected_by_user_id,
    )


def ensure_week(
    db: Session,
    snapshot_date: date | None = None,
    *,
    trigger: str = "IMPORT",
    user_id: int | None = None,
    week_start: date | None = None,
) -> PlanningWeek | None:
    """Create a week only after Monday and only from its configured baseline."""
    today = datetime.now(TUNIS).date()
    start = week_start or week_start_for(today)
    if today < start:
        return None
    config = week_config(db)
    if trigger != "MANUAL" and today > week_end_for(db, start):
        return None
    requested = start - timedelta(days=int(config.get("baseline_offset_days", 2)))
    week = db.scalar(select(PlanningWeek).where(PlanningWeek.week_start == start))
    if week is not None:
        if snapshot_date:
            refresh_week(db, week, snapshot_date)
        attach_post_disbursement_expectations(db, week)
        return week

    # Manual generation may choose an explicit baseline. Import and scheduler
    # triggers always use the requested date (or the configured older fallback).
    explicit = snapshot_date if trigger == "MANUAL" else None
    baseline, is_exact = _source_snapshot(db, requested, config, explicit)
    if baseline is None:
        return None

    has_raw = db.scalar(select(LoanRaw.contract_no).where(LoanRaw.snapshot_date == baseline).limit(1))
    if not has_raw:
        return None
    source = db.scalars(select(PlanningItem).where(PlanningItem.snapshot_date == baseline, PlanningItem.is_planning_eligible.is_(True)).order_by(PlanningItem.contract_no)).all()
    if not source:
        # This can occur when generation failed earlier while the MCR import
        # itself committed. Retry only from the already imported loans_raw.
        from app.services.planning.generator import generate_planning
        generate_planning(db, baseline, trigger="WEEKLY_BASELINE")
        source = db.scalars(select(PlanningItem).where(PlanningItem.snapshot_date == baseline, PlanningItem.is_planning_eligible.is_(True)).order_by(PlanningItem.contract_no)).all()
    if not source:
        return None

    batch = db.scalar(select(ImportBatch).where(ImportBatch.snapshot_date == baseline).order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc()).limit(1))
    week = PlanningWeek(
        week_start=start, week_end=week_end_for(db, start), status="OPEN",
        baseline_snapshot_date=baseline, baseline_requested_date=requested,
        baseline_is_exact=is_exact, baseline_import_batch_id=batch.id if batch else None,
        rules_version_id=source[0].rules_version_id, created_trigger=trigger,
        created_by_user_id=user_id,
    )
    db.add(week)
    db.flush()
    for item in source:
        db.add(week_item_from_planning_item(week, item))
    db.flush()
    attach_post_disbursement_expectations(db, week)
    week_items = {item.contract_no: item for item in db.scalars(select(PlanningWeekItem).where(PlanningWeekItem.week_id == week.id)).all()}
    actions = db.scalars(select(PlanningAction).where(
        PlanningAction.action_date >= start, PlanningAction.action_date <= week.week_end,
        PlanningAction.week_id.is_(None),
    )).all()
    stamp = datetime.now(TUNIS).replace(tzinfo=None)
    for action in actions:
        week_item = week_items.get(action.contract_no)
        if week_item and week_item.agent_name == action.agent_name:
            action.week_id = week.id
            action.week_item_id = week_item.id
            if week_item.selected_for_week_at is None:
                week_item.selected_for_week_at = stamp
                week_item.selected_by_user_id = action.created_by_user_id
            counted=week_config(db).get("counted_action_types")
            if action.action_type in counted if counted is not None else action.action_type!="NON_CONTACTE":
                week_item.status="DONE"
    return week


def refresh_week(db: Session, week: PlanningWeek, snapshot_date: date) -> None:
    baseline = week.baseline_snapshot_date
    if week.status != "OPEN" or baseline is None or snapshot_date <= baseline or snapshot_date > week.week_end:
        return
    current = db.scalars(select(PlanningItem).where(PlanningItem.snapshot_date == snapshot_date)).all()
    by_contract = {row.contract_no: row for row in current}
    week_items = db.scalars(select(PlanningWeekItem).where(PlanningWeekItem.week_id == week.id)).all()
    stamp = datetime.now(TUNIS).replace(tzinfo=None)
    rules = resolve_config(ensure_default_config(db).config).get("business_rules", {})
    exit_dpd = int(rules.get("planning_exit_dpd", 120))
    for item in week_items:
        if item.current_snapshot_date and snapshot_date <= item.current_snapshot_date:
            continue
        row = by_contract.get(item.contract_no)
        if row is None:
            item.absent_from_latest_mcr = True
            item.signals = list(item.signals or [])
            if "ABSENT_DERNIER_MCR" not in item.signals:
                item.signals.append("ABSENT_DERNIER_MCR")
            item.last_refreshed_at = stamp
            continue
        item.absent_from_latest_mcr = False
        item.current_dpd = row.dpd
        item.current_glp = row.glp
        item.current_total_due = row.total_due
        item.current_par_level = row.par_level
        item.signals = list(row.signals or [])
        item.priority_current = row.priority
        item.current_snapshot_date = snapshot_date
        item.last_refreshed_at = stamp
        item.dpd_change_since_monday = row.dpd - item.start_dpd if row.dpd is not None and item.start_dpd is not None else None
        item.glp_change_since_monday = row.glp - item.start_glp if row.glp is not None and item.start_glp is not None else None
        item.par_level_changed_since_baseline = row.par_level != item.start_par_level
        if not row.is_planning_eligible or (row.dpd is not None and row.dpd >= exit_dpd):
            item.status = "EXCLUDED"
            item.scheduled_date = None
            item.scheduled_by_user_id = None
            item.scheduled_at = None
            continue
        regularized = (
            (item.start_dpd is not None and item.start_dpd > 30 and row.dpd is not None and row.dpd <= 30)
            or (item.start_par_level not in (None, "PAR0") and row.par_level in (None, "PAR0"))
            or (row.glp is not None and row.glp <= 0 and row.total_due is not None and row.total_due <= 0)
        )
        if regularized and item.status not in {"DONE", "REGULARIZED"}:
            item.status = "REGULARIZED"
            item.regularized_at = stamp
