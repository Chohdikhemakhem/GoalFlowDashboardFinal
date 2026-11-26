from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401 - register all mapped tables
from app.api.deps import get_current_user
from app.api.v1.users import router as users_router
from app.db.base import Base
from app.db.session import get_db
from app.models.entities import (
    Agency,
    Agent,
    AgentLifecycleSyncAudit,
    DailyMetric,
    ImportBatch,
    LoanRaw,
    RefreshToken,
    User,
)
from app.models.enums import ImportBatchType, UserRole
from app.services.agent_lifecycle import AgentLifecycleError, build_agent_lifecycle_preview, retire_confirmed_agents
from app.services.agent_identity import canonical_agent_reference
from app.services.lookups import get_or_create_agent
from app.services.user_accounts import ensure_agent_accounts, provision_single_gp_account


def _loan(batch: ImportBatch, agent: Agent, number: int) -> LoanRaw:
    return LoanRaw(
        contract_no=f"C-{number}", client_id=f"CL-{number}", client_name="Client",
        agency_name=agent.agency.name, agent_name=agent.name, disbursement_date=date(2026, 10, 1),
        snapshot_date=batch.snapshot_date, import_batch_id=batch.id,
    )


def _setup(*, complete: bool = True):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        agency = Agency(name="ARIANA")
        db.add(agency); db.flush()
        present = [Agent(name=name, agency_id=agency.id) for name in ("Alice Active", "Bruno Active", "Carla Active")]
        departed = Agent(name="Dina Departed", agency_id=agency.id)
        db.add_all([*present, departed]); db.flush()
        batch = ImportBatch(batch_type=ImportBatchType.CURRENT_STATE, snapshot_date=date(2026, 10, 17), file_name="current.xlsx")
        db.add(batch); db.flush()
        for index, agent in enumerate(present if complete else present[:1], start=1):
            db.add(_loan(batch, agent, index))
        admin = User(email="admin@example.test", full_name="Admin", hashed_password="x", role=UserRole.SUPER_ADMIN)
        active_user = User(email="alice@example.test", full_name=present[0].name, hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=agency.id, agent_id=present[0].id)
        departed_user = User(email="dina@example.test", full_name=departed.name, hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=agency.id, agent_id=departed.id)
        non_gp = User(email="operations@example.test", full_name="Operations", hashed_password="x", role=UserRole.ADMIN)
        db.add_all([admin, active_user, departed_user, non_gp]); db.flush()
        db.add(RefreshToken(user_id=departed_user.id, token_hash="a" * 64, jti="b" * 32, expires_at=datetime.now() + timedelta(days=1)))
        db.add(DailyMetric(agency_id=agency.id, agent_id=departed.id, date=date(2026, 9, 30)))
        ids = {
            "batch": batch.id,
            "present": [agent.id for agent in present],
            "departed": departed.id,
            "admin": admin.id,
            "departed_user": departed_user.id,
            "non_gp": non_gp.id,
        }
        db.commit()
        return engine, ids


def test_preview_distinguishes_active_absent_accounts_and_historical_delete_blockers():
    engine, seeded = _setup()
    try:
        with Session(engine) as db:
            preview = build_agent_lifecycle_preview(db)
            assert preview["current_state_valid"] is True
            assert preview["mcr_agents_count"] == 3
            assert len(preview["active_mcr_with_account"]) == 1
            assert len(preview["active_mcr_without_account"]) == 2
            assert [item["agent_id"] for item in preview["absent_mcr_with_account"]] == [seeded["departed"]]
            assert preview["absent_mcr_with_account"][0]["physical_deletion_blocked"] is True
            assert preview["absent_mcr_with_account"][0]["historical_references"]["daily_metrics"] == 1
            assert preview["accounts_without_agent"] == []
    finally:
        engine.dispose()


def test_confirmed_retirement_revokes_access_preserves_historical_metrics_and_is_audited():
    engine, seeded = _setup()
    try:
        with Session(engine) as db:
            result = retire_confirmed_agents(
                db,
                agent_ids=[seeded["departed"]],
                expected_current_state_batch_id=seeded["batch"],
                actor=db.get(User, seeded["admin"]),
            )
            db.commit()
            assert result["retired_agent_ids"] == [seeded["departed"]]
            assert result["disabled_user_ids"] == [seeded["departed_user"]]
            assert result["historical_data_preserved"] is True

        with Session(engine) as db:
            departed = db.get(Agent, seeded["departed"])
            departed_user = db.get(User, seeded["departed_user"])
            token = db.scalar(select(RefreshToken).where(RefreshToken.user_id == departed_user.id))
            assert departed.is_active is False and departed.retired_from_import_batch_id == seeded["batch"]
            assert departed_user.is_active is False and departed_user.session_nonce == 1
            assert token.revoked_at is not None
            assert db.scalar(select(DailyMetric).where(DailyMetric.agent_id == departed.id)) is not None
            audit = db.scalar(select(AgentLifecycleSyncAudit))
            assert audit.agent_ids == [departed.id] and audit.disabled_user_ids == [departed_user.id]

            preview_after = build_agent_lifecycle_preview(db)
            assert all(item["agent_id"] != departed.id for item in preview_after["absent_mcr_with_account"])
    finally:
        engine.dispose()


def test_incomplete_current_state_and_non_candidates_cannot_retire_agents():
    engine, seeded = _setup(complete=False)
    try:
        with Session(engine) as db:
            preview = build_agent_lifecycle_preview(db)
            assert preview["current_state_valid"] is False
            with pytest.raises(AgentLifecycleError, match="couverture"):
                retire_confirmed_agents(
                    db,
                    agent_ids=[seeded["departed"]],
                    expected_current_state_batch_id=seeded["batch"],
                    actor=db.get(User, seeded["admin"]),
                )
            assert db.get(Agent, seeded["departed"]).is_active is True
    finally:
        engine.dispose()


def test_lifecycle_endpoints_are_super_admin_only_and_need_confirmation_phrase():
    engine, seeded = _setup()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    current = {"actor_id": seeded["non_gp"]}
    app = FastAPI()
    app.include_router(users_router)

    def test_db():
        with factory() as db:
            yield db

    def current_user():
        with factory() as db:
            return db.get(User, current["actor_id"])

    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_current_user] = current_user
    client = TestClient(app)
    try:
        assert client.get("/users/agent-lifecycle-sync/preview").status_code == 403
        current["actor_id"] = seeded["admin"]
        preview = client.get("/users/agent-lifecycle-sync/preview")
        assert preview.status_code == 200, preview.text
        rejected = client.post("/users/agent-lifecycle-sync/retire", json={
            "agent_ids": [seeded["departed"]],
            "current_state_batch_id": seeded["batch"],
            "confirmation": "non",
        })
        assert rejected.status_code == 422
        with factory() as db:
            assert db.get(Agent, seeded["departed"]).is_active is True
    finally:
        engine.dispose()


def test_import_reconciliation_does_not_create_accounts_for_new_mcr_agents():
    engine, _seeded = _setup()
    try:
        with Session(engine) as db:
            before = db.query(User).count()
            provisioned = ensure_agent_accounts(db, create_missing=False)
            db.commit()
            assert provisioned == []
            assert db.query(User).count() == before
    finally:
        engine.dispose()


def test_only_a_current_state_match_reactivates_a_retired_identity():
    engine, seeded = _setup()
    try:
        with Session(engine) as db:
            departed = db.get(Agent, seeded["departed"])
            agency = db.get(Agency, departed.agency_id)
            departed.is_active = False
            db.flush()
            # Snapshot/historical recalculation keeps historical identities retired.
            get_or_create_agent(db, departed.name, agency, reactivate_existing=False, new_agent_active=False)
            assert departed.is_active is False
            # The validated CURRENT_STATE path is the only one allowed to reactivate it.
            get_or_create_agent(db, departed.name, agency, reactivate_existing=True, new_agent_active=True)
            assert departed.is_active is True

            manually_disabled = db.get(Agent, seeded["present"][0])
            manual_agency = db.get(Agency, manually_disabled.agency_id)
            manually_disabled.is_active = False
            manually_disabled.retired_by_user_id = seeded["admin"]
            manually_disabled.retired_from_import_batch_id = None
            get_or_create_agent(
                db,
                manually_disabled.name,
                manual_agency,
                reactivate_existing=True,
                new_agent_active=True,
            )
            assert manually_disabled.is_active is False
    finally:
        engine.dispose()


def test_repeated_reconciliation_is_idempotent_and_does_not_duplicate_agents():
    engine, seeded = _setup()
    try:
        with Session(engine) as db:
            agent = db.get(Agent, seeded["present"][0])
            agency = db.get(Agency, agent.agency_id)
            before = db.query(Agent).count()
            first = get_or_create_agent(
                db, agent.name, agency, reactivate_existing=True, new_agent_active=True
            )
            second = get_or_create_agent(
                db, agent.name, agency, reactivate_existing=True, new_agent_active=True
            )
            db.flush()
            assert first.id == second.id == agent.id
            assert db.query(Agent).count() == before
    finally:
        engine.dispose()


def test_repeated_provisioning_reuses_the_existing_account():
    engine, seeded = _setup()
    try:
        with Session(engine) as db:
            agent = db.get(Agent, seeded["present"][1])
            first = provision_single_gp_account(db, agent.name, issue_credentials=False)
            second = provision_single_gp_account(db, f"  {agent.name.lower()}  ", issue_credentials=False)
            db.flush()
            assert first["created"] is True
            assert second["created"] is False
            assert first["user_id"] == second["user_id"]
            assert db.query(User).filter(User.agent_id == agent.id, User.role == UserRole.PORTFOLIO_MANAGER).count() == 1
    finally:
        engine.dispose()


def test_absent_duplicate_identity_is_visible_as_ambiguous_not_hidden():
    engine, seeded = _setup()
    try:
        with Session(engine) as db:
            original = db.get(Agent, seeded["departed"])
            second_agency = Agency(name="OTHER AGENCY")
            db.add(second_agency)
            db.flush()
            duplicate = Agent(name=original.name, agency_id=second_agency.id)
            db.add(duplicate)
            db.flush()
            preview = build_agent_lifecycle_preview(db)
            ambiguous = [
                item for item in preview["ambiguous"]
                if item.get("agent_name") == original.name
            ]
            assert {item["classification"] for item in ambiguous} == {"ABSENT_MCR_AMBIGUOUS"}
            assert {item["agent_id"] for item in ambiguous} == {original.id, duplicate.id}
            assert all(item["agent_id"] not in {original.id, duplicate.id} for item in preview["absent_mcr_with_account"])
    finally:
        engine.dispose()


def test_confirmed_cross_agency_identity_uses_business_reference_once():
    engine, seeded = _setup()
    try:
        with Session(engine) as db:
            ariana = Agency(name="AGENCE ARIANA")
            nabeul = Agency(name="AGENCE NABEUL")
            db.add_all([ariana, nabeul]); db.flush()
            primary = Agent(name="ABIR.BEN.HOUIDI", agency_id=ariana.id)
            secondary = Agent(name="ABIR.BEN.HOUIDI", agency_id=nabeul.id)
            db.add_all([primary, secondary]); db.flush()
            db.add_all([
                User(email="abir.primary@example.test", full_name=primary.name, hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=primary.agency_id, agent_id=primary.id),
                User(email="abir.secondary@example.test", full_name=secondary.name, hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=secondary.agency_id, agent_id=secondary.id),
            ])
            db.add(LoanRaw(
                contract_no="ABIR-1", client_id="ABIR-CL-1", client_name="Client",
                agency_name=nabeul.name, agent_name="ABIR BEN HOUIDI",
                disbursement_date=date(2026, 10, 1), snapshot_date=db.get(ImportBatch, seeded["batch"]).snapshot_date,
                import_batch_id=seeded["batch"],
            ))
            db.flush()

            preview = build_agent_lifecycle_preview(db)

            matched = [item for item in preview["active_mcr_with_account"] if item["agent_name"] == primary.name]
            assert len(matched) == 1
            assert matched[0]["agent_id"] == primary.id
            assert not [item for item in preview["ambiguous"] if item.get("agent_name") == primary.name]
            assert preview["active_agents_count"] == 5
            assert preview["active_agent_records_count"] == 6
    finally:
        engine.dispose()


def test_confirmed_cross_agency_accounts_are_not_merged_or_duplicated_implicitly():
    engine, _seeded = _setup()
    try:
        with Session(engine) as db:
            ariana = Agency(name="AGENCE ARIANA")
            nabeul = Agency(name="AGENCE NABEUL")
            db.add_all([ariana, nabeul]); db.flush()
            primary = Agent(name="ABIR.BEN.HOUIDI", agency_id=ariana.id)
            secondary = Agent(name="ABIR.BEN.HOUIDI", agency_id=nabeul.id)
            db.add_all([primary, secondary]); db.flush()
            db.add_all([
                User(email="abir.one@example.test", full_name=primary.name, hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=primary.agency_id, agent_id=primary.id),
                User(email="abir.two@example.test", full_name=secondary.name, hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=secondary.agency_id, agent_id=secondary.id),
            ])
            db.flush()
            before = db.query(User).filter(User.role == UserRole.PORTFOLIO_MANAGER).count()

            ensure_agent_accounts(db, create_missing=True)
            assert db.query(User).filter(User.role == UserRole.PORTFOLIO_MANAGER).count() >= before
            assert db.query(User).filter(User.agent_id.in_([primary.id, secondary.id])).count() == 2
            assert provision_single_gp_account(db, "abir ben houidi", issue_credentials=False) is None
    finally:
        engine.dispose()


def test_bouthaina_business_reference_is_inactive_without_touching_database():
    reference = canonical_agent_reference(" Bouthaina  Amroussi ")
    assert reference == {"agency_name": "AGENCE TCV", "is_active": False}
