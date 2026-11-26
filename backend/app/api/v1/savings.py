from __future__ import annotations

from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from openpyxl.cell import WriteOnlyCell
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, pagination, require_module_visible, require_roles
from app.db.session import get_db
from app.models.entities import User
from app.models.enums import UserRole
from app.services.savings_accounts import client_accounts, client_page, iter_saving_account_export_rows, savings_summary

VIEW_ROLES = [
    UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER, UserRole.AGENCY_MANAGER,
    UserRole.PORTFOLIO_MANAGER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD,
]
router = APIRouter(
    prefix="/savings",
    tags=["savings"],
    dependencies=[Depends(require_module_visible("dashboard"))],
)


@router.get("/summary", dependencies=[Depends(require_roles(VIEW_ROLES))])
def get_summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return savings_summary(db, user)


@router.get("/clients", dependencies=[Depends(require_roles(VIEW_ROLES))])
def get_clients(
    q: str | None = Query(default=None), agency_id: int | None = None, agent_id: int | None = None,
    sort: str = Query(default="balance_desc", pattern="^(balance_desc|balance_asc)$"),
    page: tuple[int, int] = Depends(pagination), db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    limit, offset = page
    return client_page(db, user, q=q, agency_id=agency_id, agent_id=agent_id, sort=sort, limit=limit, offset=offset)


@router.get("/clients/{client_number}", dependencies=[Depends(require_roles(VIEW_ROLES))])
def get_client_accounts(client_number: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    result = client_accounts(db, user, client_number)
    if not result["items"]:
        raise HTTPException(status_code=404, detail={"code": "saving_client_not_found", "message": "Client sans compte interne accessible"})
    return result


@router.get("/export.xlsx", dependencies=[Depends(require_roles(VIEW_ROLES))])
def export_clients(
    detail: bool = False, q: str | None = None, agency_id: int | None = None, agent_id: int | None = None,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    # The detailed export can contain tens of thousands of accounts.  Write
    # it as a stream so neither the query result nor workbook cells are kept
    # in memory as one large list.
    workbook = Workbook(write_only=detail)
    sheet = workbook.create_sheet("Comptes internes") if detail else workbook.active
    if not detail:
        sheet.title = "Comptes internes"
    if detail:
        detail_fields = [
            ("account_number", "Compte"), ("bound_account", "Compte lie"), ("outstanding_principal", "Solde compte"),
            ("average_outstanding_amount", "Solde moyen"), ("last_movement_date", "Dernier mouvement"),
            ("last_movement_amount", "Montant mouvement"), ("cumulative_debit_mvt", "Cumul debit"),
            ("cumulative_credit_mvt", "Cumul credit"), ("cumulative_mvt", "Cumul mouvements"),
            ("interests_accrued", "Interets courus"), ("total_interest_amount", "Interets totaux"),
            ("term_deposit_status", "Statut DAT"), ("term_deposit_maturity_date", "Echeance DAT"),
            ("currency", "Devise"), ("saving_rate", "Taux"), ("delivery_point", "Point de distribution"),
            ("dao", "DAO source"), ("dao_name", "DAO Name source"), ("customer_dao", "Customer DAO source"),
            ("agency_name", "Agence reconnue"), ("agent_name", "GP reconnu"), ("match_status", "Statut rapprochement"),
        ]
        headers = ["Numero client", *[label for _, label in detail_fields]]
        sheet.freeze_panes = "A2"
        sheet.append([
            _bold_write_only_cell(sheet, header)
            for header in headers
        ])
        # This is intentionally not based on client_page(): its 500-row cap is
        # appropriate for a UI table but would truncate an operational export.
        for account in iter_saving_account_export_rows(
            db, user, q=q, agency_id=agency_id, agent_id=agent_id,
        ):
            sheet.append([account["client_number"], *[account.get(field) for field, _ in detail_fields]])
    else:
        # The client-summary export retains its established operational cap.
        # Detailed accounts use the unpaged iterator above.
        page = client_page(db, user, q=q, agency_id=agency_id, agent_id=agent_id, sort="balance_desc", limit=50000, offset=0)
        sheet.append(["Numero client", "Nom client", "Agence", "GP", "Nombre de comptes", "Solde total"])
        for client in page["items"]:
            sheet.append([client["client_number"], " ".join(filter(None, [client.get("client_name"), client.get("client_first_name")])), client.get("agency_name"), client.get("agent_name"), client["account_count"], client["total_balance"]])
        for cell in sheet[1]:
            cell.font = cell.font.copy(bold=True)
        for column in sheet.columns:
            sheet.column_dimensions[column[0].column_letter].width = min(34, max(12, max(len(str(item.value or "")) for item in column) + 2))
    output = BytesIO(); workbook.save(output); output.seek(0)
    name = "comptes_internes_detail.xlsx" if detail else "comptes_internes_clients.xlsx"
    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment; filename={name}"})


def _bold_write_only_cell(sheet, value: str) -> WriteOnlyCell:
    cell = WriteOnlyCell(sheet, value=value)
    cell.font = Font(bold=True)
    return cell
