from datetime import date
from decimal import Decimal

from app.core.planning_defaults import DEFAULT_PLANNING_CONFIG


def calculate_glp(principal_outstanding, principal_due):
    if principal_outstanding is None or principal_due is None:
        return None
    return Decimal(str(principal_outstanding)) + Decimal(str(principal_due))


def par_level(dpd: int | None, config: dict | None = None) -> str | None:
    if dpd is None or dpd < 0:
        return None
    if dpd == 0:
        return "PREVENTIF"
    for band in (config or DEFAULT_PLANNING_CONFIG).get("par_bands", []):
        if band["max"] is None or dpd <= band["max"]:
            return band["label"]
    return "PAR365+"


def transition_signals(current_dpd: int | None, previous_dpd: int | None) -> list[str]:
    if current_dpd is None or previous_dpd is None:
        return []
    signals = []
    if previous_dpd <= 30 < current_dpd:
        signals.append("NOUVEAU_PAR30")
    if previous_dpd <= 60 < current_dpd:
        signals.append("NOUVEAU_PAR60")
    if previous_dpd <= 90 < current_dpd:
        signals.append("NOUVEAU_PAR90")
    if current_dpd > previous_dpd:
        signals.append("AGGRAVATION_DPD")
    if previous_dpd > 30 and current_dpd <= 30:
        signals.append("SORTIE_PAR")
    if previous_dpd < 30 <= current_dpd:
        signals.append("RISQUE_BASCULEMENT_PAR30")
    return signals


def date_gap(current: date | None, previous: date | None) -> int | None:
    return (current - previous).days if current and previous else None
