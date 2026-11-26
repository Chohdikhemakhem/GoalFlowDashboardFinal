from decimal import Decimal

from app.core.planning_defaults import DEFAULT_PLANNING_CONFIG
from app.services.planning.config import resolve_config
from app.services.planning.risk_engine import calculate_glp, par_level, transition_signals
from app.services.planning.score_engine import score_loan


def run_rule_scenarios(config=None):
    config = resolve_config(config or DEFAULT_PLANNING_CONFIG)
    checks = []
    def check(name, expected, actual):
        checks.append({"name": name, "expected": expected, "actual": actual, "ok": expected == actual})
    check("GLP = principal outstanding + principal dû", Decimal("10500"), calculate_glp(10000, 500))
    bounds = {0:"PREVENTIF", 1:"EARLY_WARNING", 7:"EARLY_WARNING", 8:"EARLY_PAR", 30:"EARLY_PAR", 31:"PAR30", 60:"PAR30", 61:"PAR60", 90:"PAR60", 91:"PAR90", 120:"PAR90", 121:"PAR120", 180:"PAR120", 181:"PAR180", 364:"PAR180", 365:"PAR365+"}
    for dpd, expected in bounds.items(): check(f"DPD {dpd}", expected, par_level(dpd, config))
    check("Nouveau PAR30", True, "NOUVEAU_PAR30" in transition_signals(31, 29))
    check("Basculement PAR30", True, "RISQUE_BASCULEMENT_PAR30" in transition_signals(30, 29))
    row = {"days_overdue":35,"glp":Decimal("10000"),"total_due":Decimal("650"),"loan_credit_risk":None,"client_rating":None,"pd_indicator":None,"last_repayment_date":None,"restructuration_indicator":None,"next_schedule_date":None}
    result = score_loan(row, None, config)
    check("DPD seul ne déclenche pas une priorité", "P3", result["priority"])
    check("Score final sans ajustement", result["risk_score"], result["final_score"])
    configured_rate = resolve_config(config)
    configured_rate["business_rules"]["repayment_rate_max_p1"] = 20
    configured_rate["business_rules"]["repayment_rate_max_p2"] = 30
    check("Taux courant à la borne P1", "P1", score_loan({"days_overdue": 80, "glp": 20, "disbursement_amount": 100, "total_due": 500}, None, configured_rate)["priority"])
    check("Taux courant à la borne P2", "P2", score_loan({"days_overdue": 80, "glp": 30, "disbursement_amount": 100, "total_due": 500}, None, configured_rate)["priority"])
    check("Reste Schedule à 500 DT", "P1", score_loan({"days_overdue": 80, "schedule_remaining": 500, "total_due": 500}, None, config)["priority"])
    check("Reste Schedule à 1 000 DT", "P2", score_loan({"days_overdue": 80, "schedule_remaining": 1000, "total_due": 500}, None, config)["priority"])
    check("TOTAL_DUE_AMT à 200 DT", "P2", score_loan({"days_overdue": 80, "total_due": 200}, None, config)["priority"])
    return {"passed": sum(x["ok"] for x in checks), "failed": sum(not x["ok"] for x in checks), "scenarios": checks}
