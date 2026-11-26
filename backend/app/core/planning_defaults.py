"""Provisional, versioned defaults for Planning DAO."""

DEFAULT_PLANNING_CONFIG = {
    "weights": {"dpd": 25, "glp": 20, "due": 15, "aggravation": 15, "credit_risk": 10, "payment_history": 5, "restructuring": 5, "schedule_proximity": 5},
    "normalization": {"dpd_max": 365, "glp_max": 100000, "due_max": 50000, "evolution_max": 30, "neutral_missing": 50},
    "par_bands": [{"max": 0, "label": "PREVENTIF"}, {"max": 7, "label": "EARLY_WARNING"}, {"max": 30, "label": "EARLY_PAR"}, {"max": 60, "label": "PAR30"}, {"max": 90, "label": "PAR60"}, {"max": 120, "label": "PAR90"}, {"max": 180, "label": "PAR120"}, {"max": 364, "label": "PAR180"}, {"max": None, "label": "PAR365+"}],
    "priority_thresholds": {"p1": 80, "p2": 60, "p3": 40, "p4": 20, "high_glp": 50000, "high_credit_risk": 75},
    "recommended_actions": {"dpd_29": "ACTION AVANT BASCULEMENT PAR30", "par90_plus": "TRAITEMENT CRITIQUE / ESCALADE", "par60_plus": "VISITE / SUIVI RENFORCÉ", "par30_plus": "APPEL / VISITE SELON RISQUE", "early_par": "APPEL URGENT", "early_warning": "APPEL PRÉVENTIF", "preventive": "SURVEILLANCE / RAPPEL D’ÉCHÉANCE"},
    "mappings": {"client_rating": {}, "pd_indicator": {}, "loan_credit_risk": {}},
    "restructuration_values": ["OUI", "YES", "RESTRUCTURE", "RESTRUCTURÉ", "RESTRUCTURED"],
    "comparison_gap_warning_days": 5,
    "business_rules": {
        # Explicit configuration is required: legacy 10/5 drop values are not
        # valid defaults for the current repayment-rate rule.
        "repayment_rate_max_p1": None,
        "repayment_rate_max_p2": None,
        "repayment_rate_drop_p1": 10,
        "repayment_rate_drop_p2": 5,
        "dpd_p1_max": 15,
        "dpd_p2_max": 60,
        "par30_risk_p1_days": 3,
        "par30_risk_p2_days": 7,
        "schedule_remaining_p1": 1000,
        "schedule_remaining_p2": 500,
        "schedule_remaining_max_p1": 500,
        "schedule_remaining_max_p2": 1000,
        "total_due_low_threshold": 200,
        "j_minus_days": 7,
        "planning_exit_dpd": 120,
    },
}
