"""MCR_SAVING import and read services.

Savings snapshots are intentionally isolated from ``loans_raw``.  They use
``Client number`` as their only automatic customer key; neither an account
number nor a customer name can become a credit-contract key.
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import re

import pandas as pd
from sqlalchemy import case, delete, false, func, or_, select
from sqlalchemy.orm import Session

from app.models.entities import Agency, Agent, ImportBatch, LoanRaw, SavingAccountSnapshot, SavingImportBatch, SavingImportIssue, User
from app.models.enums import ImportBatchType, UserRole
from app.services.agent_identity import normalized_agent_name_key
from app.services.data_scope import custom_agency_scope_condition, get_user_data_scope, region_scope_condition
from app.services.portfolio_identity import matching_agent_ids_query, user_portfolio_identity_key
from app.services.tabular_files import read_tabular_frame

REQUIRED_COLUMNS = {
    "account_number": ("Account/contract Number",),
    "client_number": ("Client number",),
    "outstanding_principal": ("Outstanding principal",),
}
OPTIONAL_COLUMNS = {
    "bound_account": ("Bound account",), "last_movement_date": ("Last movement Date By Customer",),
    "last_movement_amount": ("Last movement Amt By Customer",), "category": ("Category",),
    "client_name": ("Client Name",), "client_first_name": ("Client First Name",), "gender": ("Gender",),
    "client_age": ("Client Age",), "sector": ("Sector",), "dao": ("DAO",), "dao_name": ("DAO Name",),
    "dao_description": ("DAO Description",), "parent_dao": ("Parent DAO",),
    "parent_dao_description": ("Parent DAO Description",), "source_user": ("USER",),
    "dept_level": ("DEPT .LEVEL", "DEPT.LEVEL"), "delivery_point": ("DELIVERY.POINT",),
    "account_creation_date": ("account Creation Date",), "term_deposit_maturity_date": ("Term deposit maturity date",),
    "average_outstanding_amount": ("Average outstanding amount",),
    "cumulative_debit_mvt": ("Cumulative Debit mvt since beginning of the month",),
    "cumulative_credit_mvt": ("Cumulative Credit mvt since beginning of the month",),
    "cumulative_mvt": ("Cumulative mvt since beginning of the month",), "interests_accrued": ("Interests accrued",),
    "term_deposit_status": ("Term Deposit Status",), "total_interest_amount": ("Total Interest Amount",),
    "customer_dao": ("Customer DAO",), "saving_rate": ("Saving Rate",), "currency": ("Currency",),
    "sp_maturity_date": ("SP Maturity Date",),
}
DATE_FIELDS = {"last_movement_date", "account_creation_date", "term_deposit_maturity_date", "sp_maturity_date"}
DECIMAL_FIELDS = {
    "last_movement_amount", "outstanding_principal", "average_outstanding_amount", "cumulative_debit_mvt",
    "cumulative_credit_mvt", "cumulative_mvt", "interests_accrued", "total_interest_amount", "saving_rate",
}


def _column_key(value: object) -> str:
    return re.sub(r"[^A-Z0-9]+", "", str(value).upper())


def _clean_text(value: object) -> str | None:
    if value is None or pd.isna(value):
        return None
    result = str(value).strip()
    # Excel serialises identifiers such as 12345 as 12345.0.
    return result[:-2] if result.endswith(".0") and result[:-2].isdigit() else (result or None)


def _normalize_client_number(value: object) -> str | None:
    """Normalize identifier representation only, never infer it from a name."""
    text = _clean_text(value)
    if not text:
        return None
    compact = "".join(text.split())
    return compact[:-2] if compact.endswith(".0") and compact[:-2].isdigit() else compact


def _clean_decimal(value: object, *, field: str, row_number: int) -> Decimal | None:
    text = _clean_text(value)
    if text is None:
        return None
    compact = text.replace(" ", "").replace("\u00a0", "")
    if compact.count(",") == 1 and compact.count(".") >= 1:
        compact = compact.replace(".", "").replace(",", ".")
    elif compact.count(",") == 1:
        compact = compact.replace(",", ".")
    elif compact.count(",") > 1:
        compact = compact.replace(",", "")
    try:
        return Decimal(compact).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field}|valeur numerique invalide|{text}") from exc


def _clean_date(value: object, *, field: str, row_number: int) -> date | None:
    if value is None or pd.isna(value) or (isinstance(value, str) and not value.strip()):
        return None
    try:
        if isinstance(value, (int, float)) and 20_000 <= int(value) <= 90_000:
            return pd.to_datetime(value, unit="D", origin="1899-12-30").date()
        return pd.to_datetime(value, dayfirst=True, errors="raise").date()
    except Exception as exc:
        raise ValueError(f"{field}|date invalide|{value}") from exc


def _read_frame(content: bytes, file_name: str) -> pd.DataFrame:
    return read_tabular_frame(content, file_name)


def _resolve_columns(frame: pd.DataFrame) -> dict[str, str | None]:
    lookup = {_column_key(column): column for column in frame.columns}
    resolved: dict[str, str | None] = {}
    missing: list[str] = []
    for field, aliases in REQUIRED_COLUMNS.items():
        found = next((lookup.get(_column_key(alias)) for alias in aliases if lookup.get(_column_key(alias))), None)
        if not found:
            missing.append(aliases[0])
        resolved[field] = found
    if missing:
        raise ValueError("Colonnes obligatoires manquantes: " + ", ".join(missing))
    for field, aliases in OPTIONAL_COLUMNS.items():
        resolved[field] = next((lookup.get(_column_key(alias)) for alias in aliases if lookup.get(_column_key(alias))), None)
    return resolved


def _latest_current_client_map(db: Session) -> dict[str, set[tuple[str, str]]]:
    batch = db.scalar(select(ImportBatch).where(ImportBatch.batch_type == ImportBatchType.CURRENT_STATE).order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc()).limit(1))
    if not batch:
        return {}
    rows = db.execute(select(LoanRaw.client_id, LoanRaw.agency_name, LoanRaw.agent_name).where(LoanRaw.import_batch_id == batch.id)).all()
    result: dict[str, set[tuple[str, str]]] = {}
    for client_id, agency_name, agent_name in rows:
        key = _normalize_client_number(client_id)
        if key and agency_name and agent_name:
            result.setdefault(key, set()).add((str(agency_name).strip(), str(agent_name).strip()))
    return result


def _assignment_maps(db: Session) -> tuple[dict[str, int], dict[tuple[str, str], list[int]]]:
    agencies = {str(name).strip().upper(): identifier for identifier, name in db.execute(select(Agency.id, Agency.name)).all()}
    agents: dict[tuple[str, str], list[int]] = {}
    for agent_id, agent_name, agency_name in db.execute(select(Agent.id, Agent.name, Agency.name).join(Agency, Agent.agency_id == Agency.id).where(Agent.is_active.is_(True))).all():
        agents.setdefault((str(agency_name).strip().upper(), normalized_agent_name_key(agent_name)), []).append(agent_id)
    return agencies, agents


def _resolve_assignment(client_number: str, client_map, agencies, agents) -> tuple[int | None, int | None, str, str | None]:
    candidates = client_map.get(client_number, set())
    if not candidates:
        return None, None, "CLIENT_UNMATCHED", "Client number absent du dernier CURRENT_STATE valide"
    if len(candidates) != 1:
        return None, None, "ASSIGNMENT_AMBIGUOUS", "Plusieurs couples agence/GP dans le CURRENT_STATE"
    agency_name, agent_name = next(iter(candidates))
    agency_id = agencies.get(agency_name.upper())
    agent_ids = agents.get((agency_name.upper(), normalized_agent_name_key(agent_name)), [])
    if agency_id is None:
        return None, None, "AGENCY_UNMATCHED", "Agence MCR non reconnue dans le referentiel"
    if len(agent_ids) != 1:
        return agency_id, None, "GP_UNMATCHED", "GP actif non reconnu de facon certaine"
    return agency_id, agent_ids[0], "MATCHED", None


def import_saving_snapshot(db: Session, content: bytes, file_name: str, actor: User | None = None) -> dict:
    """Validate then persist a whole snapshot atomically; no partial snapshot is valid."""
    digest = sha256(content).hexdigest()
    existing = db.scalar(
        select(SavingImportBatch)
        .where(SavingImportBatch.content_hash == digest, SavingImportBatch.status == "VALID")
        .order_by(SavingImportBatch.imported_at.desc(), SavingImportBatch.id.desc())
        .limit(1)
    )
    if existing:
        # Idempotence also repairs historical installations that may still
        # contain older saving batches from before replacement semantics.
        try:
            _retain_only_saving_batch(db, existing.id)
            db.commit()
        except Exception:
            db.rollback()
            raise
        db.refresh(existing)
        return _batch_payload(existing, duplicate=True)
    frame = _read_frame(content, file_name)
    resolved = _resolve_columns(frame)
    client_map = _latest_current_client_map(db)
    agencies, agents = _assignment_maps(db)
    accounts: dict[str, SavingAccountSnapshot] = {}
    rejected_issues: list[dict[str, object]] = []
    consolidated_issues: list[dict[str, object]] = []
    for index, raw in frame.iterrows():
        row_number = int(index) + 2
        try:
            account_number = _clean_text(raw[resolved["account_number"]])
            client_number = _normalize_client_number(raw[resolved["client_number"]])
            if not account_number:
                raise ValueError("Account/contract Number|numero de compte manquant|")
            if not client_number:
                raise ValueError("Client number|numero client manquant|")
            values: dict[str, object] = {"account_number": account_number, "client_number": client_number}
            for field, source_column in resolved.items():
                if field in {"account_number", "client_number"} or not source_column:
                    continue
                value = raw[source_column]
                if field in DECIMAL_FIELDS:
                    values[field] = _clean_decimal(value, field=field, row_number=row_number)
                elif field in DATE_FIELDS:
                    values[field] = _clean_date(value, field=field, row_number=row_number)
                elif field == "client_age":
                    text = _clean_text(value)
                    values[field] = int(text) if text else None
                else:
                    values[field] = _clean_text(value)
            source_outstanding_principal = values.get("outstanding_principal")
            if source_outstanding_principal is None:
                raise ValueError("Outstanding principal|solde manquant|")
            # The MCR_SAVING source balance is retained for audit purposes;
            # every operational consumer reads the inverted balance exactly
            # once from outstanding_principal.
            values["source_outstanding_principal"] = source_outstanding_principal
            values["outstanding_principal"] = -Decimal(source_outstanding_principal)
            agency_id, agent_id, match_status, match_detail = _resolve_assignment(client_number, client_map, agencies, agents)
            row = SavingAccountSnapshot(source_row_number=row_number, agency_id=agency_id, agent_id=agent_id, match_status=match_status, match_detail=match_detail, **values)
            canonical = accounts.get(account_number)
            if canonical is None:
                accounts[account_number] = row
            elif (
                canonical.client_number != client_number
                or canonical.source_outstanding_principal != row.source_outstanding_principal
            ):
                raise ValueError("Account/contract Number|compte duplique contradictoire|" + account_number)
            else:
                # The source has movement-level duplicates for one account.
                # They must not multiply its Outstanding principal.  Keep the
                # first account state and record every consolidated raw line.
                consolidated_issues.append({
                    "row": row_number, "type": "CONSOLIDATED_DUPLICATE", "column": "Account/contract Number",
                    "raw": account_number, "converted": f"ligne de reference {canonical.source_row_number}",
                    "reason": "Compte en doublon de mouvement : meme client et meme Outstanding principal; une seule ligne de compte est retenue.",
                })
        except Exception as exc:
            parts = str(exc).split("|", 2)
            column = parts[0] if len(parts) > 1 else None
            reason = parts[1] if len(parts) > 1 else str(exc)
            raw = parts[2] if len(parts) > 2 else None
            rejected_issues.append({"row": row_number, "type": "REJECTED", "column": column, "raw": raw, "converted": None, "reason": reason})
    snapshot_date = date.today()
    # A partially invalid source must not become the new operational state:
    # retain its audit trail but keep every account row out of valid snapshots.
    if rejected_issues:
        failed_batch = SavingImportBatch(
            snapshot_date=snapshot_date, file_name=file_name, content_hash=digest, status="FAILED",
            total_rows=len(frame.index), imported_rows=0, rejected_rows=len(rejected_issues),
            consolidated_rows=len(consolidated_issues), errors_json=_issue_summary(rejected_issues),
            imported_by_user_id=getattr(actor, "id", None),
        )
        try:
            db.add(failed_batch); db.flush()
            # Keep only the latest failed diagnostic alongside the operational
            # snapshot.  Failed files never alter the valid reference.
            _delete_failed_import_audits(db, except_batch_id=failed_batch.id)
            _persist_issues(db, failed_batch.id, [*rejected_issues, *consolidated_issues])
            db.commit()
        except Exception:
            db.rollback()
            raise
        db.refresh(failed_batch)
        return _batch_payload(failed_batch, duplicate=False)
    rows = list(accounts.values())
    if not rows:
        raise ValueError("Aucune ligne MCR_SAVING valide a importer")

    matched = [row for row in rows if row.match_status == "MATCHED"]
    matching_issues = [
        {"row": row.source_row_number, "type": row.match_status, "column": "Client number", "raw": row.client_number, "converted": row.client_number, "reason": row.match_detail or row.match_status}
        for row in rows if row.match_status != "MATCHED"
    ]
    batch = SavingImportBatch(
        snapshot_date=snapshot_date, file_name=file_name, content_hash=digest, status="VALID",
        total_rows=len(frame.index), imported_rows=len(rows), rejected_rows=0, consolidated_rows=len(consolidated_issues),
        recognized_client_count=len({row.client_number for row in matched}), recognized_account_count=len(matched),
        unmatched_client_count=sum(row.match_status == "CLIENT_UNMATCHED" for row in rows),
        ambiguous_assignment_count=sum(row.match_status in {"ASSIGNMENT_AMBIGUOUS", "GP_UNMATCHED", "AGENCY_UNMATCHED"} for row in rows),
        errors_json=_issue_summary([*consolidated_issues, *matching_issues]), imported_by_user_id=getattr(actor, "id", None), rows=rows,
    )
    try:
        db.add(batch); db.flush()
        _persist_issues(db, batch.id, consolidated_issues)
        # A successful import replaces the entire prior MCR_SAVING state in
        # this very transaction.  Child rows and audit rows are deleted first
        # so the operation works on databases where FK cascades are disabled.
        _retain_only_saving_batch(db, batch.id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(batch)
    return _batch_payload(batch, duplicate=False)


def _issue_summary(issues: list[dict[str, object]]) -> list[dict[str, object]]:
    """Small UI payload; the complete audit remains queryable/exportable."""
    summary: dict[tuple[str, str], int] = {}
    for issue in issues:
        key = (str(issue.get("type") or "OTHER"), str(issue.get("reason") or ""))
        summary[key] = summary.get(key, 0) + 1
    return [{"type": key[0], "error": key[1], "count": count} for key, count in sorted(summary.items())]


def _persist_issues(db: Session, batch_id: int, issues: list[dict[str, object]]) -> None:
    if not issues:
        return
    db.bulk_save_objects([
        SavingImportIssue(import_batch_id=batch_id, source_row_number=int(issue["row"]), issue_type=str(issue["type"]), column_name=issue.get("column"), raw_value=None if issue.get("raw") is None else str(issue.get("raw")), converted_value=None if issue.get("converted") is None else str(issue.get("converted")), reason=str(issue["reason"]))
        for issue in issues
    ])


def _retain_only_saving_batch(db: Session, batch_id: int) -> None:
    """Delete only obsolete MCR_SAVING data, never credit-import data."""
    obsolete_ids = select(SavingImportBatch.id).where(SavingImportBatch.id != batch_id)
    db.execute(delete(SavingImportIssue).where(SavingImportIssue.import_batch_id.in_(obsolete_ids)))
    db.execute(delete(SavingAccountSnapshot).where(SavingAccountSnapshot.import_batch_id.in_(obsolete_ids)))
    db.execute(delete(SavingImportBatch).where(SavingImportBatch.id != batch_id))


def _delete_failed_import_audits(db: Session, *, except_batch_id: int) -> None:
    """Avoid accumulation of failed-file diagnostics while retaining the latest one."""
    obsolete_ids = select(SavingImportBatch.id).where(
        SavingImportBatch.status == "FAILED", SavingImportBatch.id != except_batch_id
    )
    db.execute(delete(SavingImportIssue).where(SavingImportIssue.import_batch_id.in_(obsolete_ids)))
    db.execute(delete(SavingImportBatch).where(SavingImportBatch.id.in_(obsolete_ids)))


def _batch_payload(batch: SavingImportBatch, duplicate: bool = False) -> dict:
    return {
        "id": batch.id, "snapshot_date": batch.snapshot_date, "file_name": batch.file_name, "status": batch.status,
        "imported_at": batch.imported_at, "total_rows": batch.total_rows, "imported_rows": batch.imported_rows,
        "rejected_rows": batch.rejected_rows, "recognized_client_count": batch.recognized_client_count,
        "recognized_account_count": batch.recognized_account_count, "unmatched_client_count": batch.unmatched_client_count,
        "ambiguous_assignment_count": batch.ambiguous_assignment_count, "errors": batch.errors_json or [], "duplicate": duplicate,
        "consolidated_rows": batch.consolidated_rows,
    }


def latest_batch(db: Session) -> SavingImportBatch | None:
    return db.scalar(select(SavingImportBatch).where(SavingImportBatch.status == "VALID").order_by(SavingImportBatch.imported_at.desc(), SavingImportBatch.id.desc()).limit(1))


def list_batches(db: Session) -> list[dict]:
    return [_batch_payload(batch) for batch in db.scalars(select(SavingImportBatch).order_by(SavingImportBatch.imported_at.desc(), SavingImportBatch.id.desc()).limit(100)).all()]


def _scope_filters(db: Session, user: User, batch_id: int) -> list[object]:
    scope = get_user_data_scope(user)
    filters: list[object] = [SavingAccountSnapshot.import_batch_id == batch_id, SavingAccountSnapshot.match_status == "MATCHED"]
    custom_profile_condition = custom_agency_scope_condition(SavingAccountSnapshot.agency_id, scope)
    if custom_profile_condition is not None:
        filters.append(custom_profile_condition)
    if scope.role in {UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.COMMITTEE_MEMBER}:
        return filters
    regional_condition = region_scope_condition(Agency.name, scope.region)
    if regional_condition is not None:
        filters.append(regional_condition)
    if scope.role == UserRole.AGENCY_MANAGER:
        filters.append(SavingAccountSnapshot.agency_id == scope.agency_id if scope.agency_id else false())
    elif scope.role == UserRole.PORTFOLIO_MANAGER:
        identity = user_portfolio_identity_key(db, user)
        filters.append(SavingAccountSnapshot.agent_id.in_(matching_agent_ids_query(identity)) if identity else false())
    else:
        filters.append(false())
    return filters


def savings_summary(db: Session, user: User) -> dict:
    batch = latest_batch(db)
    if not batch:
        return {
            "last_import": None, "total_balance": Decimal("0"), "client_count": 0,
            "account_count": 0, "creditor_account_count": 0,
            "negative_balance_account_count": 0, "zero_balance_account_count": 0,
            "average_balance": Decimal("0"),
        }
    filters = _scope_filters(db, user, batch.id)
    account_number = SavingAccountSnapshot.account_number
    balance = SavingAccountSnapshot.outstanding_principal
    row = db.execute(
        select(
            func.coalesce(func.sum(balance), 0),
            func.count(func.distinct(SavingAccountSnapshot.client_number)),
            func.count(func.distinct(account_number)),
            func.count(func.distinct(case((balance > 0, account_number), else_=None))),
            func.count(func.distinct(case((balance < 0, account_number), else_=None))),
            func.count(func.distinct(case((balance == 0, account_number), else_=None))),
        )
        .select_from(SavingAccountSnapshot)
        .outerjoin(Agency, Agency.id == SavingAccountSnapshot.agency_id)
        .where(*filters)
    ).one()
    total = Decimal(row[0] or 0)
    clients = int(row[1] or 0)
    return {
        "last_import": batch.snapshot_date,
        "total_balance": total,
        "client_count": clients,
        "account_count": int(row[2] or 0),
        "creditor_account_count": int(row[3] or 0),
        "negative_balance_account_count": int(row[4] or 0),
        "zero_balance_account_count": int(row[5] or 0),
        "average_balance": total / clients if clients else Decimal("0"),
    }


def client_page(db: Session, user: User, *, q: str | None, agency_id: int | None, agent_id: int | None, sort: str, limit: int, offset: int) -> dict:
    batch = latest_batch(db)
    if not batch:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}
    filters = _scope_filters(db, user, batch.id)
    if agency_id:
        filters.append(SavingAccountSnapshot.agency_id == agency_id)
    if agent_id:
        filters.append(SavingAccountSnapshot.agent_id == agent_id)
    if q and q.strip():
        term = f"%{q.strip()}%"
        filters.append(or_(SavingAccountSnapshot.client_number.ilike(term), func.coalesce(SavingAccountSnapshot.client_name, "").ilike(term), func.coalesce(SavingAccountSnapshot.client_first_name, "").ilike(term)))
    total_balance = func.coalesce(func.sum(SavingAccountSnapshot.outstanding_principal), 0).label("total_balance")
    grouped = select(SavingAccountSnapshot.client_number.label("client_number"), func.max(SavingAccountSnapshot.client_name).label("client_name"), func.max(SavingAccountSnapshot.client_first_name).label("client_first_name"), func.max(Agency.name).label("agency_name"), func.max(Agent.name).label("agent_name"), func.count(SavingAccountSnapshot.id).label("account_count"), total_balance).select_from(SavingAccountSnapshot).join(Agency, Agency.id == SavingAccountSnapshot.agency_id).join(Agent, Agent.id == SavingAccountSnapshot.agent_id).where(*filters).group_by(SavingAccountSnapshot.client_number)
    total = db.scalar(select(func.count()).select_from(grouped.subquery())) or 0
    order = total_balance.asc() if sort == "balance_asc" else total_balance.desc()
    items = [dict(row) for row in db.execute(grouped.order_by(order, SavingAccountSnapshot.client_number.asc()).limit(limit).offset(offset)).mappings()]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def client_accounts(db: Session, user: User, client_number: str) -> dict:
    batch = latest_batch(db)
    if not batch:
        return {"client_number": client_number, "total_balance": Decimal("0"), "items": []}
    filters = [*_scope_filters(db, user, batch.id), SavingAccountSnapshot.client_number == client_number]
    records = db.execute(select(SavingAccountSnapshot).join(Agency, Agency.id == SavingAccountSnapshot.agency_id).where(*filters).order_by(SavingAccountSnapshot.account_number)).scalars().all()
    fields = (
        "account_number", "bound_account", "outstanding_principal", "average_outstanding_amount", "last_movement_date",
        "last_movement_amount", "cumulative_debit_mvt", "cumulative_credit_mvt", "interests_accrued",
        "total_interest_amount", "term_deposit_status", "term_deposit_maturity_date", "currency", "saving_rate",
        "category", "client_name", "client_first_name", "gender", "client_age", "sector", "dao", "dao_name",
        "dao_description", "parent_dao", "parent_dao_description", "source_user", "dept_level", "delivery_point",
        "account_creation_date", "cumulative_mvt", "customer_dao", "sp_maturity_date", "match_status", "match_detail",
    )
    items = [{**{field: getattr(record, field) for field in fields}, "agency_name": record.agency.name if record.agency else None, "agent_name": record.agent.name if record.agent else None} for record in records]
    total = sum((Decimal(item.get("outstanding_principal") or 0) for item in items), Decimal("0"))
    return {"client_number": client_number, "total_balance": total, "items": items}


def iter_saving_account_export_rows(
    db: Session,
    user: User,
    *,
    q: str | None,
    agency_id: int | None,
    agent_id: int | None,
    batch_size: int = 1_000,
) -> Iterator[dict[str, object]]:
    """Yield every authorised account of the latest valid snapshot.

    This deliberately bypasses UI pagination.  Account uniqueness is enforced
    by ``uq_saving_snapshot_account`` during import, so one yielded row equals
    one distinct account in the current MCR_SAVING reference.
    """
    batch = latest_batch(db)
    if not batch:
        return
    filters = _scope_filters(db, user, batch.id)
    if agency_id:
        filters.append(SavingAccountSnapshot.agency_id == agency_id)
    if agent_id:
        filters.append(SavingAccountSnapshot.agent_id == agent_id)
    if q and q.strip():
        term = f"%{q.strip()}%"
        filters.append(or_(
            SavingAccountSnapshot.client_number.ilike(term),
            func.coalesce(SavingAccountSnapshot.client_name, "").ilike(term),
            func.coalesce(SavingAccountSnapshot.client_first_name, "").ilike(term),
        ))
    statement = (
        select(
            SavingAccountSnapshot,
            Agency.name.label("agency_name"),
            Agent.name.label("agent_name"),
        )
        .join(Agency, Agency.id == SavingAccountSnapshot.agency_id)
        .join(Agent, Agent.id == SavingAccountSnapshot.agent_id)
        .where(*filters)
        .order_by(SavingAccountSnapshot.client_number, SavingAccountSnapshot.account_number)
        .execution_options(stream_results=True)
    )
    fields = (
        "account_number", "bound_account", "outstanding_principal", "average_outstanding_amount", "last_movement_date",
        "last_movement_amount", "cumulative_debit_mvt", "cumulative_credit_mvt", "cumulative_mvt", "interests_accrued",
        "total_interest_amount", "term_deposit_status", "term_deposit_maturity_date", "currency", "saving_rate",
        "delivery_point", "dao", "dao_name", "customer_dao", "match_status",
    )
    result = db.execute(statement).yield_per(batch_size)
    for record, agency_name, agent_name in result:
        yield {
            "client_number": record.client_number,
            **{field: getattr(record, field) for field in fields},
            "agency_name": agency_name,
            "agent_name": agent_name,
        }


def saving_balance_by_client_ids(db: Session, client_ids: list[str]) -> dict[str, Decimal]:
    """Shared source for arrears exports. The report scope is enforced on loans."""
    batch = latest_batch(db)
    if not batch or not client_ids:
        return {}
    rows = db.execute(select(SavingAccountSnapshot.client_number, func.coalesce(func.sum(SavingAccountSnapshot.outstanding_principal), 0)).where(SavingAccountSnapshot.import_batch_id == batch.id, SavingAccountSnapshot.client_number.in_(set(client_ids))).group_by(SavingAccountSnapshot.client_number)).all()
    return {str(client): Decimal(balance or 0) for client, balance in rows}
