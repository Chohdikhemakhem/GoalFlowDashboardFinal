from __future__ import annotations

import os
import sys
import unittest
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DB_PATH = BACKEND_DIR / "tmp_missing_mcr_preservation.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET_KEY"] = "MissingMcrPreservationTestsSecret!2026"
os.environ["ENVIRONMENT"] = "test"
os.environ["COOKIE_SECURE"] = "false"
os.environ["BONUS_MODULE_ACTIVE"] = "false"
os.environ["BOOTSTRAP_SUPERADMIN_EMAIL"] = ""
os.environ["BOOTSTRAP_SUPERADMIN_PASSWORD"] = ""

from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import select

from app.core.config import get_settings

get_settings.cache_clear()

from app.main import app
from app.db.base import Base
from app.db.migrations import add_missing_columns
from app.db.session import SessionLocal, engine
from app.models.entities import Agency, ImportBatch, LoanRaw, RestructuredContract
from app.models.enums import ImportBatchType
from app.services.imports import import_current_state
from app.services.restructured import import_restructured_contracts


class MissingMcrPreservationTestCase(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        add_missing_columns(engine)
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    @staticmethod
    def _workbook(contract_no: str) -> bytes:
        workbook = Workbook()
        sheet = workbook.active
        sheet.append([
            "Numero contrat", "No contrat", "Colonne1", "date de decalage",
            "dans MCR", "CATEGORY_DESC", "Total_Due", "LOAN_DURATION",
        ])
        sheet.append([
            contract_no, contract_no, "RST", date(2026, 1, 10), "Oui",
            "Credits Restructures", 1000, 12,
        ])
        output = BytesIO()
        workbook.save(output)
        return output.getvalue()

    def _seed_current_mcr(self) -> None:
        with SessionLocal() as db:
            agency = Agency(name="Agence Preservation")
            db.add(agency)
            db.flush()
            batch = ImportBatch(
                batch_type=ImportBatchType.CURRENT_STATE,
                snapshot_date=date(2026, 10, 19),
                file_name="current.xlsx",
            )
            db.add(batch)
            db.flush()
            db.add(LoanRaw(
                contract_no="PRESENT-001",
                client_id="CLIENT-1",
                agency_name=agency.name,
                agent_name="Agent",
                disbursement_amount=Decimal("1000"),
                principal_outstanding=Decimal("800"),
                principal_due=Decimal("100"),
                total_scheduled_amount=Decimal("100"),
                total_due=Decimal("100"),
                days_overdue=0,
                disbursement_date=date(2026, 1, 1),
                snapshot_date=batch.snapshot_date,
                import_batch_id=batch.id,
            ))
            db.add(RestructuredContract(
                contract_no="ABSENT-001",
                normalized_contract_no="ABSENT-001",
                credit_family="restructured",
                source="list",
            ))
            db.commit()

    @staticmethod
    def _current_workbook(contract_nos: list[str]) -> bytes:
        workbook = Workbook()
        sheet = workbook.active
        sheet.append([
            "CONTRACT_NO", "CLIENT_NO", "BRANCH", "DAO_NAME",
            "DISBURSEMENT_AMOUNT", "PRINCIPAL_OUTSTANDING",
            "TOTAL_PRINCIPAL_DUE_AMT", "TOTAL_CUR_NO_OF_DAYS_OVERDUE",
            "TOTAL_DUE_AMT", "DISBURSEMENT_DATE", "DateEOD",
        ])
        for contract_no in contract_nos:
            sheet.append([
                contract_no, f"CLIENT-{contract_no}", "Agence Preservation", "Agent",
                1000, 800, 100, 0, 100, 20260101, 20261019,
            ])
        output = BytesIO()
        workbook.save(output)
        return output.getvalue()

    def test_import_omission_preserves_historical_contract(self) -> None:
        self._seed_current_mcr()
        with SessionLocal() as db:
            result = import_restructured_contracts(
                db,
                self._workbook("PRESENT-001"),
                "liste_restructures.xlsx",
            )
            self.assertEqual(result.deleted, 0)
            self.assertIsNotNone(db.scalar(select(RestructuredContract).where(
                RestructuredContract.contract_no == "ABSENT-001"
            )))

    def test_absent_mcr_delete_endpoint_is_removed(self) -> None:
        response = self.client.request(
            "DELETE",
            "/api/v1/credits-restructures/absents-mcr/contracts",
            json={"contract_nos": ["ABSENT-001"]},
        )
        self.assertIn(response.status_code, (404, 405))

    def test_same_day_current_state_reimport_preserves_omitted_rows_as_history(self) -> None:
        with SessionLocal() as db:
            first = import_current_state(
                db,
                self._current_workbook(["PRESENT-001", "ABSENT-001"]),
                "current-1.xlsx",
            )
            second = import_current_state(
                db,
                self._current_workbook(["PRESENT-001"]),
                "current-2.xlsx",
            )
            self.assertEqual(first.rows_seen, 2)
            self.assertEqual(second.rows_seen, 1)
            batches = db.scalars(select(ImportBatch).order_by(ImportBatch.id)).all()
            self.assertEqual(sum(batch.batch_type == ImportBatchType.CURRENT_STATE for batch in batches), 1)
            self.assertEqual(sum(batch.batch_type == ImportBatchType.SNAPSHOT for batch in batches), 1)
            absent_rows = db.scalars(select(LoanRaw).where(LoanRaw.contract_no == "ABSENT-001")).all()
            self.assertEqual(len(absent_rows), 1)
            self.assertEqual(absent_rows[0].import_batch_id, batches[0].id)

    def test_preview_requires_authentication(self) -> None:
        response = self.client.post(
            "/api/v1/imports/restructured-contracts/preview",
            files={"file": ("liste_restructures.xlsx", self._workbook("PRESENT-001"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertIn(response.status_code, (401, 403))


if __name__ == "__main__":
    unittest.main()
