from calendar import monthrange
from datetime import date
from decimal import Decimal
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import String, case, cast, false, func, or_, select, true
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, pagination, require_module_visible, require_roles
from app.core.config import get_settings
from app.db.session import get_db
from app.models.entities import Agency, Agent, BonusRule, ImportBatch, LoanRaw, RestructuredScheduleRow, Target, User
from app.models.enums import ImportBatchType, TargetType, UserRole
from app.schemas.common import Page
from app.schemas.domain import (
    ActiveSnapshotRead,
    ClosedMonthOptionRead,
    CurrentCreditRead,
    DailyMetricRead,
    MetricsChartRead,
    MetricsSummary,
    PortfolioCoverageRead,
    PortfolioDashboardRead,
    SnapshotOptionRead,
    ParReductionRead,
)
from app.services.agent_identity import normalized_agent_name_expression
from app.services.bonus import evaluate_bonus_expression
from app.services.data_scope import custom_agency_scope_condition, get_user_data_scope, region_scope_condition
from app.services.committee_access import (
    closed_month_key,
    is_committee_member,
    list_closed_month_batches,
    normalize_committee_historical_request,
)
from app.services.objective_metrics import (
    compute_objective_par_stock_for_batch,
    compute_objective_period_realizations,
    resolve_previous_month_end_batch,
)
from app.services.portfolio_identity import matching_agent_ids_query, user_portfolio_identity_key
from app.services.selection import normalize_agency_ids, normalize_sector_ids, sector_filter_condition
from app.services.par_reduction import (
    compute_par_reduction,
    compute_par_reduction_evolution,
    resolve_reduction_scope,
)

router = APIRouter(
    prefix="/metrics",
    tags=["metrics"],
    dependencies=[
        Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER, UserRole.AGENCY_MANAGER, UserRole.PORTFOLIO_MANAGER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD])),
        Depends(require_module_visible("dashboard")),
    ],
)
logger = logging.getLogger(__name__)

RISK_CATEGORY_KEYS = {
    "cohort_1_30",
    "cohort_1_15",
    "cohort_16_30",
    "cohort_31_60",
    "cohort_61_90",
    "cohort_91_120",
    "par_0",
    "par_30",
    "par_120",
}


def _agent_join_condition():
    return (
        (normalized_agent_name_expression(Agent.name) == normalized_agent_name_expression(LoanRaw.agent_name))
        & (Agent.agency_id == Agency.id)
    )


def _latest_snapshot_date_legacy(db: Session) -> date | None:
    return db.scalar(select(func.max(LoanRaw.snapshot_date)))


def _latest_current_batch(
    db: Session,
    *,
    not_after: date | None = None,
) -> ImportBatch | None:
    """Return the newest CURRENT_STATE by its business as-of date.

    ``imported_at`` is operational metadata: an older MCR can legitimately be
    re-imported after a newer one. It may therefore break ties only after
    ``snapshot_date`` has selected the business-current portfolio state.
    """
    statement = select(ImportBatch).where(
        ImportBatch.batch_type == ImportBatchType.CURRENT_STATE,
    )
    if not_after is not None:
        statement = statement.where(ImportBatch.snapshot_date <= not_after)
    return db.scalar(
        statement.order_by(
            ImportBatch.snapshot_date.desc(),
            ImportBatch.imported_at.desc(),
            ImportBatch.id.desc(),
        ).limit(1)
    )


def _active_snapshot_scope(db: Session) -> tuple[date | None, object | None]:
    current_batch = _latest_current_batch(db)
    if current_batch:
        return current_batch.snapshot_date, LoanRaw.import_batch_id == current_batch.id

    has_batch_metadata = (db.scalar(select(func.count(ImportBatch.id))) or 0) > 0
    if has_batch_metadata:
        return None, None

    snapshot_date = _latest_snapshot_date_legacy(db)
    if snapshot_date is None:
        return None, None
    return snapshot_date, LoanRaw.snapshot_date == snapshot_date


def _parse_risk_categories(raw_value: str | None) -> list[str]:
    if not raw_value:
        return []
    normalized: list[str] = []
    for token in raw_value.split(","):
        key = token.strip().lower().replace("-", "_")
        if not key:
            continue
        if key not in RISK_CATEGORY_KEYS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "invalid_risk_category",
                    "message": f"Unknown risk category: {token.strip()}",
                },
            )
        if key not in normalized:
            normalized.append(key)
    return normalized


def _risk_category_filter(categories: list[str]):
    conditions = []
    for category in categories:
        if category == "cohort_1_30":
            conditions.append((LoanRaw.days_overdue > 0) & (LoanRaw.days_overdue <= 30))
        elif category == "cohort_1_15":
            conditions.append((LoanRaw.days_overdue > 0) & (LoanRaw.days_overdue <= 15))
        elif category == "cohort_16_30":
            conditions.append((LoanRaw.days_overdue >= 16) & (LoanRaw.days_overdue <= 30))
        elif category == "cohort_31_60":
            conditions.append((LoanRaw.days_overdue > 30) & (LoanRaw.days_overdue <= 60))
        elif category == "cohort_61_90":
            conditions.append((LoanRaw.days_overdue > 60) & (LoanRaw.days_overdue <= 90))
        elif category == "cohort_91_120":
            conditions.append((LoanRaw.days_overdue > 90) & (LoanRaw.days_overdue <= 120))
        elif category == "par_0":
            conditions.append(LoanRaw.days_overdue > 0)
        elif category == "par_30":
            conditions.append(LoanRaw.days_overdue > 30)
        elif category == "par_120":
            conditions.append(LoanRaw.days_overdue > 120)
    return or_(*conditions) if conditions else None


def _period_label_from_dates(date_from: date | None, date_to: date | None) -> str | None:
    _validate_same_month_period(date_from, date_to)
    reference_date = date_from or date_to
    if not reference_date:
        return None
    return f"{reference_date.year:04d}-{reference_date.month:02d}"


def _effective_date_bounds(
    date_from: date | None, date_to: date | None
) -> tuple[date | None, date | None]:
    return date_from, date_to


def _month_batch_not_found(period_label: str) -> HTTPException:
    year, month = _period_year_month(period_label)
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={
            "code": "historical_month_not_found",
            "message": f"Aucune donnee historique MCR disponible pour {month:02d}/{year}.",
        },
    )


def _batch_matches_period(batch: ImportBatch, period_label: str) -> bool:
    if batch.batch_type == ImportBatchType.HISTORICAL_MONTH and batch.period:
        return batch.period == period_label
    if batch.snapshot_date is None:
        return False
    return f"{batch.snapshot_date.year:04d}-{batch.snapshot_date.month:02d}" == period_label


def _try_monthly_mcr_batch(db: Session, period_label: str) -> ImportBatch | None:
    """Tente de trouver l'import MCR mensuel (HISTORICAL_MONTH) pour `period_label`.

    Si aucun HISTORICAL_MONTH n'existe, tente de trouver un snapshot
    (CURRENT_STATE / SNAPSHOT) dont snapshot_date est le dernier jour du mois.

    Retourne None si aucun import n'est trouvé — ne lève pas d'erreur,
    contrairement à `_selected_month_batch`.
    """
    # 1) Priorité au vrai MCR mensuel (HISTORICAL_MONTH)
    batch = db.scalar(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type == ImportBatchType.HISTORICAL_MONTH,
            ImportBatch.period == period_label,
        )
        .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
        .limit(1)
    )
    if batch:
        return batch

    # 2) Sinon, chercher un snapshot dont snapshot_date == dernier jour du mois
    month_start, month_end = _month_bounds_from_period(period_label)
    batch = db.scalar(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type.in_(
                [ImportBatchType.CURRENT_STATE, ImportBatchType.SNAPSHOT]
            ),
            ImportBatch.snapshot_date == month_end,
        )
        .order_by(
            case((ImportBatch.batch_type == ImportBatchType.CURRENT_STATE, 0), else_=1),
            ImportBatch.snapshot_date.desc(),
            ImportBatch.imported_at.desc(),
            ImportBatch.id.desc(),
        )
        .limit(1)
    )
    return batch


def _selected_month_batch(db: Session, period_label: str) -> ImportBatch:
    batch = db.scalar(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type == ImportBatchType.HISTORICAL_MONTH,
            ImportBatch.period == period_label,
        )
        .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
        .limit(1)
    )
    if batch:
        return batch

    month_start, month_end = _month_bounds_from_period(period_label)
    batch = db.scalar(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type.in_(
                [ImportBatchType.CURRENT_STATE, ImportBatchType.SNAPSHOT]
            ),
            ImportBatch.snapshot_date >= month_start,
            ImportBatch.snapshot_date <= month_end,
        )
        .order_by(
            case((ImportBatch.batch_type == ImportBatchType.CURRENT_STATE, 0), else_=1),
            ImportBatch.snapshot_date.desc(),
            ImportBatch.imported_at.desc(),
            ImportBatch.id.desc(),
        )
        .limit(1)
    )
    if batch:
        return batch
    raise _month_batch_not_found(period_label)


def resolve_snapshot_at_or_before(db: Session, end_date: date | None) -> ImportBatch | None:
    if end_date is None:
        return None
    return db.scalar(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type.in_(
                [ImportBatchType.CURRENT_STATE, ImportBatchType.SNAPSHOT]
            ),
            ImportBatch.snapshot_date <= end_date,
        )
        .order_by(
            ImportBatch.snapshot_date.desc(),
            ImportBatch.imported_at.desc(),
            ImportBatch.id.desc(),
        )
        .limit(1)
    )


def _daily_snapshot_batch_for_date(db: Session, target_date: date) -> ImportBatch | None:
    """Retourne le snapshot journalier correspondant a `target_date`.

    Chaque import quotidien enregistre l'etat de la veille comme un
    snapshot (CURRENT_STATE ou SNAPSHOT). L'image historique correcte pour
    une date choisie est donc le snapshot le plus recent dont
    snapshot_date <= target_date (match exact prioritaire, sinon le plus
    proche avant cette date).
    """
    return resolve_snapshot_at_or_before(db, target_date)


def _chart_reference_batch(
    db: Session,
    *,
    user: User,
    agency_id: str | None,
    agent_id: int | None,
    date_to: date | None,
    snapshot_batch_ids: str | None,
) -> ImportBatch | None:
    """Resolve the one MCR state used by the flow and stock charts.

    A date limit is authoritative: it can only resolve a snapshot at or before
    that date. Without a date, an explicitly selected snapshot is used;
    otherwise the normal current-state source remains unchanged.
    """
    if date_to is not None:
        return _daily_snapshot_batch_for_date(db, date_to)

    selected_ids = _parse_snapshot_batch_ids(snapshot_batch_ids)
    if selected_ids:
        batches = _scoped_snapshot_batches(
            db=db,
            user=user,
            agency_id=agency_id,
            agent_id=agent_id,
            snapshot_batch_ids=selected_ids,
        )
        return batches[-1] if batches else None

    return _latest_current_batch(db, not_after=_current_business_date())


def _is_last_day_of_month(d: date) -> bool:
    """Retourne True si `d` est le dernier jour de son mois."""
    if d is None:
        return False
    return d.day == monthrange(d.year, d.month)[1]


def _data_scope_for_period(
    db: Session,
    date_from: date | None,
    date_to: date | None,
    user: User | None = None,
) -> tuple[date | None, object | None, ImportBatch | None]:
    normalized_from = date_from
    normalized_to = date_to
    committee_batch = None
    if user is not None and is_committee_member(user):
        normalized_from, normalized_to, committee_batch = normalize_committee_historical_request(
            db,
            user,
            date_from,
            date_to,
        )

    if committee_batch is not None:
        period_label = _period_label_from_dates(normalized_from, normalized_to)
        _, month_end = _month_bounds_from_period(period_label)
        return committee_batch.snapshot_date or month_end, LoanRaw.import_batch_id == committee_batch.id, committee_batch

    if not normalized_to:
        snapshot_date, scope_filter = _active_snapshot_scope(db)
        return snapshot_date, scope_filter, None

    # Si date_to correspond au DERNIER JOUR du mois, prioriser le MCR mensuel
    # (HISTORICAL_MONTH) de ce mois ci. Cela garantit que le snapshot utilise
    # l'import MCR officiel du mois et non un snapshot journalier intermediaire.
    if _is_last_day_of_month(normalized_to):
        period_label = _period_label_from_dates(normalized_from, normalized_to)
        if period_label:
            monthly_batch = _try_monthly_mcr_batch(db, period_label)
            if monthly_batch is not None:
                logger.info(
                    "snapshot_selection date_to=%s is_month_end=true "
                    "period=%s selected_batch_id=%s snapshot_date=%s "
                    "(MCR mensuel priorise sur snapshot journalier)",
                    normalized_to,
                    period_label,
                    monthly_batch.id,
                    monthly_batch.snapshot_date,
                )
                return (
                    monthly_batch.snapshot_date
                    or normalized_to,
                    LoanRaw.import_batch_id == monthly_batch.id,
                    monthly_batch,
                )

    # 1) Priorite au snapshot journalier le plus proche (<=) de date_to :
    #    c'est l'image historique reelle demandee par l'utilisateur.
    batch = _daily_snapshot_batch_for_date(db, normalized_to)
    if batch is not None:
        logger.info(
            "snapshot_selection date_to=%s is_month_end=%s selected_batch_id=%s snapshot_date=%s",
            normalized_to,
            _is_last_day_of_month(normalized_to),
            batch.id,
            batch.snapshot_date,
        )
        return batch.snapshot_date, LoanRaw.import_batch_id == batch.id, batch

    # 2) Repli sur l'ancien mecanisme mensuel (donnees historiques
    #    importees avant la mise en place des snapshots journaliers, ou
    #    aucun snapshot journalier n'existe encore avant cette date).
    period_label = _period_label_from_dates(normalized_from, normalized_to)
    if not period_label:
        snapshot_date, scope_filter = _active_snapshot_scope(db)
        return snapshot_date, scope_filter, None

    batch = _selected_month_batch(db, period_label)
    _, month_end = _month_bounds_from_period(period_label)
    logger.info(
        "snapshot_selection date_to=%s is_month_end=%s selected_batch_id=%s snapshot_date=%s (fallback mensuel)",
        normalized_to,
        _is_last_day_of_month(normalized_to),
        batch.id,
        batch.snapshot_date,
    )
    return batch.snapshot_date or month_end, LoanRaw.import_batch_id == batch.id, batch


def _scope_filters(
    db: Session,
    user: User,
    agency_id: str | None,
    agent_id: int | None,
    sector_ids: list[int] | None = None,
):
    scope = get_user_data_scope(user)
    filters = []
    regional_condition = region_scope_condition(Agency.name, scope.region)
    if regional_condition is not None:
        filters.append(regional_condition)
    custom_profile_condition = custom_agency_scope_condition(Agency.id, scope)
    if custom_profile_condition is not None:
        filters.append(custom_profile_condition)
    if scope.role == UserRole.AGENCY_MANAGER and scope.agency_id is not None:
        if not db.get(Agency, scope.agency_id):
            return [false()]
        filters.append(Agency.id == scope.agency_id)
    elif scope.role == UserRole.PORTFOLIO_MANAGER and scope.agent_id is not None:
        identity_key = user_portfolio_identity_key(db, user)
        if not identity_key:
            return [false()]
        filters.append(Agent.id.in_(matching_agent_ids_query(identity_key)))

    selected_agency_ids = normalize_agency_ids(agency_id=agency_id)
    if selected_agency_ids and scope.role != UserRole.PORTFOLIO_MANAGER:
        existing_agency_ids = set(
            db.scalars(select(Agency.id).where(Agency.id.in_(selected_agency_ids))).all()
        )
        if len(existing_agency_ids) != len(selected_agency_ids):
            return [false()]
        if len(selected_agency_ids) == 1:
            filters.append(Agency.id == selected_agency_ids[0])
        else:
            filters.append(Agency.id.in_(selected_agency_ids))
    if agent_id:
        selected_agent = db.get(Agent, agent_id)
        if not selected_agent:
            return [false()]
        if scope.role == UserRole.PORTFOLIO_MANAGER and scope.agent_id is not None:
            identity_key = user_portfolio_identity_key(db, user)
            selected_key = normalized_agent_name_expression(Agent.name)
            is_allowed = db.scalar(
                select(func.count(Agent.id)).where(
                    Agent.id == selected_agent.id,
                    selected_key == identity_key,
                )
            )
            if not is_allowed:
                return [false()]
        else:
            filters.append(Agent.id == agent_id)
    if sector_ids:
        sector_condition = sector_filter_condition(db, sector_ids)
        if sector_condition is not None:
            filters.append(sector_condition)
    return filters


def _loan_filters(
    db: Session,
    user: User,
    scope_filter: object,
    agency_id: str | None,
    agent_id: int | None,
    sector_ids: list[int] | None = None,
):
    return [scope_filter, *_scope_filters(db, user, agency_id, agent_id, sector_ids)]


def _flow_condition(date_from: date | None, date_to: date | None):
    condition = true()
    if date_from:
        condition = condition & (LoanRaw.disbursement_date >= date_from)
    if date_to:
        condition = condition & (LoanRaw.disbursement_date <= date_to)
    return condition


def _stock_condition(date_to: date | None):
    condition = true()
    if date_to:
        condition = condition & (LoanRaw.disbursement_date <= date_to)
    return condition


def _validate_same_month_period(date_from: date | None, date_to: date | None) -> None:
    if not date_from or not date_to:
        return
    if date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_date_filter", "message": "La date de debut doit etre avant la date de fin."},
        )
    if (date_from.year, date_from.month) != (date_to.year, date_to.month):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "date_filter_cross_month",
                "message": "La periode filtree doit appartenir au meme mois.",
            },
        )


def _chart_mode(user: User, agency_id: str | None, agent_id: int | None) -> str:
    scope = get_user_data_scope(user)
    if scope.agent_id is not None or agent_id:
        return "AGENT_MONTHLY_TREND"
    if scope.agency_id is not None or normalize_agency_ids(agency_id=agency_id):
        return "AGENCY_MONTHLY_TREND"
    return "GLOBAL_BY_AGENCY"


def _month_bounds_from_period(period_label: str) -> tuple[date, date]:
    year = int(period_label[:4])
    month = int(period_label[5:7])
    end_day = monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, end_day)


def _period_year_month(period_label: str) -> tuple[int, int]:
    return int(period_label[:4]), int(period_label[5:7])


def _format_snapshot_label(snapshot_date: date) -> str:
    return f"Snapshot {snapshot_date.strftime('%d/%m/%Y')}"


def _format_closed_month_label(snapshot_date: date) -> str:
    label = snapshot_date.strftime("%B %Y")
    return label[:1].upper() + label[1:]


def _parse_snapshot_batch_ids(raw_ids: str | None) -> list[int]:
    if not raw_ids:
        return []
    parsed: list[int] = []
    for token in raw_ids.split(","):
        value = token.strip()
        if not value:
            continue
        try:
            parsed_id = int(value)
        except ValueError:
            continue
        if parsed_id > 0:
            parsed.append(parsed_id)
    return list(dict.fromkeys(parsed))


def _scoped_snapshot_batches(
    db: Session,
    user: User,
    agency_id: str | None,
    agent_id: int | None,
    snapshot_batch_ids: list[int] | None = None,
) -> list[ImportBatch]:
    query = (
        select(ImportBatch)
        .join(LoanRaw, LoanRaw.import_batch_id == ImportBatch.id)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .join(Agent, _agent_join_condition())
        .where(ImportBatch.batch_type == ImportBatchType.SNAPSHOT)
    )
    if snapshot_batch_ids is not None:
        if not snapshot_batch_ids:
            return []
        query = query.where(ImportBatch.id.in_(snapshot_batch_ids))

    scope_conditions = _scope_filters(db=db, user=user, agency_id=agency_id, agent_id=agent_id)
    if scope_conditions:
        query = query.where(*scope_conditions)

    return db.scalars(
        query.group_by(ImportBatch.id)
        .order_by(ImportBatch.snapshot_date.asc(), ImportBatch.imported_at.asc(), ImportBatch.id.asc())
    ).all()


def _safe_ratio(current_value: Decimal, target_value: Decimal) -> Decimal:
    if not target_value:
        return Decimal("0")
    return (current_value / target_value).quantize(Decimal("0.0001"))


def _par_reduction_coverage(
    initial_value: Decimal,
    target_value: Decimal,
    current_value: Decimal,
) -> dict[str, Decimal | str | None]:
    """Calculate PAR coverage from the M-1 stock, never from a risk ceiling.

    A PAR target is the desired end-of-month level. Its coverage is therefore
    the effective reduction divided by the reduction needed from M-1. Values
    are intentionally not capped: a negative result signals deterioration and
    a result above one signals that the target has been exceeded.
    """
    required_reduction = initial_value - target_value
    if required_reduction <= 0:
        return {
            "ratio": None,
            "realized_reduction": None,
            "required_reduction": required_reduction,
            "remaining_reduction": None,
            "status": "OBJECTIF_DEJA_ATTEINT",
        }

    realized_reduction = initial_value - current_value
    remaining_reduction = current_value - target_value
    ratio = (realized_reduction / required_reduction).quantize(Decimal("0.0001"))
    if current_value <= target_value:
        status = "OBJECTIF_ATTEINT"
    elif current_value > initial_value:
        status = "DEGRADATION"
    elif realized_reduction == 0:
        status = "AUCUNE_REDUCTION"
    else:
        status = "EN_COURS"
    return {
        "ratio": ratio,
        "realized_reduction": realized_reduction,
        "required_reduction": required_reduction,
        "remaining_reduction": remaining_reduction,
        "status": status,
    }


def calculate_potentially_radiable_threshold(reference_date: date | None) -> int:
    if reference_date is None:
        return 365
    month_end = date(reference_date.year, reference_date.month, monthrange(reference_date.year, reference_date.month)[1])
    days_remaining = (month_end - reference_date).days
    return max(0, 365 - days_remaining)


def _potentially_radiable_condition(reference_date: date | None, days_overdue_expr):
    threshold = calculate_potentially_radiable_threshold(reference_date)
    return (days_overdue_expr.is_not(None)) & (days_overdue_expr >= threshold)


def client_potentially_radiable_subquery(filters: list, reference_date: date | None):
    threshold = calculate_potentially_radiable_threshold(reference_date)
    return (
        select(LoanRaw.client_id)
        .where(
            *filters,
            LoanRaw.client_id.is_not(None),
            LoanRaw.days_overdue.is_not(None),
            LoanRaw.days_overdue >= threshold,
        )
        .group_by(LoanRaw.client_id)
        .subquery()
    )


@router.get("/active-snapshot", response_model=ActiveSnapshotRead)
def active_snapshot(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if is_committee_member(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "current_state_forbidden", "message": "Le profil Membre comité n'a pas accès à l'état actuel."},
        )
    snapshot_date, scope_filter = _active_snapshot_scope(db)
    if snapshot_date is None or scope_filter is None:
        return ActiveSnapshotRead(snapshot_date=None, label=None)
    return ActiveSnapshotRead(
        snapshot_date=snapshot_date,
        label=_format_snapshot_label(snapshot_date),
    )


@router.get("/closed-months", response_model=list[ClosedMonthOptionRead])
def list_closed_months(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.role not in {UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "closed_months_forbidden", "message": "Ce profil ne peut pas consulter la liste des mois clotures."},
        )
    logger.info(
        "Closed months requested | user_id=%s | role=%s",
        user.id,
        user.role,
    )
    items: list[ClosedMonthOptionRead] = []
    for batch in list_closed_month_batches(db):
        if batch.snapshot_date is None:
            continue
        month_key = closed_month_key(batch.snapshot_date)
        items.append(
            ClosedMonthOptionRead(
                key=month_key,
                period=month_key,
                label=_format_closed_month_label(batch.snapshot_date),
                snapshot_date=batch.snapshot_date,
                batch_id=batch.id,
            )
        )
    logger.info(
        "Closed months response | user_id=%s | role=%s | count=%s | months=%s",
        user.id,
        user.role,
        len(items),
        [item.key for item in items],
    )
    return items


@router.get("/daily", response_model=Page[DailyMetricRead])
def list_daily_metrics(
    agency_id: str | None = None,
    agent_id: int | None = None,
    sector_ids: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = Query(default=None, min_length=1),
    page: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    limit, offset = page
    try:
        date_from, date_to, _committee_batch = normalize_committee_historical_request(
            db,
            user,
            date_from,
            date_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "historical_only", "message": str(exc)}) from exc
    snapshot_date, scope_filter, selected_batch = _data_scope_for_period(db, date_from, date_to, user=user)
    if snapshot_date is None or scope_filter is None:
        return Page(items=[], total=0, limit=limit, offset=offset)

    exposure = LoanRaw.principal_outstanding + LoanRaw.principal_due
    effective_date_from, effective_date_to = _effective_date_bounds(date_from, date_to)
    flow_condition = _flow_condition(effective_date_from, effective_date_to)
    stock_condition = _stock_condition(effective_date_to)
    is_healthy = LoanRaw.days_overdue == 0
    is_par_0 = LoanRaw.days_overdue > 0
    is_par_1_30 = (LoanRaw.days_overdue > 0) & (LoanRaw.days_overdue <= 30)
    is_par_1_15 = (LoanRaw.days_overdue > 0) & (LoanRaw.days_overdue <= 15)
    is_par_16_30 = (LoanRaw.days_overdue >= 16) & (LoanRaw.days_overdue <= 30)
    is_par_31_60 = (LoanRaw.days_overdue >= 31) & (LoanRaw.days_overdue <= 60)
    is_par_61_90 = (LoanRaw.days_overdue > 60) & (LoanRaw.days_overdue <= 90)
    is_par_91_120 = (LoanRaw.days_overdue > 90) & (LoanRaw.days_overdue <= 120)
    is_par_120 = LoanRaw.days_overdue > 120
    is_par_30 = LoanRaw.days_overdue > 30
    category_desc_text = func.lower(func.coalesce(LoanRaw.category_desc, ""))
    is_afari_credit = category_desc_text.contains("آفاري") | category_desc_text.contains("afari")|category_desc_text.contains("سندنا") | category_desc_text.contains("sanadna")
    is_tpme_credit = (~is_afari_credit) & (LoanRaw.disbursement_amount > 20000)
    is_micro_credit = (~is_afari_credit) & (LoanRaw.disbursement_amount <= 20000)
    is_afari_credit = func.coalesce(LoanRaw.category_desc, "").contains("آفاري")
    is_tpme_credit = (~is_afari_credit) & (LoanRaw.disbursement_amount > 20000)
    is_micro_credit = (~is_afari_credit) & (LoanRaw.disbursement_amount <= 20000)

    filters = _loan_filters(
        db=db,
        user=user,
        scope_filter=scope_filter,
        agency_id=agency_id,
        agent_id=agent_id,
        sector_ids=normalize_sector_ids(sector_ids=sector_ids),
    )
    if q:
        term = f"%{q.strip()}%"
        filters.append(
            (
                Agency.name.ilike(term)
                | Agent.name.ilike(term)
                | cast(LoanRaw.snapshot_date, String).ilike(term)
            )
        )
    scope = get_user_data_scope(user)
    grouped_ids = (
        select(Agency.id.label("agency_id"), Agent.id.label("agent_id"))
        .select_from(LoanRaw)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .join(Agent, _agent_join_condition())
        .where(*filters)
        .group_by(Agency.id, Agent.id)
        .subquery()
    )
    total = db.scalar(select(func.count()).select_from(grouped_ids)) or 0

    rows = db.execute(
        select(
            Agency.id.label("agency_id"),
            Agency.name.label("agency_name"),
            Agent.id.label("agent_id"),
            Agent.name.label("agent_name"),
            func.coalesce(func.sum(case((flow_condition, 1), else_=0)), 0).label(
                "disbursement_count"
            ),
            func.coalesce(
                func.sum(case((flow_condition, LoanRaw.disbursement_amount), else_=0)), 0
            ).label("disbursement_volume"),
            func.count(
                func.distinct(case((stock_condition, LoanRaw.client_id), else_=None))
            ).label("nb_clients"),
            func.coalesce(func.sum(case((stock_condition, exposure), else_=0)), 0).label(
                "outstanding"
            ),
            func.coalesce(
                func.sum(case((stock_condition & is_healthy, exposure), else_=0)), 0
            ).label("healthy_outstanding"),
            func.coalesce(
                func.sum(case((stock_condition & is_par_0, exposure), else_=0)), 0
            ).label("par_0"),
            func.coalesce(
                func.sum(case((stock_condition & is_par_1_30, exposure), else_=0)), 0
            ).label("par_1_30"),
            func.coalesce(func.sum(case((stock_condition & is_par_1_15, exposure), else_=0)), 0).label("par_1_15"),
            func.coalesce(func.sum(case((stock_condition & is_par_16_30, exposure), else_=0)), 0).label("par_16_30"),
            func.coalesce(
                func.sum(case((stock_condition & is_par_31_60, exposure), else_=0)), 0
            ).label("par_31_60"),
            func.coalesce(
                func.sum(case((stock_condition & is_par_61_90, exposure), else_=0)), 0
            ).label("par_61_90"),
            func.coalesce(
                func.sum(case((stock_condition & is_par_91_120, exposure), else_=0)), 0
            ).label("par_91_120"),
            func.coalesce(
                func.sum(case((stock_condition & is_par_120, exposure), else_=0)), 0
            ).label("par_120"),
            func.coalesce(
                func.sum(case((stock_condition & is_par_30, exposure), else_=0)), 0
            ).label("par_30"),
        )
        .select_from(LoanRaw)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .join(Agent, _agent_join_condition())
        .where(*filters)
        .group_by(Agency.id, Agency.name, Agent.id, Agent.name)
        .order_by(Agency.name.asc(), Agent.name.asc())
        .limit(limit)
        .offset(offset)
    ).mappings()

    items = []
    for index, row in enumerate(rows, start=1):
        items.append(
            {
                "id": offset + index,
                "agency_id": row["agency_id"],
                "agent_id": row["agent_id"],
                "date": snapshot_date,
                "disbursement_count": row["disbursement_count"],
                "disbursement_volume": row["disbursement_volume"],
                "nb_clients": row["nb_clients"],
                "outstanding": row["outstanding"],
                "healthy_outstanding": row["healthy_outstanding"],
                "par_0": row["par_0"],
                "par_1_30": row["par_1_30"],
                "par_1_15": row["par_1_15"],
                "par_16_30": row["par_16_30"],
                "par_31_60": row["par_31_60"],
                "par_61_90": row["par_61_90"],
                "par_91_120": row["par_91_120"],
                "par_120": row["par_120"],
                "par_30": row["par_30"],
                "agency": {
                    "id": row["agency_id"] or 0,
                    "name": row["agency_name"],
                },
                "agent": {
                    "id": row["agent_id"] or 0,
                    "name": row["agent_name"],
                    "agency_id": row["agency_id"] or 0,
                },
            }
        )

    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/current-credits", response_model=Page[CurrentCreditRead])
def list_current_credits(
    agency_id: str | None = None,
    agent_id: int | None = None,
    sector_ids: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = Query(default=None, min_length=1),
    risk_categories: str | None = Query(default=None),
    page: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    limit, offset = page
    try:
        date_from, date_to, _committee_batch = normalize_committee_historical_request(
            db,
            user,
            date_from,
            date_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "historical_only", "message": str(exc)}) from exc
    _, scope_filter, _selected_batch = _data_scope_for_period(db, date_from, date_to, user=user)
    if scope_filter is None:
        return Page(items=[], total=0, limit=limit, offset=offset)
    effective_date_from, effective_date_to = _effective_date_bounds(date_from, date_to)

    filters = _loan_filters(
        db=db,
        user=user,
        scope_filter=scope_filter,
        agency_id=agency_id,
        agent_id=agent_id,
    )
    if effective_date_from:
        filters.append(LoanRaw.disbursement_date >= effective_date_from)
    if effective_date_to:
        filters.append(LoanRaw.disbursement_date <= effective_date_to)
    risk_filter = _risk_category_filter(_parse_risk_categories(risk_categories))
    if risk_filter is not None:
        filters.append(risk_filter)
    if q:
        term_raw = q.strip()
        term = f"%{term_raw}%"
        normalized_term = "".join(term_raw.lower().split())
        normalized_rating = func.replace(func.lower(func.coalesce(LoanRaw.client_rating, "")), " ", "")
        search_condition = (
            LoanRaw.contract_no.ilike(term)
            | LoanRaw.client_id.ilike(term)
            | func.coalesce(LoanRaw.client_name, "").ilike(term)
            | func.coalesce(LoanRaw.client_first_name, "").ilike(term)
            | LoanRaw.agency_name.ilike(term)
            | LoanRaw.agent_name.ilike(term)
            | func.coalesce(LoanRaw.client_rating, "").ilike(term)
            | normalized_rating.like(f"%{normalized_term}%")
        )
        if user.role == UserRole.SUPER_ADMIN:
            search_condition = search_condition | func.coalesce(LoanRaw.client_ncni, "").ilike(term)
        filters.append(search_condition)

    base_stmt = (
        select(LoanRaw.id)
        .select_from(LoanRaw)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .join(Agent, _agent_join_condition())
        .where(*filters)
    )
    total = db.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0

    encours_expr = (
        func.coalesce(LoanRaw.principal_outstanding, 0)
        + func.coalesce(LoanRaw.principal_due, 0)
    ).label("encours")
    rows = db.execute(
        select(
            LoanRaw.contract_no,
            LoanRaw.client_name,
            LoanRaw.client_first_name,
            LoanRaw.client_id,
            LoanRaw.client_ncni,
            LoanRaw.agency_name,
            LoanRaw.agent_name,
            LoanRaw.client_rating,
            LoanRaw.disbursement_date,
            LoanRaw.maturity_date,
            LoanRaw.disbursement_amount,
            LoanRaw.days_overdue,
            LoanRaw.total_scheduled_amount,
            LoanRaw.principal_outstanding,
            LoanRaw.total_due,
            encours_expr,
        )
        .select_from(LoanRaw)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .join(Agent, _agent_join_condition())
        .where(*filters)
        .order_by(LoanRaw.disbursement_date.asc(), LoanRaw.contract_no.asc())
        .limit(limit)
        .offset(offset)
    ).mappings()
    items = [dict(row) for row in rows]
    if user.role != UserRole.SUPER_ADMIN:
        for item in items:
            item["client_ncni"] = None
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/summary", response_model=MetricsSummary)
def metrics_summary(
    agency_id: str | None = None,
    agent_id: int | None = None,
    sector_ids: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        date_from, date_to, _committee_batch = normalize_committee_historical_request(
            db,
            user,
            date_from,
            date_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "historical_only", "message": str(exc)}) from exc
    snapshot_date, scope_filter, selected_batch = _data_scope_for_period(db, date_from, date_to, user=user)
    if scope_filter is None or snapshot_date is None:
        return MetricsSummary(
            credits_count=0,
            disbursement_count=0,
            disbursements_count=0,
            disbursement_volume=0,
            nb_clients=0,
            outstanding=0,
            healthy_outstanding=0,
            healthy_count=0,
            healthy_client_count=0,
            par_0=0,
            par_0_count=0,
            par_0_client_count=0,
            par_1_15=0,
            par_1_15_count=0,
            par_1_15_client_count=0,
            par_16_30=0,
            par_16_30_count=0,
            par_16_30_client_count=0,
            par_31_60=0,
            par_31_60_count=0,
            par_31_60_client_count=0,
            par_61_90=0,
            par_61_90_count=0,
            par_61_90_client_count=0,
            par_91_120=0,
            par_91_120_count=0,
            par_91_120_client_count=0,
            par_120=0,
            par_120_count=0,
            par_120_client_count=0,
            par_30=0,
            par_30_count=0,
            par_30_client_count=0,
            potentially_radiable_volume=0,
            potentially_radiable_rate=0,
        )

    reference_date = snapshot_date or date_to or date_from or date.today()
    threshold = calculate_potentially_radiable_threshold(reference_date)
    exposure = (
        func.coalesce(LoanRaw.principal_outstanding, 0)
        + func.coalesce(LoanRaw.principal_due, 0)
    )
    effective_date_from, effective_date_to = _effective_date_bounds(date_from, date_to)
    flow_condition = _flow_condition(effective_date_from, effective_date_to)
    stock_condition = _stock_condition(effective_date_to)
    is_healthy = LoanRaw.days_overdue == 0
    is_par_0 = LoanRaw.days_overdue > 0
    is_par_1_30 = (LoanRaw.days_overdue > 0) & (LoanRaw.days_overdue <= 30)
    is_par_1_15 = (LoanRaw.days_overdue > 0) & (LoanRaw.days_overdue <= 15)
    is_par_16_30 = (LoanRaw.days_overdue >= 16) & (LoanRaw.days_overdue <= 30)
    is_par_31_60 = (LoanRaw.days_overdue >= 31) & (LoanRaw.days_overdue <= 60)
    is_par_61_90 = (LoanRaw.days_overdue > 60) & (LoanRaw.days_overdue <= 90)
    is_par_91_120 = (LoanRaw.days_overdue > 90) & (LoanRaw.days_overdue <= 120)
    is_par_120 = LoanRaw.days_overdue > 120
    is_par_30 = LoanRaw.days_overdue > 30

    filters = _loan_filters(
        db=db,
        user=user,
        scope_filter=scope_filter,
        agency_id=agency_id,
        agent_id=agent_id,
        sector_ids=normalize_sector_ids(sector_ids=sector_ids),
    )

    client_radiable_ids = client_potentially_radiable_subquery(filters, reference_date)
    client_radiable_condition = LoanRaw.client_id.in_(select(client_radiable_ids.c.client_id))

    row = db.execute(
        select(
            func.coalesce(func.sum(case((stock_condition, 1), else_=0)), 0),
            func.coalesce(func.sum(case((flow_condition, 1), else_=0)), 0),
            func.count(case((stock_condition, LoanRaw.contract_no), else_=None)),
            func.coalesce(func.sum(case((flow_condition, LoanRaw.disbursement_amount), else_=0)), 0),
            func.count(
                func.distinct(case((stock_condition, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(func.sum(case((stock_condition, exposure), else_=0)), 0),
            func.coalesce(
                func.sum(case((stock_condition & is_healthy, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((stock_condition & is_healthy, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_healthy, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(
                func.sum(case((stock_condition & is_par_0, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_0, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_0, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(
                func.sum(case((stock_condition & is_par_1_30, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_1_30, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_1_30, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(func.sum(case((stock_condition & is_par_1_15, exposure), else_=0)), 0),
            func.count(
                func.distinct(case((stock_condition & is_par_1_15, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_1_15, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(func.sum(case((stock_condition & is_par_16_30, exposure), else_=0)), 0),
            func.count(
                func.distinct(case((stock_condition & is_par_16_30, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_16_30, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(
                func.sum(case((stock_condition & is_par_31_60, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_31_60, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_31_60, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(
                func.sum(case((stock_condition & is_par_61_90, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_61_90, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_61_90, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(
                func.sum(case((stock_condition & is_par_91_120, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_91_120, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_91_120, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(
                func.sum(case((stock_condition & is_par_120, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_120, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_120, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(
                func.sum(case((stock_condition & is_par_30, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_30, LoanRaw.contract_no), else_=None))
            ),
            func.count(
                func.distinct(case((stock_condition & is_par_30, LoanRaw.client_id), else_=None))
            ),
            func.coalesce(
                func.sum(case((client_radiable_condition & stock_condition, exposure), else_=0)), 0
            ),
            func.count(
                func.distinct(case((client_radiable_condition & stock_condition, LoanRaw.client_id), else_=None))
            ),
            func.count(case((client_radiable_condition & stock_condition, LoanRaw.id), else_=None)),
        )
        .select_from(LoanRaw)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .join(Agent, _agent_join_condition())
        .where(*filters)
    ).one()

    total_outstanding = row[5]
    healthy_outstanding = row[6]
    healthy_count = int(row[7] or 0)
    healthy_client_count = int(row[8] or 0)
    par_0 = row[9]
    par_0_count = int(row[10] or 0)
    par_0_client_count = int(row[11] or 0)
    par_1_30 = row[12]
    par_1_30_count = int(row[13] or 0)
    par_1_30_client_count = int(row[14] or 0)
    par_1_15 = row[15]
    par_1_15_count = int(row[16] or 0)
    par_1_15_client_count = int(row[17] or 0)
    par_16_30 = row[18]
    par_16_30_count = int(row[19] or 0)
    par_16_30_client_count = int(row[20] or 0)
    par_31_60 = row[21]
    par_31_60_count = int(row[22] or 0)
    par_31_60_client_count = int(row[23] or 0)
    par_61_90 = row[24]
    par_61_90_count = int(row[25] or 0)
    par_61_90_client_count = int(row[26] or 0)
    par_91_120 = row[27]
    par_91_120_count = int(row[28] or 0)
    par_91_120_client_count = int(row[29] or 0)
    par_120 = row[30]
    par_120_count = int(row[31] or 0)
    par_120_client_count = int(row[32] or 0)
    par_30 = row[33]
    par_30_count = int(row[34] or 0)
    par_30_client_count = int(row[35] or 0)
    potentially_radiable_volume = row[36]
    potentially_radiable_client_count = row[37]
    potentially_radiable_loan_count = row[38]
    logger.info(
        "POTENTIELLE_RADIABLE_DEBUG requested_end_date=%s effective_snapshot_date=%s "
        "snapshot_batch_id=%s snapshot_filter=%s reference_date=%s threshold=%s volume=%s rate=%s",
        date_to,
        snapshot_date,
        selected_batch.id if selected_batch is not None else None,
        scope_filter,
        reference_date,
        threshold,
        potentially_radiable_volume,
        Decimal("0") if not total_outstanding else (potentially_radiable_volume / total_outstanding).quantize(Decimal("0.0001")),
    )
    return MetricsSummary(
        credits_count=row[0],
        disbursement_count=row[1],
        disbursements_count=row[2],
        disbursement_volume=row[3],
        nb_clients=row[4],
        outstanding=total_outstanding,
        healthy_outstanding=healthy_outstanding,
        healthy_count=healthy_count,
        healthy_client_count=healthy_client_count,
        par_0=par_0,
        par_0_count=par_0_count,
        par_0_client_count=par_0_client_count,
        par_1_30=par_1_30,
        par_1_30_count=par_1_30_count,
        par_1_30_client_count=par_1_30_client_count,
        par_1_15=par_1_15,
        par_1_15_count=par_1_15_count,
        par_1_15_client_count=par_1_15_client_count,
        par_16_30=par_16_30,
        par_16_30_count=par_16_30_count,
        par_16_30_client_count=par_16_30_client_count,
        par_31_60=par_31_60,
        par_31_60_count=par_31_60_count,
        par_31_60_client_count=par_31_60_client_count,
        par_61_90=par_61_90,
        par_61_90_count=par_61_90_count,
        par_61_90_client_count=par_61_90_client_count,
        par_91_120=par_91_120,
        par_91_120_count=par_91_120_count,
        par_91_120_client_count=par_91_120_client_count,
        par_120=par_120,
        par_120_count=par_120_count,
        par_120_client_count=par_120_client_count,
        par_30=par_30,
        par_30_count=par_30_count,
        par_30_client_count=par_30_client_count,
        potentially_radiable_volume=potentially_radiable_volume,
        potentially_radiable_rate=Decimal("0") if not total_outstanding else (potentially_radiable_volume / total_outstanding).quantize(Decimal("0.0001")),
        requested_date_to=date_to,
        effective_snapshot_date=snapshot_date,
        effective_import_batch_id=selected_batch.id if selected_batch is not None else None,
        potential_radiable_reference_date=reference_date,
        potential_radiable_threshold=threshold,
        potential_radiable_client_count=potentially_radiable_client_count,
        potential_radiable_loan_count=potentially_radiable_loan_count,
    )


@router.get("/snapshots", response_model=list[SnapshotOptionRead])
def list_snapshots(
    agency_id: str | None = None,
    agent_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if is_committee_member(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "daily_snapshots_forbidden", "message": "Le profil Membre comité ne peut pas consulter les snapshots journaliers."},
        )
    batches = _scoped_snapshot_batches(
        db=db,
        user=user,
        agency_id=agency_id,
        agent_id=agent_id,
    )
    return [
        SnapshotOptionRead(
            batch_id=batch.id,
            snapshot_date=batch.snapshot_date,
            label=_format_snapshot_label(batch.snapshot_date),
        )
        for batch in batches
    ]


@router.get("/charts", response_model=MetricsChartRead)
def metrics_charts(
    agency_id: str | None = None,
    agent_id: int | None = None,
    sector_ids: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    snapshot_batch_ids: str | None = None,
    months: int = Query(default=6, ge=2, le=24),
    quality_scope: str = Query(default="agency", pattern="^(agency|global)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        date_from, date_to, _committee_batch = normalize_committee_historical_request(
            db,
            user,
            date_from,
            date_to,
            snapshot_batch_ids=snapshot_batch_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "historical_only", "message": str(exc)}) from exc
    period_label = _period_label_from_dates(date_from, date_to)
    selected_period_batch = _selected_month_batch(db, period_label) if period_label else None
    if user.role == UserRole.PORTFOLIO_MANAGER and quality_scope == "global":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Portfolio managers cannot access the global quality portfolio chart.",
        )
    mode = "GLOBAL_QUALITY_TREND" if quality_scope == "global" else _chart_mode(
        user=user, agency_id=agency_id, agent_id=agent_id
    )
    exposure = LoanRaw.principal_outstanding + LoanRaw.principal_due
    is_healthy = LoanRaw.days_overdue == 0
    is_par_0 = LoanRaw.days_overdue > 0
    is_par_1_30 = (LoanRaw.days_overdue > 0) & (LoanRaw.days_overdue <= 30)
    is_par_1_15 = (LoanRaw.days_overdue > 0) & (LoanRaw.days_overdue <= 15)
    is_par_16_30 = (LoanRaw.days_overdue >= 16) & (LoanRaw.days_overdue <= 30)
    is_par_31_60 = (LoanRaw.days_overdue >= 31) & (LoanRaw.days_overdue <= 60)
    is_par_61_90 = (LoanRaw.days_overdue > 60) & (LoanRaw.days_overdue <= 90)
    is_par_91_120 = (LoanRaw.days_overdue > 90) & (LoanRaw.days_overdue <= 120)
    is_par_120 = LoanRaw.days_overdue > 120
    is_par_30 = LoanRaw.days_overdue > 30
    category_desc_text = func.lower(func.coalesce(LoanRaw.category_desc, ""))
    is_afari_credit = category_desc_text.contains("آفاري") | category_desc_text.contains("afari")|category_desc_text.contains("سندنا") | category_desc_text.contains("sanadna")
    is_tpme_credit = (~is_afari_credit) & (LoanRaw.disbursement_amount >= 20000)
    is_micro_credit = (~is_afari_credit) & (LoanRaw.disbursement_amount < 20000)

    if mode == "GLOBAL_BY_AGENCY":
        snapshot_date, scope_filter, _selected_batch = _data_scope_for_period(db, date_from, date_to, user=user)
        if snapshot_date is None or scope_filter is None:
            return MetricsChartRead(mode=mode, points=[])
        effective_date_from, effective_date_to = _effective_date_bounds(date_from, date_to)
        stock_end_date = effective_date_to or snapshot_date
        flow_condition = _flow_condition(effective_date_from, effective_date_to)
        stock_condition = _stock_condition(stock_end_date)
        filters = _loan_filters(
            db=db,
            user=user,
            scope_filter=scope_filter,
            agency_id=agency_id,
            agent_id=agent_id,
            sector_ids=normalize_sector_ids(sector_ids=sector_ids),
        )
        valid_disbursement_date = (LoanRaw.disbursement_date >= date(2000, 1, 1)) & (
            LoanRaw.disbursement_date <= stock_end_date
        )
        rows = db.execute(
            select(
                Agency.name.label("label"),
                func.coalesce(func.sum(case((flow_condition, 1), else_=0)), 0).label(
                    "disbursement_count"
                ),
                func.coalesce(func.sum(case((flow_condition, LoanRaw.disbursement_amount), else_=0)), 0).label(
                    "disbursement_volume"
                ),
                func.coalesce(func.sum(case((flow_condition & is_micro_credit, LoanRaw.disbursement_amount), else_=0)), 0).label("micro_disbursement_volume"),
                func.coalesce(func.sum(case((flow_condition & is_micro_credit, 1), else_=0)), 0).label("micro_disbursement_count"),
                func.coalesce(func.sum(case((flow_condition & is_tpme_credit, LoanRaw.disbursement_amount), else_=0)), 0).label("tpme_disbursement_volume"),
                func.coalesce(func.sum(case((flow_condition & is_tpme_credit, 1), else_=0)), 0).label("tpme_disbursement_count"),
                func.coalesce(func.sum(case((flow_condition & is_afari_credit, LoanRaw.disbursement_amount), else_=0)), 0).label("afari_disbursement_volume"),
                func.coalesce(func.sum(case((flow_condition & is_afari_credit, 1), else_=0)), 0).label("afari_disbursement_count"),
                func.coalesce(func.sum(case((stock_condition, exposure), else_=0)), 0).label("outstanding"),
                func.coalesce(func.sum(case((stock_condition & is_healthy, exposure), else_=0)), 0).label(
                    "healthy_outstanding"
                ),
                func.coalesce(func.sum(case((stock_condition & is_par_0, exposure), else_=0)), 0).label(
                    "par_0"
                ),
                func.coalesce(func.sum(case((stock_condition & is_par_1_30, exposure), else_=0)), 0).label(
                    "par_1_30"
                ),
                func.coalesce(func.sum(case((stock_condition & is_par_1_15, exposure), else_=0)), 0).label(
                    "par_1_15"
                ),
                func.coalesce(func.sum(case((stock_condition & is_par_16_30, exposure), else_=0)), 0).label(
                    "par_16_30"
                ),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_31_60, exposure), else_=0)), 0
                ).label("par_31_60"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_61_90, exposure), else_=0)), 0
                ).label("par_61_90"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_91_120, exposure), else_=0)), 0
                ).label("par_91_120"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_120, exposure), else_=0)), 0
                ).label("par_120"),
                func.coalesce(func.sum(case((stock_condition & is_par_30, exposure), else_=0)), 0).label(
                    "par_30"
                ),
            )
            .select_from(LoanRaw)
            .join(Agency, Agency.name == LoanRaw.agency_name)
            .join(Agent, _agent_join_condition())
            .where(*filters, valid_disbursement_date)
            .group_by(Agency.id, Agency.name)
        ).mappings()
        points = sorted(
            [dict(row) for row in rows],
            key=lambda point: Decimal(str(point.get("disbursement_volume") or 0)),
            reverse=True,
        )
        return MetricsChartRead(mode=mode, points=points)

    selected_snapshot_ids = _parse_snapshot_batch_ids(snapshot_batch_ids)
    selected_snapshots = _scoped_snapshot_batches(
        db=db,
        user=user,
        agency_id=agency_id,
        agent_id=agent_id,
        snapshot_batch_ids=selected_snapshot_ids,
    )

    current_batch = _latest_current_batch(db)
    historical_limit = max(0, months - (1 if current_batch else 0))
    historical_batches = db.scalars(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type == ImportBatchType.HISTORICAL_MONTH,
            ImportBatch.period.is_not(None),
        )
        .order_by(ImportBatch.period.desc(), ImportBatch.imported_at.desc(), ImportBatch.id.desc())
        .limit(historical_limit)
    ).all()

    historical_period_batches = list(reversed(historical_batches))
    current_state_batches: list[ImportBatch] = [current_batch] if current_batch else []

    if selected_period_batch:
        trend_batches: list[ImportBatch] = [selected_period_batch]
    else:
        trend_batches = [
            *historical_period_batches,
            *selected_snapshots,
            *current_state_batches,
        ]

    # Legacy fallback when old data exists without import batch metadata.
    if not trend_batches:
        legacy_snapshot = _latest_snapshot_date_legacy(db)
        if legacy_snapshot:
            fallback_batch = ImportBatch(
                id=0,
                batch_type=ImportBatchType.CURRENT_STATE,
                period=None,
                snapshot_date=legacy_snapshot,
                file_name="legacy-snapshot",
            )
            trend_batches = [fallback_batch]

    points: list[dict] = []
    for batch in trend_batches:
        if period_label and not _batch_matches_period(batch, period_label):
            continue
        if batch.id == 0:
            batch_filter = LoanRaw.snapshot_date == batch.snapshot_date
        else:
            batch_filter = LoanRaw.import_batch_id == batch.id

        if batch.batch_type == ImportBatchType.HISTORICAL_MONTH and batch.period:
            month_start, month_end = _month_bounds_from_period(batch.period)
            label = batch.period
        elif batch.batch_type == ImportBatchType.SNAPSHOT:
            month_start = batch.snapshot_date.replace(day=1)
            month_end = batch.snapshot_date
            label = _format_snapshot_label(batch.snapshot_date)
        else:
            month_start = batch.snapshot_date.replace(day=1)
            month_end = batch.snapshot_date
            label = "CURRENT"

        if date_to:
            month_end = date_to
        flow_condition = _flow_condition(date_from, date_to or month_end)

        valid_disbursement_date = (LoanRaw.disbursement_date >= date(2000, 1, 1)) & (
            LoanRaw.disbursement_date <= month_end
        )
        stock_condition = LoanRaw.disbursement_date <= month_end
        filters = [batch_filter, *_scope_filters(db, user, agency_id, agent_id, normalize_sector_ids(sector_ids=sector_ids))]

        row = db.execute(
            select(
                func.coalesce(func.sum(case((flow_condition, 1), else_=0)), 0).label(
                    "disbursement_count"
                ),
                func.coalesce(
                    func.sum(case((flow_condition, LoanRaw.disbursement_amount), else_=0)),
                    0,
                ).label("disbursement_volume"),
                func.coalesce(func.sum(case((flow_condition & is_micro_credit, LoanRaw.disbursement_amount), else_=0)), 0).label("micro_disbursement_volume"),
                func.coalesce(func.sum(case((flow_condition & is_micro_credit, 1), else_=0)), 0).label("micro_disbursement_count"),
                func.coalesce(func.sum(case((flow_condition & is_tpme_credit, LoanRaw.disbursement_amount), else_=0)), 0).label("tpme_disbursement_volume"),
                func.coalesce(func.sum(case((flow_condition & is_tpme_credit, 1), else_=0)), 0).label("tpme_disbursement_count"),
                func.coalesce(func.sum(case((flow_condition & is_afari_credit, LoanRaw.disbursement_amount), else_=0)), 0).label("afari_disbursement_volume"),
                func.coalesce(func.sum(case((flow_condition & is_afari_credit, 1), else_=0)), 0).label("afari_disbursement_count"),
                func.coalesce(func.sum(case((stock_condition, exposure), else_=0)), 0).label(
                    "outstanding"
                ),
                func.coalesce(
                    func.sum(case((stock_condition & is_healthy, exposure), else_=0)), 0
                ).label("healthy_outstanding"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_0, exposure), else_=0)), 0
                ).label("par_0"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_1_30, exposure), else_=0)), 0
                ).label("par_1_30"),
                func.coalesce(func.sum(case((stock_condition & is_par_1_15, exposure), else_=0)), 0).label("par_1_15"),
                func.coalesce(func.sum(case((stock_condition & is_par_16_30, exposure), else_=0)), 0).label("par_16_30"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_31_60, exposure), else_=0)), 0
                ).label("par_31_60"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_61_90, exposure), else_=0)), 0
                ).label("par_61_90"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_91_120, exposure), else_=0)), 0
                ).label("par_91_120"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_120, exposure), else_=0)), 0
                ).label("par_120"),
                func.coalesce(
                    func.sum(case((stock_condition & is_par_30, exposure), else_=0)), 0
                ).label("par_30"),
            )
            .select_from(LoanRaw)
            .join(Agency, Agency.name == LoanRaw.agency_name)
            .join(Agent, _agent_join_condition())
            .where(*filters, valid_disbursement_date)
        ).mappings().one()
        points.append({"label": label, **dict(row)})

    return MetricsChartRead(mode=mode, points=points)


def _disbursement_chart_point(
    label: str,
    count: int,
    volume: Decimal,
    *,
    snapshot_date: date | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
    is_partial_period: bool = False,
) -> dict[str, object]:
    """Build the standard chart contract without inventing risk stock values."""
    return {
        "label": label,
        "snapshot_date": snapshot_date,
        "period_start": period_start,
        "period_end": period_end,
        "is_partial_period": is_partial_period,
        "disbursement_count": int(count or 0),
        "disbursement_volume": volume or Decimal("0"),
        "outstanding": Decimal("0"),
        "healthy_outstanding": Decimal("0"),
        "par_0": Decimal("0"),
        "par_1_30": Decimal("0"),
        "par_1_15": Decimal("0"),
        "par_16_30": Decimal("0"),
        "par_31_60": Decimal("0"),
        "par_61_90": Decimal("0"),
        "par_91_120": Decimal("0"),
        "par_120": Decimal("0"),
        "par_30": Decimal("0"),
    }


def _current_business_date() -> date:
    """Keep the current-date dependency explicit and testable."""
    return date.today()


def _normalized_contract_expression(column):
    """Normalise the business key without converting it to a number.

    Contract numbers can contain leading zeroes.  Imports also sometimes
    serialise a text identifier as ``123.0``; remove that Excel artefact while
    retaining the rest of the identifier.  The expression uses SQL functions
    available in PostgreSQL and SQLite so that the isolated API tests exercise
    the same deduplication rule.
    """
    normalized = func.upper(func.trim(func.coalesce(column, "")))
    for whitespace in (" ", "\t", "\n", "\r"):
        normalized = func.replace(normalized, whitespace, "")
    without_excel_suffix = case(
        (normalized.like("%.0"), func.substr(normalized, 1, func.length(normalized) - 2)),
        else_=normalized,
    )
    return func.rtrim(without_excel_suffix, ".")


def _snapshot_disbursements_query(
    *,
    batch: ImportBatch,
    period_start: date,
    period_end: date,
    scope_filters: list[object],
):
    """Select one eligible contract row from one, and only one, MCR batch."""
    contract_key = _normalized_contract_expression(LoanRaw.contract_no)
    return (
        select(
            LoanRaw.agency_name.label("agency_name"),
            LoanRaw.disbursement_amount.label("disbursement_amount"),
            func.row_number().over(
                partition_by=contract_key,
                order_by=LoanRaw.id.desc(),
            ).label("contract_rank"),
        )
        .select_from(LoanRaw)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .join(Agent, _agent_join_condition())
        .where(
            LoanRaw.import_batch_id == batch.id,
            contract_key != "",
            LoanRaw.disbursement_date >= period_start,
            LoanRaw.disbursement_date <= period_end,
            LoanRaw.disbursement_amount.is_not(None),
            *scope_filters,
        )
        .cte(f"disbursements_batch_{batch.id}")
    )


def _historical_snapshot_batches(
    db: Session,
    *,
    before_month: date,
) -> list[ImportBatch]:
    """Choose the latest MCR snapshot available inside every historical month.

    The selection is made from the snapshot date, never from a later MCR
    import.  For a month with several snapshots, the latest snapshot date is
    necessarily the end-of-month snapshot when one exists; otherwise it is the
    last available snapshot in that month.
    """
    candidates = db.scalars(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type.in_([
                ImportBatchType.HISTORICAL_MONTH,
                ImportBatchType.SNAPSHOT,
            ]),
            ImportBatch.snapshot_date < before_month,
        )
        .order_by(
            ImportBatch.snapshot_date.asc(),
            ImportBatch.imported_at.asc(),
            ImportBatch.id.asc(),
        )
    ).all()
    by_month: dict[str, ImportBatch] = {}
    for batch in candidates:
        month_key = f"{batch.snapshot_date.year:04d}-{batch.snapshot_date.month:02d}"
        selected = by_month.get(month_key)
        if selected is None or (
            batch.snapshot_date,
            batch.imported_at,
            batch.id,
        ) > (
            selected.snapshot_date,
            selected.imported_at,
            selected.id,
        ):
            by_month[month_key] = batch
    return [by_month[key] for key in sorted(by_month)]


def _snapshot_outstanding_query(
    *,
    batch: ImportBatch,
    scope_filters: list[object],
):
    """Select each contract once from a snapshot, without a disbursement filter."""
    contract_key = _normalized_contract_expression(LoanRaw.contract_no)
    glp = func.coalesce(LoanRaw.principal_outstanding, 0) + func.coalesce(LoanRaw.principal_due, 0)
    return (
        select(
            LoanRaw.agency_name.label("agency_name"),
            glp.label("outstanding"),
            func.row_number().over(
                partition_by=contract_key,
                order_by=LoanRaw.id.desc(),
            ).label("contract_rank"),
        )
        .select_from(LoanRaw)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .outerjoin(Agent, _agent_join_condition())
        .where(
            LoanRaw.import_batch_id == batch.id,
            contract_key != "",
            *scope_filters,
        )
        .cte(f"outstanding_batch_{batch.id}")
    )


def _outstanding_chart_point(
    label: str,
    count: int,
    outstanding: Decimal,
    *,
    snapshot_date: date | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
    is_partial_period: bool = False,
) -> dict[str, object]:
    """Build the chart contract for stock without fabricating a disbursement flow."""
    point = _disbursement_chart_point(
        label,
        0,
        Decimal("0"),
        snapshot_date=snapshot_date,
        period_start=period_start,
        period_end=period_end,
        is_partial_period=is_partial_period,
    )
    point["disbursement_count"] = int(count or 0)
    point["outstanding"] = outstanding or Decimal("0")
    return point


@router.get("/disbursement-chart", response_model=MetricsChartRead)
def disbursement_chart(
    view: str = Query(default="agency", pattern="^(agency|global)$"),
    agency_id: str | None = None,
    agent_id: int | None = None,
    sector_ids: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    snapshot_batch_ids: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Calculate disbursement flow from the MCR version mandated by each view.

    ``agency`` is the current-month flow from the latest CURRENT_STATE.
    ``global`` uses exactly one historical snapshot per closed month, then the
    latest CURRENT_STATE for the running month.  Rows are never combined across
    MCR batches; contract deduplication is deliberately local to each chosen
    snapshot.
    """
    _validate_same_month_period(date_from, date_to)
    reference_batch = _chart_reference_batch(
        db,
        user=user,
        agency_id=agency_id,
        agent_id=agent_id,
        date_to=date_to,
        snapshot_batch_ids=snapshot_batch_ids,
    )
    reference_month_start = (
        reference_batch.snapshot_date.replace(day=1) if reference_batch else _current_business_date().replace(day=1)
    )
    reference_period_start = date_from or reference_month_start
    reference_period_end = min(date_to or reference_batch.snapshot_date, reference_batch.snapshot_date) if reference_batch else None

    scope_filters = _scope_filters(
        db=db,
        user=user,
        agency_id=agency_id,
        agent_id=agent_id,
        sector_ids=normalize_sector_ids(sector_ids=sector_ids),
    )
    if view == "agency":
        if reference_batch is None or reference_period_end is None:
            return MetricsChartRead(mode="GLOBAL_BY_AGENCY", points=[])
        current_rows = _snapshot_disbursements_query(
            batch=reference_batch,
            period_start=reference_period_start,
            period_end=reference_period_end,
            scope_filters=scope_filters,
        )
        rows = db.execute(
            select(
                current_rows.c.agency_name.label("label"),
                func.count().label("disbursement_count"),
                func.coalesce(func.sum(current_rows.c.disbursement_amount), 0).label("disbursement_volume"),
            )
            .where(current_rows.c.contract_rank == 1)
            .group_by(current_rows.c.agency_name)
        ).mappings().all()
        points = sorted(
            (
                _disbursement_chart_point(
                    row["label"],
                    row["disbursement_count"],
                    row["disbursement_volume"],
                    snapshot_date=reference_batch.snapshot_date,
                    period_start=reference_period_start,
                    period_end=reference_period_end,
                    is_partial_period=reference_period_end < date(reference_period_end.year, reference_period_end.month, monthrange(reference_period_end.year, reference_period_end.month)[1]),
                )
                for row in rows
            ),
            key=lambda point: Decimal(str(point["disbursement_volume"])),
            reverse=True,
        )
        return MetricsChartRead(mode="GLOBAL_BY_AGENCY", points=points)

    if reference_batch is None:
        return MetricsChartRead(mode="GLOBAL_QUALITY_TREND", points=[])
    selected_batches = _historical_snapshot_batches(db, before_month=reference_month_start)
    selected_batches.append(reference_batch)

    points: list[dict[str, object]] = []
    for batch in selected_batches:
        if batch.id == reference_batch.id:
            # The selected MCR is the authoritative partial state for its month.
            period_start, period_end = reference_period_start, reference_period_end
            label = f"{batch.snapshot_date.year:04d}-{batch.snapshot_date.month:02d}"
            is_partial_period = period_end < date(period_end.year, period_end.month, monthrange(period_end.year, period_end.month)[1])
        else:
            period_start = batch.snapshot_date.replace(day=1)
            period_end = batch.snapshot_date
            label = f"{batch.snapshot_date.year:04d}-{batch.snapshot_date.month:02d}"
            is_partial_period = False
        monthly_rows = _snapshot_disbursements_query(
            batch=batch,
            period_start=period_start,
            period_end=period_end,
            scope_filters=scope_filters,
        )
        row = db.execute(
            select(
                func.count().label("disbursement_count"),
                func.coalesce(func.sum(monthly_rows.c.disbursement_amount), 0).label("disbursement_volume"),
            ).where(monthly_rows.c.contract_rank == 1)
        ).mappings().one()
        points.append(
            _disbursement_chart_point(
                label,
                row["disbursement_count"],
                row["disbursement_volume"],
                snapshot_date=batch.snapshot_date,
                period_start=period_start,
                period_end=period_end,
                is_partial_period=is_partial_period,
            )
        )
    return MetricsChartRead(mode="GLOBAL_QUALITY_TREND", points=points)


@router.get("/outstanding-chart", response_model=MetricsChartRead)
def outstanding_chart(
    view: str = Query(default="agency", pattern="^(agency|global)$"),
    agency_id: str | None = None,
    agent_id: int | None = None,
    sector_ids: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    snapshot_batch_ids: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return GLP stock from the MCR snapshot selected for each chart point.

    Unlike the disbursement chart, stock never filters on DISBURSEMENT_DATE:
    every contract retained in the selected snapshot contributes
    ``PRINCIPAL_OUTSTANDING + TOTAL_PRINCIPAL_DUE_AMT`` exactly once.
    """
    _validate_same_month_period(date_from, date_to)
    reference_batch = _chart_reference_batch(
        db,
        user=user,
        agency_id=agency_id,
        agent_id=agent_id,
        date_to=date_to,
        snapshot_batch_ids=snapshot_batch_ids,
    )
    reference_month_start = (
        reference_batch.snapshot_date.replace(day=1) if reference_batch else _current_business_date().replace(day=1)
    )
    scope_filters = _scope_filters(
        db=db,
        user=user,
        agency_id=agency_id,
        agent_id=agent_id,
        sector_ids=normalize_sector_ids(sector_ids=sector_ids),
    )

    if view == "agency":
        if reference_batch is None:
            return MetricsChartRead(mode="GLOBAL_BY_AGENCY", points=[])
        rows_cte = _snapshot_outstanding_query(batch=reference_batch, scope_filters=scope_filters)
        rows = db.execute(
            select(
                rows_cte.c.agency_name.label("label"),
                func.count().label("contracts_count"),
                func.coalesce(func.sum(rows_cte.c.outstanding), 0).label("outstanding"),
            )
            .where(rows_cte.c.contract_rank == 1)
            .group_by(rows_cte.c.agency_name)
        ).mappings().all()
        points = sorted(
            (
                _outstanding_chart_point(
                    row["label"],
                    row["contracts_count"],
                    row["outstanding"],
                    snapshot_date=reference_batch.snapshot_date,
                    period_start=reference_month_start,
                    period_end=reference_batch.snapshot_date,
                    is_partial_period=reference_batch.snapshot_date < date(reference_batch.snapshot_date.year, reference_batch.snapshot_date.month, monthrange(reference_batch.snapshot_date.year, reference_batch.snapshot_date.month)[1]),
                )
                for row in rows
            ),
            key=lambda point: Decimal(str(point["outstanding"])),
            reverse=True,
        )
        return MetricsChartRead(mode="GLOBAL_BY_AGENCY", points=points)

    if reference_batch is None:
        return MetricsChartRead(mode="GLOBAL_QUALITY_TREND", points=[])
    selected_batches = _historical_snapshot_batches(db, before_month=reference_month_start)
    selected_batches.append(reference_batch)

    points: list[dict[str, object]] = []
    for batch in selected_batches:
        is_current_batch = batch.id == reference_batch.id
        label_date = batch.snapshot_date
        rows_cte = _snapshot_outstanding_query(batch=batch, scope_filters=scope_filters)
        row = db.execute(
            select(
                func.count().label("contracts_count"),
                func.coalesce(func.sum(rows_cte.c.outstanding), 0).label("outstanding"),
            ).where(rows_cte.c.contract_rank == 1)
        ).mappings().one()
        points.append(
            _outstanding_chart_point(
                f"{label_date.year:04d}-{label_date.month:02d}",
                row["contracts_count"],
                row["outstanding"],
                snapshot_date=batch.snapshot_date,
                period_start=(reference_month_start if is_current_batch else batch.snapshot_date.replace(day=1)),
                period_end=batch.snapshot_date,
                is_partial_period=is_current_batch,
            )
        )
    return MetricsChartRead(mode="GLOBAL_QUALITY_TREND", points=points)


def _normalized_contract_number(value: str) -> str:
    compact = "".join(str(value or "").split()).upper()
    while compact.endswith(".0"):
        compact = compact[:-2]
    return compact.rstrip(".")


def _scoped_loan_for_contract(db: Session, user: User, contract_no: str) -> LoanRaw:
    """Resolve one credit without exposing contracts outside the authenticated scope."""
    normalized_contract = _normalized_contract_number(contract_no)
    if not normalized_contract:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Numero de contrat invalide.")

    scope_filters = _scope_filters(db, user, None, None)
    loan = db.scalar(
        select(LoanRaw)
        .join(Agency, Agency.name == LoanRaw.agency_name)
        .join(Agent, _agent_join_condition())
        .where(LoanRaw.contract_no == normalized_contract, *scope_filters)
        .order_by(LoanRaw.snapshot_date.desc(), LoanRaw.id.desc())
        .limit(1)
    )
    if loan is None:
        # Do not reveal whether the contract exists outside the caller's scope.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contrat introuvable dans votre perimetre.")
    return loan


@router.get("/credit-details/{contract_no}")
def credit_details(
    contract_no: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return the current business fields of one scoped credit, read-only."""
    loan = _scoped_loan_for_contract(db, user, contract_no)
    glp = Decimal(str(loan.principal_outstanding or 0)) + Decimal(str(loan.principal_due or 0))
    return {
        "contract_no": loan.contract_no,
        "client_name": " ".join(value for value in [loan.client_name, loan.client_first_name] if value).strip() or None,
        "client_id": loan.client_id,
        "client_ncni": loan.client_ncni,
        "agency_name": loan.agency_name,
        "agent_name": loan.agent_name,
        "disbursement_date": loan.disbursement_date.isoformat() if loan.disbursement_date else None,
        "disbursement_amount": loan.disbursement_amount,
        "maturity_date": loan.maturity_date.isoformat() if loan.maturity_date else None,
        "teg_rate": loan.teg_rate,
        "glp": glp,
        "status": loan.status,
        "days_overdue": loan.days_overdue,
        "risk_band": loan.loan_credit_risk,
        "category_desc": loan.category_desc,
        "snapshot_date": loan.snapshot_date.isoformat() if loan.snapshot_date else None,
    }


@router.get("/payment-details/{contract_no}")
def payment_details(
    contract_no: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Read one contract's imported SCHEDULE rows after enforcing loan scope."""
    normalized_contract = _normalized_contract_number(contract_no)
    loan = _scoped_loan_for_contract(db, user, normalized_contract)

    normalized_account = func.upper(func.replace(func.trim(RestructuredScheduleRow.account_number), " ", ""))
    rows = db.scalars(
        select(RestructuredScheduleRow)
        .where(normalized_account == normalized_contract)
        .order_by(RestructuredScheduleRow.due_date.asc(), RestructuredScheduleRow.installment_no.asc())
    ).all()
    installments: list[dict[str, object]] = []
    paid_count = 0
    for row in rows:
        due = Decimal(str(row.principal_due or 0))
        paid = Decimal(str(row.principal_paid or 0))
        is_paid = due > 0 and abs(paid - due) < Decimal("0.01")
        is_partial = due > 0 and paid > 0 and not is_paid
        if is_paid:
            paid_count += 1
        payment_date = row.value_date if is_paid else None
        delay = (payment_date - row.due_date).days if payment_date and row.due_date else None
        installments.append({
            "installment_no": row.installment_no,
            "due_date": row.due_date.isoformat() if row.due_date else None,
            "payment_date": payment_date.isoformat() if payment_date else None,
            "delay_days": delay,
            "status": "PAID" if is_paid else "PARTIAL" if is_partial else "UNPAID",
        })
    last_due_date = next((row.due_date for row in reversed(rows) if row.due_date), None)
    duration_days = (last_due_date - loan.disbursement_date).days if last_due_date and loan.disbursement_date else None
    return {
        "contract_no": normalized_contract,
        "client_name": " ".join(value for value in [loan.client_name, loan.client_first_name] if value).strip() or None,
        "agency_name": loan.agency_name,
        "disbursement_date": loan.disbursement_date.isoformat() if loan.disbursement_date else None,
        "last_due_date": last_due_date.isoformat() if last_due_date else None,
        "duration_days": duration_days,
        "installments_total": len(rows),
        "installments_paid": paid_count,
        "installments_remaining": max(0, len(rows) - paid_count),
        "installments": installments,
    }


@router.get("/par-reduction", response_model=ParReductionRead)
def par_reduction(
    month: int | None = Query(default=None, ge=1, le=12),
    year: int | None = Query(default=None, ge=2000),
    agency_id: str | None = None,
    agent_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    today = date.today()
    selected_month = month or today.month
    selected_year = year or today.year
    scoped_agency, scoped_agent = resolve_reduction_scope(user, agency_id, agent_id)
    return compute_par_reduction(
        db,
        month=selected_month,
        year=selected_year,
        user=user,
        agency_id=scoped_agency,
        agent_id=scoped_agent,
    )


@router.get("/par-reduction/evolution")
def par_reduction_evolution(
    month: int | None = Query(default=None, ge=1, le=12),
    year: int | None = Query(default=None, ge=2000),
    agency_id: str | None = None,
    agent_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    today = date.today()
    selected_month = month or today.month
    selected_year = year or today.year
    scoped_agency, scoped_agent = resolve_reduction_scope(user, agency_id, agent_id)
    return compute_par_reduction_evolution(
        db,
        month=selected_month,
        year=selected_year,
        user=user,
        agency_id=scoped_agency,
        agent_id=scoped_agent,
    )


@router.get("/portfolio-performance", response_model=PortfolioDashboardRead)
def portfolio_performance(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.role != UserRole.PORTFOLIO_MANAGER:
        return PortfolioDashboardRead(
            has_target=False,
            has_bonus_rule=False,
            coverage_ratio=Decimal("0"),
            bonus_amount=Decimal("0"),
            details=[],
            message="This dashboard widget is available for portfolio managers only.",
        )

    if user.agency_id is None or user.agent_id is None:
        return PortfolioDashboardRead(
            has_target=False,
            has_bonus_rule=False,
            coverage_ratio=Decimal("0"),
            bonus_amount=Decimal("0"),
            details=[],
            message="Portfolio manager account is missing agency or agent assignment.",
        )
    scoped_agent = db.get(Agent, user.agent_id)
    if not scoped_agent:
        return PortfolioDashboardRead(
            has_target=False,
            has_bonus_rule=False,
            coverage_ratio=Decimal("0"),
            bonus_amount=Decimal("0"),
            details=[],
            message="Portfolio manager account has an unknown agent assignment.",
        )

    snapshot_date, scope_filter = _active_snapshot_scope(db)
    if snapshot_date is None or scope_filter is None:
        return PortfolioDashboardRead(
            has_target=False,
            has_bonus_rule=False,
            coverage_ratio=Decimal("0"),
            bonus_amount=Decimal("0"),
            details=[],
            message="No imported data available yet.",
        )

    target = db.scalar(
        select(Target).where(
            Target.target_type == TargetType.AGENT,
            Target.agency_id == user.agency_id,
            Target.agent_id == user.agent_id,
            Target.month == snapshot_date.month,
            Target.year == snapshot_date.year,
        )
    )

    if not target:
        return PortfolioDashboardRead(
            reference_month=snapshot_date.month,
            reference_year=snapshot_date.year,
            has_target=False,
            has_bonus_rule=False,
            coverage_ratio=Decimal("0"),
            bonus_amount=Decimal("0"),
            details=[],
            message="No agent objective is defined for the current period.",
        )

    realized = compute_objective_period_realizations(
        db=db,
        month=target.month,
        year=target.year,
        agency_id=None,
        agent_id=user.agent_id,
    )

    current_values = {
        "disbursement_count": Decimal(str(realized["disbursement_count"] or 0)),
        "disbursement_volume": Decimal(str(realized["disbursement_volume"] or 0)),
        "nb_clients": Decimal(str(realized["nb_clients"] or 0)),
        "outstanding": Decimal(str(realized["outstanding"] or 0)),
        "healthy_outstanding": Decimal(str(realized["healthy_outstanding"] or 0)),
        "par_0": Decimal(str(realized["par_0"] or 0)),
        "par_1_30": Decimal(str(realized["par_1_30"] or 0)),
        "par_31_60": Decimal(str(realized["par_31_60"] or 0)),
        "par_30": Decimal(str(realized["par_30"] or 0)),
    }
    current_values["par_30_rate"] = _safe_ratio(current_values["par_30"], current_values["outstanding"])
    current_values["healthy_rate"] = _safe_ratio(
        current_values["healthy_outstanding"], current_values["outstanding"]
    )
    current_values["par_0_rate"] = _safe_ratio(current_values["par_0"], current_values["outstanding"])
    current_values["par_1_30_rate"] = _safe_ratio(
        current_values["par_1_30"], current_values["outstanding"]
    )
    current_values["par_31_60_rate"] = _safe_ratio(
        current_values["par_31_60"], current_values["outstanding"]
    )

    target_values = {
        "target_disbursement_count": Decimal(str(target.target_disbursement_count or 0)),
        "target_nb_clients": Decimal(str(target.target_nb_clients or 0)),
        "target_disbursement": Decimal(str(target.target_disbursement or 0)),
        "target_outstanding": Decimal(str(target.target_outstanding or 0)),
        "target_par": Decimal(str(target.target_par or 0)),
        "target_healthy_outstanding": Decimal(str(target.target_healthy_outstanding or 0)),
        "target_par_0": Decimal(str(target.target_par_0 or 0)),
        "target_par_1_30": Decimal(str(target.target_par_1_30 or 0)),
        "target_par_31_60": Decimal(str(target.target_par_31_60 or 0)),
        "target_par_30": Decimal(str(target.target_par_30 or 0)),
    }

    previous_month_batch = resolve_previous_month_end_batch(
        db,
        month=target.month,
        year=target.year,
    )
    baseline_values: dict[str, Decimal] | None = None
    if previous_month_batch is not None:
        baseline_values = compute_objective_par_stock_for_batch(
            db,
            import_batch_id=previous_month_batch.id,
            agent_id=user.agent_id,
        )
        baseline_values["par_30_rate"] = _safe_ratio(
            baseline_values["par_30"], baseline_values["outstanding"]
        )

    details: list[PortfolioCoverageRead] = []
    coverage_components: list[Decimal] = []

    def add_detail(
        label: str,
        current_key: str,
        target_key: str,
        *,
        value_type: str = "AMOUNT",
    ):
        target_value = target_values[target_key]
        current_value = current_values[current_key]
        if target_value <= 0:
            return
        ratio = _safe_ratio(current_value, target_value)
        details.append(
            PortfolioCoverageRead(
                label=label,
                current_value=current_value,
                target_value=target_value,
                ratio=ratio,
                value_type=value_type,
            )
        )
        coverage_components.append(ratio)

    def add_par_detail(
        label: str,
        current_key: str,
        target_key: str,
        *,
        value_type: str = "AMOUNT",
    ):
        target_value = target_values[target_key]
        if target_value <= 0:
            return
        current_value = current_values[current_key]
        if baseline_values is None:
            details.append(
                PortfolioCoverageRead(
                    label=label,
                    current_value=current_value,
                    target_value=target_value,
                    ratio=Decimal("0"),
                    direction="LOWER_IS_BETTER",
                    value_type=value_type,
                    status="HISTORIQUE_M1_INDISPONIBLE",
                )
            )
            return

        baseline_value = baseline_values[current_key]
        calculation = _par_reduction_coverage(
            baseline_value,
            target_value,
            current_value,
        )
        ratio = calculation["ratio"]
        details.append(
            PortfolioCoverageRead(
                label=label,
                current_value=current_value,
                target_value=target_value,
                ratio=ratio if isinstance(ratio, Decimal) else Decimal("0"),
                direction="LOWER_IS_BETTER",
                value_type=value_type,
                baseline_value=baseline_value,
                realized_reduction=calculation["realized_reduction"],
                required_reduction=calculation["required_reduction"],
                remaining_reduction=calculation["remaining_reduction"],
                status=calculation["status"],
            )
        )
        if isinstance(ratio, Decimal):
            coverage_components.append(ratio)

    add_detail(
        "Nb decaissements", "disbursement_count", "target_disbursement_count", value_type="COUNT"
    )
    add_detail("Nb clients", "nb_clients", "target_nb_clients", value_type="COUNT")
    add_detail("Volume decaisse", "disbursement_volume", "target_disbursement")
    add_detail("Encours", "outstanding", "target_outstanding")
    add_detail("Encours sain", "healthy_outstanding", "target_healthy_outstanding")
    add_par_detail("PAR0", "par_0", "target_par_0")
    add_par_detail("PAR1-30", "par_1_30", "target_par_1_30")
    add_par_detail("PAR31-60", "par_31_60", "target_par_31_60")
    add_par_detail("PAR30", "par_30", "target_par_30")
    add_par_detail("PAR30 %", "par_30_rate", "target_par", value_type="RATIO")

    coverage_ratio = (
        (sum(coverage_components) / Decimal(str(len(coverage_components)))).quantize(Decimal("0.0001"))
        if coverage_components
        else Decimal("0")
    )

    settings = get_settings()
    if not settings.bonus_module_active:
        return PortfolioDashboardRead(
            reference_month=target.month,
            reference_year=target.year,
            has_target=True,
            has_bonus_rule=False,
            coverage_ratio=coverage_ratio,
            bonus_amount=Decimal("0"),
            details=details,
            message="Module Bonus en developpement dans cet environnement de test.",
        )

    active_rule = db.scalar(
        select(BonusRule).where(BonusRule.is_active.is_(True)).order_by(BonusRule.id.desc())
    )

    bonus_amount = Decimal("0")
    has_bonus_rule = active_rule is not None
    if active_rule:
        expression = (active_rule.formula or {}).get("expression")
        if expression:
            try:
                variables = {**current_values, **target_values}
                bonus_amount = max(
                    evaluate_bonus_expression(expression, variables).quantize(Decimal("0.01")),
                    Decimal("0"),
                )
            except ValueError:
                bonus_amount = Decimal("0")

    return PortfolioDashboardRead(
        reference_month=target.month,
        reference_year=target.year,
        has_target=True,
        has_bonus_rule=has_bonus_rule,
        coverage_ratio=coverage_ratio,
        bonus_amount=bonus_amount,
        details=details,
        message=None if has_bonus_rule else "No active bonus formula configured by admin.",
    )
