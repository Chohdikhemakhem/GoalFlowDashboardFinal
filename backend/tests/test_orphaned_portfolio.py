from __future__ import annotations

import os
import sys
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DB_PATH = BACKEND_DIR / "tmp_orphaned_portfolio.db"
os.environ.update(
    {
        "DATABASE_URL": f"sqlite:///{DB_PATH.as_posix()}",
        "JWT_SECRET_KEY": "OrphanedPortfolioTestsRequireStrongSecret!2026",
        "ENVIRONMENT": "test",
        "COOKIE_SECURE": "false",
        "BOOTSTRAP_SUPERADMIN_EMAIL": "",
        "BOOTSTRAP_SUPERADMIN_PASSWORD": "",
    }
)

from app.core.config import get_settings

get_settings.cache_clear()

from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models.entities import Agent, Agency, GpDirectoryEntry, GpDirectoryImport, ImportBatch, LoanRaw, User
from app.models.enums import ImportBatchType, UserRole
from app.api.v1.restructured import ORPHANED_PORTFOLIO_ROLES
from app.api.deps import require_roles
from app.schemas.restructured import OrphanedPortfolioRead
from app.services.orphaned_portfolio import (
    HISTORICAL_GP_UNKNOWN,
    ORPHAN_CONFIRMED,
    ORPHAN_TO_VERIFY,
    _group,
    build_orphaned_export,
    get_orphaned_portfolio,
)
from openpyxl import load_workbook


class OrphanedPortfolioTestCase(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        self.db = SessionLocal()
        self.admin = User(
            email="orphan.admin@example.com",
            full_name="Orphan admin",
            hashed_password="not-used",
            role=UserRole.ADMIN,
            is_active=True,
            password_changed_at=datetime.now(timezone.utc),
        )
        self.db.add(self.admin)
        self.db.flush()

    def tearDown(self) -> None:
        self.db.close()

    def _loan(self, batch, agency, contract, agent, *, client, days=0, due="100", principal="900", category="Commerce"):
        return LoanRaw(
            contract_no=contract,
            client_name=client,
            client_first_name="Client",
            client_id=f"ID-{client}",
            agency_name=agency.name,
            agent_name=agent,
            category_desc=category,
            disbursement_amount=Decimal("1000"),
            principal_outstanding=Decimal(principal),
            principal_due=Decimal(due),
            total_scheduled_amount=Decimal("1000"),
            days_overdue=days,
            total_due=Decimal(due),
            status="active",
            disbursement_date=date(2026, 1, 10),
            snapshot_date=batch.snapshot_date,
            import_batch_id=batch.id,
        )

    def test_categories_are_exclusive_and_contracts_are_deduplicated(self):
        agency_a = Agency(name="AGENCE ARIANA")
        agency_b = Agency(name="AGENCE SUD")
        agency_c = Agency(name="AGENCE CENTRE")
        agency_d = Agency(name="AGENCE NORD")
        self.db.add_all([agency_a, agency_b, agency_c, agency_d])
        self.db.flush()
        active_agent = Agent(name="Active.GP", agency_id=agency_a.id, is_active=True)
        old_agent = Agent(name="Old.GP", agency_id=agency_b.id, is_active=False)
        dual_a = Agent(name="Dual.GP", agency_id=agency_c.id, is_active=True)
        dual_b = Agent(name="Dual.GP", agency_id=agency_d.id, is_active=True)
        self.db.add_all([active_agent, old_agent, dual_a, dual_b])
        self.db.flush()
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 19),
            file_name="current.xlsx",
        )
        directory = GpDirectoryImport(file_name="gp.xlsx", status="CONFIRMED")
        self.db.add_all([batch, directory])
        self.db.flush()
        self.db.add(
            GpDirectoryEntry(
                import_id=directory.id,
                source_row=2,
                full_name="Active.GP",
                normalized_name="ACTIVE.GP",
                agency_name=agency_a.name,
                agent_id=active_agent.id,
                matched_agent_ids=[active_agent.id],
                match_status="UPDATE",
            )
        )
        self.db.add_all(
            [
                GpDirectoryEntry(
                    import_id=directory.id,
                    source_row=3,
                    full_name="Dual.GP",
                    normalized_name="DUAL.GP",
                    agency_name=agency_c.name,
                    agent_id=dual_a.id,
                    matched_agent_ids=[dual_a.id],
                    match_status="UPDATE",
                ),
                GpDirectoryEntry(
                    import_id=directory.id,
                    source_row=4,
                    full_name="Dual.GP",
                    normalized_name="DUAL.GP",
                    agency_name=agency_d.name,
                    agent_id=dual_b.id,
                    matched_agent_ids=[dual_b.id],
                    match_status="UPDATE",
                ),
            ]
        )
        self.db.add_all(
            [
                self._loan(batch, agency_a, "ACTIVE-1", "Active GP", client="ACTIVE"),
                self._loan(batch, agency_b, "ORPHAN-1", "Old GP", client="OLD", days=45, due="150"),
                self._loan(batch, agency_b, "UNKNOWN-1", "", client="UNKNOWN", days=5),
                self._loan(batch, agency_c, "AMB-1", "Dual GP", client="AMB", days=130),
                self._loan(batch, agency_b, "DUP-1", "Old GP", client="DUP"),
                self._loan(batch, agency_b, "DUP 1", "Old GP", client="DUP", days=2),
            ]
        )
        # The MCR carries a label which does not map to either active agency;
        # both directory candidates must therefore remain to be verified.
        self.db.flush()
        ambiguous_loan = self.db.query(LoanRaw).filter(LoanRaw.contract_no == "AMB-1").one()
        ambiguous_loan.agency_name = "AGENCE INCONNUE"
        self.db.commit()

        payload = get_orphaned_portfolio(self.db, self.admin, limit=100)
        OrphanedPortfolioRead.model_validate(payload)
        items = {item["contract_no"]: item for item in payload["items"]}
        self.assertEqual(payload["status"], "READY")
        self.assertNotIn("ACTIVE-1", items)
        self.assertEqual(payload["kpis"]["orphan_contracts"], 4)
        self.assertEqual(payload["kpis"]["confirmed_orphan_contracts"], 2)
        self.assertEqual(payload["kpis"]["historical_unknown_contracts"], 1)
        self.assertEqual(payload["kpis"]["contracts_to_verify"], 1)
        self.assertEqual(items["ORPHAN-1"]["category"], ORPHAN_CONFIRMED)
        self.assertEqual(items["UNKNOWN-1"]["category"], HISTORICAL_GP_UNKNOWN)
        self.assertEqual(items["AMB-1"]["category"], ORPHAN_TO_VERIFY)
        self.assertEqual(payload["kpis"]["orphan_contracts"], len({item["contract_key"] for item in payload["items"]}))
        for grouped_items in payload["groups"].values():
            self.assertEqual(
                sum(item["contracts"] for item in grouped_items),
                payload["kpis"]["orphan_contracts"],
            )

    def test_missing_current_state_is_safe_and_does_not_classify(self):
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 19),
            file_name="empty.xlsx",
        )
        self.db.add(batch)
        self.db.commit()
        payload = get_orphaned_portfolio(self.db, self.admin)
        self.assertEqual(payload["status"], "NO_CURRENT_STATE")
        self.assertEqual(payload["kpis"]["orphan_contracts"], 0)

    def test_interactive_dimensions_are_or_within_dimension_and_and_across_dimensions(self):
        agency = Agency(name="AGENCE SUD")
        self.db.add(agency)
        self.db.flush()
        agent = Agent(name="Legacy.GP", agency_id=agency.id, is_active=False)
        self.db.add(agent)
        self.db.flush()
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 19),
            file_name="current.xlsx",
        )
        self.db.add(batch)
        self.db.flush()
        self.db.add_all([
            self._loan(batch, agency, "ORPHAN-A", "Legacy GP", client="A", days=45),
            self._loan(batch, agency, "ORPHAN-B", "Legacy GP", client="B", days=130),
        ])
        self.db.commit()

        payload = get_orphaned_portfolio(
            self.db,
            self.admin,
            old_gp="Legacy GP",
            agency="AGENCE SUD",
            risk_band="PAR30-90,PAR120-180",
            disbursement_year="2026",
            disbursement_amount_band="0_5000",
            limit=100,
        )

        self.assertEqual({item["contract_no"] for item in payload["items"]}, {"ORPHAN-A", "ORPHAN-B"})
        self.assertEqual(payload["kpis"]["global_portfolio_contracts"], 2)
        self.assertIsNotNone(payload["kpis"]["global_portfolio_glp"])
        self.assertEqual({group["label"] for group in payload["disbursement"]["amount_bands"]}, {"0_5000"})

    def test_shared_matricule_activates_all_reliable_agent_fiches(self):
        agency_a = Agency(name="AGENCE BEN AROUS")
        agency_b = Agency(name="AGENCE TOZEUR")
        self.db.add_all([agency_a, agency_b])
        self.db.flush()
        active_agent = Agent(name="Mohamed.BenAlia", agency_id=agency_a.id, is_active=True)
        historical_agent = Agent(name="Mohamed.BenAlia", agency_id=agency_b.id, is_active=False)
        self.db.add_all([active_agent, historical_agent])
        self.db.flush()
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 19),
            file_name="current.xlsx",
        )
        directory = GpDirectoryImport(file_name="gp.xlsx", status="CONFIRMED")
        self.db.add_all([batch, directory])
        self.db.flush()
        self.db.add(
            GpDirectoryEntry(
                import_id=directory.id,
                source_row=2,
                matricule="984",
                full_name="Mohamed.BenAlia",
                normalized_name="MOHAMED.BENALIA",
                agency_name="AgenceBENAROUS",
                agent_id=active_agent.id,
                matched_agent_ids=[active_agent.id, historical_agent.id],
                match_status="ACTIVATE_ALL_MATCHES",
            )
        )
        self.db.add(self._loan(batch, agency_b, "MOHAMED-1", "Mohamed.BenAlia", client="MOHAMED"))
        self.db.commit()

        payload = get_orphaned_portfolio(self.db, self.admin, limit=100)

        self.assertNotIn("MOHAMED-1", {item["contract_no"] for item in payload["items"]})
        self.assertEqual(payload["kpis"]["orphan_contracts"], 0)

    def test_official_active_directory_drives_rawaa_wahiba_and_ahmed_cases(self):
        agency = Agency(name="AGENCE ARIANA")
        self.db.add(agency)
        self.db.flush()
        self.db.add_all([
            Agent(name="RAWAA.MHAMDI", agency_id=agency.id, is_active=True),
            Agent(name="Wahiba.Omrani", agency_id=agency.id, is_active=True),
            Agent(name="AHMED.AYARI", agency_id=agency.id, is_active=False),
        ])
        self.db.flush()
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 19),
            file_name="current.xlsx",
        )
        self.db.add(batch)
        self.db.flush()
        self.db.add_all([
            self._loan(batch, agency, "RAWAA-1", " rawaa.mhamdi  ", client="RAWAA"),
            self._loan(batch, agency, "WAHIBA-1", "WAHIBA.OMRANI", client="WAHIBA"),
            self._loan(batch, agency, "AHMED-1", "AHMED.AYARI", client="AHMED"),
        ])
        self.db.commit()

        payload = get_orphaned_portfolio(self.db, self.admin, limit=100)
        items = {item["contract_no"]: item for item in payload["items"]}
        self.assertNotIn("RAWAA-1", items)
        self.assertNotIn("WAHIBA-1", items)
        self.assertEqual(items["AHMED-1"]["category"], ORPHAN_CONFIRMED)

        workbook = load_workbook(BytesIO(build_orphaned_export(self.db, self.admin)), read_only=True)
        headers = next(workbook.active.iter_rows(min_row=1, max_row=1, values_only=True))
        self.assertNotIn("Diagnostic", headers)
        exported_contracts = {
            row[0]
            for row in workbook.active.iter_rows(min_row=2, values_only=True)
        }
        self.assertEqual(len(exported_contracts), payload["kpis"]["orphan_contracts"])
        self.assertNotIn("RAWAA-1", exported_contracts)
        self.assertNotIn("WAHIBA-1", exported_contracts)

    def test_origin_groups_preserve_unicode_labels_and_distinct_contracts(self):
        items = [
            {"origin": "مشروعي لتجارة المواد الغذائية", "contract_key": "A-1", "client_id": "C1", "glp": Decimal("10")},
            {"origin": "مشروعي لتجارة المواد الغذائية", "contract_key": "A-2", "client_id": "C2", "glp": Decimal("20")},
            {"origin": "مشروعي للفلاحة", "contract_key": "B-1", "client_id": "C3", "glp": Decimal("30")},
            # A duplicated source row must not increase the contract count.
            {"origin": "مشروعي لتجارة المواد الغذائية", "contract_key": "A-1", "client_id": "C1", "glp": Decimal("10")},
        ]

        groups = {item["label"]: item for item in _group(items, "origin")}

        self.assertEqual(groups["مشروعي لتجارة المواد الغذائية"]["contracts"], 2)
        self.assertEqual(groups["مشروعي للفلاحة"]["contracts"], 1)
        self.assertEqual(len(groups), 2)

    def test_empty_official_active_directory_classifies_unmatched_name_as_orphan(self):
        agency = Agency(name="AGENCE SUD")
        self.db.add(agency)
        self.db.flush()
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 19),
            file_name="current.xlsx",
        )
        self.db.add(batch)
        self.db.flush()
        self.db.add(self._loan(batch, agency, "NO-REF", "Legacy GP", client="LEGACY"))
        self.db.commit()
        payload = get_orphaned_portfolio(self.db, self.admin)
        self.assertTrue(payload["gp_reference_valid"])
        self.assertEqual(payload["items"][0]["category"], ORPHAN_CONFIRMED)

    def test_endpoint_role_allowlist_excludes_support_and_portfolio_users(self):
        dependency = require_roles(ORPHANED_PORTFOLIO_ROLES)
        with self.assertRaises(HTTPException):
            dependency(User(role=UserRole.SUPPORT, is_active=True))
        with self.assertRaises(HTTPException):
            dependency(User(role=UserRole.PORTFOLIO_MANAGER, is_active=True))


if __name__ == "__main__":
    unittest.main()
