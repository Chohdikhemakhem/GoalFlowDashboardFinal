from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table, create_engine, event, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import ImportBatch, User
from app.models.enums import ImportBatchType, UserRole
from app.models.planning_entities import (
    PlanningAction,
    PlanningCalendarEntry,
    PlanningGenerationRun,
    PlanningItem,
    PlanningWeek,
    PlanningWeekItem,
)
from app.services.batch_references import detach_batch_references


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        for table_name in ("future_batch_reference", "required_batch_reference"):
            table = Base.metadata.tables.get(table_name)
            if table is not None:
                table.drop(engine, checkfirst=True)
                Base.metadata.remove(table)
        engine.dispose()


def _batch(db: Session) -> ImportBatch:
    batch = ImportBatch(
        batch_type=ImportBatchType.SNAPSHOT,
        snapshot_date=date(2026, 10, 3),
        file_name="snapshot.xlsx",
    )
    db.add(batch)
    db.flush()
    return batch


def _reference_metadata() -> MetaData:
    metadata = MetaData()
    Table("import_batches", metadata, Column("id", Integer, primary_key=True))
    return metadata


def test_batch_replacement_detaches_planning_and_preserves_actions_and_placements(db):
    batch = _batch(db)
    user = User(
        email="batch-reference@example.test",
        full_name="Batch Reference",
        hashed_password="x",
        role=UserRole.SUPER_ADMIN,
    )
    db.add(user)
    db.flush()
    planning_item = PlanningItem(
        snapshot_date=batch.snapshot_date,
        contract_no="CONTRACT-1",
        agency_name="Agence test",
        agent_name="DAO test",
        signals=[],
        risk_score=Decimal("1"),
        final_score=Decimal("2"),
        score_breakdown={},
        priority="P1",
        risk_reasons=[],
        recommended_action="Appeler",
        source_data={},
        import_batch_id=batch.id,
    )
    run = PlanningGenerationRun(
        snapshot_date=batch.snapshot_date,
        import_batch_id=batch.id,
        trigger="TEST",
        status="SUCCESS",
        warnings=[],
    )
    week = PlanningWeek(
        week_start=date(2026, 10, 5),
        week_end=date(2026, 10, 9),
        baseline_snapshot_date=batch.snapshot_date,
        baseline_import_batch_id=batch.id,
    )
    db.add_all([planning_item, run, week])
    db.flush()
    week_item = PlanningWeekItem(
        week_id=week.id,
        contract_no=planning_item.contract_no,
        agency_name=planning_item.agency_name,
        agent_name=planning_item.agent_name,
        start_dpd=35,
        start_glp=Decimal("100"),
        start_par_level="PAR30",
        priority_planned="P1",
        final_score_planned=Decimal("2"),
        recommended_action="Appeler",
        scheduled_date=date(2026, 10, 5),
    )
    db.add(week_item)
    db.flush()
    action = PlanningAction(
        contract_no=planning_item.contract_no,
        snapshot_date=batch.snapshot_date,
        agent_name=planning_item.agent_name,
        agency_name=planning_item.agency_name,
        action_date=date(2026, 10, 5),
        action_type="CONTACTE",
        created_by_user_id=user.id,
        week_id=week.id,
        week_item_id=week_item.id,
    )
    placement = PlanningCalendarEntry(
        week_id=week.id,
        week_item_id=week_item.id,
        contract_no=planning_item.contract_no,
        agent_name=planning_item.agent_name,
        agency_name=planning_item.agency_name,
        scheduled_date=date(2026, 10, 5),
        created_by_user_id=user.id,
    )
    db.add_all([action, placement])

    future_reference = Table(
        "future_batch_reference",
        _reference_metadata(),
        Column("id", Integer, primary_key=True),
        Column("batch_id", Integer, ForeignKey("import_batches.id"), nullable=True),
    )
    future_reference.create(db.connection())
    db.execute(future_reference.insert().values(batch_id=batch.id))
    db.commit()
    batch_id = batch.id
    item_id = planning_item.id
    run_id = run.id
    week_id = week.id
    action_id = action.id
    placement_id = placement.id

    batch = db.get(ImportBatch, batch_id)
    detach_batch_references(db, batch.id)
    db.delete(batch)
    db.flush()
    db.expire_all()

    assert db.get(ImportBatch, batch_id) is None
    assert db.get(PlanningItem, item_id).import_batch_id is None
    assert db.get(PlanningGenerationRun, run_id).import_batch_id is None
    frozen_week = db.get(PlanningWeek, week_id)
    assert frozen_week.baseline_import_batch_id is None
    assert db.get(PlanningWeekItem, week_item.id).start_glp == Decimal("100")
    assert db.get(PlanningAction, action_id) is not None
    assert db.get(PlanningCalendarEntry, placement_id) is not None
    assert db.execute(select(future_reference.c.batch_id)).scalar_one() is None

    replacement = _batch(db)
    db.get(PlanningItem, item_id).import_batch_id = replacement.id
    db.get(PlanningGenerationRun, run_id).import_batch_id = replacement.id
    db.commit()
    assert db.get(PlanningItem, item_id).import_batch_id == replacement.id
    assert db.get(PlanningGenerationRun, run_id).import_batch_id == replacement.id
    assert db.get(PlanningWeek, week_id).baseline_import_batch_id is None
    future_reference.drop(db.connection())


def test_non_nullable_batch_reference_fails_before_detaching_any_rows(db):
    batch = _batch(db)
    item = PlanningItem(
        snapshot_date=batch.snapshot_date,
        contract_no="CONTRACT-2",
        agency_name="Agence test",
        agent_name="DAO test",
        signals=[],
        risk_score=Decimal("1"),
        final_score=Decimal("2"),
        score_breakdown={},
        priority="P1",
        risk_reasons=[],
        recommended_action="Appeler",
        source_data={},
        import_batch_id=batch.id,
    )
    db.add(item)
    db.flush()
    item_id = item.id
    non_nullable = Table(
        "required_batch_reference",
        _reference_metadata(),
        Column("id", Integer, primary_key=True),
        Column("batch_id", Integer, ForeignKey("import_batches.id"), nullable=False),
    )
    non_nullable.create(db.connection())
    db.execute(non_nullable.insert().values(batch_id=batch.id))
    db.commit()

    with pytest.raises(RuntimeError, match="required_batch_reference.batch_id"):
        detach_batch_references(db, batch.id)

    assert db.get(PlanningItem, item_id).import_batch_id == batch.id
    non_nullable.drop(db.connection())
