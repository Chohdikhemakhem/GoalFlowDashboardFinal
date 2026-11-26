from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.db.base import Base
from app.models.entities import Agency, Agent, ImportBatch, LoanRaw
from app.models.enums import ImportBatchType
from app.models.planning_entities import PlanningItem
from app.services.credit_assignment_reconciliation import build_credit_assignment_reconciliation


def _db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


def _loan(batch, contract, agent_name, agency_name):
    return LoanRaw(
        contract_no=contract,
        client_id=f"client-{contract}",
        client_name="Client",
        agency_name=agency_name,
        agent_name=agent_name,
        disbursement_date=batch.snapshot_date,
        snapshot_date=batch.snapshot_date,
        import_batch_id=batch.id,
    )


def _planning(snapshot_date, contract, agent_name, agency_name):
    return PlanningItem(
        snapshot_date=snapshot_date,
        contract_no=contract,
        client_id=f"client-{contract}",
        client_name="Client",
        agency_name=agency_name,
        agent_name=agent_name,
        priority="P1",
        recommended_action="REVIEW",
    )


def test_reconciliation_classifies_contract_changes_and_application_mismatch():
    engine = _db()
    try:
        with Session(engine) as db:
            ariana = Agency(name="ARIANA")
            tunis = Agency(name="TUNIS")
            db.add_all([ariana, tunis]); db.flush()
            alice = Agent(name="Alice Active", agency_id=ariana.id)
            bob_ariana = Agent(name="Bob Active", agency_id=ariana.id)
            bob_tunis = Agent(name="Bob Active", agency_id=tunis.id)
            db.add_all([alice, bob_ariana, bob_tunis]); db.flush()
            reference = ImportBatch(batch_type=ImportBatchType.SNAPSHOT, snapshot_date=date(2026, 9, 30), file_name="reference.xlsx")
            current = ImportBatch(batch_type=ImportBatchType.CURRENT_STATE, snapshot_date=date(2026, 10, 17), file_name="current.xlsx")
            db.add_all([reference, current]); db.flush()
            db.add_all([
                _loan(reference, "C1", "Alice Active", "ARIANA"), _loan(current, "C1", "Alice Active", "ARIANA"),
                _loan(reference, "C2", "Alice Active", "ARIANA"), _loan(current, "C2", "Bob Active", "ARIANA"),
                _loan(reference, "C3", "Alice Active", "ARIANA"), _loan(current, "C3", "Bob Active", "TUNIS"),
                _loan(reference, "C4", "Alice Active", "ARIANA"), _loan(current, "C4", "Alice Active", "ARIANA"),
                _loan(current, "C5", "Bob Active", "ARIANA"), _loan(reference, "C6", "Alice Active", "ARIANA"),
            ])
            db.add_all([
                _planning(current.snapshot_date, "C1", "Alice Active", "ARIANA"),
                _planning(current.snapshot_date, "C2", "Bob Active", "ARIANA"),
                _planning(current.snapshot_date, "C3", "Bob Active", "TUNIS"),
                _planning(current.snapshot_date, "C4", "Alice Active", "TUNIS"),
                _planning(current.snapshot_date, "C5", "Bob Active", "ARIANA"),
            ])
            db.commit()

            result = build_credit_assignment_reconciliation(db, current_batch_id=current.id, reference_batch_id=reference.id, limit=50)
            by_contract = {item["contract_no"]: item["category"] for item in result["items"]}
            assert by_contract == {
                "C1": "UNCHANGED",
                "C2": "GP_CHANGED",
                "C3": "GP_AND_AGENCY_CHANGED",
                "C4": "APPLICATION_ASSIGNMENT_MISMATCH",
                "C5": "NEW_CONTRACT",
                "C6": "MISSING_FROM_CURRENT_MCR",
            }
            assert result["current_valid"] is True
            assert result["reference_valid"] is True
            assert result["items"][0]["history_preserved"] is True
            assert result["items"][3]["correction_eligible"] is True

            filtered = build_credit_assignment_reconciliation(
                db,
                current_batch_id=current.id,
                reference_batch_id=reference.id,
                category="GP_CHANGED",
                limit=50,
            )
            assert filtered["total"] == 1
            assert filtered["counts"]["GP_CHANGED"] == 1
            assert filtered["counts"]["UNCHANGED"] == 1
    finally:
        engine.dispose()


def test_duplicate_contract_blocks_validity_and_is_not_arbitrarily_chosen(monkeypatch):
    from app.services import credit_assignment_reconciliation as reconciliation

    engine = _db()
    try:
        with Session(engine) as db:
            agency = Agency(name="ARIANA")
            db.add(agency); db.flush()
            agent = Agent(name="Alice Active", agency_id=agency.id)
            db.add(agent); db.flush()
            reference = ImportBatch(batch_type=ImportBatchType.SNAPSHOT, snapshot_date=date(2026, 9, 30), file_name="reference.xlsx")
            current = ImportBatch(batch_type=ImportBatchType.CURRENT_STATE, snapshot_date=date(2026, 10, 17), file_name="current.xlsx")
            db.add_all([reference, current]); db.flush()
            db.commit()

            def fake_rows(_db, batch_id):
                return ({}, {"DUP"}) if batch_id == current.id else ({}, set())

            monkeypatch.setattr(reconciliation, "_load_contract_rows", fake_rows)
            result = build_credit_assignment_reconciliation(db, current_batch_id=current.id, reference_batch_id=reference.id)
            assert result["current_valid"] is False
            assert result["items"][0]["category"] == "DUPLICATE_CONTRACT"
            assert result["items"][0]["correction_eligible"] is False
    finally:
        engine.dispose()


def test_ambiguous_agent_and_missing_application_are_not_correctable():
    engine = _db()
    try:
        with Session(engine) as db:
            agency = Agency(name="ARIANA")
            db.add(agency); db.flush()
            db.add_all([Agent(name="Alice.Active", agency_id=agency.id), Agent(name="Alice Active", agency_id=agency.id)])
            reference = ImportBatch(batch_type=ImportBatchType.SNAPSHOT, snapshot_date=date(2026, 9, 30), file_name="reference.xlsx")
            current = ImportBatch(batch_type=ImportBatchType.CURRENT_STATE, snapshot_date=date(2026, 10, 17), file_name="current.xlsx")
            db.add_all([reference, current]); db.flush()
            db.add_all([_loan(reference, "A1", "Alice Active", "ARIANA"), _loan(current, "A1", "Alice Active", "ARIANA"), _loan(reference, "A2", "Alice Active", "ARIANA"), _loan(current, "A2", "Alice Active", "ARIANA")])
            db.add(_planning(current.snapshot_date, "A1", "Alice Active", "ARIANA")); db.commit()
            result = build_credit_assignment_reconciliation(db, current_batch_id=current.id, reference_batch_id=reference.id)
            categories = {item["contract_no"]: item["category"] for item in result["items"]}
            assert categories["A1"] == "AMBIGUOUS_AGENT"
            assert categories["A2"] == "AMBIGUOUS_AGENT"
            assert all(item["correction_eligible"] is False for item in result["items"])
    finally:
        engine.dispose()


def test_missing_reference_snapshot_blocks_classification():
    engine = _db()
    try:
        with Session(engine) as db:
            agency = Agency(name="ARIANA")
            db.add(agency); db.flush()
            agent = Agent(name="Alice Active", agency_id=agency.id)
            db.add(agent); db.flush()
            current = ImportBatch(batch_type=ImportBatchType.CURRENT_STATE, snapshot_date=date(2026, 10, 17), file_name="current.xlsx")
            db.add(current); db.flush()
            db.add(_loan(current, "C1", "Alice Active", "ARIANA")); db.commit()
            result = build_credit_assignment_reconciliation(db, current_batch_id=current.id, reference_batch_id=current.id)
            assert result["current_valid"] is True
            assert result["reference_valid"] is False
            assert result["items"] == []
            assert result["total"] == 0
    finally:
        engine.dispose()
