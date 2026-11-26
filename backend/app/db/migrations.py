from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


TARGET_COLUMNS = {
    "target_disbursement_count": "INTEGER DEFAULT 0 NOT NULL",
    "target_nb_clients": "INTEGER DEFAULT 0 NOT NULL",
    "target_par_0": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "target_par_1_30": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "target_par_31_60": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "target_par_30": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "target_type": "VARCHAR(16) DEFAULT 'AGENCY' NOT NULL",
    "agent_id": "INTEGER",
    "active_from": "DATE",
    "active_until": "DATE",
    "created_at": "TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL",
    "updated_at": "TIMESTAMP",
    "created_by": "INTEGER",
    "updated_by": "INTEGER",
}

PAR_REDUCTION_TARGET_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS par_reduction_targets (
    id INTEGER NOT NULL PRIMARY KEY,
    agency_id INTEGER NOT NULL REFERENCES agencies(id),
    agent_id INTEGER NOT NULL REFERENCES agents(id),
    month INTEGER NOT NULL,
    year INTEGER NOT NULL,
    target_par30 NUMERIC(18, 2) NOT NULL DEFAULT 0,
    target_cohort_1_15 NUMERIC(18, 2) NOT NULL DEFAULT 0,
    target_cohort_16_30 NUMERIC(18, 2) NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_par_reduction_target_agent_period UNIQUE (agent_id, month, year)
)
"""

LOANS_RAW_COLUMNS = {
    "client_name": "VARCHAR(255)",
    "client_first_name": "VARCHAR(255)",
    "client_ncni": "VARCHAR(120)",
    "client_rating": "VARCHAR(100)",
    "category_desc": "VARCHAR(255)",
    "teg_rate": "NUMERIC(10, 4) DEFAULT 0 NOT NULL",
    "principal_due": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "interest_due_amt": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "total_scheduled_amount": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "total_scheduled_amount_provided": "BOOLEAN DEFAULT FALSE NOT NULL",
    "pd_indicator": "VARCHAR(100)",
    "pd_due_date": "DATE",
    "last_repayment_date": "DATE",
    "restructuration_indicator": "VARCHAR(100)",
    "max_overdue_days": "INTEGER",
    "total_overdue_days": "INTEGER",
    "loan_credit_risk": "VARCHAR(100)",
    "maturity_date": "DATE",
    "next_schedule_date": "DATE",
    "import_batch_id": "INTEGER",
}

DAILY_METRIC_COLUMNS = {
    "nb_clients": "INTEGER DEFAULT 0 NOT NULL",
    "par_1_15": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "par_16_30": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "par_61_90": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "par_91_120": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
    "par_120": "NUMERIC(18, 2) DEFAULT 0 NOT NULL",
}

USER_COLUMNS = {
    "session_nonce": "INTEGER DEFAULT 0 NOT NULL",
    "failed_login_attempts": "INTEGER DEFAULT 0 NOT NULL",
    "locked_until": "TIMESTAMP",
    "password_changed_at": "TIMESTAMP",
    "temporary_password": "VARCHAR(255)",
    "excluded_from_gp_mcr_audit_at": "TIMESTAMP",
    "excluded_from_gp_mcr_audit_by_user_id": "INTEGER",
}

IMPORT_BATCH_COLUMNS = {
    "period": "VARCHAR(7)",
    "snapshot_date": "DATE",
    "file_name": "VARCHAR(255)",
}

RESTRUCTURED_CONTRACT_COLUMNS = {
    "normalized_contract_no": "VARCHAR(100)",
    "credit_family": "VARCHAR(24)",
    "source": "VARCHAR(40)",
    # Presence in the latest validated CURRENT_STATE MCR.  Existing rows are
    # initialized conservatively and recalculated below when a valid batch is
    # available; they are never all assumed active.
    "statut": "VARCHAR(8) DEFAULT 'INACTIF' NOT NULL",
    "completed_by_user_id": "INTEGER",
    "completed_at": "TIMESTAMP",
}

RESTRUCTURED_IMPORT_LOG_COLUMNS = {
    "inserted_count": "INTEGER",
    "updated_count": "INTEGER",
    "deleted_count": "INTEGER",
    "recalculated_contracts": "INTEGER",
    "progress_percent": "INTEGER",
    "phase": "VARCHAR(40)",
    "source_rows_seen": "INTEGER",
    "ignored_rows_count": "INTEGER",
    "rows_per_second": "NUMERIC(12, 2)",
    "eta_seconds": "NUMERIC(12, 2)",
    "memory_peak_mb": "NUMERIC(12, 2)",
    "last_activity_at": "TIMESTAMP",
    "phase_details": "TEXT",
}

PENDING_RESTRUCTURED_CONTRACT_INDEX_STATEMENTS = [
    "CREATE INDEX IF NOT EXISTS ix_pending_restructured_contracts_credit_family ON pending_restructured_contracts (credit_family)",
    "CREATE INDEX IF NOT EXISTS ix_pending_restructured_contracts_status ON pending_restructured_contracts (status)",
    "CREATE INDEX IF NOT EXISTS ix_pending_restructured_contracts_detected_from_import ON pending_restructured_contracts (detected_from_import)",
    "CREATE INDEX IF NOT EXISTS ix_pending_restructured_contracts_agency_name ON pending_restructured_contracts (agency_name)",
    "CREATE INDEX IF NOT EXISTS ix_pending_restructured_contracts_agent_name ON pending_restructured_contracts (agent_name)",
]

ACM_RATE_VERSION_COLUMNS = {
    "effective_start_date": "DATE",
    "effective_end_date": "DATE",
    "is_open_ended": "BOOLEAN DEFAULT FALSE NOT NULL",
    "status": "VARCHAR(20) DEFAULT 'historique' NOT NULL",
    "comment": "TEXT",
}

PLANNING_ACTION_COLUMNS = {
    "planning_item_id": "INTEGER REFERENCES planning_items(id) ON DELETE SET NULL",
    "snapshot_date": "DATE",
    "result": "VARCHAR(80)",
    "promise_flag": "BOOLEAN DEFAULT FALSE NOT NULL",
    "next_action": "VARCHAR(255)",
    "week_id": "INTEGER",
    "week_item_id": "INTEGER",
    "client_name": "VARCHAR(512)",
    "created_by_user_name": "VARCHAR(255)",
    "travel_address": "VARCHAR(512)",
    "governorate_code": "INTEGER",
    "delegation_code": "INTEGER",
    "client_phone": "VARCHAR(8)",
    "visit_reason": "VARCHAR(64)",
    "visit_type": "VARCHAR(32)",
    "prospect_activity": "VARCHAR(255)",
    "prospection_object": "VARCHAR(255)",
    "prospection_description": "TEXT",
    "idempotency_key": "VARCHAR(100)",
    "status": "VARCHAR(16) DEFAULT 'ACTIVE' NOT NULL",
}

PLANNING_ITEM_COLUMNS = {
    "client_id": "VARCHAR(100)",
    "region": "VARCHAR(16)",
    "total_due": "NUMERIC(18, 2)",
    "total_scheduled": "NUMERIC(18, 2)",
    "previous_snapshot_date": "DATE",
    "signals": "JSON DEFAULT '[]' NOT NULL",
    "risk_reasons": "JSON DEFAULT '[]' NOT NULL",
    "rules_version_id": "INTEGER",
    "generation_run_id": "INTEGER",
    "source_data": "JSON DEFAULT '{}' NOT NULL",
    "is_planning_eligible": "BOOLEAN DEFAULT TRUE NOT NULL",
    "planning_exclusion_reason": "VARCHAR(64)",
}

RESTRUCTURED_INDEX_STATEMENTS = [
    "CREATE INDEX IF NOT EXISTS ix_restructured_contracts_normalized_contract_no ON restructured_contracts (normalized_contract_no)",
    "CREATE INDEX IF NOT EXISTS ix_restructured_contracts_credit_family ON restructured_contracts (credit_family)",
    "CREATE INDEX IF NOT EXISTS ix_restructured_schedule_rows_account_number ON restructured_schedule_rows (account_number)",
    "CREATE INDEX IF NOT EXISTS ix_restructured_schedule_rows_due_date ON restructured_schedule_rows (due_date)",
    "CREATE INDEX IF NOT EXISTS ix_restructured_schedule_rows_account_due_date ON restructured_schedule_rows (account_number, due_date)",
    "CREATE INDEX IF NOT EXISTS ix_restructured_schedule_rows_agency_name ON restructured_schedule_rows (agency_name)",
    "CREATE INDEX IF NOT EXISTS ix_restructured_schedule_rows_agent_name ON restructured_schedule_rows (agent_name)",
]


def _add_columns_if_missing(connection, table_name: str, columns: dict[str, str]) -> None:
    inspector = inspect(connection)
    if table_name not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns(table_name)}
    for name, definition in columns.items():
        if name not in existing:
            connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {name} {definition}"))


def _normalise_contract_key(value) -> str | None:
    if value is None:
        return None
    compact = "".join(str(value).strip().split())
    while compact.endswith(".0"):
        compact = compact[:-2]
    if compact.endswith("."):
        compact = compact[:-1]
    return compact.upper() or None


def _migrate_restructured_contract_status(connection) -> None:
    """Upgrade ``restructured_contracts.statut`` without touching history.

    The application deliberately has no Alembic environment.  This startup
    migration is the project's reversible schema-migration convention.  The
    data migration only trusts a non-empty CURRENT_STATE batch; otherwise
    existing rows stay conservatively INACTIF until an explicit valid import
    recalculates them.
    """
    inspector = inspect(connection)
    if "restructured_contracts" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("restructured_contracts")}
    if "statut" not in columns:
        connection.execute(
            text(
                "ALTER TABLE restructured_contracts "
                "ADD COLUMN statut VARCHAR(8) DEFAULT 'INACTIF' NOT NULL"
            )
        )
    # Normalize legacy/null values before adding the database check.
    connection.execute(
        text(
            "UPDATE restructured_contracts SET statut = 'INACTIF' "
            "WHERE statut IS NULL OR statut NOT IN ('ACTIF', 'INACTIF')"
        )
    )

    # Recalculate only from the latest non-empty CURRENT_STATE batch.  An
    # empty or missing batch cannot prove absence from the MCR.
    # ``batch_type`` is the native PostgreSQL ``importbatchtype`` enum.  The
    # SQLAlchemy model defines its CURRENT_STATE label in uppercase; comparing
    # it to the legacy lowercase spelling makes PostgreSQL reject the whole
    # statement before it can return the valid batch.  Use the one label that
    # actually exists in the enum (and that is used by the import services).
    table_names = set(inspector.get_table_names())
    current_batch = None
    if "import_batches" in table_names and "loans_raw" in table_names:
        # A failed/incomplete import either never commits its batch or has no
        # payload rows.  Walk newest-to-oldest and use the newest non-empty
        # batch, so an empty newer batch cannot hide the last valid MCR.
        current_batches = connection.execute(
            text(
                "SELECT id FROM import_batches "
                "WHERE batch_type = 'CURRENT_STATE' "
                "ORDER BY imported_at DESC NULLS LAST, id DESC"
            )
        ).all()
        for candidate in current_batches:
            if connection.execute(
                text(
                    "SELECT 1 FROM loans_raw "
                    "WHERE import_batch_id = :batch_id LIMIT 1"
                ),
                {"batch_id": candidate[0]},
            ).first():
                current_batch = candidate
                break
    if current_batch:
        contract_rows = connection.execute(
            text("SELECT contract_no FROM loans_raw WHERE import_batch_id = :batch_id"),
            {"batch_id": current_batch[0]},
        ).all()
        current_keys = {
            key for row in contract_rows if (key := _normalise_contract_key(row[0]))
        }
        if current_keys:
            existing = connection.execute(
                text("SELECT id, contract_no, normalized_contract_no FROM restructured_contracts")
            ).all()
            for row_id, contract_no, normalized_contract_no in existing:
                key = _normalise_contract_key(normalized_contract_no or contract_no)
                if key:
                    connection.execute(
                        text(
                            "UPDATE restructured_contracts SET statut = :statut WHERE id = :id"
                        ),
                        {"statut": "ACTIF" if key in current_keys else "INACTIF", "id": row_id},
                    )

    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_restructured_contracts_statut "
            "ON restructured_contracts (statut)"
        )
    )
    if connection.dialect.name == "sqlite":
        # SQLite cannot add a CHECK constraint to an existing table without a
        # table rebuild.  These triggers provide the same invariant for
        # legacy test/development tables while preserving every row.
        connection.execute(
            text(
                "CREATE TRIGGER IF NOT EXISTS trg_restructured_contracts_statut_insert "
                "BEFORE INSERT ON restructured_contracts "
                "WHEN NEW.statut NOT IN ('ACTIF', 'INACTIF') "
                "BEGIN SELECT RAISE(ABORT, 'invalid restructured contract statut'); END"
            )
        )
        connection.execute(
            text(
                "CREATE TRIGGER IF NOT EXISTS trg_restructured_contracts_statut_update "
                "BEFORE UPDATE OF statut ON restructured_contracts "
                "WHEN NEW.statut NOT IN ('ACTIF', 'INACTIF') "
                "BEGIN SELECT RAISE(ABORT, 'invalid restructured contract statut'); END"
            )
        )
    if connection.dialect.name == "postgresql":
        constraint_names = {
            item.get("name") for item in inspect(connection).get_check_constraints("restructured_contracts")
        }
        if "ck_restructured_contracts_statut" not in constraint_names:
            connection.execute(
                text(
                    "ALTER TABLE restructured_contracts ADD CONSTRAINT "
                    "ck_restructured_contracts_statut CHECK (statut IN ('ACTIF', 'INACTIF'))"
                )
            )


def upgrade_restructured_contract_status(engine: Engine) -> None:
    """Explicit, idempotent upgrade entry point for operators/tests."""
    with engine.begin() as connection:
        _migrate_restructured_contract_status(connection)


def downgrade_restructured_contract_status(engine: Engine) -> None:
    """Reverse only the schema addition; no business rows are deleted.

    PostgreSQL supports the reversible ALTER statements used by production.
    SQLite test databases keep the column because dropping columns is not
    supported consistently across the versions used by this project.
    """
    with engine.begin() as connection:
        if connection.dialect.name != "postgresql":
            return
        inspector = inspect(connection)
        if "restructured_contracts" not in inspector.get_table_names():
            return
        constraints = {
            item.get("name") for item in inspector.get_check_constraints("restructured_contracts")
        }
        if "ck_restructured_contracts_statut" in constraints:
            connection.execute(
                text(
                    "ALTER TABLE restructured_contracts DROP CONSTRAINT "
                    "ck_restructured_contracts_statut"
                )
            )
        connection.execute(text("DROP INDEX IF EXISTS ix_restructured_contracts_statut"))
        columns = {column["name"] for column in inspect(connection).get_columns("restructured_contracts")}
        if "statut" in columns:
            connection.execute(text("ALTER TABLE restructured_contracts DROP COLUMN statut"))


def _migrate_planning_import_batch_foreign_keys(connection) -> None:
    if connection.dialect.name != "postgresql":
        return

    table_columns = {
        "planning_items": "import_batch_id",
        "planning_generation_runs": "import_batch_id",
        "planning_weeks": "baseline_import_batch_id",
    }
    inspector = inspect(connection)
    existing_tables = set(inspector.get_table_names())
    preparer = connection.dialect.identifier_preparer

    for table_name, column_name in table_columns.items():
        if table_name not in existing_tables:
            continue
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        if column_name not in columns:
            continue
        references = [
            foreign_key
            for foreign_key in inspector.get_foreign_keys(table_name)
            if foreign_key.get("constrained_columns") == [column_name]
            and foreign_key.get("referred_table") == "import_batches"
            and foreign_key.get("referred_columns") == ["id"]
        ]
        needs_replacement = [
            foreign_key
            for foreign_key in references
            if (foreign_key.get("options") or {}).get("ondelete", "").upper()
            != "SET NULL"
        ]
        constraint_name = f"{table_name}_{column_name}_fkey"
        qualified_table = preparer.quote(table_name)
        for foreign_key in needs_replacement:
            old_name = foreign_key.get("name")
            if old_name:
                connection.execute(
                    text(
                        f"ALTER TABLE {qualified_table} "
                        f"DROP CONSTRAINT {preparer.quote(old_name)}"
                    )
                )
        if not references or needs_replacement:
            connection.execute(
                text(
                    f"ALTER TABLE {qualified_table} "
                    f"ADD CONSTRAINT {preparer.quote(constraint_name)} "
                    f"FOREIGN KEY ({preparer.quote(column_name)}) "
                    "REFERENCES import_batches (id) ON DELETE SET NULL"
                )
            )


def _migrate_planning_actions(connection) -> None:
    inspector = inspect(connection)
    if "planning_actions" not in inspector.get_table_names():
        return

    _add_columns_if_missing(connection, "planning_actions", PLANNING_ACTION_COLUMNS)
    if connection.dialect.name == "postgresql":
        connection.execute(text("ALTER TABLE planning_actions ALTER COLUMN contract_no DROP NOT NULL"))
    existing_columns = {
        column["name"] for column in inspect(connection).get_columns("planning_actions")
    }
    if "action_date" in existing_columns:
        connection.execute(
            text(
                "UPDATE planning_actions "
                "SET snapshot_date = COALESCE("
                "(SELECT planning_items.snapshot_date FROM planning_items "
                "WHERE planning_items.id = planning_actions.planning_item_id), "
                "action_date, CURRENT_DATE) "
                "WHERE snapshot_date IS NULL"
            )
        )
    else:
        connection.execute(
            text(
                "UPDATE planning_actions SET snapshot_date = CURRENT_DATE "
                "WHERE snapshot_date IS NULL"
            )
        )
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("ALTER TABLE planning_actions ALTER COLUMN snapshot_date SET NOT NULL")
        )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_planning_actions_planning_item_id "
            "ON planning_actions (planning_item_id)"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_planning_actions_snapshot_date "
            "ON planning_actions (snapshot_date)"
        )
    )
    connection.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_planning_action_idempotency "
            "ON planning_actions (idempotency_key)"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_planning_actions_status "
            "ON planning_actions (status)"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_planning_actions_visit_reason "
            "ON planning_actions (visit_reason)"
        )
    )


def _ensure_mission_order_tables(connection) -> None:
    """Create OM tables during startup migration when the core tables exist.

    The project has no Alembic environment; create_all normally runs first,
    but this guard also makes the startup migration self-sufficient on an
    existing database without disturbing minimal migration fixtures.
    """
    existing_tables = set(inspect(connection).get_table_names())
    required = {"users", "agencies", "agents", "planning_actions"}
    if not required.issubset(existing_tables):
        return
    from app.db.base import Base
    from app.models.planning_entities import (
        AgentMatricule,
        MissionOrder,
        MissionOrderLine,
        MissionOrderLineAudit,
        PlanningVisitExpectation,
        ReferenceDelegation,
        ReferenceGovernorate,
    )
    Base.metadata.create_all(
        bind=connection,
        tables=[
            AgentMatricule.__table__,
            MissionOrder.__table__,
            MissionOrderLine.__table__,
            MissionOrderLineAudit.__table__,
            PlanningVisitExpectation.__table__,
            ReferenceGovernorate.__table__,
            ReferenceDelegation.__table__,
        ],
    )
    _add_columns_if_missing(connection, "mission_order_lines", {
        "governorate_code": "INTEGER",
        "delegation_code": "INTEGER",
        "client_phone": "VARCHAR(8)",
        "action_type": "VARCHAR(40)",
        "visit_type": "VARCHAR(32)",
        "validation_status": "VARCHAR(16) DEFAULT 'PENDING'",
        "validated_by_user_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
        "validated_by_role": "VARCHAR(64)",
        "validated_at": "TIMESTAMP",
        "validation_comment": "TEXT",
    })
    connection.execute(text(
        "UPDATE mission_order_lines SET validation_status = 'PENDING' "
        "WHERE validation_status IS NULL"
    ))
    if "planning_actions" in inspect(connection).get_table_names():
        connection.execute(text(
            "UPDATE planning_actions SET visit_type = CASE "
            "WHEN visit_reason = 'Prospection' THEN 'PROSPECTION' "
            "WHEN visit_reason IN ('Évaluation', 'Evaluation', 'Visite évaluation') THEN 'EVALUATION' "
            "ELSE visit_type END WHERE visit_type IS NULL"
        ))
    _add_columns_if_missing(connection, "planning_visit_expectations", {
        "planning_week_item_id": "INTEGER REFERENCES planning_week_items(id) ON DELETE SET NULL",
    })
    _add_columns_if_missing(connection, "planning_week_items", {
        "visit_expectation_id": "INTEGER REFERENCES planning_visit_expectations(id) ON DELETE SET NULL",
        "expected_visit_type": "VARCHAR(32)",
        "expected_visit_due_date": "DATE",
        "expected_visit_deadline_date": "DATE",
        "expected_visit_disbursement_date": "DATE",
        "expected_visit_status": "VARCHAR(16)",
    })
    _add_columns_if_missing(connection, "agent_matricules", {
        "updated_by_user_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
    })


def _ensure_schedule_history_table(connection) -> None:
    """Create the append-only Schedule history independently from Planning.

    Schedule imports can run on an installation where mission-order tables are
    not available yet. Keeping this migration separate prevents that optional
    module from controlling whether import versions are preserved.
    """
    existing_tables = set(inspect(connection).get_table_names())
    required = {"restructured_import_logs", "restructured_schedule_rows"}
    if not required.issubset(existing_tables):
        return
    from app.db.base import Base
    from app.models.entities import RestructuredScheduleRowHistory

    Base.metadata.create_all(
        bind=connection,
        tables=[RestructuredScheduleRowHistory.__table__],
    )


def _ensure_module_visibility_table(connection) -> None:
    """Create the module visibility table on existing installations.

    This project does not ship an Alembic environment; this idempotent
    metadata migration is the established startup migration mechanism.
    Existing rows are never changed here and default rows are seeded by the
    startup service after the transaction completes.
    """
    from app.db.base import Base
    from app.models.entities import ModuleVisibility

    Base.metadata.create_all(bind=connection, tables=[ModuleVisibility.__table__])


def _ensure_custom_access_profile_tables(connection) -> None:
    """Add the reusable multi-agency perimeter tables without altering users."""
    existing = set(inspect(connection).get_table_names())
    if not {"users", "agencies"}.issubset(existing):
        return
    from app.db.base import Base
    from app.models.entities import CustomAccessProfile, User, custom_access_profile_agencies
    Base.metadata.create_all(
        bind=connection,
        tables=[CustomAccessProfile.__table__, custom_access_profile_agencies],
    )
    _add_columns_if_missing(connection, "users", {
        "custom_access_profile_id": "INTEGER REFERENCES custom_access_profiles(id) ON DELETE SET NULL",
    })
    connection.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_users_custom_access_profile_id "
        "ON users (custom_access_profile_id)"
    ))


def _ensure_gp_directory_tables(connection) -> None:
    existing = set(inspect(connection).get_table_names())
    if not {"users", "agents"}.issubset(existing):
        return
    from app.db.base import Base
    from app.models.entities import GpDirectoryImport, GpDirectoryEntry, GpDirectoryAgencyMapping
    Base.metadata.create_all(bind=connection, tables=[
        GpDirectoryImport.__table__, GpDirectoryEntry.__table__, GpDirectoryAgencyMapping.__table__,
    ])
    _add_columns_if_missing(connection, "gp_directory_imports", {
        "ignored_non_gp_count": "INTEGER DEFAULT 0",
    })
    _add_columns_if_missing(connection, "gp_directory_entries", {
        "matched_agent_ids": "JSON",
    })


def _ensure_saving_snapshot_tables(connection) -> None:
    """Create independent MCR_SAVING snapshot tables without touching loans."""
    existing = set(inspect(connection).get_table_names())
    if not {"users", "agencies", "agents"}.issubset(existing):
        return
    from app.db.base import Base
    from app.models.entities import SavingAccountSnapshot, SavingImportBatch, SavingImportIssue

    Base.metadata.create_all(bind=connection, tables=[
        SavingImportBatch.__table__, SavingAccountSnapshot.__table__, SavingImportIssue.__table__,
    ])
    _add_columns_if_missing(connection, "saving_import_batches", {
        "consolidated_rows": "INTEGER DEFAULT 0 NOT NULL",
    })
    _add_columns_if_missing(connection, "saving_account_snapshots", {
        "source_outstanding_principal": "NUMERIC(18, 2)",
    })
    # Imports created before the sign convention kept the source balance
    # directly in outstanding_principal.  Preserve that source value once,
    # then derive the operational balance from it.  The WHERE clause makes
    # this migration idempotent and limits it strictly to MCR_SAVING rows.
    connection.execute(text(
        "UPDATE saving_account_snapshots "
        "SET source_outstanding_principal = outstanding_principal, "
        "outstanding_principal = -outstanding_principal "
        "WHERE source_outstanding_principal IS NULL "
        "AND outstanding_principal IS NOT NULL"
    ))
    # Failed files must be retryable after a parser correction.  A unique
    # content hash prevents that legitimate workflow, while the service still
    # treats an already VALID hash as idempotent.
    if connection.dialect.name == "postgresql":
        for constraint in inspect(connection).get_unique_constraints("saving_import_batches"):
            if constraint.get("column_names") == ["content_hash"] and constraint.get("name"):
                connection.execute(text(
                    f"ALTER TABLE saving_import_batches DROP CONSTRAINT {connection.dialect.identifier_preparer.quote(constraint['name'])}"
                ))


def _migrate_planning_items(connection) -> None:
    inspector = inspect(connection)
    if "planning_items" not in inspector.get_table_names():
        return

    _add_columns_if_missing(connection, "planning_items", PLANNING_ITEM_COLUMNS)
    columns = {column["name"] for column in inspect(connection).get_columns("planning_items")}
    if "recommended_action" in columns:
        connection.execute(
            text(
                "UPDATE planning_items SET recommended_action = 'Regenerer le planning' "
                "WHERE recommended_action IS NULL"
            )
        )
        if connection.dialect.name == "postgresql":
            connection.execute(
                text("ALTER TABLE planning_items ALTER COLUMN recommended_action SET NOT NULL")
            )
    if "action_bonus" in columns and connection.dialect.name == "postgresql":
        connection.execute(
            text("ALTER TABLE planning_items ALTER COLUMN action_bonus SET DEFAULT 0")
        )
        connection.execute(
            text("UPDATE planning_items SET action_bonus = 0 WHERE action_bonus IS NULL")
        )
        connection.execute(
            text("ALTER TABLE planning_items ALTER COLUMN action_bonus SET NOT NULL")
        )
    for index_name, column_name in (
        ("ix_planning_items_client_id", "client_id"),
        ("ix_planning_items_region", "region"),
        ("ix_planning_items_final_score", "final_score"),
        ("ix_planning_items_rules_version_id", "rules_version_id"),
        ("ix_planning_items_generation_run_id", "generation_run_id"),
    ):
        if column_name in columns:
            connection.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS {index_name} "
                    f"ON planning_items ({column_name})"
                )
            )


def _migrate_par_reduction_targets(connection) -> None:
    inspector = inspect(connection)
    if "par_reduction_targets" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("par_reduction_targets")}
    legacy_columns = {
        "target_par30_reduction": "legacy_target_par30_reduction",
        "target_cohort_1_15_reduction": "legacy_target_cohort_1_15_reduction",
        "target_cohort_16_30_reduction": "legacy_target_cohort_16_30_reduction",
    }
    for old_name, legacy_name in legacy_columns.items():
        if old_name in columns and legacy_name not in columns:
            connection.execute(text(f"ALTER TABLE par_reduction_targets RENAME COLUMN {old_name} TO {legacy_name}"))
            columns.remove(old_name)
            columns.add(legacy_name)

    # Legacy reduction values are retained for historical compatibility only.
    # New records deliberately leave them NULL because target_* now means the
    # level to reach, not the reduction volume.
    if connection.dialect.name == "postgresql":
        for legacy_name in legacy_columns.values():
            if legacy_name in columns:
                connection.execute(
                    text(
                        f"ALTER TABLE par_reduction_targets "
                        f"ALTER COLUMN {legacy_name} DROP NOT NULL"
                    )
                )
    _add_columns_if_missing(
        connection,
        "par_reduction_targets",
        {
            "target_par30": "NUMERIC(18, 2) NOT NULL DEFAULT 0",
            "target_cohort_1_15": "NUMERIC(18, 2) NOT NULL DEFAULT 0",
            "target_cohort_16_30": "NUMERIC(18, 2) NOT NULL DEFAULT 0",
            "target_levels_migrated": "BOOLEAN NOT NULL DEFAULT FALSE",
        },
    )
    if not all(name in columns for name in legacy_columns.values()):
        return
    rows = connection.execute(
        text(
            "SELECT id, agency_id, agent_id, month, year, "
            "legacy_target_par30_reduction, legacy_target_cohort_1_15_reduction, "
            "legacy_target_cohort_16_30_reduction FROM par_reduction_targets "
            "WHERE target_levels_migrated = FALSE "
            "AND legacy_target_par30_reduction IS NOT NULL "
            "AND legacy_target_cohort_1_15_reduction IS NOT NULL "
            "AND legacy_target_cohort_16_30_reduction IS NOT NULL"
        )
    ).mappings().all()
    for row in rows:
        period_start = f"{int(row['year']):04d}-{int(row['month']):02d}-01"
        batch_id = connection.execute(
            text(
                "SELECT id FROM import_batches "
                "WHERE batch_type IN ('HISTORICAL_MONTH', 'SNAPSHOT', 'CURRENT_STATE') "
                "AND snapshot_date < :period_start "
                "ORDER BY snapshot_date DESC, imported_at DESC, id DESC LIMIT 1"
            ),
            {"period_start": period_start},
        ).scalar()
        if batch_id is None:
            continue
        initial_row = connection.execute(
            text(
                "SELECT "
                "COALESCE(SUM(CASE WHEN lr.days_overdue > 30 THEN COALESCE(lr.principal_outstanding, 0) + COALESCE(lr.principal_due, 0) ELSE 0 END), 0) AS par30, "
                "COALESCE(SUM(CASE WHEN lr.days_overdue > 0 AND lr.days_overdue <= 15 THEN COALESCE(lr.principal_outstanding, 0) + COALESCE(lr.principal_due, 0) ELSE 0 END), 0) AS cohort_1_15, "
                "COALESCE(SUM(CASE WHEN lr.days_overdue >= 16 AND lr.days_overdue <= 30 THEN COALESCE(lr.principal_outstanding, 0) + COALESCE(lr.principal_due, 0) ELSE 0 END), 0) AS cohort_16_30 "
                "FROM loans_raw lr "
                "JOIN agencies a ON a.name = lr.agency_name "
                "JOIN agents ag ON ag.agency_id = a.id AND LOWER(TRIM(ag.name)) = LOWER(TRIM(lr.agent_name)) "
                "WHERE lr.import_batch_id = :batch_id AND a.id = :agency_id AND ag.id = :agent_id"
            ),
            {"batch_id": batch_id, "agency_id": row["agency_id"], "agent_id": row["agent_id"]},
        ).mappings().one()
        converted = {
            "target_par30": max(initial_row["par30"] - (row["legacy_target_par30_reduction"] or 0), 0),
            "target_cohort_1_15": max(initial_row["cohort_1_15"] - (row["legacy_target_cohort_1_15_reduction"] or 0), 0),
            "target_cohort_16_30": max(initial_row["cohort_16_30"] - (row["legacy_target_cohort_16_30_reduction"] or 0), 0),
        }
        connection.execute(
            text(
                "UPDATE par_reduction_targets SET target_par30 = :target_par30, "
                "target_cohort_1_15 = :target_cohort_1_15, "
                "target_cohort_16_30 = :target_cohort_16_30, "
                "target_levels_migrated = TRUE "
                "WHERE id = :id"
            ),
            {**converted, "id": row["id"]},
        )


def _rebuild_targets_sqlite(connection) -> None:
    inspector = inspect(connection)
    existing_cols = {column["name"] for column in inspector.get_columns("targets")}

    # Ensure optional legacy columns exist before copy expression generation.
    connection.execute(text("PRAGMA foreign_keys=OFF"))
    connection.execute(text("ALTER TABLE targets RENAME TO targets_old"))
    connection.execute(
        text(
            """
            CREATE TABLE targets (
                id INTEGER NOT NULL,
                target_type VARCHAR(16) NOT NULL DEFAULT 'AGENCY',
                agency_id INTEGER NOT NULL,
                agent_id INTEGER,
                month INTEGER NOT NULL,
                year INTEGER NOT NULL,
                active_from DATE,
                active_until DATE,
                target_disbursement_count INTEGER NOT NULL DEFAULT 0,
                target_nb_clients INTEGER NOT NULL DEFAULT 0,
                target_disbursement NUMERIC(18, 2) NOT NULL DEFAULT 0,
                target_outstanding NUMERIC(18, 2) NOT NULL DEFAULT 0,
                target_par NUMERIC(8, 4) NOT NULL DEFAULT 0,
                target_healthy_outstanding NUMERIC(18, 2) NOT NULL DEFAULT 0,
                target_par_0 NUMERIC(18, 2) NOT NULL DEFAULT 0,
                target_par_1_30 NUMERIC(18, 2) NOT NULL DEFAULT 0,
                target_par_31_60 NUMERIC(18, 2) NOT NULL DEFAULT 0,
                target_par_30 NUMERIC(18, 2) NOT NULL DEFAULT 0,
                PRIMARY KEY (id),
                CONSTRAINT uq_target_agent_scope UNIQUE (target_type, agent_id, month, year),
                FOREIGN KEY(agency_id) REFERENCES agencies (id),
                FOREIGN KEY(agent_id) REFERENCES agents (id)
            )
            """
        )
    )

    def column_expr(name: str, fallback: str) -> str:
        return name if name in existing_cols else fallback

    connection.execute(
        text(
            f"""
            INSERT INTO targets (
                id, target_type, agency_id, agent_id, month, year,
                active_from, active_until,
                target_disbursement_count, target_nb_clients, target_disbursement,
                target_outstanding, target_par, target_healthy_outstanding,
                target_par_0, target_par_1_30, target_par_31_60, target_par_30
            )
            SELECT
                {column_expr("id", "NULL")},
                {column_expr("target_type", "'AGENCY'")},
                {column_expr("agency_id", "NULL")},
                {column_expr("agent_id", "NULL")},
                {column_expr("month", "1")},
                {column_expr("year", "2000")},
                {column_expr("active_from", "NULL")},
                {column_expr("active_until", "NULL")},
                {column_expr("target_disbursement_count", "0")},
                {column_expr("target_nb_clients", "0")},
                {column_expr("target_disbursement", "0")},
                {column_expr("target_outstanding", "0")},
                {column_expr("target_par", "0")},
                {column_expr("target_healthy_outstanding", "0")},
                {column_expr("target_par_0", "0")},
                {column_expr("target_par_1_30", "0")},
                {column_expr("target_par_31_60", "0")},
                {column_expr("target_par_30", "0")}
            FROM targets_old
            """
        )
    )
    connection.execute(text("DROP TABLE targets_old"))
    connection.execute(text("PRAGMA foreign_keys=ON"))


def _migrate_targets(connection, engine: Engine) -> None:
    inspector = inspect(connection)
    if "targets" not in inspector.get_table_names():
        return

    if engine.dialect.name == "sqlite":
        table_sql = connection.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='targets'")
        ).scalar() or ""
        schema_ok = (
            "target_type" in table_sql
            and "agent_id" in table_sql
            and "uq_target_agent_scope" in table_sql
        )
        if not schema_ok:
            _rebuild_targets_sqlite(connection)
            return
        _add_columns_if_missing(connection, "targets", TARGET_COLUMNS)
        return

    _add_columns_if_missing(connection, "targets", TARGET_COLUMNS)
    constraint_names = {c["name"] for c in inspect(connection).get_unique_constraints("targets")}
    if "uq_target_month" in constraint_names:
        connection.execute(text("ALTER TABLE targets DROP CONSTRAINT uq_target_month"))
    if "uq_target_agency_scope" in constraint_names:
        connection.execute(text("ALTER TABLE targets DROP CONSTRAINT uq_target_agency_scope"))
    if "uq_target_agent_scope" not in constraint_names:
        connection.execute(
            text(
                "ALTER TABLE targets ADD CONSTRAINT uq_target_agent_scope "
                "UNIQUE (target_type, agent_id, month, year)"
            )
        )


def _migrate_import_batches(connection, engine: Engine) -> None:
    inspector = inspect(connection)
    if "import_batches" not in inspector.get_table_names():
        return

    _add_columns_if_missing(connection, "import_batches", IMPORT_BATCH_COLUMNS)
    if engine.dialect.name != "postgresql":
        return

    enum_names = {item.get("name") for item in inspector.get_enums() if item.get("name")}
    for enum_type in ("importbatchtype", "import_batch_type", "importbatchtype_enum"):
        if enum_type not in enum_names:
            continue
        connection.execute(text(f"ALTER TYPE {enum_type} ADD VALUE IF NOT EXISTS 'SNAPSHOT'"))
        return


def _migrate_user_roles(connection, engine: Engine) -> None:
    inspector = inspect(connection)
    if "users" not in inspector.get_table_names():
        return

    if engine.dialect.name == "postgresql":
        enum_names = {item.get("name") for item in inspector.get_enums() if item.get("name")}
        for enum_type in ("userrole", "user_role", "userrole_enum"):
            if enum_type not in enum_names:
                continue
            connection.execute(text(f"ALTER TYPE {enum_type} ADD VALUE IF NOT EXISTS 'SUPER_ADMIN'"))
            connection.execute(text(f"ALTER TYPE {enum_type} ADD VALUE IF NOT EXISTS 'SUPPORT'"))
            connection.execute(text(f"ALTER TYPE {enum_type} ADD VALUE IF NOT EXISTS 'COMMITTEE_MEMBER'"))
            connection.execute(text(f"ALTER TYPE {enum_type} ADD VALUE IF NOT EXISTS 'REGIONAL_MANAGER_NORD'"))
            connection.execute(text(f"ALTER TYPE {enum_type} ADD VALUE IF NOT EXISTS 'REGIONAL_MANAGER_SUD'"))
            break
        # Do not update rows to SUPER_ADMIN in the same transaction as ALTER TYPE.
        # PostgreSQL requires a commit boundary before the new enum value can be used.
        return

    # Promote legacy full-access admins (old microcredapp/local accounts) to SUPER_ADMIN.
    connection.execute(
        text(
            """
            UPDATE users
            SET role = 'SUPER_ADMIN'
            WHERE LOWER(role) = 'admin'
              AND (
                    LOWER(email) LIKE '%@microcredapp.com'
                 OR LOWER(email) LIKE '%@microcred.local'
              )
            """
        )
    )


def _rebuild_users_sqlite(connection) -> None:
    inspector = inspect(connection)
    existing_cols = {column["name"] for column in inspector.get_columns("users")}

    connection.execute(text("PRAGMA foreign_keys=OFF"))
    connection.execute(text("ALTER TABLE users RENAME TO users_old"))
    connection.execute(
        text(
            """
            CREATE TABLE users (
                id INTEGER NOT NULL,
                email VARCHAR(255) NOT NULL,
                full_name VARCHAR(255) NOT NULL,
                hashed_password VARCHAR(255) NOT NULL,
                role VARCHAR(32) NOT NULL,
                agency_id INTEGER,
                agent_id INTEGER,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                session_nonce INTEGER NOT NULL DEFAULT 0,
                failed_login_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TIMESTAMP,
                password_changed_at TIMESTAMP,
                must_change_password BOOLEAN NOT NULL DEFAULT 1,
                temporary_password VARCHAR(255),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE (email),
                FOREIGN KEY(agency_id) REFERENCES agencies (id),
                FOREIGN KEY(agent_id) REFERENCES agents (id)
            )
            """
        )
    )

    def column_expr(name: str, fallback: str) -> str:
        return name if name in existing_cols else fallback

    connection.execute(
        text(
            f"""
            INSERT INTO users (
                id, email, full_name, hashed_password, role, agency_id, agent_id,
                is_active, session_nonce, failed_login_attempts, locked_until, password_changed_at,
                must_change_password, temporary_password, created_at
            )
            SELECT
                {column_expr("id", "NULL")},
                {column_expr("email", "''")},
                {column_expr("full_name", "''")},
                {column_expr("hashed_password", "''")},
                {column_expr("role", "'portfolio_manager'")},
                {column_expr("agency_id", "NULL")},
                {column_expr("agent_id", "NULL")},
                {column_expr("is_active", "1")},
                {column_expr("session_nonce", "0")},
                {column_expr("failed_login_attempts", "0")},
                {column_expr("locked_until", "NULL")},
                {column_expr("password_changed_at", "NULL")},
                {column_expr("must_change_password", "CASE WHEN UPPER(CAST(role AS VARCHAR)) = 'SUPER_ADMIN' THEN 0 ELSE 1 END")},
                {column_expr("temporary_password", "NULL")},
                {column_expr("created_at", "CURRENT_TIMESTAMP")}
            FROM users_old
            """
        )
    )
    connection.execute(text("DROP TABLE users_old"))
    connection.execute(text("CREATE INDEX IF NOT EXISTS ix_users_email ON users (email)"))
    connection.execute(text("PRAGMA foreign_keys=ON"))


def _migrate_users(connection, engine: Engine) -> None:
    inspector = inspect(connection)
    if "users" not in inspector.get_table_names():
        return

    if engine.dialect.name == "sqlite":
        table_sql = connection.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'")
        ).scalar() or ""
        needs_rebuild = (
            "initial_password" in table_sql
            or "failed_login_attempts" not in table_sql
            or "session_nonce" not in table_sql
        )
        if needs_rebuild:
            _rebuild_users_sqlite(connection)
            return

    _add_columns_if_missing(connection, "users", USER_COLUMNS)
    existing_columns = {column["name"] for column in inspect(connection).get_columns("users")}
    if "must_change_password" not in existing_columns:
        connection.execute(
            text("ALTER TABLE users ADD COLUMN must_change_password BOOLEAN DEFAULT TRUE NOT NULL")
        )
        connection.execute(
            text(
                """
                UPDATE users
                SET must_change_password = CASE
                    WHEN UPPER(CAST(role AS VARCHAR)) = 'SUPER_ADMIN' THEN FALSE
                    ELSE TRUE
                END
                """
            )
        )

    if engine.dialect.name == "postgresql":
        connection.execute(text("ALTER TABLE users DROP COLUMN IF EXISTS initial_password"))


def _ensure_restructured_indexes(connection) -> None:
    inspector = inspect(connection)
    existing_tables = set(inspector.get_table_names())
    if "restructured_contracts" not in existing_tables or "restructured_schedule_rows" not in existing_tables:
        return
    for statement in RESTRUCTURED_INDEX_STATEMENTS:
        connection.execute(text(statement))
    if "pending_restructured_contracts" in existing_tables:
        for statement in PENDING_RESTRUCTURED_CONTRACT_INDEX_STATEMENTS:
            connection.execute(text(statement))


def _migrate_acm_rate_versions(connection) -> None:
    inspector = inspect(connection)
    if "acm_rate_versions" not in inspector.get_table_names():
        return

    _add_columns_if_missing(connection, "acm_rate_versions", ACM_RATE_VERSION_COLUMNS)
    existing_columns = {column["name"] for column in inspector.get_columns("acm_rate_versions")}

    created_at_expr = "DATE(created_at)" if "created_at" in existing_columns else "CURRENT_DATE"
    if "effective_start_date" in {column["name"] for column in inspect(connection).get_columns("acm_rate_versions")}:
        connection.execute(
            text(
                f"""
                UPDATE acm_rate_versions
                SET effective_start_date = COALESCE(effective_start_date, {created_at_expr})
                WHERE effective_start_date IS NULL
                """
            )
        )

    connection.execute(
        text(
            """
            UPDATE acm_rate_versions
            SET is_open_ended = CASE
                WHEN effective_end_date IS NULL THEN TRUE
                ELSE COALESCE(is_open_ended, FALSE)
            END
            WHERE is_open_ended IS NULL
            """
        )
    )

    connection.execute(
        text(
            """
            UPDATE acm_rate_versions
            SET status = CASE
                WHEN effective_end_date IS NOT NULL AND effective_end_date < CURRENT_DATE THEN 'historique'
                WHEN effective_end_date IS NULL THEN COALESCE(status, 'actif')
                WHEN effective_start_date IS NOT NULL AND effective_start_date > CURRENT_DATE THEN 'actif'
                ELSE status
            END
            WHERE status IS NULL OR TRIM(status) = ''
            """
        )
    )


def add_missing_columns(engine: Engine) -> None:
    with engine.begin() as connection:
        _ensure_module_visibility_table(connection)
        _ensure_custom_access_profile_tables(connection)
        _ensure_gp_directory_tables(connection)
        _ensure_saving_snapshot_tables(connection)
        connection.execute(text(PAR_REDUCTION_TARGET_TABLE_SQL))
        _migrate_par_reduction_targets(connection)
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "uq_par_reduction_target_agent_period_idx "
                "ON par_reduction_targets (agent_id, month, year)"
            )
        )
        for table_name, columns in {
            "loans_raw": LOANS_RAW_COLUMNS,
            "daily_metrics": DAILY_METRIC_COLUMNS,
            "restructured_contracts": RESTRUCTURED_CONTRACT_COLUMNS,
            "restructured_import_logs": RESTRUCTURED_IMPORT_LOG_COLUMNS,
        }.items():
            _add_columns_if_missing(connection, table_name, columns)
        _ensure_schedule_history_table(connection)
        _migrate_restructured_contract_status(connection)
        _migrate_import_batches(connection, engine)
        _migrate_targets(connection, engine)
        _migrate_user_roles(connection, engine)
        _migrate_users(connection, engine)
        _add_columns_if_missing(connection, "agents", {
            "is_active": "BOOLEAN DEFAULT TRUE NOT NULL",
            "retired_at": "TIMESTAMP",
            "retired_from_import_batch_id": "INTEGER REFERENCES import_batches(id) ON DELETE SET NULL",
            "retired_by_user_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
        })
        if "agents" in inspect(connection).get_table_names():
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_agents_is_active ON agents (is_active)"))
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_agents_retired_at ON agents (retired_at)"))
        _migrate_acm_rate_versions(connection)
        _migrate_planning_items(connection)
        _migrate_planning_actions(connection)
        _ensure_mission_order_tables(connection)
        _add_columns_if_missing(connection, "planning_actions", PLANNING_ACTION_COLUMNS)
        _add_columns_if_missing(connection, "planning_weeks", {
            "final_stats": "JSON",
            "baseline_requested_date": "DATE",
            "baseline_is_exact": "BOOLEAN",
        })
        _add_columns_if_missing(connection, "planning_week_items", {
            "planning_item_id": "INTEGER REFERENCES planning_items(id) ON DELETE SET NULL",
            "selected_for_week_at": "TIMESTAMP",
            "selected_by_user_id": "INTEGER",
            "par_level_changed_since_baseline": "BOOLEAN",
            "absent_from_latest_mcr": "BOOLEAN",
            "scheduled_date": "DATE",
            "scheduled_by_user_id": "INTEGER",
            "scheduled_at": "TIMESTAMP",
            "legacy_calendar_migrated": "BOOLEAN",
        })
        _migrate_planning_import_batch_foreign_keys(connection)
        if "planning_week_items" in inspect(connection).get_table_names():
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_planning_week_items_week_schedule "
                "ON planning_week_items (week_id, scheduled_date)"
            ))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_planning_week_items_week_selection "
                "ON planning_week_items (week_id, selected_for_week_at)"
            ))
        _migrate_legacy_planning_calendar(connection)
        _ensure_restructured_indexes(connection)


def _migrate_legacy_planning_calendar(connection) -> None:
    """Preserve old calendar rows and copy each dossier's last active date."""
    tables = set(inspect(connection).get_table_names())
    if not {"planning_calendar_entries", "planning_week_items"}.issubset(tables):
        return
    columns = {column["name"] for column in inspect(connection).get_columns("planning_week_items")}
    if not {"scheduled_date", "legacy_calendar_migrated"}.issubset(columns):
        return
    connection.execute(text(
        "UPDATE planning_week_items SET scheduled_date = ("
        "SELECT CASE WHEN e.status IN ('CANCELLED', 'UNPLACED') THEN NULL ELSE e.scheduled_date END "
        "FROM planning_calendar_entries e WHERE e.week_item_id = planning_week_items.id "
        "AND e.id = (SELECT MAX(e2.id) FROM planning_calendar_entries e2 "
        "WHERE e2.week_item_id = planning_week_items.id)"
        ") WHERE scheduled_date IS NULL AND legacy_calendar_migrated IS NULL"
    ))
    connection.execute(text(
        "UPDATE planning_week_items SET legacy_calendar_migrated = TRUE "
        "WHERE legacy_calendar_migrated IS NULL"
    ))
