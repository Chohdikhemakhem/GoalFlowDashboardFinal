from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import Agency, Agent, ImportBatch, LoanRaw, User
from app.models.enums import ImportBatchType, UserRole
from app.services.gp_account_audit import build_gp_mcr_account_audit


def _loan(batch: ImportBatch, agent_name: str, number: int, agency_name: str) -> LoanRaw:
    return LoanRaw(
        import_batch_id=batch.id,
        contract_no=f"C-{number}",
        client_id=f"CL-{number}",
        agent_name=agent_name,
        agency_name=agency_name,
        disbursement_date=date(2026, 1, 1),
        snapshot_date=batch.snapshot_date,
    )


def _user(agent: Agent, *, full_name: str | None = None, active: bool = True, needs_password: bool = False, excluded: bool = False) -> User:
    return User(
        email=f"user-{agent.id}@example.test",
        full_name=full_name or agent.name,
        hashed_password="x",
        role=UserRole.PORTFOLIO_MANAGER,
        agency_id=agent.agency_id,
        agent_id=agent.id,
        is_active=active,
        must_change_password=needs_password,
        excluded_from_gp_mcr_audit_at=datetime.now(timezone.utc) if excluded else None,
    )


def test_gp_audit_separates_absent_accounts_from_existing_account_issues():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        agency = Agency(name="AGENCE TEST")
        db.add(agency)
        db.flush()
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 17),
            file_name="current.xlsx",
        )
        db.add(batch)
        db.flush()

        ready_agent = Agent(name="Ada Test", agency_id=agency.id)
        excluded_agent = Agent(name="Compte Exclu", agency_id=agency.id)
        inactive_agent = Agent(name="Compte Inactif", agency_id=agency.id)
        different_agent = Agent(name="Autre Agent", agency_id=agency.id)
        absent_agent = Agent(name="GP Absent MCR", agency_id=agency.id)
        db.add_all([ready_agent, excluded_agent, inactive_agent, different_agent, absent_agent])
        db.flush()
        db.add_all([
            _user(ready_agent),
            _user(excluded_agent, needs_password=True, excluded=True),
            _user(inactive_agent, active=False),
            _user(different_agent, full_name="Association Incorrecte"),
            _user(absent_agent),
        ])
        db.add_all([
            _loan(batch, "GP Sans Compte", 1, agency.name),
            _loan(batch, "ada, test", 2, agency.name),
            _loan(batch, "Compte Exclu", 3, agency.name),
            _loan(batch, "Compte Inactif", 4, agency.name),
            _loan(batch, "Association Incorrecte", 5, agency.name),
        ])
        db.commit()

        audit = build_gp_mcr_account_audit(db)

        assert [row["agent_name"] for row in audit["new_gp_without_accounts"]] == ["GP Sans Compte"]
        assert {row["agent_name"] for row in audit["existing_accounts_requiring_attention"]} == {
            "Compte Exclu",
            "Compte Inactif",
        }
        assert all(row["has_account"] for row in audit["existing_accounts_requiring_attention"])
        assert {row["action"] for row in audit["existing_accounts_requiring_attention"]} == {
            "PROVISION_PASSWORD",
            "REVIEW_ACCOUNT_STATUS",
        }
        assert [row["agent_name"] for row in audit["account_association_anomalies"]] == ["Association Incorrecte"]
        assert audit["account_association_anomalies"][0]["action"] == "REVIEW_ASSOCIATION"
        assert {row["agent_name"] for row in audit["existing_accounts_not_in_mcr"]} == {"GP Absent MCR"}
        assert {row["agent_name"] for row in audit["new_gp_without_accounts"]}.isdisjoint(
            {row["agent_name"] for row in audit["existing_accounts_requiring_attention"]}
        )
        assert all(row["has_account"] for row in audit["existing_accounts_requiring_attention"])


def test_gp_audit_uses_latest_current_state_not_a_later_historical_upload():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        agency = Agency(name="AGENCE TEST")
        agent = Agent(name="Dao Test", agency=agency)
        current = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 17),
            file_name="current.xlsx",
        )
        historical = ImportBatch(
            batch_type=ImportBatchType.HISTORICAL_MONTH,
            period="2026-08",
            snapshot_date=date(2026, 8, 31),
            file_name="later-upload.xlsx",
        )
        db.add_all([agency, agent, current, historical])
        db.flush()
        db.add(_user(agent))
        db.add(_loan(current, "Other GP", 1, agency.name))
        historical.imported_at = datetime.now(timezone.utc) + timedelta(days=1)
        db.commit()

        audit = build_gp_mcr_account_audit(db)

        assert audit["import_batch"]["id"] == current.id
        assert audit["existing_accounts_not_in_mcr"] == [{
            "user_id": 1,
            "agent_name": "Dao Test",
            "email": "user-1@example.test",
            "agency_name": "AGENCE TEST",
            "agent_id": 1,
            "is_active": True,
            "must_change_password": False,
            "temporary_password_available": False,
            "account_status": "Compte actif",
        }]


def test_gp_audit_returns_empty_collections_when_no_import_exists():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        audit = build_gp_mcr_account_audit(db)

    assert audit == {
        "import_batch": None,
        "current_state_valid": False,
        "coverage_ratio": 0,
        "safety_message": "Aucun import CURRENT_STATE valide n'est disponible.",
        "new_gp_without_accounts": [],
        "existing_accounts_requiring_attention": [],
        "account_association_anomalies": [],
        "existing_accounts_not_in_mcr": [],
    }


def test_gp_audit_blocks_classification_for_empty_current_state():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        agency = Agency(name="AGENCE TEST")
        agent = Agent(name="Agent Historique", agency=agency)
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 17),
            file_name="empty-current.xlsx",
        )
        db.add_all([agency, agent, batch])
        db.flush()
        db.add(_user(agent))
        db.commit()

        audit = build_gp_mcr_account_audit(db)

        assert audit["current_state_valid"] is False
        assert audit["coverage_ratio"] == 0
        assert "invalide" in audit["safety_message"]
        assert audit["new_gp_without_accounts"] == []
        assert audit["existing_accounts_requiring_attention"] == []
        assert audit["existing_accounts_not_in_mcr"] == []


def test_confirmed_cross_agency_identity_does_not_create_or_hide_duplicate_accounts():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        ariana = Agency(name="AGENCE ARIANA")
        nabeul = Agency(name="AGENCE NABEUL")
        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=date(2026, 10, 19),
            file_name="current.xlsx",
        )
        db.add_all([ariana, nabeul, batch]); db.flush()
        primary = Agent(name="ABIR.BEN.HOUIDI", agency_id=ariana.id)
        secondary = Agent(name="ABIR.BEN.HOUIDI", agency_id=nabeul.id)
        other = Agent(name="Other GP", agency_id=ariana.id)
        db.add_all([primary, secondary, other]); db.flush()
        first_user = _user(primary)
        second_user = _user(secondary)
        db.add_all([first_user, second_user, _user(other)])
        db.add(_loan(batch, "ABIR BEN HOUIDI", 1, nabeul.name))
        db.add(_loan(batch, "Other GP", 2, ariana.name))
        db.commit()

        audit = build_gp_mcr_account_audit(db)

        assert audit["new_gp_without_accounts"] == []
        assert audit["existing_accounts_requiring_attention"] == []
        anomaly = next(row for row in audit["account_association_anomalies"] if row["agent_name"] == "ABIR BEN HOUIDI")
        assert anomaly["action"] == "REVIEW_CANONICAL_ACCOUNT"
        assert set(anomaly["user_ids"]) == {first_user.id, second_user.id}
        assert audit["existing_accounts_not_in_mcr"] == []
