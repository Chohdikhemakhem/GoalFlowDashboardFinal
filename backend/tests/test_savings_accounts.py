import asyncio
from datetime import date
from decimal import Decimal
from io import BytesIO

import pandas as pd
import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.services.savings_accounts as savings_service
from app.api.v1.savings import export_clients
from app.db.base import Base
from app.models.entities import Agency, Agent, ImportBatch, LoanRaw, SavingAccountSnapshot, SavingImportBatch, SavingImportIssue, User
from app.models.enums import ImportBatchType, UserRole
from app.services.savings_accounts import client_page, import_saving_snapshot, iter_saving_account_export_rows, savings_summary


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    tables = [Agency.__table__, Agent.__table__, User.__table__, ImportBatch.__table__, LoanRaw.__table__, SavingImportBatch.__table__, SavingAccountSnapshot.__table__, SavingImportIssue.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as session:
        agency = Agency(name="AGENCE TEST")
        session.add(agency); session.flush()
        agent = Agent(name="GP.TEST", agency_id=agency.id, is_active=True)
        admin = User(email="admin@test.local", full_name="Admin", hashed_password="x", role=UserRole.SUPER_ADMIN)
        session.add_all([agent, admin]); session.flush()
        batch = ImportBatch(batch_type=ImportBatchType.CURRENT_STATE, snapshot_date=date(2026, 11, 12), file_name="current.xlsx")
        session.add(batch); session.flush()
        session.add(LoanRaw(contract_no="CREDIT-1", client_id="CLIENT-A", agency_name=agency.name, agent_name=agent.name, disbursement_amount=0, principal_outstanding=0, principal_due=0, interest_due_amt=0, total_scheduled_amount=0, total_scheduled_amount_provided=False, teg_rate=0, days_overdue=0, total_due=0, disbursement_date=date(2026, 1, 1), snapshot_date=date(2026, 11, 12), import_batch_id=batch.id))
        session.commit()
        yield session, admin


def workbook(rows, columns=None):
    frame = pd.DataFrame(rows, columns=columns)
    output = BytesIO()
    frame.to_excel(output, index=False)
    return output.getvalue()


def csv_content(rows, *, separator=";"):
    return pd.DataFrame(rows).to_csv(index=False, sep=separator).encode("utf-8-sig")


async def _response_bytes(response) -> bytes:
    return b"".join([chunk async for chunk in response.body_iterator])


@pytest.mark.parametrize("separator", [";", ","])
def test_saving_import_accepts_csv_with_the_same_distinct_account_balance(separator, db):
    session, admin = db
    content = csv_content([
        {"Account/contract Number": "001", "Client number": "CLIENT-A", "Client Name": "\u00c9lodie", "Outstanding principal": "1 000,00"},
        {"Account/contract Number": "002", "Client number": "CLIENT-A", "Client Name": "\u00c9lodie", "Outstanding principal": "250,50"},
    ], separator=separator)

    result = import_saving_snapshot(session, content, "MCR_SAVING.csv", admin)

    assert result["status"] == "VALID"
    assert result["imported_rows"] == 2
    assert savings_summary(session, admin)["total_balance"] == Decimal("-1250.50")
    assert [row.account_number for row in session.scalars(select(SavingAccountSnapshot).order_by(SavingAccountSnapshot.account_number))] == ["001", "002"]


def test_saving_import_replaces_prior_snapshot_and_inverts_only_account_balances(db):
    session, admin = db
    content = workbook([
        {"Account/contract Number": "001", "Client number": "CLIENT-A", "Client Name": "A", "Outstanding principal": "1 000,00"},
        {"Account/contract Number": "002", "Client number": "CLIENT-A", "Client Name": "A", "Outstanding principal": "500"},
        {"Account/contract Number": "003", "Client number": "CLIENT-B", "Client Name": "B", "Outstanding principal": "300"},
    ])
    result = import_saving_snapshot(session, content, "MCR_SAVING.xlsx", admin)
    assert result["imported_rows"] == 3
    assert result["recognized_client_count"] == 1
    # Client B stays in the snapshot, but does not leak into scoped dashboard totals.
    assert session.query(SavingAccountSnapshot).count() == 3
    summary = savings_summary(session, admin)
    assert summary["total_balance"] == Decimal("-1500.00")
    assert summary["client_count"] == 1
    page = client_page(session, admin, q=None, agency_id=None, agent_id=None, sort="balance_desc", limit=20, offset=0)
    assert page["items"][0]["total_balance"] == Decimal("-1500.00")
    changed = workbook([
        {"Account/contract Number": "001", "Client number": "CLIENT-A", "Client Name": "A", "Outstanding principal": "900"},
    ])
    import_saving_snapshot(session, changed, "MCR_SAVING_2.xlsx", admin)
    # The new state physically replaces the former MCR_SAVING snapshot: the
    # account absent from the second file cannot leak into dashboard/reporting.
    assert savings_summary(session, admin)["total_balance"] == Decimal("-900.00")
    assert session.query(SavingImportBatch).count() == 1
    assert session.query(SavingAccountSnapshot).count() == 1
    stored = session.scalar(select(SavingAccountSnapshot))
    assert stored.account_number == "001"
    assert stored.source_outstanding_principal == Decimal("900.00")
    assert stored.outstanding_principal == Decimal("-900.00")
    repeat = import_saving_snapshot(session, changed, "renamed.xlsx", admin)
    assert repeat["duplicate"] is True
    assert session.query(SavingImportBatch).count() == 1


def test_saving_import_rejects_missing_columns_and_consolidates_consistent_duplicate_accounts(db):
    session, admin = db
    with pytest.raises(ValueError, match="Colonnes obligatoires manquantes"):
        import_saving_snapshot(session, workbook([{"Client number": "A"}]), "bad.xlsx", admin)
    content = workbook([
        {"Account/contract Number": "001", "Client number": "CLIENT-A", "Outstanding principal": "100"},
        {"Account/contract Number": "001", "Client number": "CLIENT-A", "Outstanding principal": "100"},
    ])
    result = import_saving_snapshot(session, content, "dupe.xlsx", admin)
    assert result["status"] == "VALID"
    assert result["imported_rows"] == 1
    assert result["rejected_rows"] == 0
    assert result["consolidated_rows"] == 1
    assert session.query(SavingAccountSnapshot).count() == 1


def test_savings_kpis_count_each_distinct_account_by_its_inverted_balance(db):
    session, admin = db
    content = workbook([
        # -100 source becomes +100: creditor.
        {"Account/contract Number": "creditor", "Client number": "CLIENT-A", "Outstanding principal": "-100"},
        # +250 source becomes -250: negative balance.
        {"Account/contract Number": "negative", "Client number": "CLIENT-A", "Outstanding principal": "250"},
        {"Account/contract Number": "zero", "Client number": "CLIENT-A", "Outstanding principal": "0"},
        # Same movement/account: consolidated and never double-counted.
        {"Account/contract Number": "negative", "Client number": "CLIENT-A", "Outstanding principal": "250"},
    ])
    result = import_saving_snapshot(session, content, "kpis.xlsx", admin)
    summary = savings_summary(session, admin)

    assert result["consolidated_rows"] == 1
    assert summary["total_balance"] == Decimal("-150.00")
    assert summary["creditor_account_count"] == 1
    assert summary["negative_balance_account_count"] == 1
    assert summary["zero_balance_account_count"] == 1
    assert summary["account_count"] == 3
    assert (
        summary["creditor_account_count"]
        + summary["negative_balance_account_count"]
        + summary["zero_balance_account_count"]
        == summary["account_count"]
    )


def test_saving_import_rolls_back_replacement_when_a_duplicate_account_conflicts(db):
    session, admin = db
    valid = workbook([
        {"Account/contract Number": "stable", "Client number": "CLIENT-A", "Outstanding principal": "100"},
    ])
    import_saving_snapshot(session, valid, "valid.xlsx", admin)
    content = workbook([
        {"Account/contract Number": "001", "Client number": "CLIENT-A", "Outstanding principal": "100"},
        {"Account/contract Number": "001", "Client number": "CLIENT-A", "Outstanding principal": "200"},
    ])
    result = import_saving_snapshot(session, content, "conflict.xlsx", admin)
    assert result["status"] == "FAILED"
    assert result["rejected_rows"] == 1
    # The failed batch is only an auditable diagnostic; the prior valid
    # operational snapshot survives intact.
    assert session.query(SavingAccountSnapshot).count() == 1
    assert savings_summary(session, admin)["total_balance"] == Decimal("-100.00")
    assert session.query(SavingImportBatch).filter_by(status="VALID").count() == 1
    assert session.query(SavingImportIssue).filter_by(import_batch_id=result["id"]).count() == 1


def test_saving_replacement_rolls_back_if_pruning_old_rows_fails(db, monkeypatch):
    session, admin = db
    initial = workbook([
        {"Account/contract Number": "stable", "Client number": "CLIENT-A", "Outstanding principal": "100"},
    ])
    import_saving_snapshot(session, initial, "initial.xlsx", admin)

    def fail_after_new_rows_are_staged(*_args, **_kwargs):
        raise RuntimeError("suppression simulee impossible")

    monkeypatch.setattr(savings_service, "_retain_only_saving_batch", fail_after_new_rows_are_staged)
    replacement = workbook([
        {"Account/contract Number": "replacement", "Client number": "CLIENT-A", "Outstanding principal": "900"},
    ])
    with pytest.raises(RuntimeError, match="suppression simulee impossible"):
        import_saving_snapshot(session, replacement, "replacement.xlsx", admin)

    # The rollback removes the staged replacement and restores the prior
    # operational reference exactly as it was before the failed transaction.
    assert session.query(SavingImportBatch).count() == 1
    assert session.query(SavingAccountSnapshot).count() == 1
    assert session.scalar(select(SavingAccountSnapshot.account_number)) == "stable"
    assert savings_summary(session, admin)["total_balance"] == Decimal("-100.00")


@pytest.mark.parametrize("account_count", [300, 500, 1_000, 10_000, 47_371])
def test_saving_detail_export_iterator_never_uses_the_ui_page_limit(db, account_count):
    session, admin = db
    batch = SavingImportBatch(
        snapshot_date=date(2026, 11, 12), file_name="export.xlsx", content_hash=f"export-{account_count}", status="VALID",
    )
    session.add(batch); session.flush()
    agency = session.scalar(select(Agency))
    agent = session.scalar(select(Agent))
    session.bulk_save_objects([
        SavingAccountSnapshot(
            import_batch_id=batch.id,
            source_row_number=index + 2,
            account_number=f"ACCOUNT-{index:05d}",
            client_number="CLIENT-A",
            source_outstanding_principal=Decimal("100.00"),
            outstanding_principal=Decimal("-100.00"),
            agency_id=agency.id,
            agent_id=agent.id,
            match_status="MATCHED",
        )
        for index in range(account_count)
    ])
    session.commit()

    rows = iter_saving_account_export_rows(session, admin, q=None, agency_id=None, agent_id=None, batch_size=257)
    assert sum(1 for _ in rows) == account_count

    response = export_clients(detail=True, q=None, agency_id=None, agent_id=None, db=session, user=admin)
    exported = load_workbook(BytesIO(asyncio.run(_response_bytes(response))), read_only=True)
    # One header row plus every authorised distinct account; no 500-row UI cap.
    assert sum(1 for _ in exported.active.iter_rows()) - 1 == account_count
