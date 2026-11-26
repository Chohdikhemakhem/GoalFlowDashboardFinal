from __future__ import annotations

from pathlib import Path

from sqlalchemy import Column, Integer, MetaData, Table

from app.db import schema_check


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_operational_scripts_require_explicit_confirmation():
    migration = (BACKEND_ROOT / "scripts" / "migrate_schema.py").read_text(encoding="utf-8")
    initialization = (BACKEND_ROOT / "scripts" / "initialize_runtime.py").read_text(encoding="utf-8")
    maintenance = (BACKEND_ROOT / "scripts" / "maintenance_runtime_state.py").read_text(encoding="utf-8")
    assert "--apply" in migration and "--confirm" in migration and "--allow-destructive" in migration
    assert "--apply" in initialization and "--confirm" in initialization
    assert "--report" in maintenance and "--confirm" in maintenance


def test_schema_preflight_reports_missing_elements_without_repair(monkeypatch):
    metadata = MetaData()
    Table("expected_table", metadata, Column("id", Integer, primary_key=True), Column("required_value", Integer))

    class Inspector:
        def get_table_names(self):
            return ["expected_table"]

        def get_columns(self, _table):
            return [{"name": "id"}]

        def get_unique_constraints(self, _table):
            return []

        def get_foreign_keys(self, _table):
            return []

        def get_check_constraints(self, _table):
            return []

        def get_indexes(self, _table):
            return []

    monkeypatch.setattr(schema_check, "inspect", lambda _engine: Inspector())
    issues = schema_check.schema_compatibility_issues(object(), metadata=metadata)
    assert issues == ["missing column: expected_table.required_value"]
