"""Read-only compatibility checks for the deployed database schema.

The API must never attempt schema repair while it starts.  Operators run the
separate migration command after reviewing its plan and taking a backup.
"""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import Engine, MetaData, inspect

from app.db.base import Base


class SchemaCompatibilityError(RuntimeError):
    """Raised when the database needs an explicit migration before startup."""


def _named_constraints(table) -> dict[str, set[str]]:
    names = {"unique": set(), "foreign_key": set(), "check": set(), "index": set()}
    for constraint in table.constraints:
        if not constraint.name:
            continue
        constraint_type = getattr(constraint, "__visit_name__", "")
        if constraint_type == "unique_constraint":
            names["unique"].add(constraint.name)
        elif constraint_type == "foreign_key_constraint":
            names["foreign_key"].add(constraint.name)
        elif constraint_type == "check_constraint":
            names["check"].add(constraint.name)
    names["index"] = {index.name for index in table.indexes if index.name}
    return names


def schema_compatibility_issues(
    engine: Engine,
    *,
    tables: Iterable[str] | None = None,
    metadata: MetaData = Base.metadata,
) -> list[str]:
    """Return missing schema elements without issuing any write statement."""
    inspector = inspect(engine)
    available_tables = set(inspector.get_table_names())
    requested_tables = tuple(tables) if tables is not None else tuple(metadata.tables)
    issues: list[str] = []

    for table_name in requested_tables:
        table = metadata.tables.get(table_name)
        if table is None:
            issues.append(f"unknown metadata table: {table_name}")
            continue
        if table_name not in available_tables:
            issues.append(f"missing table: {table_name}")
            continue

        available_columns = {column["name"] for column in inspector.get_columns(table_name)}
        for column in table.columns:
            if column.name not in available_columns:
                issues.append(f"missing column: {table_name}.{column.name}")

        expected = _named_constraints(table)
        actual = {
            "unique": {item.get("name") for item in inspector.get_unique_constraints(table_name)},
            "foreign_key": {item.get("name") for item in inspector.get_foreign_keys(table_name)},
            "check": {item.get("name") for item in inspector.get_check_constraints(table_name)},
            "index": {item.get("name") for item in inspector.get_indexes(table_name)},
        }
        for kind, expected_names in expected.items():
            for name in expected_names - actual[kind]:
                issues.append(f"missing {kind} constraint/index: {table_name}.{name}")

    return issues


def assert_schema_compatible(engine: Engine) -> None:
    """Fail startup explicitly instead of attempting an implicit migration."""
    issues = schema_compatibility_issues(engine)
    if issues:
        details = "; ".join(issues[:20])
        extra = "" if len(issues) <= 20 else f"; and {len(issues) - 20} more"
        raise SchemaCompatibilityError(
            "Database schema is incompatible. Run the reviewed migration procedure "
            f"before starting the API: {details}{extra}"
        )
