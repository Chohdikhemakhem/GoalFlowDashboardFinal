from __future__ import annotations

from calendar import monthrange
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import LoanRaw
from app.models.planning_entities import PlanningAction, PlanningItem, PlanningVisitExpectation


POST_DISBURSEMENT = "POST_DISBURSEMENT"
CONTROL = "CONTROL"
POST_DISBURSEMENT_REASON = "Visite post décaissement"
ACTIVE_EXPECTATION_STATUSES = {"TO_PLAN", "OVERDUE", "PLANNED"}
INACTIVE_CREDIT_MARKERS = ("CLOSED", "CANCEL", "CLOTUR", "FERM")


def add_calendar_month(value: date, months: int = 1) -> date:
    """Add calendar months, clamping the day to the target month's end."""
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


def calendar_month_bounds(value: date) -> tuple[date, date]:
    """Return the inclusive first and last day of the calendar month."""
    return date(value.year, value.month, 1), date(value.year, value.month, monthrange(value.year, value.month)[1])


def is_reliable_disbursement_date(value: date | None, *, today: date | None = None) -> bool:
    today = today or date.today()
    return value is not None and date(2000, 1, 1) <= value <= today


def control_due_dates(reference_date: date, count: int) -> list[date]:
    if count < 1:
        return []
    return [add_calendar_month(reference_date, 2 * index) for index in range(count)]


def _credit_is_active(raw: LoanRaw) -> bool:
    status = str(raw.status or "").strip().upper()
    return not any(marker in status for marker in INACTIVE_CREDIT_MARKERS)


def _refresh_status(expectation: PlanningVisitExpectation, *, today: date | None = None) -> None:
    if expectation.planning_action_id or expectation.status in {"REALIZED", "CANCELLED", "PLANNED"}:
        return
    today = today or date.today()
    expectation.status = "OVERDUE" if expectation.due_date < today else "TO_PLAN"


def ensure_post_disbursement_expectation(
    db: Session,
    raw: LoanRaw,
    item: PlanningItem,
    *,
    today: date | None = None,
) -> PlanningVisitExpectation | None:
    """Upsert the one post-disbursement expectation for a credit/date key."""
    if not is_reliable_disbursement_date(raw.disbursement_date, today=today) or not _credit_is_active(raw):
        return None
    due_date = add_calendar_month(raw.disbursement_date)
    expectation = db.scalar(
        select(PlanningVisitExpectation).where(
            PlanningVisitExpectation.contract_no == raw.contract_no,
            PlanningVisitExpectation.visit_type == POST_DISBURSEMENT,
            PlanningVisitExpectation.due_date == due_date,
        )
    )
    if expectation is None:
        expectation = PlanningVisitExpectation(
            planning_item_id=item.id,
            contract_no=raw.contract_no,
            client_id=raw.client_id,
            client_name=" ".join(part for part in (raw.client_first_name, raw.client_name) if part) or None,
            agency_name=raw.agency_name,
            agent_name=raw.agent_name,
            region=item.region,
            visit_type=POST_DISBURSEMENT,
            source_disbursement_date=raw.disbursement_date,
            due_date=due_date,
            status="TO_PLAN",
        )
        db.add(expectation)
    else:
        expectation.planning_item_id = item.id
        expectation.client_id = raw.client_id
        expectation.client_name = " ".join(part for part in (raw.client_first_name, raw.client_name) if part) or None
        expectation.agency_name = raw.agency_name
        expectation.agent_name = raw.agent_name
        expectation.region = item.region
        expectation.source_disbursement_date = raw.disbursement_date
        _refresh_status(expectation, today=today)
    return expectation


def ensure_control_expectations(
    db: Session,
    *,
    contract_no: str,
    client_id: str | None,
    client_name: str | None,
    agency_name: str,
    agent_name: str,
    region: str | None,
    reference_date: date,
    count: int = 1,
    planning_item_id: int | None = None,
) -> list[PlanningVisitExpectation]:
    """Persist control dates once the business reference date is supplied.

    No caller uses this automatically until the first-date business rule is
    confirmed. The unique key makes repeated synchronisations safe.
    """
    result = []
    for due_date in control_due_dates(reference_date, count):
        expectation = db.scalar(
            select(PlanningVisitExpectation).where(
                PlanningVisitExpectation.contract_no == contract_no,
                PlanningVisitExpectation.visit_type == CONTROL,
                PlanningVisitExpectation.due_date == due_date,
            )
        )
        if expectation is None:
            expectation = PlanningVisitExpectation(
                planning_item_id=planning_item_id,
                contract_no=contract_no,
                client_id=client_id,
                client_name=client_name,
                agency_name=agency_name,
                agent_name=agent_name,
                region=region,
                visit_type=CONTROL,
                reference_date=reference_date,
                due_date=due_date,
                status="TO_PLAN",
            )
            db.add(expectation)
        else:
            expectation.planning_item_id = planning_item_id or expectation.planning_item_id
            expectation.client_id = client_id
            expectation.client_name = client_name
            expectation.agency_name = agency_name
            expectation.agent_name = agent_name
            expectation.region = region
            expectation.reference_date = reference_date
            _refresh_status(expectation)
        result.append(expectation)
    return result


def sync_post_disbursement_action(db: Session, action: PlanningAction) -> None:
    """Link/unlink a realised post-disbursement action without creating rows."""
    expectations = db.scalars(
        select(PlanningVisitExpectation)
        .where(
            PlanningVisitExpectation.contract_no == action.contract_no,
            PlanningVisitExpectation.visit_type == POST_DISBURSEMENT,
        )
        .order_by(PlanningVisitExpectation.due_date, PlanningVisitExpectation.id)
    ).all()
    if not expectations:
        return
    matching = action.status != "CANCELLED" and action.visit_reason == POST_DISBURSEMENT_REASON
    if matching:
        target = next((row for row in expectations if row.planning_action_id in {None, action.id}), None)
        if target is not None:
            target.planning_action_id = action.id
            target.status = "REALIZED"
            return
    for expectation in expectations:
        if expectation.planning_action_id == action.id:
            expectation.planning_action_id = None
            _refresh_status(expectation)
