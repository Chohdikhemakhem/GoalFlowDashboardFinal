from datetime import date


PRIORITY_RANK = {"P1": 1, "P2": 2, "P3": 3}


def _rate(glp, disbursed):
    if glp is None or disbursed is None:
        return None
    try:
        glp_value = float(glp)
        disbursed_value = float(disbursed)
    except (TypeError, ValueError):
        return None
    if glp_value < 0 or disbursed_value <= 0:
        return None
    return glp_value / disbursed_value * 100


def _number(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def score_loan(row: dict, previous: dict | None, config: dict, *, today: date | None = None):
    """Rule-based Planning priority. PAR bands remain descriptive only."""
    rules = config["business_rules"]
    dpd = int(row.get("days_overdue") or 0)
    exit_dpd = int(rules["planning_exit_dpd"])
    eligible = dpd < exit_dpd
    reasons = []
    candidates = []

    current_rate = _rate(row.get("glp"), row.get("disbursement_amount"))
    previous_rate = _rate(previous.get("glp"), previous.get("disbursement_amount")) if previous else None
    rate_drop = previous_rate - current_rate if current_rate is not None and previous_rate is not None else None
    rate_p1 = rules.get("repayment_rate_max_p1")
    rate_p2 = rules.get("repayment_rate_max_p2")
    if current_rate is not None and rate_p1 is not None and rate_p2 is not None:
        if current_rate <= float(rate_p1):
            candidates.append(("P1", "REPAYMENT_RATE_LOW_P1", "Taux de remboursement courant sous le seuil P1", round(current_rate, 2)))
        elif current_rate <= float(rate_p2):
            candidates.append(("P2", "REPAYMENT_RATE_LOW_P2", "Taux de remboursement courant sous le seuil P2", round(current_rate, 2)))

    days_before_par30 = max(0, 30 - dpd) if dpd <= 30 else None
    if dpd < 30 and days_before_par30 <= int(rules["par30_risk_p1_days"]):
        candidates.append(("P1", "PAR30_RISK_P1", "Passage en PAR30 imminent", days_before_par30))
    elif dpd < 30 and days_before_par30 <= int(rules["par30_risk_p2_days"]):
        candidates.append(("P2", "PAR30_RISK_P2", "Risque proche de passage en PAR30", days_before_par30))

    schedule_remaining = _number(row.get("schedule_remaining"))
    if schedule_remaining is not None and 0 < schedule_remaining <= float(rules["schedule_remaining_max_p1"]):
        candidates.append(("P1", "SCHEDULE_REMAINING_LOW_P1", "Reste Schedule sous le seuil P1", schedule_remaining))
    elif schedule_remaining is not None and 0 < schedule_remaining <= float(rules["schedule_remaining_max_p2"]):
        candidates.append(("P2", "SCHEDULE_REMAINING_LOW_P2", "Reste Schedule sous le seuil P2", schedule_remaining))

    total_due = _number(row.get("total_due"))
    if total_due is not None and total_due <= float(rules["total_due_low_threshold"]):
        candidates.append(("P2", "TOTAL_DUE_LOW", "TOTAL_DUE_AMT inférieur ou égal au seuil", total_due))

    schedule_date = row.get("next_schedule_date")
    schedule_days = (schedule_date - today).days if today and schedule_date else None
    if schedule_days == 0:
        candidates.append(("P1", "SCHEDULE_DUE_TODAY", "Échéance au jour J", 0))
    elif schedule_days is not None and 0 < schedule_days <= int(rules["j_minus_days"]):
        candidates.append(("P3", "SCHEDULE_J_MINUS", f"Échéance à J-{schedule_days}", schedule_days))

    if not candidates:
        candidates.append(("P3", "DEFAULT_MONITORING", "Surveillance sans déclencheur prioritaire", None))

    priority, _, _, _ = min(candidates, key=lambda item: PRIORITY_RANK[item[0]])
    for candidate_priority, code, label, value in candidates:
        reasons.append({"code": code, "label": label, "value": value, "priority": candidate_priority})
    if not eligible:
        reasons.append({"code": "PLANNING_EXIT_DPD", "label": f"Sortie opérationnelle à {exit_dpd} jours", "value": dpd})

    breakdown = {
        "dpd": dpd,
        "days_before_par30": days_before_par30,
        "repayment_rate": round(current_rate, 2) if current_rate is not None else None,
        "previous_repayment_rate": round(previous_rate, 2) if previous_rate is not None else None,
        "repayment_rate_drop": round(rate_drop, 2) if rate_drop is not None else None,
        "schedule_remaining": schedule_remaining,
        "schedule_due_date": schedule_date.isoformat() if schedule_date else None,
        "total_due_amt": total_due,
        "candidates": [{"priority": p, "code": c, "value": v} for p, c, _l, v in candidates],
    }
    score = {"P1": 100, "P2": 66.67, "P3": 33.33}[priority]
    action = "VISITER" if priority == "P1" else "CONTACTER" if priority == "P2" else "SURVEILLER"
    return {
        "risk_score": score, "final_score": score, "priority": priority,
        "score_breakdown": breakdown, "risk_reasons": reasons,
        "recommended_action": action, "is_planning_eligible": eligible,
        "planning_exclusion_reason": None if eligible else "DPD_120_PLUS",
    }
