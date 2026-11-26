from copy import deepcopy
from datetime import date
from decimal import Decimal
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest

from app.core.planning_defaults import DEFAULT_PLANNING_CONFIG
from app.services.planning.config import validate_config
from app.services.planning.risk_engine import calculate_glp, par_level, transition_signals
from app.services.planning.rule_scenarios import run_rule_scenarios
from app.services.planning.score_engine import score_loan


def test_glp_and_par_boundaries():
    assert calculate_glp(10_000, 500) == Decimal("10500")
    expected = {0:"PREVENTIF",1:"EARLY_WARNING",7:"EARLY_WARNING",8:"EARLY_PAR",30:"EARLY_PAR",31:"PAR30",60:"PAR30",61:"PAR60",90:"PAR60",91:"PAR90",120:"PAR90",121:"PAR120",180:"PAR120",181:"PAR180",364:"PAR180",365:"PAR365+"}
    assert {day:par_level(day) for day in expected} == expected


def test_transition_signals():
    assert "RISQUE_BASCULEMENT_PAR30" in transition_signals(30,29)
    assert "NOUVEAU_PAR30" in transition_signals(31,29)


def test_dpd_does_not_create_an_independent_priority_with_missing_history():
    row={"days_overdue":35,"glp":Decimal("10000"),"total_due":Decimal("650"),"loan_credit_risk":None,"client_rating":None,"pd_indicator":None,"last_repayment_date":None,"restructuration_indicator":None,"next_schedule_date":None}
    result=score_loan(row,None,DEFAULT_PLANNING_CONFIG)
    assert result["priority"] == "P3"
    assert result["final_score"] == result["risk_score"]
    assert result["score_breakdown"]["repayment_rate"] is None
    assert result["score_breakdown"]["repayment_rate_drop"] is None
    assert not any(reason["code"] == "DPD_BASE" for reason in result["risk_reasons"])
    assert any(reason["code"] == "DEFAULT_MONITORING" for reason in result["risk_reasons"])


def _config_with_rate_thresholds(p1=20, p2=30):
    config = deepcopy(DEFAULT_PLANNING_CONFIG)
    config["business_rules"]["repayment_rate_max_p1"] = p1
    config["business_rules"]["repayment_rate_max_p2"] = p2
    return config


@pytest.mark.parametrize(
    "rate,expected",
    [(10, "P1"), (20, "P1"), (25, "P2"), (30, "P2"), (31, "P3")],
)
def test_current_repayment_rate_uses_maximum_thresholds(rate, expected):
    config = _config_with_rate_thresholds()
    current = {
        "days_overdue": 80,
        "glp": Decimal(str(rate)),
        "disbursement_amount": Decimal("100"),
        "total_due": Decimal("500"),
    }
    previous = {"glp": Decimal("90"), "disbursement_amount": Decimal("100")}
    result = score_loan(current, previous, config)
    assert result["score_breakdown"]["repayment_rate"] == rate
    assert result["priority"] == expected


@pytest.mark.parametrize("glp,disbursed", [(None, 100), (20, None), (20, 0), (20, -1)])
def test_invalid_repayment_rate_inputs_do_not_trigger_priority(glp, disbursed):
    result = score_loan(
        {"days_overdue": 80, "glp": glp, "disbursement_amount": disbursed, "total_due": 500},
        None,
        _config_with_rate_thresholds(),
    )
    assert result["score_breakdown"]["repayment_rate"] is None
    assert result["priority"] == "P3"


def test_rate_rule_is_disabled_until_both_thresholds_are_configured():
    result = score_loan(
        {"days_overdue": 80, "glp": 10, "disbursement_amount": 100, "total_due": 500},
        None,
        DEFAULT_PLANNING_CONFIG,
    )
    assert result["priority"] == "P3"


@pytest.mark.parametrize(
    "remaining,expected",
    [(300, "P1"), (500, "P1"), (501, "P2"), (700, "P2"), (1000, "P2"), (1001, "P3"), (0, "P3"), (None, "P3")],
)
def test_schedule_remaining_uses_maximum_thresholds_and_ignores_non_positive_values(remaining, expected):
    result = score_loan(
        {"days_overdue": 80, "schedule_remaining": remaining, "total_due": 500},
        None,
        DEFAULT_PLANNING_CONFIG,
    )
    assert result["priority"] == expected


@pytest.mark.parametrize("total_due,expected", [(50, "P2"), (100, "P2"), (200, "P2"), (201, "P3")])
def test_total_due_uses_inclusive_maximum_threshold(total_due, expected):
    result = score_loan({"days_overdue": 80, "total_due": total_due}, None, DEFAULT_PLANNING_CONFIG)
    assert result["priority"] == expected


@pytest.mark.parametrize(
    "rate,schedule_remaining,total_due,expected,codes",
    [
        (10, 1200, 500, "P1", {"REPAYMENT_RATE_LOW_P1"}),
        (80, 300, 500, "P1", {"SCHEDULE_REMAINING_LOW_P1"}),
        (25, 300, 500, "P1", {"REPAYMENT_RATE_LOW_P2", "SCHEDULE_REMAINING_LOW_P1"}),
        (25, 1200, 100, "P2", {"REPAYMENT_RATE_LOW_P2", "TOTAL_DUE_LOW"}),
    ],
)
def test_highest_priority_wins_when_multiple_rules_match(rate, schedule_remaining, total_due, expected, codes):
    result = score_loan(
        {
            "days_overdue": 80,
            "glp": rate,
            "disbursement_amount": 100,
            "schedule_remaining": schedule_remaining,
            "total_due": total_due,
        },
        None,
        _config_with_rate_thresholds(),
    )
    assert result["priority"] == expected
    assert codes <= {reason["code"] for reason in result["risk_reasons"]}


@pytest.mark.parametrize("dpd,days_left,expected", [(20, 10, "P3"), (25, 5, "P2"), (29, 1, "P1"), (30, 0, "P3")])
def test_days_remaining_before_par30(dpd, days_left, expected):
    result = score_loan({"days_overdue": dpd, "glp": 1000, "disbursement_amount": 1000, "total_due": 500}, None, DEFAULT_PLANNING_CONFIG)
    assert result["score_breakdown"]["days_before_par30"] == days_left
    assert result["priority"] == expected


@pytest.mark.parametrize(
    "day_offset,expected_priority,expected_code",
    [(-8, "P3", None), (-7, "P3", "SCHEDULE_J_MINUS"), (-1, "P3", "SCHEDULE_J_MINUS"), (0, "P1", "SCHEDULE_DUE_TODAY"), (1, "P3", None)],
)
def test_schedule_day_boundaries(day_offset, expected_priority, expected_code):
    today = date(2026, 11, 10)
    schedule_date = date.fromordinal(today.toordinal() - day_offset)
    result = score_loan(
        {"days_overdue": 80, "next_schedule_date": schedule_date, "total_due": 500},
        None,
        DEFAULT_PLANNING_CONFIG,
        today=today,
    )
    codes = {reason["code"] for reason in result["risk_reasons"]}
    assert result["priority"] == expected_priority
    if expected_code is None:
        assert "SCHEDULE_J_MINUS" not in codes
        assert "SCHEDULE_DUE_TODAY" not in codes
    else:
        assert expected_code in codes


@pytest.mark.parametrize("dpd,eligible", [(119, True), (120, False), (121, False)])
def test_planning_exit_boundary(dpd, eligible):
    result = score_loan({"days_overdue": dpd, "total_due": 500}, None, DEFAULT_PLANNING_CONFIG)
    assert result["is_planning_eligible"] is eligible


def test_schedule_remaining_j_rules_and_dpd_120_exclusion():
    due = date(2026, 11, 10)
    result = score_loan({"days_overdue": 80, "schedule_remaining": 1500, "next_schedule_date": due, "total_due": 500}, None, DEFAULT_PLANNING_CONFIG, today=due)
    assert result["priority"] == "P1"
    assert any(reason["code"] == "SCHEDULE_DUE_TODAY" for reason in result["risk_reasons"])
    excluded = score_loan({"days_overdue": 120, "total_due": 500}, None, DEFAULT_PLANNING_CONFIG, today=due)
    assert excluded["is_planning_eligible"] is False
    assert excluded["planning_exclusion_reason"] == "DPD_120_PLUS"


def test_config_validation_and_scenarios():
    validate_config(DEFAULT_PLANNING_CONFIG)
    invalid={**DEFAULT_PLANNING_CONFIG,"weights":{**DEFAULT_PLANNING_CONFIG["weights"],"dpd":24}}
    with pytest.raises(ValueError):validate_config(invalid)
    outcomes=run_rule_scenarios()
    assert outcomes["failed"] == 0, outcomes["scenarios"]


def test_config_rejects_invalid_new_threshold_ordering():
    invalid_rate = _config_with_rate_thresholds(30, 20)
    with pytest.raises(ValueError, match="taux de remboursement"):
        validate_config(invalid_rate)
    incomplete_rate = _config_with_rate_thresholds(20, None)
    with pytest.raises(ValueError, match="renseignés ensemble"):
        validate_config(incomplete_rate)
    invalid_schedule = deepcopy(DEFAULT_PLANNING_CONFIG)
    invalid_schedule["business_rules"]["schedule_remaining_max_p1"] = 1000
    invalid_schedule["business_rules"]["schedule_remaining_max_p2"] = 500
    with pytest.raises(ValueError, match="Schedule P1"):
        validate_config(invalid_schedule)
