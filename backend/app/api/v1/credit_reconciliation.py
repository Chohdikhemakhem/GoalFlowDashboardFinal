from __future__ import annotations

from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.enums import UserRole
from app.schemas.credit_reconciliation import CreditReconciliationBatchRead, CreditReconciliationResponse
from app.services.credit_assignment_reconciliation import CATEGORIES, build_credit_assignment_reconciliation, list_reconciliation_batches


router = APIRouter(prefix="/credit-reconciliation", tags=["credit-reconciliation"])
AUDIT_ROLES = [UserRole.SUPER_ADMIN, UserRole.SUPPORT]


@router.get(
    "/batches",
    response_model=list[CreditReconciliationBatchRead],
    dependencies=[Depends(require_roles(AUDIT_ROLES))],
)
def get_credit_reconciliation_batches(db: Session = Depends(get_db)):
    return list_reconciliation_batches(db)


def _filters(
    current_batch_id: int | None,
    reference_batch_id: int | None,
    category: str | None,
    q: str | None,
    agency: str | None,
    previous_agent: str | None,
    current_agent: str | None,
    offset: int,
    limit: int,
) -> dict:
    if category and category not in CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "invalid_reconciliation_category", "message": "Catégorie de rapprochement inconnue."},
        )
    return {
        "current_batch_id": current_batch_id,
        "reference_batch_id": reference_batch_id,
        "category": category,
        "q": q,
        "agency": agency,
        "previous_agent": previous_agent,
        "current_agent": current_agent,
        "offset": offset,
        "limit": limit,
    }


@router.get(
    "/preview",
    response_model=CreditReconciliationResponse,
    dependencies=[Depends(require_roles(AUDIT_ROLES))],
)
def preview_credit_reconciliation(
    current_batch_id: int | None = None,
    reference_batch_id: int | None = None,
    category: str | None = None,
    q: str | None = None,
    agency: str | None = None,
    previous_agent: str | None = None,
    current_agent: str | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return build_credit_assignment_reconciliation(db, **_filters(
        current_batch_id, reference_batch_id, category, q, agency, previous_agent, current_agent, offset, limit,
    ))


def _flatten(item: dict) -> list:
    previous = item.get("previous") or {}
    current = item.get("current") or {}
    application = item.get("application") or {}
    return [
        item.get("contract_no"),
        item.get("category"),
        previous.get("agent_name"),
        previous.get("agency_name"),
        current.get("agent_name"),
        current.get("agency_name"),
        application.get("agent_name"),
        application.get("agency_name"),
        ", ".join(str(value) for value in item.get("current_agent_ids", [])),
        item.get("application_assignment_mismatch"),
        item.get("correction_eligible"),
        item.get("reason"),
    ]


@router.get(
    "/export.xlsx",
    dependencies=[Depends(require_roles(AUDIT_ROLES))],
)
def export_credit_reconciliation(
    current_batch_id: int | None = None,
    reference_batch_id: int | None = None,
    category: str | None = None,
    q: str | None = None,
    agency: str | None = None,
    previous_agent: str | None = None,
    current_agent: str | None = None,
    db: Session = Depends(get_db),
):
    result = build_credit_assignment_reconciliation(db, **_filters(
        current_batch_id, reference_batch_id, category, q, agency, previous_agent, current_agent, 0, 50000,
    ))
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Affectations crédits"
    headers = [
        "CONTRACT_NO", "Catégorie", "GP précédent", "Agence précédente", "GP actuel MCR", "Agence actuelle MCR",
        "GP application", "Agence application", "Agent IDs candidats", "Écart application/MCR", "Correction éligible", "Diagnostic",
    ]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for item in result["items"]:
        sheet.append(_flatten(item))
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    widths = [18, 32, 28, 24, 28, 24, 28, 24, 18, 20, 18, 60]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[chr(64 + index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    current_id = result.get("current_batch", {}).get("id", "unknown") if result.get("current_batch") else "unknown"
    reference_id = result.get("reference_batch", {}).get("id", "unknown") if result.get("reference_batch") else "unknown"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="credit_assignment_reconciliation_{current_id}_{reference_id}.xlsx"'},
    )
