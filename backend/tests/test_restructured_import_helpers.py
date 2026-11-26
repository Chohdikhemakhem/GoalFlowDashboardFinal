import tempfile
import unittest
from pathlib import Path
import os
import sys

from openpyxl import Workbook
import pandas as pd
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("JWT_SECRET_KEY", "RestructuredHelpersNeedAVeryStrongSecret!2026")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(BACKEND_DIR / 'tmp_restructured_helpers.db').as_posix()}")

from app.services.restructured import (
    CONSOLIDATED_FAMILY,
    RESTRUCTURED_FAMILY,
    _credit_family_from_category,
    _normalize_contract_key,
    _stream_schedule_csv_to_csv,
    _stream_schedule_xlsx_to_csv,
    _tracked_mcr_credit_family,
    _upsert_schedule_rows,
)
from app import models  # noqa: F401
from app.db.base import Base
from app.models.entities import RestructuredScheduleRow, RestructuredScheduleRowHistory


class RestructuredImportHelpersTest(unittest.TestCase):
    def test_normalize_contract_key_strips_spaces_and_excel_suffix(self):
        self.assertEqual(_normalize_contract_key(" 000123.0 "), "000123")
        self.assertEqual(_normalize_contract_key("AB 45 67"), "AB4567")

    def test_credit_family_detects_consolidated_label(self):
        self.assertEqual(
            _credit_family_from_category("Credits Consolidés"),
            CONSOLIDATED_FAMILY,
        )
        self.assertEqual(
            _credit_family_from_category("credits consolides"),
            CONSOLIDATED_FAMILY,
        )
        self.assertEqual(
            _credit_family_from_category("Micro crédit"),
            RESTRUCTURED_FAMILY,
        )

    def test_tracked_mcr_family_ignores_non_target_categories(self):
        self.assertEqual(
            _tracked_mcr_credit_family("Credits Consolidés"),
            CONSOLIDATED_FAMILY,
        )
        self.assertEqual(
            _tracked_mcr_credit_family("Credits Restructurés"),
            RESTRUCTURED_FAMILY,
        )
        self.assertIsNone(_tracked_mcr_credit_family("Commerce"))

    def test_stream_schedule_xlsx_to_csv_keeps_only_useful_contracts(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            source_path = Path(tmp_dir) / "schedule.xlsx"
            csv_path = Path(tmp_dir) / "filtered.csv"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(
                [
                    "Numéro Contrat Abacus (AccountNumber)",
                    "N° d'Echéance",
                    "Date d'échéance",
                    "Échéance payée en capital",
                    "Capital dû",
                    "Nom Agence",
                    "Nom du GP",
                ]
            )
            sheet.append(["000123.0", 1, "2026-01-10", 100, 100, "AG 1", "GP 1"])
            sheet.append(["999999", 1, "2026-01-10", 50, 100, "AG 2", "GP 2"])
            workbook.save(source_path)
            workbook.close()

            row_count, metrics = _stream_schedule_xlsx_to_csv(
                source_path,
                csv_path,
                useful_contracts={"000123"},
            )

            self.assertEqual(row_count, 1)
            self.assertEqual(metrics["source_rows"], 2)
            self.assertEqual(metrics["accepted_rows"], 1)
            self.assertEqual(metrics["ignored_rows"], 1)
            csv_lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(csv_lines), 1)
            self.assertIn("000123", csv_lines[0])
            self.assertNotIn("999999", csv_lines[0])

    def test_stream_schedule_csv_to_csv_keeps_only_useful_contracts(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            source_path = Path(tmp_dir) / "schedule.csv"
            csv_path = Path(tmp_dir) / "filtered.csv"
            source_path.write_text(
                "\n".join(
                    [
                        "AccountNumber,N° d'Echéance,Date d'échéance,Échéance payée en capital,Capital dû,Nom Agence,Nom du GP",
                        "000123.0,1,2026-01-10,100,100,AG 1,GP 1",
                        "999999,1,2026-01-10,50,100,AG 2,GP 2",
                    ]
                ),
                encoding="utf-8",
            )

            row_count, metrics = _stream_schedule_csv_to_csv(
                source_path,
                csv_path,
                useful_contracts={"000123"},
            )

            self.assertEqual(row_count, 1)
            self.assertEqual(metrics["source_rows"], 2)
            self.assertEqual(metrics["accepted_rows"], 1)
            self.assertEqual(metrics["ignored_rows"], 1)
            csv_lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(csv_lines), 1)
            self.assertIn("000123", csv_lines[0])
            self.assertNotIn("999999", csv_lines[0])

    def test_stream_schedule_without_contract_filter_keeps_all_credit_families(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            source_path = Path(tmp_dir) / "schedule.csv"
            csv_path = Path(tmp_dir) / "all.csv"
            source_path.write_text(
                "\n".join([
                    "AccountNumber,N° d'Echéance,Date d'échéance,Échéance payée en capital,Capital dû,Nom Agence,Nom du GP",
                    "RESTRUCT-1,1,2026-01-10,10,100,AG 1,GP 1",
                    "STANDARD-1,1,2026-01-10,20,200,AG 2,GP 2",
                ]),
                encoding="utf-8",
            )
            row_count, metrics = _stream_schedule_csv_to_csv(
                source_path, csv_path, useful_contracts=None,
            )
            self.assertEqual(row_count, 2)
            self.assertEqual(metrics["accepted_rows"], 2)
            self.assertEqual(metrics["ignored_rows"], 0)
            content = csv_path.read_text(encoding="utf-8")
            self.assertIn("RESTRUCT-1", content)
            self.assertIn("STANDARD-1", content)

    def test_stream_schedule_processes_a_large_input_without_family_filter(self):
        row_total = 25_000
        with tempfile.TemporaryDirectory() as tmp_dir:
            source_path = Path(tmp_dir) / "schedule-large.csv"
            csv_path = Path(tmp_dir) / "all-large.csv"
            with source_path.open("w", encoding="utf-8", newline="") as handle:
                handle.write(
                    "AccountNumber,No d'Echeance,Date d'echeance,"
                    "Echeance payee en capital,Capital du,Nom Agence,Nom du GP\n"
                )
                for index in range(row_total):
                    handle.write(
                        f"CONTRACT-{index // 10},{index % 10 + 1},2026-01-10,10,100,AG 1,GP 1\n"
                    )

            row_count, metrics = _stream_schedule_csv_to_csv(
                source_path, csv_path, useful_contracts=None,
            )

            self.assertEqual(row_count, row_total)
            self.assertEqual(metrics["source_rows"], row_total)
            self.assertEqual(metrics["accepted_rows"], row_total)
            self.assertEqual(metrics["ignored_rows"], 0)

    def test_schedule_upsert_preserves_absent_rows_and_archives_changed_version(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            db.add_all([
                RestructuredScheduleRow(account_number="KEEP-1", installment_no=1, principal_due=100),
                RestructuredScheduleRow(account_number="ABSENT-1", installment_no=1, principal_due=50),
            ])
            db.commit()
            frame = pd.DataFrame([
                {"account_number": "KEEP-1", "installment_no": 1, "principal_due": 125},
                {"account_number": "NEW-1", "installment_no": 1, "principal_due": 200},
            ])
            inserted, updated, deleted = _upsert_schedule_rows(db, frame)
            db.commit()
            self.assertEqual((inserted, updated, deleted), (1, 1, 0))
            self.assertEqual(db.scalar(select(func.count()).select_from(RestructuredScheduleRow)), 3)
            self.assertEqual(db.scalar(select(RestructuredScheduleRow.principal_due).where(RestructuredScheduleRow.account_number == "ABSENT-1")), 50)
            history = db.scalar(select(RestructuredScheduleRowHistory).where(RestructuredScheduleRowHistory.account_number == "KEEP-1"))
            self.assertIsNotNone(history)
            self.assertEqual(history.row_data["principal_due"], "100.000")


if __name__ == "__main__":
    unittest.main()
