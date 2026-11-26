from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from functools import lru_cache
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Agent, Agency, ImportBatch, LoanRaw, User
from app.models.enums import ImportBatchType
from app.models.planning_entities import AgentMatricule
from app.services.data_scope import REGION_NORD_AGENCIES, get_user_data_scope
from app.services.selection import normalize_agency_ids


ORPHAN_CONFIRMED = "ORPHELINE_CONFIRMEE"
HISTORICAL_GP_UNKNOWN = "GP_HISTORIQUE_INCONNU"
ORPHAN_TO_VERIFY = "A_VERIFIER"

_PLACEHOLDER_GP_NAMES = {"N/A", "NA", "UNKNOWN", "INCONNU", "NON RENSEIGNE", "NON RENSEIGNEE", "-"}


def _normalized(value: object) -> str:
    return _normalized_text(str(value or ""))


@lru_cache(maxsize=65536)
def _normalized_text(value: str) -> str:
    text = unicodedata.normalize("NFKD", value).replace("\xa0", " ")
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^A-Z0-9]+", "", text.upper())


def _contract_key(value: object) -> str:
    return _contract_key_text(str(value or ""))


@lru_cache(maxsize=65536)
def _contract_key_text(value: str) -> str:
    raw = re.sub(r"\s+", "", value.upper())
    raw = re.sub(r"\.0+$", "", raw)
    return _normalized(raw)


_NORMALIZED_NORD_AGENCIES = frozenset(_normalized(item) for item in REGION_NORD_AGENCIES)
_NORMALIZED_PLACEHOLDER_GP_NAMES = frozenset(_normalized(item) for item in _PLACEHOLDER_GP_NAMES)


def _display(value: object, fallback: str = "À confirmer") -> str:
    text = re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ").strip())
    return text or fallback


def _decimal(value: object) -> Decimal:
    if value is None:
        return Decimal("0")
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _is_nord(agency_name: str | None) -> bool:
    return _normalized(agency_name) in _NORMALIZED_NORD_AGENCIES


def _risk_band(days_overdue: int | None) -> str:
    days = int(days_overdue or 0)
    if days <= 0:
        return "SAIN"
    if days <= 30:
        return "PAR0-30"
    if days <= 90:
        return "PAR30-90"
    if days <= 120:
        return "PAR90-120"
    if days <= 180:
        return "PAR120-180"
    return "PAR180+"


def _age_bucket(snapshot_date: date | None, disbursement_date: date | None) -> tuple[int | None, str]:
    if not snapshot_date or not disbursement_date:
        return None, "À confirmer"
    age_days = max(0, (snapshot_date - disbursement_date).days)
    if age_days < 365:
        return age_days, "< 1 an"
    if age_days < 1095:
        return age_days, "1-3 ans"
    return age_days, "> 3 ans"


def _disbursement_amount_band(value: object) -> str:
    amount = _decimal(value) if value is not None else None
    if amount is None:
        return "UNKNOWN"
    if amount <= Decimal("5000"):
        return "0_5000"
    if amount <= Decimal("20000"):
        return "5001_20000"
    if amount <= Decimal("40000"):
        return "20001_40000"
    return "OVER_40000"


def _latest_current_batch(db: Session) -> ImportBatch | None:
    # Select the newest non-empty batch in one query.  The previous loop ran a
    # separate COUNT for every empty CURRENT_STATE candidate before reaching a
    # usable import, while preserving the same non-empty/ordered semantics.
    payload_exists = select(LoanRaw.id).where(
        LoanRaw.import_batch_id == ImportBatch.id
    ).exists()
    return db.scalar(
        select(ImportBatch)
        .where(
            ImportBatch.batch_type == ImportBatchType.CURRENT_STATE,
            payload_exists,
        )
        .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
        .limit(1)
    )


def _active_directory_candidates(db: Session) -> dict[str, list[dict]]:
    """Build the official active GP reference from the Users directory.

    ``Agent.is_active`` is the lifecycle source of truth.  Import snapshots and
    historical directory rows are deliberately not consulted for this lookup.
    """
    rows = db.execute(
        select(Agent, Agency, AgentMatricule)
        .join(Agency, Agency.id == Agent.agency_id)
        .outerjoin(AgentMatricule, AgentMatricule.agent_id == Agent.id)
        .where(Agent.is_active.is_(True))
        .order_by(Agent.id)
    ).all()
    candidates: dict[str, list[dict]] = defaultdict(list)
    for agent, agency, mapping in rows:
        name_key = _normalized(agent.name)
        if not name_key:
            continue
        matricule_key = _contract_key(mapping.matricule) if mapping and mapping.matricule else ""
        candidates[name_key].append(
            {
                "name": _display(agent.name),
                "agency": _display(agency.name),
                "agency_key": _normalized(agency.name),
                "agency_keys": {_normalized(agency.name)},
                "matricule": _display(mapping.matricule, "") if mapping else "",
                "matricule_key": matricule_key,
                "agent_ids": [agent.id],
                "active_agent_ids": [agent.id],
                "identity_key": ("agent", agent.id),
            }
        )
    return candidates


def _reliable_active_candidate(matches: list[dict], row: LoanRaw) -> bool:
    """Return true only for an exact active identity match.

    A single normalized active identity is sufficient.  When several active
    fiches share the same normalized name, the MCR agency must identify exactly
    one of them; otherwise the row remains explicitly ``A_VERIFIER``.
    """
    if not matches:
        return False
    row_agency_key = _normalized(row.agency_name)
    if len(matches) == 1:
        return True
    return sum(1 for item in matches if row_agency_key in (item.get("agency_keys") or set())) == 1


def _historical_matricules(db: Session) -> dict[tuple[str, str], list[str]]:
    rows = db.execute(
        select(Agent.name, Agency.name, AgentMatricule.matricule)
        .select_from(AgentMatricule)
        .join(Agent, Agent.id == AgentMatricule.agent_id)
        .join(Agency, Agency.id == Agent.agency_id)
        .where(AgentMatricule.matricule.is_not(None))
    ).all()
    result: dict[tuple[str, str], list[str]] = defaultdict(list)
    for agent_name, agency_name, matricule in rows:
        value = _display(matricule, "")
        key = (_normalized(agent_name), _normalized(agency_name))
        if value and value not in result[key]:
            result[key].append(value)
    return result


def _allowed_agency_names(db: Session, user: User, agency_id: str | None) -> set[str] | None:
    scope = get_user_data_scope(user)
    selected_ids = normalize_agency_ids(agency_id=agency_id)
    selected_names: set[str] | None = None
    if selected_ids:
        selected_names = {
            _normalized(name)
            for name in db.scalars(select(Agency.name).where(Agency.id.in_(selected_ids))).all()
        }
        if len(selected_names) != len(selected_ids):
            return set()
    profile_names = {_normalized(name) for name in scope.custom_agency_names} if scope.has_custom_profile else None
    if profile_names is not None:
        return profile_names if selected_names is None else profile_names & selected_names
    return selected_names


def _row_in_scope(db: Session, row: LoanRaw, user: User, agency_names: set[str] | None, agent_id: int | None) -> bool:
    scope = get_user_data_scope(user)
    agency_key = _normalized(row.agency_name)
    if agency_names is not None and agency_key not in agency_names:
        return False
    if scope.has_custom_profile and agency_key not in {_normalized(name) for name in scope.custom_agency_names}:
        return False
    if scope.region is not None:
        is_nord = _is_nord(row.agency_name)
        if scope.region.value == "NORD" and not is_nord:
            return False
        if scope.region.value == "SUD" and is_nord:
            return False
    if agent_id:
        # Agent filters are resolved against the stored identity and agency,
        # never against a caller-provided region or arbitrary display label.
        selected = db.get(Agent, agent_id)
        if selected is None:
            return False
        if _normalized(selected.name) != _normalized(row.agent_name):
            return False
        selected_agency = db.get(Agency, selected.agency_id)
        if selected_agency is None or _normalized(selected_agency.name) != agency_key:
            return False
    return True


def _classify_row(
    row: LoanRaw,
    active_candidates: dict[str, list[dict]],
    historical_matricules: dict[tuple[str, str], list[str]],
    reference_valid: bool,
) -> dict | None:
    name = _display(row.agent_name, "")
    name_key = _normalized(name)
    agency_key = _normalized(row.agency_name)
    if not reference_valid:
        category = HISTORICAL_GP_UNKNOWN
        reason = "Référentiel GP actif absent ou non fiable ; validation humaine requise."
        confidence = "LOW"
    elif not name_key or name_key in _NORMALIZED_PLACEHOLDER_GP_NAMES:
        category = HISTORICAL_GP_UNKNOWN
        reason = "Le MCR courant ne contient pas de nom GP exploitable."
        confidence = "LOW"
    else:
        matches = active_candidates.get(name_key, [])
        if _reliable_active_candidate(matches, row):
            # Reliable active assignment: this contract is not orphaned.
            return None
        if matches:
            category = ORPHAN_TO_VERIFY
            reason = "Identité GP ou agence contradictoire avec le référentiel actif."
            confidence = "MEDIUM"
        else:
            category = ORPHAN_CONFIRMED
            reason = "Présent dans le CURRENT_STATE mais aucune affectation GP active fiable."
            confidence = "HIGH"

    age_days, age_bucket = _age_bucket(row.snapshot_date, row.disbursement_date)
    glp = _decimal(row.principal_outstanding) + _decimal(row.principal_due)
    return {
        "contract_no": _display(row.contract_no, "À confirmer"),
        "contract_key": _contract_key(row.contract_no),
        "client_id": _display(row.client_id, "À confirmer"),
        "client_name": _display(" ".join(filter(None, [row.client_name, row.client_first_name])), "À confirmer"),
        "agency_name": _display(row.agency_name),
        "old_gp_name": name or "À confirmer",
        "category": category,
        "classification_reason": reason,
        "confidence": confidence,
        "requires_review": category != ORPHAN_CONFIRMED,
        "matricule": "; ".join(historical_matricules.get((name_key, agency_key), [])) or None,
        "glp": glp,
        "disbursement_amount": _decimal(row.disbursement_amount) if row.disbursement_amount is not None else None,
        "principal_outstanding": _decimal(row.principal_outstanding),
        "principal_due": _decimal(row.principal_due),
        "total_due": _decimal(row.total_due),
        "days_overdue": int(row.days_overdue or 0),
        "risk_band": _risk_band(row.days_overdue),
        "origin": _display(row.category_desc),
        "disbursement_date": row.disbursement_date,
        "disbursement_year": str(row.disbursement_date.year) if row.disbursement_date else "À confirmer",
        "disbursement_month": row.disbursement_date.strftime("%m") if row.disbursement_date else "À confirmer",
        "disbursement_amount_band": _disbursement_amount_band(row.disbursement_amount),
        "snapshot_date": row.snapshot_date,
        "age_days": age_days,
        "age_bucket": age_bucket,
    }


def _deduplicate_rows(rows: list[LoanRaw]) -> list[LoanRaw]:
    by_key: dict[str, LoanRaw] = {}
    for row in rows:
        key = _contract_key(row.contract_no)
        if key and (
            key not in by_key
            or (row.id or 0) < (by_key[key].id or 0)
        ):
            by_key[key] = row
    return list(by_key.values())


def _group(items: list[dict], key: str) -> list[dict]:
    buckets: dict[str, dict] = {}
    for item in items:
        label = _display(item.get(key))
        # Keep the source label (including Arabic/Unicode characters) as the
        # grouping key. _normalized() is intentionally ASCII-oriented for
        # identity matching and would collapse all Arabic origins together.
        group_key = label
        bucket = buckets.setdefault(
            group_key,
            {"label": label, "contract_keys": set(), "clients": set(), "glp": Decimal("0")},
        )
        contract_key = item.get("contract_key") or _contract_key(item.get("contract_no"))
        if contract_key:
            bucket["contract_keys"].add(contract_key)
        if item.get("client_id"):
            bucket["clients"].add(item["client_id"])
        bucket["glp"] += item["glp"]
    return [
        {
            "key": _normalized(value["label"]),
            "label": value["label"],
            "contracts": len(value["contract_keys"]),
            "clients": len(value["clients"]),
            "glp": value["glp"],
        }
        for value in sorted(buckets.values(), key=lambda item: (-len(item["contract_keys"]), item["label"]))
    ]


def _portfolio_totals(rows: list[LoanRaw]) -> dict:
    glp = sum((_decimal(row.principal_outstanding) + _decimal(row.principal_due) for row in rows), Decimal("0"))
    par = {
        "par_30": sum((_decimal(row.principal_outstanding) + _decimal(row.principal_due) for row in rows if int(row.days_overdue or 0) > 30), Decimal("0")),
        "par_90": sum((_decimal(row.principal_outstanding) + _decimal(row.principal_due) for row in rows if int(row.days_overdue or 0) > 90), Decimal("0")),
        "par_120": sum((_decimal(row.principal_outstanding) + _decimal(row.principal_due) for row in rows if int(row.days_overdue or 0) > 120), Decimal("0")),
        "par_180": sum((_decimal(row.principal_outstanding) + _decimal(row.principal_due) for row in rows if int(row.days_overdue or 0) > 180), Decimal("0")),
    }
    old_gps = {_normalized(row.agent_name) for row in rows if _display(row.agent_name, "")}
    return {
        "contracts": len(rows),
        "glp": glp,
        "old_gp_count": len(old_gps),
        **par,
    }


def _share(value: Decimal, total: Decimal) -> Decimal | None:
    return (value / total * Decimal("100")) if total else None


def _kpis(items: list[dict], global_totals: dict) -> dict:
    def total(predicate) -> Decimal:
        return sum((item["glp"] for item in items if predicate(item)), Decimal("0"))

    clients = {item["client_id"] for item in items if item.get("client_id")}
    par0 = total(lambda item: item["days_overdue"] > 0)
    par30 = total(lambda item: item["days_overdue"] > 30)
    par90 = total(lambda item: item["days_overdue"] > 90)
    par120 = total(lambda item: item["days_overdue"] > 120)
    par180 = total(lambda item: item["days_overdue"] > 180)
    outstanding = sum((item["glp"] for item in items), Decimal("0"))
    old_gps = {_normalized(item["old_gp_name"]) for item in items if item["old_gp_name"] != "À confirmer"}
    agencies = {_normalized(item["agency_name"]) for item in items}
    return {
        "orphan_contracts": len(items),
        "confirmed_orphan_contracts": sum(item["category"] == ORPHAN_CONFIRMED for item in items),
        "historical_unknown_contracts": sum(item["category"] == HISTORICAL_GP_UNKNOWN for item in items),
        "contracts_to_verify": sum(item["category"] == ORPHAN_TO_VERIFY for item in items),
        "distinct_clients": len(clients),
        "glp": outstanding,
        "par_0": par0,
        "par_30": par30,
        "par_90": par90,
        "par_120": par120,
        "par_180": par180,
        "total_overdue": sum((item["total_due"] for item in items if item["days_overdue"] > 0), Decimal("0")),
        "old_gp_count": len(old_gps),
        "agency_count": len(agencies),
        "global_portfolio_contracts": global_totals["contracts"],
        "share_of_global_portfolio": (Decimal(len(items)) / Decimal(global_totals["contracts"]) if global_totals["contracts"] else Decimal("0")),
        "global_portfolio_glp": global_totals["glp"],
        "global_portfolio_par_30": global_totals["par_30"],
        "global_portfolio_par_90": global_totals["par_90"],
        "global_portfolio_par_120": global_totals["par_120"],
        "global_portfolio_par_180": global_totals["par_180"],
        "global_old_gp_count": global_totals["old_gp_count"],
        "share_of_glp": _share(outstanding, global_totals["glp"]),
        "share_of_par_30": _share(par30, global_totals["par_30"]),
        "share_of_par_90": _share(par90, global_totals["par_90"]),
        "share_of_par_120": _share(par120, global_totals["par_120"]),
        "share_of_par_180": _share(par180, global_totals["par_180"]),
        "share_of_old_gp": _share(Decimal(len(old_gps)), Decimal(global_totals["old_gp_count"])),
    }


def get_orphaned_portfolio(
    db: Session,
    user: User,
    *,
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
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    current_batch = _latest_current_batch(db)
    active_candidates = _active_directory_candidates(db)
    reference_valid = True
    if current_batch is None:
        return {
            "status": "NO_CURRENT_STATE",
            "message": "Aucun CURRENT_STATE valide et non vide n'est disponible.",
            "current_snapshot_date": None,
            "current_batch_id": None,
            "gp_reference_imported_at": None,
            "gp_reference_valid": reference_valid,
            "kpis": _kpis([], {"contracts": 0, "glp": Decimal("0"), "old_gp_count": 0, "par_30": Decimal("0"), "par_90": Decimal("0"), "par_120": Decimal("0"), "par_180": Decimal("0")}),
            "groups": {"old_gp": [], "agency": [], "risk_band": [], "origin": [], "age": []},
            "disbursement": {"years": [], "amount_bands": []},
            "items": [], "total": 0, "limit": limit, "offset": offset,
        }

    allowed_agencies = _allowed_agency_names(db, user, agency_id)
    row_query = select(
        LoanRaw.id,
        LoanRaw.contract_no,
        LoanRaw.client_name,
        LoanRaw.client_first_name,
        LoanRaw.client_id,
        LoanRaw.agency_name,
        LoanRaw.agent_name,
        LoanRaw.category_desc,
        LoanRaw.disbursement_amount,
        LoanRaw.principal_outstanding,
        LoanRaw.principal_due,
        LoanRaw.total_due,
        LoanRaw.days_overdue,
        LoanRaw.disbursement_date,
        LoanRaw.snapshot_date,
    ).where(LoanRaw.import_batch_id == current_batch.id)
    # Date predicates are identity-neutral and can be pushed into SQL without
    # changing the normalized agency/agent matching rules below.
    if date_from is not None:
        row_query = row_query.where(LoanRaw.disbursement_date >= date_from)
    if date_to is not None:
        row_query = row_query.where(LoanRaw.disbursement_date <= date_to)
    rows = db.execute(row_query).all()
    scoped_rows = [
        row for row in _deduplicate_rows(rows)
        if _row_in_scope(db, row, user, allowed_agencies, agent_id)
    ]
    historical_matricules = _historical_matricules(db)
    classified = [
        item
        for row in scoped_rows
        if (item := _classify_row(row, active_candidates, historical_matricules, reference_valid))
    ]
    global_totals = _portfolio_totals(scoped_rows)
    normalized_category = str(category or "").strip().upper()
    if normalized_category and normalized_category not in {ORPHAN_CONFIRMED, HISTORICAL_GP_UNKNOWN, ORPHAN_TO_VERIFY}:
        normalized_category = ""
    if normalized_category:
        classified = [item for item in classified if item["category"] == normalized_category]
    selected_risk_bands = {str(token).strip().upper() for token in str(risk_band or "").split(",") if str(token).strip()}
    if selected_risk_bands:
        classified = [item for item in classified if item["risk_band"] in selected_risk_bands]
    for field, value in (("old_gp_name", old_gp), ("agency_name", agency), ("origin", origin)):
        selected = {_normalized(token) for token in str(value or "").split(",") if str(token).strip()}
        if selected:
            classified = [item for item in classified if _normalized(item[field]) in selected]
    selected_years = {int(token) for token in str(disbursement_year or "").split(",") if token.strip().isdigit()}
    selected_months = {int(token) for token in str(disbursement_month or "").split(",") if token.strip().isdigit()}
    if selected_years:
        classified = [item for item in classified if item.get("disbursement_date") and item["disbursement_date"].year in selected_years]
    if selected_months:
        classified = [item for item in classified if item.get("disbursement_date") and item["disbursement_date"].month in selected_months]
    selected_amount_bands = {str(token).strip().upper() for token in str(disbursement_amount_band or "").split(",") if str(token).strip()}
    if selected_amount_bands:
        classified = [item for item in classified if _disbursement_amount_band(item.get("disbursement_amount")) in selected_amount_bands]
    if q:
        needle = _normalized(q)
        classified = [
            item for item in classified
            if needle in _normalized(item["contract_no"])
            or needle in _normalized(item["client_name"])
            or needle in _normalized(item["agency_name"])
            or needle in _normalized(item["old_gp_name"])
        ]
    classified.sort(key=lambda item: (-item["days_overdue"], item["contract_no"]))
    total = len(classified)
    items = classified[offset : offset + limit]
    year_groups = _group(
        [item for item in classified if item.get("disbursement_date")],
        "disbursement_year",
    )
    month_items = []
    if len(selected_years) == 1:
        selected_year = next(iter(selected_years))
        month_items = _group(
            [item for item in classified if item.get("disbursement_date") and item["disbursement_date"].year == selected_year],
            "disbursement_month",
        )
    amount_groups = _group(classified, "disbursement_amount_band")
    return {
        "status": "READY",
        "message": "Classification calculée en lecture seule à partir du dernier CURRENT_STATE et de la liste officielle des agents actifs.",
        "current_snapshot_date": current_batch.snapshot_date,
        "current_batch_id": current_batch.id,
        "gp_reference_imported_at": None,
        "gp_reference_valid": reference_valid,
        "kpis": _kpis(classified, global_totals),
        "groups": {
            "old_gp": _group(classified, "old_gp_name"),
            "agency": _group(classified, "agency_name"),
            "risk_band": _group(classified, "risk_band"),
            "origin": _group(classified, "origin"),
            "age": _group(classified, "age_bucket"),
        },
        "disbursement": {"years": year_groups, "months": month_items, "amount_bands": amount_groups},
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def build_orphaned_export(db: Session, user: User, **params) -> bytes:
    from io import BytesIO
    from openpyxl import Workbook

    params["limit"] = 500000
    params["offset"] = 0
    payload = get_orphaned_portfolio(db, user, **params)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Credits orphelins"
    headers = ["Contrat", "Client", "Agence", "Ancien GP", "Matricule", "Catégorie", "Confiance", "GLP", "Jours de retard", "Bande de risque", "Origine", "Date MCR"]
    sheet.append(headers)
    for item in payload["items"]:
        sheet.append([
            item["contract_no"], item["client_name"], item["agency_name"], item["old_gp_name"], item["matricule"] or "À confirmer",
            item["category"], item["confidence"], float(item["glp"]),
            item["days_overdue"], item["risk_band"], item["origin"], item["snapshot_date"],
        ])
    for cell in sheet[1]:
        cell.font = cell.font.copy(bold=True)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
