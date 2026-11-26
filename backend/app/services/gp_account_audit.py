from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import func, select, update, delete
from sqlalchemy.orm import Session

from app.models.entities import Agent, ImportBatch, LoanRaw, User, RefreshToken, PasswordSetupToken, BonusResult, Complaint
from app.models.enums import ImportBatchType, UserRole
from app.services.agent_identity import canonical_agent_reference, normalized_agent_name_key


MIN_CURRENT_STATE_COVERAGE = 0.65


def _latest_import_batch(db: Session) -> ImportBatch | None:
    return db.scalar(
        select(ImportBatch)
        .where(ImportBatch.batch_type == ImportBatchType.CURRENT_STATE)
        .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
        .limit(1)
    )


def _portfolio_identity_key(user: User) -> str:
    if user.agent and user.agent.name:
        return normalized_agent_name_key(user.agent.name)
    return normalized_agent_name_key(user.full_name)


def _portfolio_agency_key(user: User) -> str:
    if user.agent and user.agent.agency:
        return normalized_agent_name_key(user.agent.agency.name)
    if user.agency:
        return normalized_agent_name_key(user.agency.name)
    return ""


def _portfolio_identity(user: User) -> tuple[str, str]:
    return _portfolio_identity_key(user), _portfolio_agency_key(user)


def _portfolio_status(user: User | None) -> str:
    if user is None:
        return "Compte absent"
    if user.temporary_password:
        return "Mot de passe provisoire disponible"
    if user.must_change_password and not user.password_changed_at:
        return "Compte cree sans mot de passe provisoire"
    if user.must_change_password:
        return "Changement de mot de passe obligatoire"
    if not user.is_active:
        return "Compte inactif"
    return "Compte actif"


def _requires_provisioning(user: User | None) -> bool:
    if user is None:
        return True
    if not user.hashed_password:
        return True
    return bool(
        user.must_change_password
        and (not user.temporary_password or not user.password_changed_at)
    )


def _imported_gp_row(imported: dict, key: str, user: User | None, *, action: str, reason: str | None = None) -> dict:
    return {
        "agent_name": imported["agent_name"],
        "normalized_key": key,
        "agency_names": sorted(imported["agency_names"]),
        "loan_count": imported["loan_count"],
        "has_account": user is not None,
        "user_id": user.id if user else None,
        "email": user.email if user else None,
        "account_status": _portfolio_status(user),
        "action": action,
        "reason": reason,
        "associated_agent_id": user.agent_id if user else None,
        "associated_agent_name": user.agent.name if user and user.agent else None,
    }


def build_gp_mcr_account_audit(
    db: Session,
    *,
    import_batch: ImportBatch | None = None,
) -> dict:
    batch = import_batch or _latest_import_batch(db)
    if batch is None:
        return {
            "import_batch": None,
            "current_state_valid": False,
            "coverage_ratio": 0,
            "safety_message": "Aucun import CURRENT_STATE valide n'est disponible.",
            "new_gp_without_accounts": [],
            "existing_accounts_requiring_attention": [],
            "account_association_anomalies": [],
            "existing_accounts_not_in_mcr": [],
        }

    imported_gp_rows = db.execute(
        select(
            LoanRaw.agent_name,
            LoanRaw.agency_name,
            func.count(LoanRaw.id).label("loan_count"),
        )
        .where(LoanRaw.import_batch_id == batch.id)
        .group_by(LoanRaw.agent_name, LoanRaw.agency_name)
        .order_by(LoanRaw.agent_name.asc(), LoanRaw.agency_name.asc())
    ).all()

    imported_gps: dict[str, dict] = {}
    for agent_name, agency_name, loan_count in imported_gp_rows:
        key = normalized_agent_name_key(agent_name)
        if not key:
            continue
        entry = imported_gps.setdefault(
            key,
            {
                "agent_name": agent_name,
                "agency_names": set(),
                "loan_count": 0,
            },
        )
        if agency_name:
            entry["agency_names"].add(agency_name)
        entry["loan_count"] += int(loan_count or 0)

    active_agent_rows = db.execute(
        select(Agent.id, Agent.name).where(Agent.is_active.is_(True))
    ).all()
    active_identity_keys: set[str] = set()
    active_agent_count = 0
    for agent_id, agent_name in active_agent_rows:
        key = normalized_agent_name_key(agent_name)
        identity_key = key if canonical_agent_reference(key) else f"{key}#{agent_id}"
        if identity_key in active_identity_keys:
            continue
        active_identity_keys.add(identity_key)
        active_agent_count += 1
    coverage_ratio = (
        len(imported_gps) / active_agent_count
        if active_agent_count
        else (1.0 if imported_gps else 0.0)
    )
    current_state_valid = bool(
        batch.batch_type == ImportBatchType.CURRENT_STATE
        and imported_gps
        and coverage_ratio >= MIN_CURRENT_STATE_COVERAGE
    )
    audit_metadata = {
        "current_state_valid": current_state_valid,
        "coverage_ratio": coverage_ratio,
        "active_agent_records_count": len(active_agent_rows),
        "active_identity_count": active_agent_count,
        "safety_message": (
            "Le dernier CURRENT_STATE est exploitable pour le rapprochement."
            if current_state_valid
            else "Le CURRENT_STATE est vide, incomplet ou invalide ; aucune classification de provisionnement/retrait n'est appliquee."
        ),
    }
    if not current_state_valid:
        return {
            "import_batch": {
                "id": batch.id,
                "batch_type": batch.batch_type,
                "period": batch.period,
                "snapshot_date": batch.snapshot_date,
                "file_name": batch.file_name,
                "imported_at": batch.imported_at,
            },
            **audit_metadata,
            "new_gp_without_accounts": [],
            "existing_accounts_requiring_attention": [],
            "account_association_anomalies": [],
            "existing_accounts_not_in_mcr": [],
        }

    users_by_key: dict[tuple[str, str], list[User]] = defaultdict(list)
    users_by_canonical_key: dict[str, list[User]] = defaultdict(list)
    visible_users_by_key: dict[tuple[str, str], list[User]] = defaultdict(list)
    visible_users_by_canonical_key: dict[str, list[User]] = defaultdict(list)
    users_by_full_name_key: dict[str, list[User]] = defaultdict(list)
    for user in db.scalars(
        select(User)
        .where(
            User.role == UserRole.PORTFOLIO_MANAGER,
        )
        .order_by(User.id.asc())
    ).all():
        identity = _portfolio_identity(user)
        if identity[0]:
            users_by_key[identity].append(user)
            if canonical_agent_reference(identity[0]):
                users_by_canonical_key[identity[0]].append(user)
            if user.excluded_from_gp_mcr_audit_at is None:
                visible_users_by_key[identity].append(user)
                if canonical_agent_reference(identity[0]):
                    visible_users_by_canonical_key[identity[0]].append(user)
        full_name_key = normalized_agent_name_key(user.full_name)
        if full_name_key:
            users_by_full_name_key[full_name_key].append(user)

    new_gp_without_accounts = []
    existing_accounts_requiring_attention = []
    account_association_anomalies = []
    association_anomaly_user_ids: set[int] = set()
    for key, imported in sorted(imported_gps.items(), key=lambda item: item[1]["agent_name"] or ""):
        exact_users = []
        if canonical_agent_reference(key):
            exact_users = list(users_by_canonical_key.get(key, []))
        elif imported["agency_names"]:
            for agency_name in imported["agency_names"]:
                exact_users.extend(users_by_key.get((key, normalized_agent_name_key(agency_name)), []))
        else:
            exact_users = [user for identity, users in users_by_key.items() if identity[0] == key for user in users]
        exact_users = list({user.id: user for user in exact_users}.values())
        user = exact_users[0] if len(exact_users) == 1 else None
        if len(exact_users) > 1:
            association_anomaly_user_ids.update(user.id for user in exact_users)
            anomaly = _imported_gp_row(
                imported,
                key,
                None,
                action="REVIEW_CANONICAL_ACCOUNT" if canonical_agent_reference(key) else "REVIEW_ASSOCIATION",
                reason="Plusieurs comptes GP correspondent a la meme identite canonique; validation du compte a conserver requise."
                if canonical_agent_reference(key)
                else "Plusieurs comptes GP correspondent a la meme identite normalisee.",
            )
            anomaly["user_ids"] = [user.id for user in exact_users]
            anomaly["account_statuses"] = [_portfolio_status(user) for user in exact_users]
            account_association_anomalies.append(anomaly)
            continue
        if user is None:
            full_name_users = users_by_full_name_key.get(key, [])
            if len(full_name_users) == 1:
                full_name_user = full_name_users[0]
                association_anomaly_user_ids.add(full_name_user.id)
                account_association_anomalies.append(
                    _imported_gp_row(
                        imported,
                        key,
                        full_name_user,
                        action="REVIEW_ASSOCIATION",
                        reason="Le compte existe mais son association agent ne correspond pas au GP du MCR.",
                    )
                )
                continue
            new_gp_without_accounts.append(
                _imported_gp_row(imported, key, None, action="CREATE_ACCOUNT")
            )
            continue
        if _requires_provisioning(user):
            existing_accounts_requiring_attention.append(
                _imported_gp_row(
                    imported,
                    key,
                    user,
                    action="PROVISION_PASSWORD",
                    reason="Le compte existe mais la finalisation du mot de passe est incomplète.",
                )
            )
        elif not user.is_active:
            existing_accounts_requiring_attention.append(
                _imported_gp_row(
                    imported,
                    key,
                    user,
                    action="REVIEW_ACCOUNT_STATUS",
                    reason="Le compte existe mais il est inactif.",
                )
            )

    existing_accounts_not_in_mcr = []
    visible_account_groups = []
    for identity, users in visible_users_by_key.items():
        if canonical_agent_reference(identity[0]):
            continue
        visible_account_groups.extend((identity, user) for user in users)
    for key, users in visible_users_by_canonical_key.items():
        visible_account_groups.extend(((key, ""), user) for user in users)
    for identity, user in sorted(
        visible_account_groups,
        key=lambda item: item[1].full_name or "",
    ):
        key, agency_key = identity
        if user.id in association_anomaly_user_ids:
            continue
        matching_import = any(imported_key == key for imported_key in imported_gps) if canonical_agent_reference(key) else any(
            imported_key == key
            and (not imported.get("agency_names") or agency_key in {
                normalized_agent_name_key(name) for name in imported["agency_names"]
            })
            for imported_key, imported in imported_gps.items()
        )
        if matching_import:
            continue
        existing_accounts_not_in_mcr.append(
            {
                "user_id": user.id,
                "agent_name": user.agent.name if user.agent else user.full_name,
                "email": user.email,
                "agency_name": user.agency.name if user.agency else None,
                "agent_id": user.agent_id,
                "is_active": bool(user.is_active),
                "must_change_password": bool(user.must_change_password),
                "temporary_password_available": bool(user.temporary_password),
                "account_status": _portfolio_status(user),
            }
        )

    return {
        "import_batch": {
            "id": batch.id,
            "batch_type": batch.batch_type,
            "period": batch.period,
            "snapshot_date": batch.snapshot_date,
            "file_name": batch.file_name,
            "imported_at": batch.imported_at,
        },
        **audit_metadata,
        "new_gp_without_accounts": new_gp_without_accounts,
        "existing_accounts_requiring_attention": existing_accounts_requiring_attention,
        "account_association_anomalies": account_association_anomalies,
        "existing_accounts_not_in_mcr": existing_accounts_not_in_mcr,
    }


logger = logging.getLogger(__name__)


def delete_gp_accounts_from_mcr_audit(
    db: Session,
    user: User,
    *,
    account_ids: list[int],
) -> dict:
    """Soft-delete the given GP accounts from the MCR audit.

    Instead of physically removing the User rows (which would cause them to be
    recreated by ``ensure_agent_accounts`` on the next startup or import), we
    set ``excluded_from_gp_mcr_audit_at`` and ``excluded_from_gp_mcr_audit_by_user_id``.

    This excludes the user from the "existing accounts not in MCR" audit view
    (the audit query filters on ``excluded_from_gp_mcr_audit_at IS NULL``),
    while keeping the user record intact so that:

    - FK integrity is preserved;
    - ``ensure_agent_accounts`` can still find the existing user (it matches by
      identity key and will not recreate it);
    - The exclusion is persistent across restarts and data refreshes.

    The given ``account_ids`` MUST currently appear in the "existing accounts
    not in MCR" audit view (otherwise they are reported as
    ``skipped_user_ids``).

    Any pending credentials (RefreshToken, PasswordSetupToken, BonusResult,
    Complaint) are still cleaned up — same pattern as the existing ``delete_user``
    endpoint — so no dangling rows remain.

    The operation is transactional: if any error occurs, the transaction is
    rolled back and no partial exclusion remains.

    Access is restricted to super_admin / support at the API layer.
    """
    normalized: list[int] = []
    seen: set[int] = set()
    for raw in account_ids or []:
        value = int(raw)
        if value <= 0 or value in seen:
            continue
        seen.add(value)
        normalized.append(value)

    if not normalized:
        return {
            "deleted_count": 0,
            "skipped_count": 0,
            "deleted_user_ids": [],
            "skipped_user_ids": [],
        }

    audit = build_gp_mcr_account_audit(db)
    allowed_account_ids = {
        entry["user_id"]
        for entry in audit.get("existing_accounts_not_in_mcr", [])
        if entry.get("user_id") is not None
    }

    skipped = [value for value in normalized if value not in allowed_account_ids]
    candidates = [value for value in normalized if value in allowed_account_ids]

    if not candidates:
        return {
            "deleted_count": 0,
            "skipped_count": len(skipped),
            "deleted_user_ids": [],
            "skipped_user_ids": skipped,
        }

    deleted_user_ids = []
    now = datetime.now(timezone.utc)
    for account_id in candidates:
        target_user = db.get(User, account_id)
        if target_user is None:
            skipped.append(account_id)
            continue
        if user.id == target_user.id:
            skipped.append(account_id)
            continue

        db.execute(delete(RefreshToken).where(RefreshToken.user_id == target_user.id))
        db.execute(
            delete(PasswordSetupToken).where(
                (PasswordSetupToken.user_id == target_user.id)
                | (PasswordSetupToken.issued_by_user_id == target_user.id)
            )
        )
        db.execute(delete(BonusResult).where(BonusResult.user_id == target_user.id))
        db.execute(delete(Complaint).where(Complaint.user_id == target_user.id))

        target_user.excluded_from_gp_mcr_audit_at = now
        target_user.excluded_from_gp_mcr_audit_by_user_id = user.id
        deleted_user_ids.append(target_user.id)

    db.commit()

    logger.info(
        "gp_mcr_account_exclude actor_id=%s excluded=%s skipped=%s",
        getattr(user, "id", None),
        len(deleted_user_ids),
        len(skipped),
    )

    return {
        "deleted_count": len(deleted_user_ids),
        "skipped_count": len(skipped),
        "deleted_user_ids": deleted_user_ids,
        "skipped_user_ids": skipped,
    }
