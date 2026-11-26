# -*- coding: utf-8 -*-
"""Simulateur TEG (note ACM n°40) : router FastAPI pour Goal Flow Dashboard.

Emplacement : backend/app/api/v1/teg.py
Préfixe     : /api/v1/teg  (le préfixe /api/v1 est ajouté par router.py)

Routes
------
GET  /teg/products   référentiel produits        tout utilisateur connecté
GET  /teg/rules      règles métier courantes     tout utilisateur connecté
POST /teg/simulate   simulation + TEG            tout utilisateur connecté
PUT  /teg/rules      modification des règles     SUPER_ADMIN uniquement

Règles métier
-------------
- Le taux nominal annuel est une règle (colonne teg_rules.nominal_rate) : le client ne l'envoie plus.
- La commission est nulle (0 DT) pour tout produit du secteur ACV : garantie par le moteur (fees_for).
- Les intérêts intercalaires sont désactivés dans cette version : interOn / inter sont acceptés
  pour compatibilité mais jamais pris en compte (le moteur reste intact pour une réactivation future).

Dépendances à adapter si besoin (voir les imports ci-dessous) :
- get_current_user, require_roles : backend/app/api/deps.py  (require_roles prend UN itérable de rôles)
- get_db                          : backend/app/db/session.py
- User, TegRules, TegRulesAudit   : backend/app/models/entities.py
- UserRole                        : backend/app/models/enums.py
- moteur de calcul                : backend/app/services/teg_engine.py (ex-engine.py du simulateur)
"""
import json
import logging
import math
import os
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_module_visible, require_roles
from app.db.session import get_db
from app.models.entities import TegRules, TegRulesAudit, User
from app.models.enums import UserRole
from app.services.teg_engine import fees_for, r3, sector_label, sim_prop, teg_t24

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/teg",
    tags=["teg"],
    dependencies=[Depends(require_module_visible("teg"))],
)

# backend/app/api/v1/teg.py -> parents[3] = backend/
DATA_DIR = Path(os.environ.get("TEG_DATA_DIR", Path(__file__).resolve().parents[3] / "data" / "teg"))
PRODUCTS_FILE = DATA_DIR / "products.json"

RULES_ROW_ID = 1  # une seule ligne de règles dans la table teg_rules
DEFAULT_RULES = {
    "nominalRate": 24.0,
    "feeRate": 2.5,
    "insRate": 0.46,
    "ird": 10.0,
    "acvCap": 6000.0,
    "agrCap": 40000.0,
}

# Intérêts intercalaires : désactivés dans cette version (le moteur les conserve pour une réactivation future).
INTERCALARY_ENABLED = False


# --------------------------------------------------------------------------- schémas
class Rules(BaseModel):
    nominalRate: float = Field(
        DEFAULT_RULES["nominalRate"], ge=0, le=200, description="Taux nominal annuel (%)"
    )
    feeRate: float = Field(DEFAULT_RULES["feeRate"], ge=0, le=100, description="Commission · frais d'étude (% du montant)")
    insRate: float = Field(DEFAULT_RULES["insRate"], ge=0, le=100, description="Assurance interne (% du montant)")
    ird: float = Field(DEFAULT_RULES["ird"], ge=0, description="Assurance IRD interne (DT)")
    acvCap: float = Field(DEFAULT_RULES["acvCap"], ge=0, description="Plafond d'un crédit ACV (DT)")
    agrCap: float = Field(DEFAULT_RULES["agrCap"], ge=0, description="Plafond d'un microcrédit AGR (DT)")


class RulesIn(BaseModel):
    """Corps du PUT : nominalRate et agrCap sont facultatifs (préservés s'ils sont absents)."""

    nominalRate: float | None = Field(default=None, ge=0, le=200)
    feeRate: float = Field(ge=0, le=100)
    insRate: float = Field(ge=0, le=100)
    ird: float = Field(ge=0)
    acvCap: float = Field(ge=0)
    agrCap: float | None = Field(default=None, ge=0)


class SimIn(BaseModel):
    prod: str = ""
    D: float = Field(gt=0, le=10_000_000)
    rate: float | None = Field(
        default=None,
        ge=0,
        le=200,
        description="Obsolète : ignoré. Le taux nominal annuel provient des règles métier.",
    )
    freq: Literal["M", "T", "Q", "S", "A"] = "M"
    ltype: Literal["amort", "flex", "infine"] = "amort"
    n: int = Field(ge=1, le=600)
    grace: int = Field(0, ge=0)
    graceType: Literal["cap", "int", "prin"] = "cap"
    insMode: Literal["int", "ext"] = "int"
    disbDate: date
    firstDate: date | None = None
    interOn: bool = Field(default=False, description="Obsolète : les intérêts intercalaires sont désactivés.")
    inter: Literal[1, 2, 3] = Field(default=1, description="Obsolète : ignoré.")


# --------------------------------------------------------------------------- utilitaires
def _error(status: int, code: str, message: str) -> HTTPException:
    """Erreur au format normalisé de Goal Flow : detail.code + detail.message."""
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def fr(v: float, d: int) -> str:
    """Nombre à la française : 6 001,000."""
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",")


def clean(x):
    """NaN / inf -> null (le JSON strict de Starlette refuse NaN)."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [clean(v) for v in x]
    return x


def sec_fr(s) -> str:
    """Libellé français du secteur ACM (« Agriculture/فلاحة » -> « Agriculture »)."""
    parts = [x.strip() for x in str(s or "").split("/") if x.strip()]
    return next((x for x in parts if any("A" <= c <= "Z" or "a" <= c <= "z" for c in x)), parts[0] if parts else "Non classé")


# --------------------------------------------------------------------------- règles métier (table teg_rules)
def _row_to_rules(row: TegRules | None) -> Rules:
    if row is None:
        return Rules()
    return Rules(
        nominalRate=row.nominal_rate,
        feeRate=row.fee_rate,
        insRate=row.ins_rate,
        ird=row.ird,
        acvCap=row.acv_cap,
        agrCap=row.agr_cap,
    )


def load_rules(db: Session) -> Rules:
    return _row_to_rules(db.get(TegRules, RULES_ROW_ID))


# --------------------------------------------------------------------------- référentiel produits (products.json)
_products_cache: dict = {"mtime": None, "data": {"period": None, "rows": []}}


def load_products() -> dict:
    """Charge products.json ; relu automatiquement si le fichier change (remplacement semestriel)."""
    try:
        mtime = PRODUCTS_FILE.stat().st_mtime
    except OSError:
        logger.warning("Référentiel TEG introuvable : %s", PRODUCTS_FILE)
        return {"period": None, "rows": []}
    if _products_cache["mtime"] == mtime:
        return _products_cache["data"]
    try:
        d = json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.exception("Référentiel TEG illisible : %s", PRODUCTS_FILE)
        return {"period": None, "rows": []}
    rows = [
        {
            "name": str(r[0]).strip(),
            "sec": sec_fr(r[1]),
            "secLabel": sector_label(sec_fr(r[1])),
            "teag": float(r[2]) if r[2] not in (None, "", 0) else None,
            "fam": "ACV" if "ACV" in str(r[3]).upper() else "AGR",
        }
        for r in d.get("rows", [])
        if r and r[0]
    ]
    data = {"period": d.get("period"), "rows": rows}
    _products_cache.update(mtime=mtime, data=data)
    return data


# --------------------------------------------------------------------------- routes
@router.get("/products")
def get_products(_: User = Depends(get_current_user)):
    return load_products()


@router.get("/rules")
def get_rules(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return load_rules(db)


@router.put("/rules")
def put_rules(
    body: RulesIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles({UserRole.SUPER_ADMIN})),
):
    row = db.get(TegRules, RULES_ROW_ID)
    before = _row_to_rules(row).model_dump()
    if row is None:
        row = TegRules(id=RULES_ROW_ID)
        db.add(row)
    row.nominal_rate = body.nominalRate if body.nominalRate is not None else before["nominalRate"]
    row.fee_rate = body.feeRate
    row.ins_rate = body.insRate
    row.ird = body.ird
    row.acv_cap = body.acvCap
    row.agr_cap = body.agrCap if body.agrCap is not None else before["agrCap"]
    row.updated_by_user_id = user.id  # updated_at est mis à jour automatiquement (onupdate=func.now())
    after = _row_to_rules(row)
    # Trace de la modification d'une règle réglementaire (qui, avant, après)
    db.add(TegRulesAudit(modified_by_user_id=user.id, previous_values_json=before, new_values_json=after.model_dump()))
    db.commit()
    logger.info("TEG rules updated by user_id=%s role=%s before=%s after=%s", user.id, user.role.value, before, after.model_dump())
    return after


@router.post("/simulate")
def simulate(s: SimIn, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    if s.firstDate and s.firstDate <= s.disbDate:
        raise _error(422, "TEG_FIRST_DATE_INVALID", "La 1re échéance doit être postérieure à la date de déblocage.")

    rules = load_rules(db)
    prod = None
    if s.prod:
        prod = next((p for p in load_products()["rows"] if p["name"].casefold() == s.prod.strip().casefold()), None)

    cap = None if prod is None else (rules.acvCap if prod["fam"] == "ACV" else rules.agrCap)
    if prod and prod["fam"] == "ACV" and s.D > cap:
        raise _error(
            422,
            "TEG_ACV_CAP_EXCEEDED",
            f"Simulation impossible : un crédit ACV ne peut pas dépasser {fr(cap, 0)} DT de microfinancement "
            f"(montant saisi : {fr(s.D, 3)} DT). Réduisez le montant ou choisissez un produit AGR.",
        )

    # Commission et assurances selon les règles métier ; assurance externe => assurance et IRD nulles.
    # La commission ACV à 0 DT est imposée par le moteur (fees_for) : elle ne dépend pas du client.
    ins_pct = 0 if s.insMode == "ext" else r3(s.D * rules.insRate / 100)
    ird = 0 if s.insMode == "ext" else rules.ird
    p = {
        "D": s.D,
        "rate": rules.nominalRate / 100,
        "freq": s.freq,
        "ltype": s.ltype,
        "n": s.n,
        "grace": s.grace,
        "graceType": s.graceType,
        "fees": fees_for(s.D, rules.feeRate, prod["sec"] if prod else None),
        "ins": r3(ins_pct + ird),
        "disbDate": s.disbDate.isoformat(),
        "firstDate": s.firstDate.isoformat() if s.firstDate else "",
        "firstDatePrinted": True,  # toujours actif : la date saisie est celle imprimée par T24 (non modifiable par le client)
        "inter": s.inter if (INTERCALARY_ENABLED and s.interOn) else 0,
    }
    r = sim_prop(p)
    return clean(
        {
            "params": {**p, "insPct": ins_pct, "ird": ird},
            "product": prod and {**prod, "cap": cap},
            "result": r,
            "tegT24": teg_t24(r, p["disbDate"]),
            "rules": rules.model_dump(),
        }
    )
