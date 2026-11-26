from __future__ import annotations

import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DB_PATH = BACKEND_DIR / "tmp_module_visibility.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET_KEY"] = "ModuleVisibilityTestsRequireAVeryStrongSecret!2026"
os.environ["ENVIRONMENT"] = "test"
os.environ["COOKIE_SECURE"] = "false"
os.environ["BOOTSTRAP_SUPERADMIN_EMAIL"] = ""
os.environ["BOOTSTRAP_SUPERADMIN_PASSWORD"] = ""

from fastapi.testclient import TestClient

from app.core.config import get_settings

get_settings.cache_clear()

from app.core.security import hash_password
from app.db.base import Base
from app.db.migrations import add_missing_columns
from app.db.session import SessionLocal, engine
from app.main import app
from app.models.entities import User
from app.models.enums import UserRole
from app.services.module_visibility import ensure_default_module_visibility


class ModuleVisibilityTestCase(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        add_missing_columns(engine)
        with SessionLocal() as db:
            ensure_default_module_visibility(db)
            db.commit()
            for email, role in (
                ("visibility.super@microcred.com", UserRole.SUPER_ADMIN),
                ("visibility.admin@microcred.com", UserRole.ADMIN),
                ("visibility.regional@microcred.com", UserRole.REGIONAL_MANAGER_NORD),
                ("visibility.agency@microcred.com", UserRole.AGENCY_MANAGER),
            ):
                db.add(
                    User(
                        email=email,
                        full_name=role.value,
                        hashed_password=hash_password("VisibilityTest!2026"),
                        role=role,
                        is_active=True,
                        password_changed_at=datetime.now(timezone.utc),
                    )
                )
            db.commit()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def _login(self, email: str):
        response = self.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "VisibilityTest!2026"},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def _set_visibility(self, module_key: str, is_visible: bool) -> None:
        self._login("visibility.super@microcred.com")
        response = self.client.patch(
            f"/api/v1/module-visibility/{module_key}",
            json={"is_visible": is_visible},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def _assert_hidden_by_module(self, path: str, module_key: str) -> None:
        response = self.client.get(path)
        self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(response.json()["detail"]["code"], "module_hidden")
        self.assertEqual(response.json()["detail"]["module_key"], module_key)

    def _assert_not_hidden_by_module(self, path: str) -> None:
        response = self.client.get(path)
        detail = response.json().get("detail") if response.headers.get("content-type", "").startswith("application/json") else None
        self.assertFalse(
            response.status_code == 403 and isinstance(detail, dict) and detail.get("code") == "module_hidden",
            response.text,
        )

    def test_super_admin_can_toggle_and_other_roles_are_blocked(self):
        self._login("visibility.super@microcred.com")
        initial = self.client.get("/api/v1/module-visibility")
        self.assertEqual(initial.status_code, 200, initial.text)
        self.assertTrue(initial.json())
        self.assertTrue(all(item["is_visible"] for item in initial.json()))
        keys = {item["module_key"] for item in initial.json()}
        self.assertIn("restructured", keys)
        self.assertIn("orphaned", keys)
        self.assertEqual(sum(item["module_key"] == "orphaned" for item in initial.json()), 1)

        hidden = self.client.patch(
            "/api/v1/module-visibility/bonus",
            json={"is_visible": False},
        )
        self.assertEqual(hidden.status_code, 200, hidden.text)
        self.assertFalse(hidden.json()["is_visible"])

        self._login("visibility.admin@microcred.com")
        persisted = self.client.get("/api/v1/module-visibility")
        self.assertEqual(persisted.status_code, 200, persisted.text)
        self.assertFalse(next(item for item in persisted.json() if item["module_key"] == "bonus")["is_visible"])

        forbidden_update = self.client.patch(
            "/api/v1/module-visibility/bonus",
            json={"is_visible": True},
        )
        self.assertEqual(forbidden_update.status_code, 403, forbidden_update.text)

    def test_hidden_module_is_denied_server_side_but_super_admin_keeps_access(self):
        self._login("visibility.super@microcred.com")
        response = self.client.patch(
            "/api/v1/module-visibility/dashboard",
            json={"is_visible": False},
        )
        self.assertEqual(response.status_code, 200, response.text)

        self._login("visibility.admin@microcred.com")
        denied = self.client.get("/api/v1/metrics/active-snapshot")
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(denied.json()["detail"]["code"], "module_hidden")

        self._login("visibility.super@microcred.com")
        allowed = self.client.get("/api/v1/metrics/active-snapshot")
        self.assertNotEqual(allowed.status_code, 403, allowed.text)

    def test_orphaned_visibility_is_secondary_to_restructured_module(self):
        restructured_path = "/api/v1/credits-restructures/kpis"
        orphaned_path = "/api/v1/credits-restructures/orphelines?limit=1"

        for restructured_visible, orphaned_visible in (
            (True, True),
            (True, False),
            (False, True),
            (False, False),
        ):
            with self.subTest(
                restructured_visible=restructured_visible,
                orphaned_visible=orphaned_visible,
            ):
                self._set_visibility("restructured", restructured_visible)
                self._set_visibility("orphaned", orphaned_visible)
                self._login("visibility.admin@microcred.com")

                if restructured_visible:
                    self._assert_not_hidden_by_module(restructured_path)
                else:
                    self._assert_hidden_by_module(restructured_path, "restructured")

                if restructured_visible and orphaned_visible:
                    self._assert_not_hidden_by_module(orphaned_path)
                elif not restructured_visible:
                    self._assert_hidden_by_module(orphaned_path, "restructured")
                else:
                    self._assert_hidden_by_module(orphaned_path, "orphaned")

    def test_orphaned_role_restrictions_remain_in_force(self):
        orphaned_path = "/api/v1/credits-restructures/orphelines?limit=1"
        self._set_visibility("restructured", True)
        self._set_visibility("orphaned", True)

        self._login("visibility.regional@microcred.com")
        self._assert_not_hidden_by_module(orphaned_path)

        self._login("visibility.agency@microcred.com")
        denied = self.client.get(orphaned_path)
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(denied.json()["detail"]["code"], "forbidden")


if __name__ == "__main__":
    unittest.main()
