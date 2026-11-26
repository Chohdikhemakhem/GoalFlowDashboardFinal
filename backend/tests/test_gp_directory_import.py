from __future__ import annotations

import io
import os
import sys
import unittest
from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
DB_PATH = BACKEND_DIR / "tmp_gp_directory.db"
os.environ.update({"DATABASE_URL": f"sqlite:///{DB_PATH.as_posix()}", "JWT_SECRET_KEY": "GpDirectoryImportTestsRequireStrongSecret!2026", "ENVIRONMENT": "test", "COOKIE_SECURE": "false", "BOOTSTRAP_SUPERADMIN_EMAIL": "", "BOOTSTRAP_SUPERADMIN_PASSWORD": ""})
from fastapi.testclient import TestClient
from openpyxl import Workbook
from app.core.config import get_settings
get_settings.cache_clear()
from app.core.security import hash_password
from app.db.base import Base
from app.db.migrations import add_missing_columns
from app.db.session import SessionLocal, engine
from app.main import app
from app.models.entities import Agent, AgentLifecycleSyncAudit, Agency, User
from app.models.enums import UserRole
from app.models.planning_entities import AgentMatricule


def workbook_bytes(duplicate=False, agency_name="AGENCE ARIANA"):
    workbook = Workbook(); sheet = workbook.active; sheet.title = "Sheet1"
    sheet.append(["Mat", "Prénom", "Nom", "nomcomplet", "Colonne1", "E-mail", "Etab", "Statut", "Manager", "Poste"])
    sheet.append(["M001", "Existing", "GP", "Existing.GP", "", "existing@example.test", agency_name, "Présent", "Manager", "GPMICRO"])
    sheet.append(["M002" if not duplicate else "M001", "New", "GP", "New.GP", "", "new@example.test", agency_name, "Présent", "Manager", "GPTPME"])
    sheet.append(["M999", "Other", "Role", "Other.Role", "", "other@example.test", agency_name, "Présent", "Manager", "DIRECTEUR"])
    corrections = workbook.create_sheet("Corrections"); corrections.append(["Mat", "Ancien nomcomplet", "Nouveau nomcomplet (DAO_NAME)", "Méthode", "Score"])
    buffer = io.BytesIO(); workbook.save(buffer); return buffer.getvalue()


def single_gp_workbook(matricule, full_name, agency_name="AGENCE ARIANA"):
    workbook = Workbook(); sheet = workbook.active; sheet.title = "Sheet1"
    sheet.append(["Mat", "Prénom", "Nom", "nomcomplet", "Colonne1", "E-mail", "Etab", "Statut", "Manager", "Poste"])
    sheet.append([matricule, full_name.split(".")[0], full_name.split(".")[-1], full_name, "", "gp@example.test", agency_name, "Présent", "Manager", "GPMICRO"])
    buffer = io.BytesIO(); workbook.save(buffer); return buffer.getvalue()


class GpDirectoryImportTestCase(unittest.TestCase):
    def setUp(self):
        Base.metadata.drop_all(bind=engine); Base.metadata.create_all(bind=engine); add_missing_columns(engine)
        with SessionLocal() as db:
            agency = Agency(name="AGENCE ARIANA"); db.add(agency); db.flush()
            agent = Agent(name="Existing.GP", agency_id=agency.id); db.add(agent); db.flush()
            db.add(AgentMatricule(agent_id=agent.id, agent_name=agent.name, normalized_name="EXISTING.GP", matricule="M001"))
            db.add(User(email="directory.super@example.com", full_name="Super", hashed_password=hash_password("Directory!2026"), role=UserRole.SUPER_ADMIN, is_active=True, password_changed_at=datetime.now(timezone.utc)))
            db.add(User(email="directory.support@example.com", full_name="Support", hashed_password=hash_password("Directory!2026"), role=UserRole.SUPPORT, is_active=True, password_changed_at=datetime.now(timezone.utc)))
            db.add(User(email="existing.gp@example.com", full_name="Existing GP", hashed_password=hash_password("Directory!2026"), role=UserRole.PORTFOLIO_MANAGER, agency_id=agency.id, agent_id=agent.id, is_active=True, password_changed_at=datetime.now(timezone.utc)))
            db.commit()
        self.client = TestClient(app)

    def tearDown(self): self.client.close()

    def login(self, email):
        response = self.client.post("/api/v1/auth/login", json={"email": email, "password": "Directory!2026"}); self.assertEqual(response.status_code, 200, response.text)

    def upload(self, path, content):
        return self.client.post(path, files={"file": ("gp.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})

    def test_preview_detects_gp_duplicate_and_confirm_preserves_accounts(self):
        self.login("directory.super@example.com")
        duplicate = self.upload("/api/v1/users/gp-directory/preview", workbook_bytes(duplicate=True))
        self.assertEqual(duplicate.status_code, 200, duplicate.text); self.assertFalse(duplicate.json()["can_confirm"]); self.assertGreaterEqual(duplicate.json()["duplicate_count"], 1)
        valid = self.upload("/api/v1/users/gp-directory/preview", workbook_bytes())
        self.assertEqual(valid.status_code, 200, valid.text); self.assertTrue(valid.json()["can_confirm"]); self.assertEqual(valid.json()["gp_count"], 2)
        confirmed = self.upload("/api/v1/users/gp-directory/confirm", workbook_bytes())
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        with SessionLocal() as db:
            self.assertEqual(db.query(Agent).count(), 2)
            self.assertEqual(db.query(User).filter(User.role == UserRole.PORTFOLIO_MANAGER).count(), 1)
            self.assertEqual(db.query(AgentMatricule).filter(AgentMatricule.matricule == "M001").count(), 1)
        second_import = self.upload("/api/v1/users/gp-directory/confirm", workbook_bytes())
        self.assertEqual(second_import.status_code, 200, second_import.text)
        with SessionLocal() as db:
            self.assertEqual(db.query(Agent).count(), 2)
            self.assertEqual(db.query(AgentMatricule).count(), 2)

    def test_existing_name_and_agency_without_matricule_is_updated(self):
        unique_name = f"OUMAIMA.MABROUKI.{uuid4().hex}"
        with SessionLocal() as db:
            agency = db.query(Agency).filter(Agency.name == "AGENCE ARIANA").one()
            existing = Agent(name=unique_name, agency_id=agency.id, is_active=False)
            db.add(existing); db.commit()
        self.login("directory.super@example.com")
        content = single_gp_workbook("489", unique_name)
        preview = self.upload("/api/v1/users/gp-directory/preview", content).json()
        self.assertTrue(preview["can_confirm"])
        self.assertEqual(preview["rows"][0]["decision"], "UPDATE")
        response = self.upload("/api/v1/users/gp-directory/confirm", content)
        self.assertEqual(response.status_code, 200, response.text)
        with SessionLocal() as db:
            self.assertEqual(db.query(Agent).filter(Agent.name == unique_name).count(), 1)
            self.assertFalse(db.query(Agent).filter(Agent.name == unique_name).one().is_active)
            self.assertEqual(db.query(AgentMatricule).filter(AgentMatricule.matricule == "489").count(), 1)

    def test_name_match_with_conflicting_matricule_requires_manual_review(self):
        with SessionLocal() as db:
            agency = db.query(Agency).filter(Agency.name == "AGENCE ARIANA").one()
            existing = Agent(name="OUMAIMA.MABROUKI", agency_id=agency.id, is_active=True)
            db.add(existing); db.flush()
            db.add(AgentMatricule(agent_id=existing.id, agent_name=existing.name, normalized_name="OUMAIMA.MABROUKI", matricule="488")); db.commit()
        self.login("directory.super@example.com")
        preview = self.upload("/api/v1/users/gp-directory/preview", single_gp_workbook("489", "OUMAIMA.MABROUKI")).json()
        self.assertFalse(preview["can_confirm"])
        self.assertEqual(preview["rows"][0]["decision"], "MANUAL_REVIEW")

    def test_non_super_admin_cannot_import(self):
        self.login("directory.support@example.com")
        response = self.upload("/api/v1/users/gp-directory/preview", workbook_bytes())
        self.assertEqual(response.status_code, 403)

    def test_existing_duplicate_matricule_preserves_each_status_without_merging(self):
        with SessionLocal() as db:
            agency = db.query(Agency).filter(Agency.name == "AGENCE ARIANA").one()
            other_agency = Agency(name="AGENCE TCV"); db.add(other_agency); db.flush()
            second = Agent(name="Existing.GP.Second", agency_id=other_agency.id, is_active=False)
            db.add(second); db.flush()
            db.add(AgentMatricule(agent_id=second.id, agent_name=second.name, normalized_name="EXISTING.GP.SECOND", matricule="M001")); db.commit()
            unrelated = Agent(name="Unrelated.GP", agency_id=agency.id, is_active=False)
            db.add(unrelated); db.flush()
            db.add(AgentMatricule(agent_id=unrelated.id, agent_name=unrelated.name, normalized_name="UNRELATED.GP", matricule="M003")); db.commit()
        self.login("directory.super@example.com")
        preview = self.upload("/api/v1/users/gp-directory/preview", workbook_bytes()).json()
        self.assertTrue(preview["can_confirm"]); row = next(item for item in preview["rows"] if item["matricule"] == "M001")
        self.assertEqual(len(row["matched_agent_ids"]), 2)
        response = self.upload("/api/v1/users/gp-directory/confirm", workbook_bytes())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["activated_agent_count"], 0)
        with SessionLocal() as db:
            self.assertEqual(db.query(Agent).filter(Agent.name == "Existing.GP").count(), 2)
            statuses = sorted(agent.is_active for agent in db.query(Agent).filter(Agent.name == "Existing.GP").all())
            self.assertEqual(statuses, [False, True])
            self.assertFalse(db.query(Agent).filter(Agent.name == "Unrelated.GP").one().is_active)
            self.assertEqual(db.query(User).filter(User.role == UserRole.PORTFOLIO_MANAGER).count(), 1)

    def test_manual_status_survives_import_new_sessions_and_explicit_reactivation(self):
        self.login("directory.super@example.com")
        with SessionLocal() as db:
            existing = db.query(Agent).filter(Agent.name == "Existing.GP").one()
            existing_id = existing.id

        deactivated = self.client.post(
            f"/api/v1/users/gp-active/{existing_id}/deactivate",
            json={"confirmation": "DESACTIVER LE GP"},
        )
        self.assertEqual(deactivated.status_code, 200, deactivated.text)
        self.assertFalse(deactivated.json()["is_active"])

        confirmed = self.upload("/api/v1/users/gp-directory/confirm", workbook_bytes())
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertEqual(confirmed.json()["activated_agent_count"], 0)

        # A fresh SQLAlchemy session represents refresh/relogin/restart reads:
        # the persisted row, not React state, is authoritative.
        with SessionLocal() as db:
            stored = db.get(Agent, existing_id)
            self.assertFalse(stored.is_active)
            self.assertIsNotNone(stored.retired_by_user_id)
            self.assertEqual(db.query(Agent).filter(Agent.name == "New.GP", Agent.is_active.is_(True)).count(), 1)
            self.assertEqual(db.query(AgentLifecycleSyncAudit).filter(AgentLifecycleSyncAudit.action == "MANUAL_DEACTIVATE").count(), 1)

        logged_out = self.client.post("/api/v1/auth/logout")
        self.assertEqual(logged_out.status_code, 200, logged_out.text)
        self.login("directory.super@example.com")
        inactive_page = self.client.get("/api/v1/users/gp-active?is_active=false&limit=100")
        self.assertEqual(inactive_page.status_code, 200, inactive_page.text)
        self.assertIn(existing_id, [item["agent_id"] for item in inactive_page.json()["items"]])

        reactivated = self.client.post(
            f"/api/v1/users/gp-active/{existing_id}/reactivate",
            json={"confirmation": "REACTIVER LE GP"},
        )
        self.assertEqual(reactivated.status_code, 200, reactivated.text)
        self.assertTrue(reactivated.json()["is_active"])
        with SessionLocal() as db:
            stored = db.get(Agent, existing_id)
            self.assertTrue(stored.is_active)
            self.assertIsNone(stored.retired_at)
            self.assertIsNone(stored.retired_by_user_id)
            self.assertEqual(db.query(AgentLifecycleSyncAudit).filter(AgentLifecycleSyncAudit.action == "MANUAL_REACTIVATE").count(), 1)

    def test_unknown_agency_requires_mapping_and_mapping_is_reused(self):
        self.login("directory.super@example.com")
        content = workbook_bytes(agency_name="AGENCECENTREVILLE")
        preview = self.upload("/api/v1/users/gp-directory/preview", content)
        self.assertEqual(preview.status_code, 200, preview.text)
        preview_data = preview.json()
        self.assertFalse(preview_data["can_confirm"])
        self.assertIn("CENTREVILLE", preview_data["agency_candidates"])
        candidates = preview_data["agency_candidates"]["CENTREVILLE"]
        self.assertTrue(any(candidate["agency_id"] for candidate in candidates))
        mapping = {"CENTREVILLE": candidates[0]["agency_id"]}
        checked = self.client.post(
            "/api/v1/users/gp-directory/preview",
            files={"file": ("gp.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"agency_mappings": __import__("json").dumps(mapping)},
        )
        self.assertEqual(checked.status_code, 200, checked.text)
        self.assertTrue(checked.json()["can_confirm"])
        confirmed = self.client.post(
            "/api/v1/users/gp-directory/confirm",
            files={"file": ("gp.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"agency_mappings": __import__("json").dumps(mapping)},
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertEqual(confirmed.json()["resolved_agency_count"], 1)
        reused = self.upload("/api/v1/users/gp-directory/preview", content)
        self.assertTrue(reused.json()["can_confirm"])
        self.assertEqual(reused.json()["agency_mappings"]["CENTREVILLE"], candidates[0]["agency_id"])

    def test_confirmation_rechecks_stale_blocking_anomalies(self):
        import json

        self.login("directory.super@example.com")
        content = workbook_bytes(duplicate=True)
        preview = self.upload("/api/v1/users/gp-directory/preview", content).json()
        self.assertFalse(preview["can_confirm"])
        response = self.client.post(
            "/api/v1/users/gp-directory/confirm",
            files={"file": ("gp.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"agency_mappings": json.dumps(preview.get("agency_mappings", {}))},
        )
        self.assertEqual(response.status_code, 422)

    def test_invalid_agency_mapping_rolls_back_confirmation(self):
        import json

        self.login("directory.super@example.com")
        content = workbook_bytes(agency_name="AGENCECENTREVILLE")
        response = self.client.post(
            "/api/v1/users/gp-directory/confirm",
            files={"file": ("gp.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"agency_mappings": json.dumps({"CENTREVILLE": 999999})},
        )
        self.assertEqual(response.status_code, 422)
        with SessionLocal() as db:
            self.assertEqual(db.query(Agent).count(), 1)
            from app.models.entities import GpDirectoryImport
            self.assertEqual(db.query(GpDirectoryImport).count(), 0)

    def test_agency_label_normalization_resolves_technical_prefix_and_accents(self):
        with SessionLocal() as db:
            db.add(Agency(name="AGENCE FAHS"))
            db.commit()
            fahs_id = db.query(Agency).filter(Agency.name == "AGENCE FAHS").one().id
        self.login("directory.super@example.com")
        preview = self.upload("/api/v1/users/gp-directory/preview", workbook_bytes(agency_name="AGENCEELFAHS"))
        self.assertEqual(preview.status_code, 200, preview.text)
        data = preview.json()
        self.assertTrue(data["can_confirm"])
        self.assertEqual(data["rows"][0]["agency_id"], fahs_id)


if __name__ == "__main__": unittest.main()
