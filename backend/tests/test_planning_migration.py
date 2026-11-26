from pathlib import Path
import sys

from sqlalchemy import create_engine, inspect, text

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.migrations import add_missing_columns


def test_existing_planning_actions_gets_nullable_planning_item_fk():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE planning_items (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE planning_actions (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE planning_weeks (id INTEGER PRIMARY KEY, week_start DATE, week_end DATE, status VARCHAR(16))"))
        connection.execute(text("INSERT INTO planning_items (id) VALUES (7)"))
        connection.execute(text("INSERT INTO planning_actions (id) VALUES (11)"))
        connection.execute(text("INSERT INTO planning_weeks (id, week_start, week_end, status) VALUES (3, '2026-10-05', '2026-10-09', 'CLOSED')"))

    add_missing_columns(engine)
    add_missing_columns(engine)

    inspector = inspect(engine)
    columns = {column["name"]: column for column in inspector.get_columns("planning_actions")}
    assert columns["planning_item_id"]["nullable"] is True
    assert columns["week_id"]["nullable"] is True
    assert columns["week_item_id"]["nullable"] is True
    assert columns["client_name"]["nullable"] is True
    assert columns["created_by_user_name"]["nullable"] is True
    week_columns={column["name"]:column for column in inspector.get_columns("planning_weeks")}
    assert week_columns["final_stats"]["nullable"] is True
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM planning_items")).scalar_one() == 7
        assert connection.execute(text("SELECT id FROM planning_actions")).scalar_one() == 11
        assert connection.execute(text("SELECT id FROM planning_weeks")).scalar_one() == 3
    foreign_keys = inspector.get_foreign_keys("planning_actions")
    assert any(
        foreign_key["constrained_columns"] == ["planning_item_id"]
        and foreign_key["referred_table"] == "planning_items"
        and foreign_key["referred_columns"] == ["id"]
        for foreign_key in foreign_keys
    )
    indexes = {index["name"] for index in inspector.get_indexes("planning_actions")}
    assert "ix_planning_actions_planning_item_id" in indexes


def test_legacy_calendar_keeps_rows_and_copies_latest_active_placement():
    engine=create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE planning_weeks (id INTEGER PRIMARY KEY, week_start DATE, week_end DATE, status VARCHAR(16))"))
        connection.execute(text("CREATE TABLE planning_week_items (id INTEGER PRIMARY KEY, week_id INTEGER, contract_no VARCHAR(100))"))
        connection.execute(text("CREATE TABLE planning_calendar_entries (id INTEGER PRIMARY KEY, week_item_id INTEGER, scheduled_date DATE, status VARCHAR(16))"))
        connection.execute(text("INSERT INTO planning_week_items (id,week_id,contract_no) VALUES (1,1,'CONTRACT-1'),(2,1,'CONTRACT-2')"))
        connection.execute(text("INSERT INTO planning_calendar_entries VALUES (10,1,'2026-10-05','PLANNED')"))
        connection.execute(text("INSERT INTO planning_calendar_entries VALUES (11,1,'2026-10-06','PLANNED')"))
        connection.execute(text("INSERT INTO planning_calendar_entries VALUES (12,1,'2026-10-07','CANCELLED')"))
        connection.execute(text("INSERT INTO planning_calendar_entries VALUES (13,2,'2026-10-05','PLANNED')"))
        connection.execute(text("INSERT INTO planning_calendar_entries VALUES (14,2,'2026-10-06','PLANNED')"))
    add_missing_columns(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT scheduled_date FROM planning_week_items WHERE id=1")).scalar_one() is None
        assert connection.execute(text("SELECT scheduled_date FROM planning_week_items WHERE id=2")).scalar_one()=="2026-10-06"
        assert connection.execute(text("SELECT COUNT(*) FROM planning_calendar_entries")).scalar_one()==5
    with engine.begin() as connection:
        connection.execute(text("UPDATE planning_week_items SET scheduled_date=NULL WHERE id=2"))
    add_missing_columns(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT scheduled_date FROM planning_week_items WHERE id=2")).scalar_one() is None


def test_schedule_history_migration_is_independent_and_idempotent():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE restructured_import_logs (id INTEGER PRIMARY KEY)"))
        connection.execute(text(
            "CREATE TABLE restructured_schedule_rows ("
            "id INTEGER PRIMARY KEY, account_number VARCHAR(100), installment_no INTEGER)"
        ))
        connection.execute(text(
            "INSERT INTO restructured_schedule_rows (id, account_number, installment_no) "
            "VALUES (1, 'KEEP-HISTORY', 2)"
        ))

    add_missing_columns(engine)
    add_missing_columns(engine)

    inspector = inspect(engine)
    assert "restructured_schedule_row_history" in inspector.get_table_names()
    with engine.connect() as connection:
        assert connection.execute(text(
            "SELECT account_number FROM restructured_schedule_rows WHERE id = 1"
        )).scalar_one() == "KEEP-HISTORY"
