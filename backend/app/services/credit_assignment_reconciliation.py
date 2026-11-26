"""Read-only reconciliation of contract assignments between MCR snapshots.

The service deliberately does not update LoanRaw, PlanningItem, Agent or User.
It compares one current snapshot with a previous valid reference and exposes
the application assignment recorded in PlanningItem for the current snapshot.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import Agent, Agency, ImportBatch, LoanRaw
from app.models.enums import ImportBatchType
from app.models.planning_entities import PlanningItem
from app.services.agent_identity import normalized_agent_name_key


CATEGORIES = (
    "UNCHANGED",
    "GP_CHANGED",
    "AGENCY_CHANGED",
    "GP_AND_AGENCY_CHANGED",
    "APPLICATION_ASSIGNMENT_MISMATCH",
    "NEW_CONTRACT",
    "MISSING_FROM_CURRENT_MCR",
    "AMBIGUOUS_AGENT",
    "DUPLICATE_CONTRACT",
    "INSUFFICIENT_DATA",
)


def _text(value: object | None) -> str:
    return str(value or "").strip()


def _contract_key(value: object | None) -> str:
    return _text(value).upper()


def _agency_key(value: object | None) -> str:
    return " ".join(_text(value).upper().split())


def _assignment_key(agent_name: object | None, agency_name: object | None) -> tuple[str, str]:
    return normalized_agent_name_key(_text(agent_name)), _agency_key(agency_name)


def _batch_row_count(db: Session, batch_id: int) -> int:
    return int(db.scalar(select(func.count(LoanRaw.id)).where(LoanRaw.import_batch_id == batch_id)) or 0)


def _load_batch(db: Session, batch_id: int | None, *, current: bool) -> ImportBatch | None:
    if batch_id is not None:
        batch = db.get(ImportBatch, batch_id)
        if batch is None:
            return None
        if current and batch.batch_type != ImportBatchType.CURRENT_STATE:
            return None
        return batch
    if current:
        return db.scalar(
            select(ImportBatch)
            .where(ImportBatch.batch_type == ImportBatchType.CURRENT_STATE)
            .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
            .limit(1)
        )
    return None


def _default_reference_batch(db: Session, current: ImportBatch) -> ImportBatch | None:
    """Pick the latest populated snapshot before the current state.

    A monthly snapshot is preferred only when it is the most recent valid
    reference; otherwise the latest valid snapshot is explicit in the result.
    """
    candidates = db.scalars(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type.in_((ImportBatchType.SNAPSHOT, ImportBatchType.HISTORICAL_MONTH)),
            ImportBatch.snapshot_date < current.snapshot_date,
        )
        .order_by(ImportBatch.snapshot_date.desc(), ImportBatch.imported_at.desc(), ImportBatch.id.desc())
    ).all()
    for batch in candidates:
        _, duplicates = _load_contract_rows(db, batch.id)
        if _batch_row_count(db, batch.id) > 0 and not duplicates:
            return batch
    return None


def _load_contract_rows(db: Session, batch_id: int) -> tuple[dict[str, dict], set[str]]:
    rows = db.scalars(
        select(LoanRaw).where(LoanRaw.import_batch_id == batch_id).order_by(LoanRaw.id)
    ).all()
    grouped: dict[str, list[LoanRaw]] = defaultdict(list)
    for row in rows:
        key = _contract_key(row.contract_no)
        if key:
            grouped[key].append(row)
    duplicates = {key for key, values in grouped.items() if len(values) > 1}
    unique = {key: values[0] for key, values in grouped.items() if len(values) == 1}
    return unique, duplicates


def _load_application_rows(db: Session, snapshot_date) -> dict[str, PlanningItem]:
    rows = db.scalars(
        select(PlanningItem)
        .where(PlanningItem.snapshot_date == snapshot_date)
        .order_by(PlanningItem.id)
    ).all()
    result: dict[str, PlanningItem] = {}
    for row in rows:
        key = _contract_key(row.contract_no)
        if key and key not in result:
            result[key] = row
    return result


def _load_agent_candidates(db: Session) -> dict[tuple[str, str], list[int]]:
    candidates: dict[tuple[str, str], list[int]] = defaultdict(list)
    rows = db.execute(select(Agent.id, Agent.name, Agency.name).join(Agency, Agency.id == Agent.agency_id)).all()
    for agent_id, agent_name, agency_name in rows:
        candidates[(normalized_agent_name_key(agent_name), _agency_key(agency_name))].append(int(agent_id))
    return candidates


def _row_payload(row: LoanRaw | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "contract_no": _text(row.contract_no),
        "agent_name": _text(row.agent_name),
        "agency_name": _text(row.agency_name),
        "snapshot_date": row.snapshot_date,
        "disbursement_date": row.disbursement_date,
    }


def _application_payload(row: PlanningItem | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "agent_name": _text(row.agent_name),
        "agency_name": _text(row.agency_name),
        "snapshot_date": row.snapshot_date,
    }


def _category_for(previous: LoanRaw | None, current: LoanRaw | None, application: PlanningItem | None, *, ambiguous: bool) -> tuple[str, str]:
    if current is None:
        return "MISSING_FROM_CURRENT_MCR", "Le contrat existe dans le snapshot de référence mais pas dans le MCR actuel."
    if previous is None:
        return "NEW_CONTRACT", "Le contrat est présent dans le MCR actuel mais absent du snapshot de référence."
    if ambiguous:
        return "AMBIGUOUS_AGENT", "Le GP actuel ne peut pas être rattaché à une fiche agent unique pour cette agence."
    if application is None:
        return "INSUFFICIENT_DATA", "Aucune affectation PlanningItem n'est disponible pour le snapshot actuel."
    previous_key = _assignment_key(previous.agent_name, previous.agency_name)
    current_key = _assignment_key(current.agent_name, current.agency_name)
    application_key = _assignment_key(application.agent_name, application.agency_name)
    if application_key != current_key:
        return "APPLICATION_ASSIGNMENT_MISMATCH", "L'affectation applicative diffère de l'affectation du MCR actuel."
    gp_changed = previous_key[0] != current_key[0]
    agency_changed = previous_key[1] != current_key[1]
    if gp_changed and agency_changed:
        return "GP_AND_AGENCY_CHANGED", "Le GP et l'agence ont changé entre les deux snapshots."
    if gp_changed:
        return "GP_CHANGED", "Le GP a changé tandis que l'agence est restée identique."
    if agency_changed:
        return "AGENCY_CHANGED", "L'agence a changé tandis que le GP normalisé est resté identique."
    return "UNCHANGED", "Aucune différence d'affectation entre les deux snapshots."


def build_credit_assignment_reconciliation(
    db: Session,
    *,
    current_batch_id: int | None = None,
    reference_batch_id: int | None = None,
    category: str | None = None,
    q: str | None = None,
    agency: str | None = None,
    previous_agent: str | None = None,
    current_agent: str | None = None,
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    current = _load_batch(db, current_batch_id, current=True)
    if current is None:
        return {"current_batch": None, "reference_batch": None, "current_valid": False, "reference_valid": False, "safety_message": "Aucun CURRENT_STATE valide n'est disponible.", "counts": Counter(), "items": [], "total": 0, "offset": offset, "limit": limit}
    reference = db.get(ImportBatch, reference_batch_id) if reference_batch_id is not None else _default_reference_batch(db, current)
    reference_is_eligible = bool(
        reference
        and reference.id != current.id
        and reference.batch_type in (ImportBatchType.SNAPSHOT, ImportBatchType.HISTORICAL_MONTH)
        and reference.snapshot_date < current.snapshot_date
    )
    current_rows, current_duplicates = _load_contract_rows(db, current.id)
    previous_rows, previous_duplicates = _load_contract_rows(db, reference.id) if reference_is_eligible else ({}, set())
    current_valid = bool(current_rows) and not current_duplicates
    reference_valid = bool(previous_rows) and not previous_duplicates
    if not reference_is_eligible:
        return {
            "current_batch": {"id": current.id, "batch_type": current.batch_type, "snapshot_date": current.snapshot_date, "file_name": current.file_name, "row_count": _batch_row_count(db, current.id), "duplicate_contracts": len(current_duplicates)},
            "reference_batch": ({"id": reference.id, "batch_type": reference.batch_type, "snapshot_date": reference.snapshot_date, "file_name": reference.file_name, "row_count": _batch_row_count(db, reference.id), "duplicate_contracts": 0} if reference else None),
            "current_valid": current_valid,
            "reference_valid": False,
            "safety_message": "Le snapshot de référence doit être un état antérieur valide ; aucune classification n'est produite.",
            "counts": {},
            "items": [],
            "total": 0,
            "offset": offset,
            "limit": limit,
            "categories": list(CATEGORIES),
        }
    application_rows = _load_application_rows(db, current.snapshot_date)
    agent_candidates = _load_agent_candidates(db)
    all_keys = set(current_rows) | set(previous_rows) | current_duplicates | previous_duplicates
    rows: list[dict[str, Any]] = []
    text_filtered_rows: list[dict[str, Any]] = []
    for contract_key in sorted(all_keys):
        current_row = current_rows.get(contract_key)
        previous_row = previous_rows.get(contract_key)
        application_row = application_rows.get(contract_key)
        duplicate = contract_key in current_duplicates or contract_key in previous_duplicates
        current_agent_ids = agent_candidates.get(_assignment_key(current_row.agent_name, current_row.agency_name), []) if current_row else []
        ambiguous = bool(current_row and not duplicate and len(current_agent_ids) != 1)
        result_category, reason = ("DUPLICATE_CONTRACT", "Le CONTRACT_NO apparaît plusieurs fois dans au moins un snapshot; aucune ligne n'est choisie.") if duplicate else _category_for(previous_row, current_row, application_row, ambiguous=ambiguous)
        current_key = _assignment_key(current_row.agent_name, current_row.agency_name) if current_row else ("", "")
        previous_key = _assignment_key(previous_row.agent_name, previous_row.agency_name) if previous_row else ("", "")
        application_key = _assignment_key(application_row.agent_name, application_row.agency_name) if application_row else ("", "")
        application_mismatch = bool(application_row and current_row and application_key != current_key)
        row = {
            "contract_no": (current_row.contract_no if current_row else previous_row.contract_no if previous_row else contract_key),
            "category": result_category,
            "reason": reason,
            "previous": _row_payload(previous_row),
            "current": _row_payload(current_row),
            "application": _application_payload(application_row),
            "application_assignment_mismatch": application_mismatch,
            "current_agent_ids": current_agent_ids,
            "agent_identity_ambiguous": ambiguous,
            "correction_eligible": bool(current_valid and reference_valid and result_category == "APPLICATION_ASSIGNMENT_MISMATCH" and len(current_agent_ids) == 1),
            "history_preserved": True,
        }
        haystack = " ".join([
            str(row["contract_no"] or ""),
            _text((row["previous"] or {}).get("agent_name")),
            _text((row["previous"] or {}).get("agency_name")),
            _text((row["current"] or {}).get("agent_name")),
            _text((row["current"] or {}).get("agency_name")),
        ]).upper()
        if agency and _agency_key(agency) not in {_agency_key((row["previous"] or {}).get("agency_name")), _agency_key((row["current"] or {}).get("agency_name"))}:
            continue
        if previous_agent and normalized_agent_name_key(previous_agent) not in {previous_key[0]}:
            continue
        if current_agent and normalized_agent_name_key(current_agent) not in {current_key[0]}:
            continue
        if q and _text(q).upper() not in haystack:
            continue
        text_filtered_rows.append(row)
        if category and result_category != category:
            continue
        rows.append(row)
    # Category badges describe the text-filtered population, while ``total``
    # describes the currently selected category.
    counts = Counter(row["category"] for row in text_filtered_rows)
    total = len(rows)
    visible = rows[offset: offset + limit]
    return {
        "current_batch": {"id": current.id, "batch_type": current.batch_type, "snapshot_date": current.snapshot_date, "file_name": current.file_name, "row_count": _batch_row_count(db, current.id), "duplicate_contracts": len(current_duplicates)},
        "reference_batch": ({"id": reference.id, "batch_type": reference.batch_type, "snapshot_date": reference.snapshot_date, "file_name": reference.file_name, "row_count": _batch_row_count(db, reference.id), "duplicate_contracts": len(previous_duplicates)} if reference else None),
        "current_valid": current_valid,
        "reference_valid": bool(reference_is_eligible and reference_valid),
        "safety_message": "Simulation en lecture seule. Aucune affectation n'est modifiée." if current_valid and reference_is_eligible and reference_valid else "Un snapshot est vide, invalide ou non antérieur ; aucune correction ne peut être proposée.",
        "counts": dict(counts),
        "items": visible,
        "total": total,
        "offset": offset,
        "limit": limit,
        "categories": list(CATEGORIES),
    }


def list_reconciliation_batches(db: Session) -> list[dict[str, Any]]:
    batches = db.scalars(
        select(ImportBatch)
        .where(ImportBatch.batch_type.in_((ImportBatchType.CURRENT_STATE, ImportBatchType.SNAPSHOT, ImportBatchType.HISTORICAL_MONTH)))
        .order_by(ImportBatch.snapshot_date.desc(), ImportBatch.imported_at.desc(), ImportBatch.id.desc())
    ).all()
    result = []
    for batch in batches:
        _, duplicates = _load_contract_rows(db, batch.id)
        row_count = _batch_row_count(db, batch.id)
        result.append({"id": batch.id, "batch_type": batch.batch_type, "snapshot_date": batch.snapshot_date, "file_name": batch.file_name, "row_count": row_count, "duplicate_contracts": len(duplicates), "valid": bool(row_count and not duplicates)})
    return result
