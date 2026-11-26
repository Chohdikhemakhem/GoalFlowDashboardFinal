from sqlalchemy import MetaData, Table, inspect, update
from sqlalchemy.orm import Session


EXCLUDED_BATCH_REFERENCE_TABLES = {"loans_raw", "taeg_daily_snapshots"}


def detach_batch_references(db: Session, batch_id: int) -> dict[str, int]:
    """Set nullable foreign keys to an import batch to NULL without deleting rows."""
    connection = db.connection()
    inspector = inspect(connection)
    metadata = MetaData()
    references: list[tuple[str | None, str, str]] = []

    for schema in inspector.get_schema_names():
        if schema == "information_schema" or schema.startswith("pg_"):
            continue
        for table_name in inspector.get_table_names(schema=schema):
            if table_name in EXCLUDED_BATCH_REFERENCE_TABLES:
                continue
            for foreign_key in inspector.get_foreign_keys(table_name, schema=schema):
                if foreign_key.get("referred_table") != "import_batches":
                    continue
                referred_columns = foreign_key.get("referred_columns") or []
                constrained_columns = foreign_key.get("constrained_columns") or []
                if "id" not in referred_columns:
                    continue
                for column, referred_column in zip(constrained_columns, referred_columns):
                    if referred_column == "id":
                        references.append((schema, table_name, column))

    columns_by_reference: dict[tuple[str | None, str, str], bool] = {}
    for schema, table_name, column_name in references:
        if (schema, table_name, column_name) in columns_by_reference:
            continue
        columns = inspector.get_columns(table_name, schema=schema)
        column = next(
            (column for column in columns if column["name"] == column_name),
            None,
        )
        if column is None:
            raise RuntimeError(
                f"Could not inspect import batch reference "
                f"{table_name}.{column_name}"
            )
        columns_by_reference[(schema, table_name, column_name)] = bool(
            column.get("nullable", True)
        )

    non_nullable = [
        f"{reference[1]}.{reference[2]}"
        for reference, nullable in columns_by_reference.items()
        if not nullable
    ]
    if non_nullable:
        raise RuntimeError(
            "Cannot detach import batch references from NOT NULL column(s): "
            + ", ".join(sorted(non_nullable))
        )

    detached: dict[str, int] = {}
    for schema, table_name, column_name in columns_by_reference:
        table = Table(
            table_name,
            metadata,
            schema=schema,
            autoload_with=connection,
        )
        result = db.execute(
            update(table)
            .where(table.c[column_name] == batch_id)
            .values({column_name: None})
        )
        detached[f"{table_name}.{column_name}"] = result.rowcount or 0
    return detached
