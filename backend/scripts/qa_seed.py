"""Create a deterministic, synthetic-only dataset for the isolated QA stack.

This script accepts only a PostgreSQL URL for ``microcred_qa`` on the QA
service or local loopback, with explicit QA mode and confirmation. It is
deliberately not imported by the normal application or docker-compose stack.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models.entities import (
    Agency,
    Agent,
    ImportBatch,
    LoanRaw,
    SavingAccountSnapshot,
    SavingImportBatch,
    Target,
    User,
)
from app.models.enums import ImportBatchType, TargetType, UserRole

QA_PASSWORD = "QaOnly-Password-2026!"
QA_MARKER_EMAIL = "qa.super_admin@invalid.example"
SNAPSHOT_DATE = date(2026, 11, 14)
ROLE_EMAILS = {
    UserRole.PORTFOLIO_MANAGER: "gp.qa@microcred.com.tn",
}


def _assert_isolated_qa_database() -> None:
    settings = get_settings()
    try:
        parsed = urlparse(settings.database_url)
        dialect = parsed.scheme.split("+", 1)[0]
        database_name = parsed.path.lstrip("/")
        host = parsed.hostname
        port = parsed.port or 5432
    except (TypeError, ValueError) as exc:
        raise RuntimeError("qa_seed.py requires a valid isolated QA PostgreSQL URL") from exc

    is_loopback_host = False
    if host:
        try:
            is_loopback_host = ipaddress.ip_address(host).is_loopback
        except ValueError:
            is_loopback_host = host.lower() == "localhost"

    if (
        os.getenv("QA_MODE") != "1"
        or settings.environment.lower() != "qa"
        or dialect != "postgresql"
        or database_name != "microcred_qa"
        or not host
        or not (host.lower() == "qa-db" or is_loopback_host)
        or port not in {5432, 5432}
    ):
        raise RuntimeError(
            "qa_seed.py refuses to run unless QA_MODE=1, ENVIRONMENT=qa, and "
            "DATABASE_URL targets PostgreSQL database microcred_qa on qa-db or local loopback"
        )


def _add_loans(db, batch: ImportBatch, agencies: list[Agency], agents: list[Agent]) -> None:
    for number, (agency, agent, overdue) in enumerate(
        [
            (agencies[0], agents[0], 0),
            (agencies[0], agents[0], 12),
            (agencies[1], agents[1], 36),
            (agencies[1], agents[1], 0),
            (agencies[2], agents[2], 128),
            (agencies[2], agents[2], 5),
        ],
        start=1,
    ):
        db.add(
            LoanRaw(
                contract_no=f"QA-LOAN-{number:04d}",
                client_id=f"QA-CLIENT-{number:04d}",
                client_name=f"Client synthétique {number}",
                agency_name=agency.name,
                agent_name=agent.name,
                principal_outstanding=Decimal("1000.00") * number,
                disbursement_amount=Decimal("1500.00") * number,
                total_due=Decimal("100.00") * number,
                days_overdue=overdue,
                disbursement_date=date(2026, 1, min(number, 28)),
                maturity_date=date(2027, 1, min(number, 28)),
                snapshot_date=SNAPSHOT_DATE,
                import_batch=batch,
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed only the explicitly approved isolated QA database.")
    parser.add_argument(
        "--confirm-qa-seed",
        action="store_true",
        help="Confirm that the isolated QA database was reviewed and may receive synthetic data.",
    )
    args = parser.parse_args()
    if not args.confirm_qa_seed:
        parser.error("qa_seed.py is disabled by default; use --confirm-qa-seed after reviewing the QA target")
    _assert_isolated_qa_database()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.email == QA_MARKER_EMAIL)):
            print("QA seed already present; no data changed.")
            return

        agencies = [
            Agency(name="QA AGENCE TUNIS NORD"),
            Agency(name="QA AGENCE SFAX SUD"),
            Agency(name="QA AGENCE CENTRE"),
        ]
        db.add_all(agencies)
        db.flush()
        agents = [
            Agent(name="GP QA Nord", agency_id=agencies[0].id),
            Agent(name="GP QA Sud", agency_id=agencies[1].id),
            Agent(name="GP QA Centre", agency_id=agencies[2].id),
        ]
        db.add_all(agents)
        db.flush()

        role_agent = {
            UserRole.PORTFOLIO_MANAGER: agents[0],
            UserRole.AGENCY_MANAGER: agents[1],
        }
        role_agency = {
            UserRole.PORTFOLIO_MANAGER: agencies[0],
            UserRole.AGENCY_MANAGER: agencies[1],
            UserRole.REGIONAL_MANAGER_NORD: agencies[0],
            UserRole.REGIONAL_MANAGER_SUD: agencies[1],
        }
        for role in UserRole:
            db.add(
                User(
                    email=QA_MARKER_EMAIL if role == UserRole.SUPER_ADMIN else ROLE_EMAILS.get(role, f"qa.{role.value}@invalid.example"),
                    full_name=f"QA {role.value.replace('_', ' ').title()}",
                    hashed_password=hash_password(QA_PASSWORD),
                    role=role,
                    agency_id=role_agency.get(role).id if role in role_agency else None,
                    agent_id=role_agent.get(role).id if role in role_agent else None,
                    is_active=True,
                    must_change_password=False,
                    password_changed_at=datetime.now(timezone.utc).replace(tzinfo=None),
                )
            )
        db.flush()
        super_admin = db.scalar(select(User).where(User.email == QA_MARKER_EMAIL))

        batch = ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            period="2026-11",
            snapshot_date=SNAPSHOT_DATE,
            file_name="qa_synthetic_current_state.xlsx",
        )
        db.add(batch)
        db.flush()
        _add_loans(db, batch, agencies, agents)

        saving_batch = SavingImportBatch(
            snapshot_date=SNAPSHOT_DATE,
            file_name="qa_synthetic_mcr_saving.csv",
            content_hash="qa-synthetic-only-20261114",
            status="VALID",
            total_rows=4,
            imported_rows=4,
            recognized_client_count=3,
            recognized_account_count=4,
            unmatched_client_count=0,
            ambiguous_assignment_count=0,
            consolidated_rows=0,
            errors_json=[],
            imported_by_user_id=super_admin.id if super_admin else None,
        )
        db.add(saving_batch)
        db.flush()
        balances = [Decimal("-1250.00"), Decimal("0.00"), Decimal("350.00"), Decimal("-400.00")]
        for index, balance in enumerate(balances, start=1):
            agency = agencies[(index - 1) % len(agencies)]
            agent = agents[(index - 1) % len(agents)]
            db.add(
                SavingAccountSnapshot(
                    import_batch_id=saving_batch.id,
                    source_row_number=index + 1,
                    account_number=f"QA-SAV-{index:04d}",
                    client_number=f"QA-SAV-CLIENT-{(index + 1) // 2:03d}",
                    client_name=f"Client épargne synthétique {(index + 1) // 2}",
                    source_outstanding_principal=-balance,
                    outstanding_principal=balance,
                    agency_id=agency.id,
                    agent_id=agent.id,
                    match_status="MATCHED",
                )
            )

        db.add(
            Target(
                target_type=TargetType.AGENT,
                agency_id=agencies[0].id,
                agent_id=agents[0].id,
                month=11,
                year=2026,
                target_disbursement_count=12,
                target_nb_clients=10,
                target_disbursement=Decimal("20000.00"),
                target_outstanding=Decimal("50000.00"),
                target_par=Decimal("2.50"),
                created_by=super_admin.id if super_admin else None,
            )
        )
        db.commit()
    print("Isolated QA synthetic dataset created: 8 roles, 3 agencies, 3 agents, 6 loans, 4 saving accounts.")


if __name__ == "__main__":
    main()
