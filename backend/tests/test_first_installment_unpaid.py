from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from app.services.first_installment_unpaid import analyse_first_installments


TODAY = date(2026, 11, 11)


def loan(contract="C-1", amount="10000"):
    return SimpleNamespace(
        contract_no=contract, agency_name="AGENCE ARIANA", agent_name="GP A",
        client_name="Nom", client_first_name="Prenom", client_id="CLIENT-1",
        disbursement_date=date(2026, 1, 15), disbursement_amount=Decimal(amount),
        principal_outstanding=Decimal("7000"), principal_due=Decimal("500"),
        category_desc="Micro", total_overdue_days=None, days_overdue=12,
    )


def schedule(number, due, *, interest_due="50", principal_due="100", principal_paid="0", interest_paid="0", all_paid=False, contract="C-1", row_id=None):
    return SimpleNamespace(
        id=row_id or number, account_number=contract, installment_no=number, due_date=due,
        interest_due=Decimal(interest_due), principal_due=Decimal(principal_due),
        principal_paid=Decimal(principal_paid), interest_paid=Decimal(interest_paid), all_paid=all_paid,
    )


def analyse(rows, loans=None):
    return analyse_first_installments(loans or [loan()], rows, today=TODAY, known_agencies={"AGENCEARIANA"})


def test_paid_first_real_installment_is_excluded():
    assert analyse([schedule(1, TODAY - timedelta(days=1), all_paid=True)]) == []


def test_unpaid_and_partially_paid_first_installments_are_included():
    unpaid = analyse([schedule(1, TODAY - timedelta(days=1))])[0]
    partial = analyse([schedule(1, TODAY - timedelta(days=1), interest_paid="5")])[0]
    assert unpaid["status"] == "Impayé"
    assert partial["status"] == "Partiellement payé"


def test_grace_month_is_ignored_and_today_or_future_first_due_is_excluded():
    grace = schedule(1, TODAY - timedelta(days=30), interest_due="0", principal_due="0")
    result = analyse([grace, schedule(2, TODAY - timedelta(days=1))])
    assert result[0]["first_due_date"] == TODAY - timedelta(days=1)
    assert analyse([schedule(1, TODAY)]) == []
    assert analyse([schedule(1, TODAY + timedelta(days=1))]) == []


def test_counts_all_unpaid_and_partially_paid_due_installments_after_first_real_one():
    rows = [
        schedule(1, TODAY - timedelta(days=10)),
        schedule(2, TODAY - timedelta(days=5), interest_paid="1"),
        schedule(3, TODAY - timedelta(days=3), all_paid=True),
        schedule(4, TODAY + timedelta(days=1)),
    ]
    assert analyse(rows)[0]["unpaid_installments_count"] == 2


def test_flexible_requires_more_than_three_interest_only_real_installments_followed_by_principal():
    flexible_rows = [schedule(index, TODAY - timedelta(days=20 - index), interest_due="25", principal_due="0") for index in range(1, 5)]
    flexible_rows.append(schedule(5, TODAY - timedelta(days=1), principal_due="100"))
    assert analyse(flexible_rows)[0]["payment_type"] == "Flexible"
    monthly_rows = [schedule(index, TODAY - timedelta(days=20 - index), interest_due="25", principal_due="0") for index in range(1, 4)]
    monthly_rows.append(schedule(4, TODAY - timedelta(days=1), principal_due="100"))
    assert analyse(monthly_rows)[0]["payment_type"] == "Paiement mensuel"


def test_only_contracts_present_in_both_sources_and_normalized_contracts_are_returned_once():
    rows = [schedule(1, TODAY - timedelta(days=1), contract=" C-1.0 ", row_id=1)]
    duplicate_loans = [loan("C-1"), loan(" C-1.0 ")]
    result = analyse(rows, duplicate_loans)
    assert len(result) == 1
    assert result[0]["glp"] == Decimal("7500")
    assert result[0]["mob"] == 1 and result[0]["yob"] == 2026
    assert result[0]["amount_band"] == "< 20 000 DT"
