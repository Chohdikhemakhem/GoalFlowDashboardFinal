from __future__ import annotations

import os
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DB_PATH = BACKEND_DIR / "tmp_restructured_status.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET_KEY"] = "RestructuredStatusTestsNeedAVeryStrongSecret!2026"
os.environ["ENVIRONMENT"] = "test"
os.environ["COOKIE_SECURE"] = "false"

from app.core.config import get_settings

get_settings.cache_clear()

from app.db.base import Base
from app.db.migrations import add_missing_columns
from app.db.session import SessionLocal, engine
from app.models.entities import ImportBatch, LoanRaw, RestructuredContract
from app.models.enums import ImportBatchType
from app.services.restructured import (
    CONSOLIDATED_FAMILY,
    RESTRUCTURED_FAMILY,
    refresh_restructured_contract_statuses_for_current_batch,
)


class RestructuredContractStatusTestCase(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        add_missing_columns(engine)

    def _batch(self, contracts: list[str], *, snapshot_date: date = date(2026, 10, 19)) -> ImportBatch:
        with SessionLocal() as db:
            batch = ImportBatch(
                batch_type=ImportBatchType.CURRENT_STATE,
                snapshot_date=snapshot_date,
                file_name="current_state.xlsx",
            )
            db.add(batch)
            db.flush()
            for index, contract_no in enumerate(contracts, start=1):
                db.add(
                    LoanRaw(
                        contract_no=contract_no,
                        client_id=f"CLI-{index}",
                        agency_name="Agence Centre",
                        agent_name="GP Centre",
                        disbursement_amount=Decimal("1000"),
                        principal_outstanding=Decimal("900"),
                        principal_due=Decimal("100"),
                        days_overdue=0,
                        total_due=Decimal("1000"),
                        disbursement_date=date(2026, 1, 1),
                        snapshot_date=snapshot_date,
                        import_batch_id=batch.id,
                    )
                )
            db.commit()
            db.refresh(batch)
            return batch

    def _seed_contracts(self) -> None:
        with SessionLocal() as db:
            db.add_all(
                [
                    RestructuredContract(
                        contract_no="RST-001",
                        normalized_contract_no="RST-001",
                        credit_family=RESTRUCTURED_FAMILY,
                    ),
                    RestructuredContract(
                        contract_no="CONS-001",
                        normalized_contract_no="CONS-001",
                        credit_family=CONSOLIDATED_FAMILY,
                    ),
                ]
            )
            db.commit()

    def test_present_absent_and_return_are_reconciled_without_deletion(self) -> None:
        self._seed_contracts()
        batch = self._batch(["RST-001"])
        with SessionLocal() as db:
            summary = refresh_restructured_contract_statuses_for_current_batch(
                db, db.get(ImportBatch, batch.id)
            )
            db.commit()
            statuses = {
                row.contract_no: row.statut
                for row in db.query(RestructuredContract).order_by(RestructuredContract.contract_no)
            }
            self.assertEqual(statuses, {"CONS-001": "INACTIF", "RST-001": "ACTIF"})
            self.assertEqual(summary["active"], 1)
            self.assertEqual(db.query(RestructuredContract).count(), 2)

        batch = self._batch(["CONS-001"])
        with SessionLocal() as db:
            refresh_restructured_contract_statuses_for_current_batch(db, db.get(ImportBatch, batch.id))
            db.commit()
            statuses = {
                row.contract_no: row.statut
                for row in db.query(RestructuredContract).order_by(RestructuredContract.contract_no)
            }
            self.assertEqual(statuses, {"CONS-001": "ACTIF", "RST-001": "INACTIF"})

    def test_repeated_reconciliation_is_idempotent(self) -> None:
        self._seed_contracts()
        batch = self._batch(["RST-001"])
        with SessionLocal() as db:
            first = refresh_restructured_contract_statuses_for_current_batch(db, db.get(ImportBatch, batch.id))
            second = refresh_restructured_contract_statuses_for_current_batch(db, db.get(ImportBatch, batch.id))
            self.assertTrue(first["applied"])
            self.assertEqual(second["updated"], 0)
            self.assertEqual(db.query(RestructuredContract).count(), 2)

    def test_empty_current_state_does_not_change_statuses(self) -> None:
        self._seed_contracts()
        with SessionLocal() as db:
            db.query(RestructuredContract).update({RestructuredContract.statut: "ACTIF"})
            batch = ImportBatch(batch_type=ImportBatchType.CURRENT_STATE, snapshot_date=date(2026, 10, 20), file_name="empty.xlsx")
            db.add(batch)
            db.commit()
            result = refresh_restructured_contract_statuses_for_current_batch(db, batch)
            self.assertFalse(result["applied"])
            self.assertEqual({row.statut for row in db.query(RestructuredContract)}, {"ACTIF"})

    def test_startup_status_migration_is_idempotent(self) -> None:
        self._seed_contracts()
        self._batch(["RST-001"])

        # The startup migration is safe to rerun and derives statuses from the
        # latest non-empty CURRENT_STATE rather than assuming every row active.
        add_missing_columns(engine)
        add_missing_columns(engine)
        with SessionLocal() as db:
            statuses = {
                row.contract_no: row.statut
                for row in db.query(RestructuredContract).order_by(RestructuredContract.contract_no)
            }
        self.assertEqual(statuses, {"CONS-001": "INACTIF", "RST-001": "ACTIF"})


if __name__ == "__main__":
    unittest.main()
