"""PostgreSQL coverage for the startup migration of restructured statuses.

The test uses temporary tables inside a transaction.  It therefore exercises
the real PostgreSQL enum without changing any application table or persisted
business data.  Set TEST_POSTGRES_URL (or TEST_DATABASE_URL) to run it.
"""

import os
from pathlib import Path
import sys

import pytest
from sqlalchemy import create_engine, text


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


DATABASE_URL = os.getenv("TEST_POSTGRES_URL") or os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL or not DATABASE_URL.startswith("postgresql"),
    reason="TEST_POSTGRES_URL or a PostgreSQL TEST_DATABASE_URL is not configured",
)


def test_restructured_status_migration_uses_real_current_state_enum():
    from app.db.migrations import _migrate_restructured_contract_status

    try:
        engine = create_engine(DATABASE_URL)
    except ModuleNotFoundError as exc:
        pytest.skip(f"PostgreSQL SQLAlchemy driver is unavailable: {exc}")

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            labels = connection.execute(
                text(
                    "SELECT e.enumlabel "
                    "FROM pg_enum e "
                    "JOIN pg_type t ON t.oid = e.enumtypid "
                    "WHERE t.typname = 'importbatchtype' "
                    "ORDER BY e.enumsortorder"
                )
            ).scalars().all()
            assert "CURRENT_STATE" in labels
            assert "current_state" not in labels

            # Temporary tables shadow the application tables for this session;
            # rollback removes them and all rows at the end of the test.
            connection.execute(
                text(
                    "CREATE TEMP TABLE import_batches ("
                    "id INTEGER PRIMARY KEY, "
                    "batch_type importbatchtype NOT NULL, "
                    "imported_at TIMESTAMP"
                    ") ON COMMIT DROP"
                )
            )
            connection.execute(
                text(
                    "CREATE TEMP TABLE loans_raw ("
                    "contract_no VARCHAR(255), import_batch_id INTEGER"
                    ") ON COMMIT DROP"
                )
            )
            connection.execute(
                text(
                    "CREATE TEMP TABLE restructured_contracts ("
                    "id INTEGER PRIMARY KEY, contract_no VARCHAR(255), "
                    "normalized_contract_no VARCHAR(255)"
                    ") ON COMMIT DROP"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO import_batches (id, batch_type, imported_at) "
                    "VALUES (1, 'CURRENT_STATE', '2026-10-19 12:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO loans_raw (contract_no, import_batch_id) "
                    "VALUES ('CTR-A', 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO restructured_contracts (id, contract_no) "
                    "VALUES (10, 'CTR-A'), (11, 'CTR-B')"
                )
            )

            _migrate_restructured_contract_status(connection)
            statuses = dict(
                connection.execute(
                    text(
                        "SELECT id, statut FROM restructured_contracts "
                        "ORDER BY id"
                    )
                ).all()
            )
            assert statuses == {10: "ACTIF", 11: "INACTIF"}

            # A newer but empty CURRENT_STATE is not evidence that CTR-A left
            # the portfolio; the migration must leave the prior statuses intact.
            connection.execute(
                text(
                    "INSERT INTO import_batches (id, batch_type, imported_at) "
                    "VALUES (2, 'CURRENT_STATE', '2026-10-20 12:00:00')"
                )
            )
            # Simulate a stale/manual value before the empty batch is seen.
            # The migration must use the previous non-empty valid batch and
            # restore the status instead of treating the empty batch as proof.
            connection.execute(
                text("UPDATE restructured_contracts SET statut = 'ACTIF' WHERE id = 11")
            )
            _migrate_restructured_contract_status(connection)
            assert dict(
                connection.execute(
                    text(
                        "SELECT id, statut FROM restructured_contracts "
                        "ORDER BY id"
                    )
                ).all()
            ) == statuses

            # Running the migration again is safe and does not alter rows.
            _migrate_restructured_contract_status(connection)
            assert dict(
                connection.execute(
                    text(
                        "SELECT id, statut FROM restructured_contracts "
                        "ORDER BY id"
                    )
                ).all()
            ) == statuses
        finally:
            transaction.rollback()
        engine.dispose()
