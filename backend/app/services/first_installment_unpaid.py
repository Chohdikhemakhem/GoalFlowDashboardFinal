"""Read-only report for loans with an unpaid first real instalment.

The rules deliberately mirror ``rapport_echeances_impayees.py``.  This
module is the single source for the API, KPIs and Excel export; it does not
write to MCR or Schedule tables.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
import re
import unicodedata
from io import BytesIO
from threading import Lock

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.models.entities import Agency, ImportBatch, LoanRaw, RestructuredScheduleRow, User
from app.models.enums import ImportBatchType
from app.services.data_scope import REGION_NORD_AGENCIES, custom_agency_name_scope_condition, get_user_data_scope, region_scope_condition
from app.services.selection import normalize_agency_ids


# The Schedule calculation is invariant while the CURRENT_STATE and Schedule
# import timestamps are unchanged.  Cache only this read-only intermediate
# result; filters, KPIs and pagination are recomputed from it per request.
_REPORT_CACHE: dict[tuple, list[dict]] = {}
_REPORT_CACHE_LOCK = Lock()


def _key(value: object) -> str:
    """Exact normalisation only: case, surrounding/internal whitespace, .0."""
    value = re.sub(r"\s+", "", str(value or "").upper())
    return re.sub(r"\.0+$", "", value)


def _number(value: object) -> Decimal:
    if value is None or value == "":
        return Decimal("0")
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _is_grace(row: object) -> bool:
    return _number(getattr(row, "interest_due", None)) == 0 and _number(getattr(row, "principal_due", None)) == 0


def _is_paid(row: object) -> bool:
    return bool(getattr(row, "all_paid", False))


def _payment_type(rows: list[object]) -> str:
    interest_only = 0
    for row in rows:
        if _is_grace(row):
            continue
        interest_due = _number(getattr(row, "interest_due", None))
        principal_due = _number(getattr(row, "principal_due", None))
        if interest_due != 0 and principal_due == 0:
            interest_only += 1
        elif principal_due != 0:
            if interest_only > 3:
                return "Flexible"
            interest_only = 0
        else:
            interest_only = 0
    return "Paiement mensuel"


def _region(agency_name: str | None, known_agencies: set[str]) -> str:
    normalised = _normalise_text(agency_name)
    if normalised in {_normalise_text(value) for value in REGION_NORD_AGENCIES}:
        return "Nord"
    return "Sud" if normalised in known_agencies else "À confirmer"


def _normalise_text(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).replace("\xa0", " ")
    return re.sub(r"[^A-Z0-9]+", "", "".join(char for char in text if not unicodedata.combining(char)).upper())


def _latest_current_batch(db: Session) -> ImportBatch | None:
    has_loans = select(LoanRaw.id).where(LoanRaw.import_batch_id == ImportBatch.id).exists()
    return db.scalar(
        select(ImportBatch)
        .where(ImportBatch.batch_type == ImportBatchType.CURRENT_STATE, has_loans)
        .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
        .limit(1)
    )


def _scoped_loans(db: Session, user: User, current_batch: ImportBatch, agency_id: str | None) -> list[LoanRaw]:
    statement = select(
        LoanRaw.contract_no,
        LoanRaw.agency_name,
        LoanRaw.agent_name,
        LoanRaw.client_first_name,
        LoanRaw.client_name,
        LoanRaw.client_id,
        LoanRaw.disbursement_date,
        LoanRaw.disbursement_amount,
        LoanRaw.principal_outstanding,
        LoanRaw.principal_due,
        LoanRaw.category_desc,
        LoanRaw.total_overdue_days,
        LoanRaw.days_overdue,
    ).where(LoanRaw.import_batch_id == current_batch.id)
    scope = get_user_data_scope(user)
    if scope.region is not None:
        statement = statement.where(region_scope_condition(LoanRaw.agency_name, scope.region))
    custom_profile_condition = custom_agency_name_scope_condition(LoanRaw.agency_name, scope)
    if custom_profile_condition is not None:
        statement = statement.where(custom_profile_condition)
    selected_ids = normalize_agency_ids(agency_id=agency_id)
    if selected_ids:
        names = db.scalars(select(Agency.name).where(Agency.id.in_(selected_ids))).all()
        if len(names) != len(selected_ids):
            return []
        statement = statement.where(LoanRaw.agency_name.in_(names))
    return list(db.execute(statement).all())


def _schedule_account_filter(account_values: set[str], trimmed_values: set[str]):
    return (
        RestructuredScheduleRow.account_number.in_(account_values)
        | func.trim(RestructuredScheduleRow.account_number).in_(trimmed_values)
    )


def analyse_first_installments(loans: list[LoanRaw], schedule_rows: list[RestructuredScheduleRow], *, today: date, known_agencies: set[str]) -> list[dict]:
    """Pure business calculation shared by all delivery channels."""
    schedules: dict[str, dict[int, RestructuredScheduleRow]] = defaultdict(dict)
    for row in schedule_rows:
        contract_key = _key(row.account_number)
        if not contract_key:
            continue
        previous = schedules[contract_key].get(row.installment_no)
        if previous is None or row.id > previous.id:
            schedules[contract_key][row.installment_no] = row

    results: list[dict] = []
    emitted: set[str] = set()
    for loan in loans:
        contract_key = _key(loan.contract_no)
        if not contract_key or contract_key in emitted:
            continue
        emitted.add(contract_key)
        instalments = sorted(schedules.get(contract_key, {}).values(), key=lambda item: (item.installment_no, item.due_date or date.max))
        if not instalments:
            continue
        first_real = next((item for item in instalments if not _is_grace(item)), None)
        if first_real is None or first_real.due_date is None or first_real.due_date >= today or _is_paid(first_real):
            continue
        status = "Impayé" if _number(first_real.principal_paid) == 0 and _number(first_real.interest_paid) == 0 else "Partiellement payé"
        unpaid_count = sum(
            1
            for item in instalments
            if item.installment_no >= first_real.installment_no
            and not _is_grace(item)
            and item.due_date is not None
            and item.due_date < today
            and not _is_paid(item)
        )
        disbursement = _number(loan.disbursement_amount)
        glp = _number(loan.principal_outstanding) + _number(loan.principal_due)
        results.append({
            "agency_name": loan.agency_name or "À confirmer",
            "agent_name": loan.agent_name or "À confirmer",
            "contract_no": loan.contract_no,
            "client_name": " ".join(part for part in [loan.client_first_name, loan.client_name] if part).strip() or "À confirmer",
            "customer_id": loan.client_id or "À confirmer",
            "disbursement_date": loan.disbursement_date,
            "mob": loan.disbursement_date.month if loan.disbursement_date else None,
            "yob": loan.disbursement_date.year if loan.disbursement_date else None,
            "disbursement_amount": disbursement,
            "amount_band": "< 20 000 DT" if disbursement < Decimal("20000") else "≥ 20 000 DT",
            "glp": glp,
            "category_desc": loan.category_desc,
            "days_overdue": int(loan.total_overdue_days if loan.total_overdue_days is not None else loan.days_overdue or 0),
            "first_due_date": first_real.due_date,
            "unpaid_installments_count": unpaid_count,
            "status": status,
            "payment_type": _payment_type(instalments),
            "region": _region(loan.agency_name, known_agencies),
        })
    return results


def _filter(rows: list[dict], *, q: str | None, agency: str | None, agent: str | None, status: str | None, payment_type: str | None, amount_band: str | None, region: str | None, unpaid_min: int | None) -> list[dict]:
    term = str(q or "").strip().casefold()
    result = []
    for row in rows:
        if agency and row["agency_name"] != agency:
            continue
        if agent and row["agent_name"] != agent:
            continue
        if status and row["status"] != status:
            continue
        if payment_type and row["payment_type"] != payment_type:
            continue
        if amount_band and row["amount_band"] != amount_band:
            continue
        if region and row["region"] != region:
            continue
        if unpaid_min is not None and row["unpaid_installments_count"] < unpaid_min:
            continue
        if term and term not in " ".join(str(row.get(key) or "") for key in ("contract_no", "client_name", "customer_id", "agent_name")).casefold():
            continue
        result.append(row)
    return result


def _groups(rows: list[dict], key: str) -> list[dict]:
    counts = Counter(str(row.get(key) or "À confirmer") for row in rows)
    return [{"label": label, "value": value} for label, value in sorted(counts.items())]


def _kpis(rows: list[dict]) -> dict:
    return {
        "total_contracts": len(rows),
        "total_glp": sum((row["glp"] for row in rows), Decimal("0")),
        "total_disbursement_amount": sum((row["disbursement_amount"] for row in rows), Decimal("0")),
        "unpaid_first_due": sum(row["status"] == "Impayé" for row in rows),
        "partial_first_due": sum(row["status"] == "Partiellement payé" for row in rows),
        "flexible_contracts": sum(row["payment_type"] == "Flexible" for row in rows),
        "monthly_contracts": sum(row["payment_type"] == "Paiement mensuel" for row in rows),
        "total_unpaid_installments": sum(row["unpaid_installments_count"] for row in rows),
    }


def get_first_installment_unpaid_report(
    db: Session, user: User, *, agency_id: str | None = None, agency: str | None = None,
    agent: str | None = None, status: str | None = None, payment_type: str | None = None,
    amount_band: str | None = None, region: str | None = None, unpaid_min: int | None = None,
    q: str | None = None, limit: int = 50, offset: int = 0, today: date | None = None,
) -> dict:
    current_batch = _latest_current_batch(db)
    schedule_imported_at = db.scalar(select(func.max(RestructuredScheduleRow.imported_at)))
    if current_batch is None:
        return _empty("NO_CURRENT_STATE", "Aucun CURRENT_STATE valide et non vide n'est disponible.", limit, offset)
    if schedule_imported_at is None:
        return _empty("NO_SCHEDULE", "Aucune donnée Schedule n'est disponible.", limit, offset, current_batch=current_batch)
    report_day = today or date.today()
    scope = get_user_data_scope(user)
    cache_key = (id(db.bind), current_batch.id, schedule_imported_at, report_day, scope.region.value if scope.region else None, tuple(sorted(scope.custom_agency_ids)), agency_id or "")
    with _REPORT_CACHE_LOCK:
        rows = _REPORT_CACHE.get(cache_key)
    if rows is None:
        loans = _scoped_loans(db, user, current_batch, agency_id)
        contract_keys = {_key(loan.contract_no) for loan in loans if _key(loan.contract_no)}
        contract_values = {str(loan.contract_no) for loan in loans if loan.contract_no}
        trimmed_values = {value.strip() for value in contract_values}
        if not contract_values:
            eligible_keys = set()
        else:
            first_installments = (
                select(
                    RestructuredScheduleRow.account_number.label("account_number"),
                    func.min(RestructuredScheduleRow.installment_no).label("installment_no"),
                )
                .where(
                    _schedule_account_filter(contract_values | trimmed_values, trimmed_values),
                    (RestructuredScheduleRow.interest_due != 0)
                    | (RestructuredScheduleRow.principal_due != 0),
                )
                .group_by(RestructuredScheduleRow.account_number)
                .subquery()
            )
            first_rows = db.execute(
                select(RestructuredScheduleRow.account_number)
                .join(
                    first_installments,
                    and_(
                        RestructuredScheduleRow.account_number == first_installments.c.account_number,
                        RestructuredScheduleRow.installment_no == first_installments.c.installment_no,
                    ),
                )
                .where(
                    RestructuredScheduleRow.due_date < report_day,
                    RestructuredScheduleRow.all_paid.is_not(True),
                )
            ).all()
            eligible_keys = {
                _key(row.account_number)
                for row in first_rows
                if _key(row.account_number) in contract_keys
            }

        candidate_loans = [loan for loan in loans if _key(loan.contract_no) in eligible_keys]
        candidate_values = {str(loan.contract_no) for loan in candidate_loans if loan.contract_no}
        candidate_trimmed_values = {value.strip() for value in candidate_values}
        if candidate_values:
            schedule_rows = list(db.execute(
                select(
                    RestructuredScheduleRow.id,
                    RestructuredScheduleRow.account_number,
                    RestructuredScheduleRow.installment_no,
                    RestructuredScheduleRow.due_date,
                    RestructuredScheduleRow.interest_due,
                    RestructuredScheduleRow.principal_due,
                    RestructuredScheduleRow.principal_paid,
                    RestructuredScheduleRow.interest_paid,
                    RestructuredScheduleRow.all_paid,
                ).where(
                    _schedule_account_filter(candidate_values | candidate_trimmed_values, candidate_trimmed_values)
                )
            ).all())
            schedule_rows = [row for row in schedule_rows if _key(row.account_number) in eligible_keys]
        else:
            schedule_rows = []
        known_agencies = {_normalise_text(name) for name in db.scalars(select(Agency.name)).all()}
        rows = analyse_first_installments(candidate_loans, schedule_rows, today=report_day, known_agencies=known_agencies)
        with _REPORT_CACHE_LOCK:
            if len(_REPORT_CACHE) >= 32:
                _REPORT_CACHE.clear()
            _REPORT_CACHE[cache_key] = rows
    filtered = _filter(rows, q=q, agency=agency, agent=agent, status=status, payment_type=payment_type, amount_band=amount_band, region=region, unpaid_min=unpaid_min)
    filtered.sort(key=lambda row: (-row["unpaid_installments_count"], row["first_due_date"], row["contract_no"]))
    warning = None
    if schedule_imported_at and current_batch.imported_at and schedule_imported_at < current_batch.imported_at:
        warning = "Le dernier import Schedule est antérieur au CURRENT_STATE utilisé ; la cohérence des périodes est à confirmer."
    return {
        "status": "READY", "message": "Calculé en lecture seule à partir du dernier CURRENT_STATE et du Schedule importé.",
        "source_warning": warning, "current_snapshot_date": current_batch.snapshot_date,
        "mcr_imported_at": current_batch.imported_at, "schedule_imported_at": schedule_imported_at,
        "kpis": _kpis(filtered), "groups": {"status": _groups(filtered, "status"), "payment_type": _groups(filtered, "payment_type"), "region": _groups(filtered, "region"), "agency": _groups(filtered, "agency_name")},
        "filters": {"agencies": sorted({row["agency_name"] for row in rows}), "agents": sorted({row["agent_name"] for row in rows})},
        "items": filtered[offset:offset + limit], "total": len(filtered), "limit": limit, "offset": offset,
    }


def _empty(status: str, message: str, limit: int, offset: int, current_batch: ImportBatch | None = None) -> dict:
    return {"status": status, "message": message, "source_warning": None, "current_snapshot_date": current_batch.snapshot_date if current_batch else None, "mcr_imported_at": current_batch.imported_at if current_batch else None, "schedule_imported_at": None, "kpis": _kpis([]), "groups": {"status": [], "payment_type": [], "region": [], "agency": []}, "filters": {"agencies": [], "agents": []}, "items": [], "total": 0, "limit": limit, "offset": offset}


_EXPORT_HEADERS = [
    ("agency_name", "Nom Agence"), ("agent_name", "DAO_NAME"), ("contract_no", "CONTRACT_NO"),
    ("client_name", "Client"), ("customer_id", "CustomerID"), ("disbursement_date", "DISBURSEMENT_DATE"),
    ("mob", "MOB"), ("yob", "YOB"), ("disbursement_amount", "DISBURSEMENT_AMOUNT"),
    ("amount_band", "Tranche"), ("glp", "GLP"), ("category_desc", "CATEGORY_DESC"),
    ("days_overdue", "TOTAL_CUR_NO_OF_DAYS_OVERDUE"), ("first_due_date", "Date de première échéance"),
    ("unpaid_installments_count", "Nombre des échéances impayées"), ("status", "Statut"), ("payment_type", "Type"),
]


def build_first_installment_unpaid_export(db: Session, user: User, **params) -> bytes:
    report = get_first_installment_unpaid_report(db, user, limit=500_000, offset=0, **params)
    rows = report["items"]
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Synthèse"
    summary.append(["Rapport première échéance impayée"])
    summary.append(["Généré le", datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")])
    summary.append(["MCR utilisé", report["current_snapshot_date"]])
    summary.append(["Schedule importé", report["schedule_imported_at"]])
    for label, value in (("Nombre de crédits", report["kpis"]["total_contracts"]), ("GLP total", report["kpis"]["total_glp"]), ("Montant total décaissé", report["kpis"]["total_disbursement_amount"]), ("Impayés", report["kpis"]["unpaid_first_due"]), ("Partiellement payés", report["kpis"]["partial_first_due"]), ("Flexible", report["kpis"]["flexible_contracts"]), ("Paiement mensuel", report["kpis"]["monthly_contracts"]), ("Échéances impayées", report["kpis"]["total_unpaid_installments"])):
        summary.append([label, value])
    summary.append([])
    summary.append(["Répartition par région"])
    for item in report["groups"]["region"]:
        summary.append([item["label"], item["value"]])
    summary.append([])
    summary.append(["Répartition par agence"])
    for item in report["groups"]["agency"]:
        summary.append([item["label"], item["value"]])
    summary["A1"].font = Font(bold=True, size=14)

    def write_rows(title: str, source: list[dict]):
        sheet = workbook.create_sheet(title[:31])
        sheet.append([label for _, label in _EXPORT_HEADERS])
        for row in source:
            sheet.append([row.get(key) for key, _ in _EXPORT_HEADERS])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1E5BB8")
            cell.alignment = Alignment(horizontal="center")
        for index, (key, _) in enumerate(_EXPORT_HEADERS, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = max(13, min(32, max([len(str(sheet.cell(row=row_no, column=index).value or "")) for row_no in range(1, sheet.max_row + 1)] or [13]) + 2))
            if key in {"disbursement_amount", "glp"}:
                for cell in list(sheet.columns)[index - 1][1:]:
                    cell.number_format = '#,##0.000 "DT"'
            if key in {"disbursement_date", "first_due_date"}:
                for cell in list(sheet.columns)[index - 1][1:]:
                    cell.number_format = "DD/MM/YYYY"

    write_rows("Toutes les agences", rows)
    for agency in sorted({row["agency_name"] for row in rows}):
        safe_name = re.sub(r'[\\/*?:\[\]]', "-", agency)[:31] or "Agence"
        write_rows(safe_name, [row for row in rows if row["agency_name"] == agency])
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output.getvalue()
