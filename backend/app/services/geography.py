"""Persistent governorate/delegation reference used by planning and OM."""

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.planning_entities import ReferenceDelegation, ReferenceGovernorate


DEFAULT_REFERENCE_PATH = Path(__file__).resolve().parents[1] / "data" / "tunisia_geo_reference.json"


def configured_reference_path() -> Path:
    candidate = Path(get_settings().geography_reference_path)
    if candidate.is_absolute():
        return candidate
    for root in (Path.cwd(), Path(__file__).resolve().parents[2]):
        resolved = root / candidate
        if resolved.is_file():
            return resolved
    return DEFAULT_REFERENCE_PATH


def load_reference(path: Path | None = None) -> dict:
    source = path or configured_reference_path()
    payload = json.loads(source.read_text(encoding="utf-8"))
    governorates = payload.get("governorates") or []
    delegations = payload.get("delegations") or []
    gov_codes = {int(row["code"]) for row in governorates}
    delegation_codes = [int(row["code"]) for row in delegations]
    if len(gov_codes) != len(governorates) or len(delegation_codes) != len(set(delegation_codes)):
        raise ValueError("Référentiel géographique dupliqué")
    if any(int(row["governorate_code"]) not in gov_codes for row in delegations):
        raise ValueError("Une délégation référence un gouvernorat inconnu")
    if len(governorates) != 25 or len(delegations) != 263:
        raise ValueError("Référentiel géographique incomplet")
    return payload


def ensure_geographic_reference(db: Session, path: Path | None = None) -> dict:
    payload = load_reference(path)
    version = payload.get("reference_version", "delegation.pdf")
    governorates = {row.code: row for row in db.scalars(select(ReferenceGovernorate)).all()}
    delegations = {row.code: row for row in db.scalars(select(ReferenceDelegation)).all()}
    created_governorates = created_delegations = 0
    for item in payload["governorates"]:
        code = int(item["code"])
        row = governorates.get(code)
        if row is None:
            row = ReferenceGovernorate(code=code, label=item["label"], source_version=version)
            db.add(row)
            created_governorates += 1
        else:
            row.label = item["label"]
            row.source_version = version
    db.flush()
    for item in payload["delegations"]:
        code = int(item["code"])
        row = delegations.get(code)
        if row is None:
            row = ReferenceDelegation(
                code=code,
                governorate_code=int(item["governorate_code"]),
                label=item["label"],
                source_version=version,
            )
            db.add(row)
            created_delegations += 1
        else:
            row.governorate_code = int(item["governorate_code"])
            row.label = item["label"]
            row.source_version = version
    db.flush()
    return {
        "governorates": len(payload["governorates"]),
        "delegations": len(payload["delegations"]),
        "created_governorates": created_governorates,
        "created_delegations": created_delegations,
        "reference_version": version,
    }


def resolve_location(db: Session, governorate_code: int | None, delegation_code: int | None) -> tuple[ReferenceGovernorate, ReferenceDelegation]:
    if governorate_code is None or delegation_code is None:
        raise ValueError("Gouvernorat et délégation sont obligatoires")
    governorate = db.get(ReferenceGovernorate, int(governorate_code))
    delegation = db.get(ReferenceDelegation, int(delegation_code))
    if governorate is None or delegation is None:
        raise ValueError("Gouvernorat ou délégation invalide")
    if delegation.governorate_code != governorate.code:
        raise ValueError("La délégation ne correspond pas au gouvernorat sélectionné")
    return governorate, delegation


def geography_payload(db: Session) -> dict:
    governorates = db.scalars(select(ReferenceGovernorate).order_by(ReferenceGovernorate.label)).all()
    delegations = db.scalars(select(ReferenceDelegation).order_by(ReferenceDelegation.governorate_code, ReferenceDelegation.label)).all()
    return {
        "governorates": [{"code": row.code, "label": row.label} for row in governorates],
        "delegations": [
            {"code": row.code, "governorate_code": row.governorate_code, "label": row.label}
            for row in delegations
        ],
    }
