from __future__ import annotations

from datetime import date, datetime, timezone
import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, pagination, require_module_visible, require_roles
from app.db.session import get_db
from app.models.entities import User
from app.models.enums import UserRole
from app.schemas.common import Page
from app.schemas.domain import MetricsChartRead
from app.schemas.restructured import (
    FirstInstallmentUnpaidRead,
    OrphanedPortfolioRead,
    RestructuredChartRead,
    RestructuredContractDetailRead,
    RestructuredDashboardKpiRead,
)
from app.services.first_installment_unpaid import (
    build_first_installment_unpaid_export,
    get_first_installment_unpaid_report,
)
from app.services.restructured_dashboard import (
    build_restructured_contracts_export,
    get_restructured_consecutive_chart,
    get_restructured_dashboard_kpis,
    get_restructured_quality_chart,
    list_restructured_contracts,
)
from app.services.orphaned_portfolio import build_orphaned_export, get_orphaned_portfolio

router = APIRouter(
    prefix="/credits-restructures",
    tags=["credits-restructures"],
)
logger = logging.getLogger(__name__)

ORPHANED_PORTFOLIO_ROLES = [
    UserRole.SUPER_ADMIN,
    UserRole.ADMIN,
    UserRole.REGIONAL_MANAGER_NORD,
    UserRole.REGIONAL_MANAGER_SUD,
]

FIRST_INSTALLMENT_UNPAID_ROLES = ORPHANED_PORTFOLIO_ROLES


def _family_param(family: str | None) -> str:
    if str(family or "").lower() == "all":
        return "all"
    return "consolidated" if str(family or "").lower() == "consolidated" else "restructured"


@router.get(
    "/kpis",
    response_model=RestructuredDashboardKpiRead,
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER, UserRole.AGENCY_MANAGER, UserRole.PORTFOLIO_MANAGER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD]))],
)
def restructured_kpis(
    family: str = Query(default="restructured"),
    agency_id: str | None = None,
    agent_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    snapshot_batch_ids: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return get_restructured_dashboard_kpis(
        db,
        user,
        family=_family_param(family),
        agency_id=agency_id,
        agent_id=agent_id,
        date_from=date_from,
        date_to=date_to,
        snapshot_batch_ids=snapshot_batch_ids,
    )


@router.get(
    "/orphelines",
    response_model=OrphanedPortfolioRead,
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_module_visible("orphaned")), Depends(require_roles(ORPHANED_PORTFOLIO_ROLES))],
)
def orphaned_portfolio(
    agency_id: str | None = None,
    agent_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    category: str | None = None,
    risk_band: str | None = None,
    old_gp: str | None = None,
    agency: str | None = None,
    origin: str | None = None,
    disbursement_year: str | None = None,
    disbursement_month: str | None = None,
    disbursement_amount_band: str | None = None,
    q: str | None = Query(default=None, min_length=1),
    page: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    limit, offset = page
    return get_orphaned_portfolio(
        db,
        user,
        agency_id=agency_id,
        agent_id=agent_id,
        date_from=date_from,
        date_to=date_to,
        category=category,
        risk_band=risk_band,
        old_gp=old_gp,
        agency=agency,
        origin=origin,
        disbursement_year=disbursement_year,
        disbursement_month=disbursement_month,
        disbursement_amount_band=disbursement_amount_band,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/orphelines/export.xlsx",
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_module_visible("orphaned")), Depends(require_roles(ORPHANED_PORTFOLIO_ROLES))],
)
def export_orphaned_portfolio_excel(
    agency_id: str | None = None,
    agent_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    category: str | None = None,
    risk_band: str | None = None,
    old_gp: str | None = None,
    agency: str | None = None,
    origin: str | None = None,
    disbursement_year: str | None = None,
    disbursement_month: str | None = None,
    disbursement_amount_band: str | None = None,
    q: str | None = Query(default=None, min_length=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    payload = build_orphaned_export(
        db,
        user,
        agency_id=agency_id,
        agent_id=agent_id,
        date_from=date_from,
        date_to=date_to,
        category=category,
        risk_band=risk_band,
        old_gp=old_gp,
        agency=agency,
        origin=origin,
        disbursement_year=disbursement_year,
        disbursement_month=disbursement_month,
        disbursement_amount_band=disbursement_amount_band,
        q=q,
    )
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M")
    file_name = quote(f"credits_orphelins_{timestamp}.xlsx")
    return StreamingResponse(
        iter([payload]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{file_name}"},
    )


@router.get(
    "/premiere-echeance-impayee",
    response_model=FirstInstallmentUnpaidRead,
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_roles(FIRST_INSTALLMENT_UNPAID_ROLES))],
)
def first_installment_unpaid(
    agency_id: str | None = None,
    agency: str | None = None,
    agent: str | None = None,
    status: str | None = None,
    payment_type: str | None = None,
    amount_band: str | None = None,
    region: str | None = None,
    unpaid_min: int | None = Query(default=None, ge=0),
    q: str | None = Query(default=None, min_length=1),
    page: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    limit, offset = page
    return get_first_installment_unpaid_report(
        db, user, agency_id=agency_id, agency=agency, agent=agent, status=status,
        payment_type=payment_type, amount_band=amount_band, region=region,
        unpaid_min=unpaid_min, q=q, limit=limit, offset=offset,
    )


@router.get(
    "/premiere-echeance-impayee/export.xlsx",
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_roles(FIRST_INSTALLMENT_UNPAID_ROLES))],
)
def export_first_installment_unpaid_excel(
    agency_id: str | None = None,
    agency: str | None = None,
    agent: str | None = None,
    status: str | None = None,
    payment_type: str | None = None,
    amount_band: str | None = None,
    region: str | None = None,
    unpaid_min: int | None = Query(default=None, ge=0),
    q: str | None = Query(default=None, min_length=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    payload = build_first_installment_unpaid_export(
        db, user, agency_id=agency_id, agency=agency, agent=agent, status=status,
        payment_type=payment_type, amount_band=amount_band, region=region,
        unpaid_min=unpaid_min, q=q,
    )
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M")
    file_name = quote(f"premiere_echeance_impayee_{timestamp}.xlsx")
    return StreamingResponse(
        iter([payload]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{file_name}"},
    )
@router.get(
    "/charts/quality-by-agency",
    response_model=MetricsChartRead,
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER, UserRole.AGENCY_MANAGER, UserRole.PORTFOLIO_MANAGER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD]))],
)
def restructured_quality_chart(
    family: str = Query(default="restructured"),
    agency_id: str | None = None,
    agent_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    snapshot_batch_ids: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return get_restructured_quality_chart(
        db,
        user,
        family=_family_param(family),
        agency_id=agency_id,
        agent_id=agent_id,
        date_from=date_from,
        date_to=date_to,
        snapshot_batch_ids=snapshot_batch_ids,
    )

@router.get(
    "/charts/repartition-consecutives",
    response_model=RestructuredChartRead,
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER, UserRole.AGENCY_MANAGER, UserRole.PORTFOLIO_MANAGER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD]))],
)
def restructured_consecutive_chart(
    family: str = Query(default="restructured"),
    agency_id: str | None = None,
    agent_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    snapshot_batch_ids: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return get_restructured_consecutive_chart(
        db,
        user,
        family=_family_param(family),
        agency_id=agency_id,
        agent_id=agent_id,
        date_from=date_from,
        date_to=date_to,
        snapshot_batch_ids=snapshot_batch_ids,
    )


@router.get(
    "/contrats",
    response_model=Page[RestructuredContractDetailRead],
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER, UserRole.AGENCY_MANAGER, UserRole.PORTFOLIO_MANAGER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD]))],
)
def restructured_contracts(
    family: str = Query(default="restructured"),
    agency_id: str | None = None,
    agent_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    snapshot_batch_ids: str | None = None,
    q: str | None = Query(default=None, min_length=1),
    closure_status: str | None = None,
    consecutive_bucket: str | None = None,
    anomaly: str | None = None,
    paid_last_four: str | None = None,
    sort_key: str | None = None,
    sort_direction: str | None = None,
    page: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    limit, offset = page
    return list_restructured_contracts(
        db,
        user,
        family=_family_param(family),
        agency_id=agency_id,
        agent_id=agent_id,
        date_from=date_from,
        date_to=date_to,
        snapshot_batch_ids=snapshot_batch_ids,
        q=q,
        closure_status=closure_status,
        consecutive_bucket=consecutive_bucket,
        anomaly=anomaly,
        paid_last_four=paid_last_four,
        sort_key=sort_key,
        sort_direction=sort_direction,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/contrats/export.xlsx",
    dependencies=[Depends(require_module_visible("restructured")), Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER, UserRole.AGENCY_MANAGER, UserRole.PORTFOLIO_MANAGER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD]))],
)
def export_restructured_contracts_excel(
    family: str = Query(default="restructured"),
    agency_id: str | None = None,
    agent_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    snapshot_batch_ids: str | None = None,
    q: str | None = Query(default=None, min_length=1),
    closure_status: str | None = None,
    consecutive_bucket: str | None = None,
    anomaly: str | None = None,
    paid_last_four: str | None = None,
    sort_key: str | None = None,
    sort_direction: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    family_value = _family_param(family)
    logger.info(
        "restructured_contracts_export_endpoint family=%s role=%s agency_id=%s agent_id=%s date_from=%s date_to=%s snapshots=%s q=%s sort_key=%s sort_direction=%s",
        family_value,
        getattr(user, "role", None),
        agency_id,
        agent_id,
        date_from,
        date_to,
        snapshot_batch_ids,
        q,
        sort_key,
        sort_direction,
    )
    buffer = build_restructured_contracts_export(
        db,
        user,
        family=family_value,
        agency_id=agency_id,
        agent_id=agent_id,
        date_from=date_from,
        date_to=date_to,
        snapshot_batch_ids=snapshot_batch_ids,
        q=q,
        closure_status=closure_status,
        consecutive_bucket=consecutive_bucket,
        anomaly=anomaly,
        paid_last_four=paid_last_four,
        sort_key=sort_key,
        sort_direction=sort_direction,
    )
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M")
    prefix = "detail_contrats_consolides" if family_value == "consolidated" else "detail_contrats_restructures"
    file_name = quote(f"{prefix}_{timestamp}.xlsx")
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{file_name}"},
    )
