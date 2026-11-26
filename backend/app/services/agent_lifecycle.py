from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Agent,
    AgentLifecycleSyncAudit,
    Agency,
    DailyMetric,
    ImportBatch,
    LoanRaw,
    ParReductionTarget,
    Target,
    TaegDailySnapshot,
    User,
)
from app.models.enums import ImportBatchType, UserRole
from app.models.planning_entities import AgentMatricule, MissionOrder
from app.services.agent_identity import (
    canonical_agent_reference,
    canonical_reference_agency_key,
    normalized_agent_name_key,
)
from app.services.auth_security import revoke_all_refresh_tokens


# A low-coverage CURRENT_STATE is usually an incomplete file, not evidence of
# mass departures.  Even above this guard, retirement is never automatic: a
# Super Admin has to select every identity and repeat the confirmation phrase.
MIN_CURRENT_STATE_COVERAGE = 0.65


class AgentLifecycleError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _latest_current_state(db: Session) -> ImportBatch | None:
    return db.scalar(
        select(ImportBatch)
        .where(ImportBatch.batch_type == ImportBatchType.CURRENT_STATE)
        .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
        .limit(1)
    )


def _mcr_agents(db: Session, batch_id: int) -> dict[str, dict]:
    rows = db.execute(
        select(LoanRaw.agent_name, LoanRaw.agency_name, func.count(LoanRaw.id))
        .where(LoanRaw.import_batch_id == batch_id)
        .group_by(LoanRaw.agent_name, LoanRaw.agency_name)
        .order_by(LoanRaw.agent_name, LoanRaw.agency_name)
    ).all()
    result: dict[str, dict] = {}
    for name, agency_name, loan_count in rows:
        key = normalized_agent_name_key(name)
        if not key:
            continue
        row = result.setdefault(key, {
            "agent_name": name,
            "agency_names": set(),
            "loan_count": 0,
        })
        if agency_name:
            row["agency_names"].add(agency_name)
        row["loan_count"] += int(loan_count or 0)
    return result


def _historical_references(db: Session, agent_id: int) -> dict[str, int]:
    """Counts references that make a physical agent deletion unsafe."""
    return {
        "daily_metrics": db.scalar(select(func.count(DailyMetric.id)).where(DailyMetric.agent_id == agent_id)) or 0,
        "targets": db.scalar(select(func.count(Target.id)).where(Target.agent_id == agent_id)) or 0,
        "par_reduction_targets": db.scalar(select(func.count(ParReductionTarget.id)).where(ParReductionTarget.agent_id == agent_id)) or 0,
        "taeg_daily_snapshots": db.scalar(select(func.count(TaegDailySnapshot.id)).where(TaegDailySnapshot.agent_id == agent_id)) or 0,
        "mission_orders": db.scalar(select(func.count(MissionOrder.id)).where(MissionOrder.agent_id == agent_id)) or 0,
        "agent_matricules": db.scalar(select(func.count(AgentMatricule.id)).where(AgentMatricule.agent_id == agent_id)) or 0,
    }


def _candidate(
    *,
    agent: Agent | None,
    agency_name: str | None,
    mapping: AgentMatricule | None,
    users: list[User],
    classification: str,
    reason: str,
    references: dict[str, int] | None = None,
    mcr: dict | None = None,
) -> dict:
    refs = references or {}
    return {
        "agent_id": agent.id if agent else None,
        "agent_name": agent.name if agent else (mcr or {}).get("agent_name"),
        "agency_id": agent.agency_id if agent else None,
        "agency_name": agency_name,
        "matricule": mapping.matricule if mapping else None,
        "user_ids": [user.id for user in users],
        "user_emails": [user.email for user in users],
        "classification": classification,
        "reason": reason,
        "mcr_agencies": sorted((mcr or {}).get("agency_names", set())),
        "mcr_loan_count": int((mcr or {}).get("loan_count", 0)),
        "historical_references": refs,
        "physical_deletion_blocked": bool(sum(refs.values())),
    }


def build_agent_lifecycle_preview(db: Session) -> dict:
    batch = _latest_current_state(db)
    empty = {
        "import_batch": None,
        "current_state_valid": False,
        "coverage_ratio": 0,
        "safety_message": "Aucun import CURRENT_STATE valide n'est disponible.",
        "mcr_agents_count": 0,
        "active_agents_count": 0,
        "active_mcr_with_account": [],
        "active_mcr_without_account": [],
        "absent_mcr_with_account": [],
        "absent_mcr_without_account": [],
        "accounts_without_agent": [],
        "ambiguous": [],
        "physical_deletion_blocked": [],
    }
    if batch is None:
        return empty

    mcr_by_key = _mcr_agents(db, batch.id)
    mcr_count = len(mcr_by_key)
    active_rows = db.execute(
        select(Agent, Agency)
        .join(Agency, Agency.id == Agent.agency_id)
        .where(Agent.is_active.is_(True))
        .order_by(Agent.id)
    ).all()
    active_agents = [agent for agent, _agency in active_rows]
    active_by_key: dict[str, list[tuple[Agent, Agency]]] = defaultdict(list)
    for agent, agency in active_rows:
        key = normalized_agent_name_key(agent.name)
        if key:
            active_by_key[key].append((agent, agency))

    mappings_by_agent = {
        mapping.agent_id: mapping
        for mapping in db.scalars(select(AgentMatricule).where(AgentMatricule.agent_id.is_not(None))).all()
    }
    portfolio_users = db.scalars(
        select(User).where(User.role == UserRole.PORTFOLIO_MANAGER).order_by(User.id)
    ).all()
    users_by_agent: dict[int, list[User]] = defaultdict(list)
    for user in portfolio_users:
        if user.agent_id is not None:
            users_by_agent[user.agent_id].append(user)

    confirmed_identity_keys = {
        key for key, matches in active_by_key.items()
        if canonical_agent_reference(key) and matches
    }
    active_identity_count = len(confirmed_identity_keys) + sum(
        1 for key, matches in active_by_key.items() if key not in confirmed_identity_keys for _ in matches
    )
    coverage_ratio = mcr_count / active_identity_count if active_identity_count else 1.0
    current_state_valid = bool(mcr_count and coverage_ratio >= MIN_CURRENT_STATE_COVERAGE)
    safety_message = (
        "Apercu uniquement : aucune fiche n'est retiree automatiquement."
        if current_state_valid
        else "Le CURRENT_STATE est vide ou sa couverture est insuffisante ; tout retrait est bloque."
    )
    payload = {
        "import_batch": {
            "id": batch.id,
            "snapshot_date": batch.snapshot_date,
            "file_name": batch.file_name,
            "imported_at": batch.imported_at,
        },
        "current_state_valid": current_state_valid,
        "coverage_ratio": coverage_ratio,
        "safety_message": safety_message,
        "mcr_agents_count": mcr_count,
        "active_agents_count": active_identity_count,
        "active_agent_records_count": len(active_agents),
        "active_mcr_with_account": [],
        "active_mcr_without_account": [],
        "absent_mcr_with_account": [],
        "absent_mcr_without_account": [],
        "accounts_without_agent": [],
        "ambiguous": [],
        "physical_deletion_blocked": [],
    }

    ambiguous_active_ids: set[int] = set()
    handled_active_ids: set[int] = set()
    for key, mcr in sorted(mcr_by_key.items(), key=lambda item: item[1]["agent_name"] or ""):
        matches = active_by_key.get(key, [])
        reference = canonical_agent_reference(key)
        canonical_matches = [
            (agent, agency) for agent, agency in matches
            if canonical_reference_agency_key(key)
            and normalized_agent_name_key(agency.name) == canonical_reference_agency_key(key)
        ]
        exact_matches = canonical_matches if reference and len(canonical_matches) == 1 else [
            (agent, agency) for agent, agency in matches if agency.name in mcr["agency_names"]
        ]
        if (reference and len(canonical_matches) == 1):
            handled_active_ids.update(agent.id for agent, _agency in matches)
        if (not reference and (len(matches) != 1 or len(exact_matches) != 1)) or (
            reference and len(canonical_matches) != 1
        ):
            if matches:
                for agent, agency in matches:
                    ambiguous_active_ids.add(agent.id)
                    payload["ambiguous"].append(_candidate(
                        agent=agent,
                        agency_name=agency.name,
                        mapping=mappings_by_agent.get(agent.id),
                        users=users_by_agent.get(agent.id, []),
                        classification="AGENCY_OR_IDENTITY_AMBIGUOUS",
                        reason="Le nom existe dans le MCR, mais l'agence ou l'identite ne permet pas un rapprochement certain.",
                        references=_historical_references(db, agent.id),
                        mcr=mcr,
                    ))
            else:
                payload["ambiguous"].append(_candidate(
                    agent=None,
                    agency_name=None,
                    mapping=None,
                    users=[],
                    classification="MCR_WITHOUT_CERTAIN_ACTIVE_AGENT",
                    reason="Le MCR contient cette identite, mais aucune fiche active unique ne peut lui etre associee.",
                    mcr=mcr,
                ))
            continue
        agent, agency = exact_matches[0]
        item = _candidate(
            agent=agent,
            agency_name=agency.name,
            mapping=mappings_by_agent.get(agent.id),
            users=users_by_agent.get(agent.id, []),
            classification="ACTIVE_MCR_WITH_ACCOUNT" if users_by_agent.get(agent.id) else "ACTIVE_MCR_WITHOUT_ACCOUNT",
            reason="Fiche active confirmee par le dernier CURRENT_STATE.",
            mcr=mcr,
        )
        payload["active_mcr_with_account" if users_by_agent.get(agent.id) else "active_mcr_without_account"].append(item)

    for agent, agency in active_rows:
        if agent.id in handled_active_ids:
            continue
        key = normalized_agent_name_key(agent.name)
        mcr = mcr_by_key.get(key)
        if agent.id in ambiguous_active_ids:
            continue
        exact_current = bool(mcr and agency.name in mcr["agency_names"] and len(active_by_key.get(key, [])) == 1)
        if exact_current:
            continue
        users = users_by_agent.get(agent.id, [])
        references = _historical_references(db, agent.id)
        if mcr is not None:
            item = _candidate(
                agent=agent, agency_name=agency.name, mapping=mappings_by_agent.get(agent.id), users=users,
                classification="AGENCY_OR_IDENTITY_AMBIGUOUS",
                reason="Le nom existe dans le MCR mais l'agence ou l'identite ne permet pas un rapprochement certain.",
                references=references, mcr=mcr,
            )
            payload["ambiguous"].append(item)
            continue
        if len(active_by_key.get(key, [])) != 1:
            item = _candidate(
                agent=agent, agency_name=agency.name, mapping=mappings_by_agent.get(agent.id), users=users,
                classification="ABSENT_MCR_AMBIGUOUS",
                reason="Absent du CURRENT_STATE, mais plusieurs fiches actives partagent la meme identite normalisee.",
                references=references,
            )
            payload["ambiguous"].append(item)
            continue
        item = _candidate(
            agent=agent, agency_name=agency.name, mapping=mappings_by_agent.get(agent.id), users=users,
            classification="ABSENT_MCR_WITH_ACCOUNT" if users else "ABSENT_MCR_WITHOUT_ACCOUNT",
            reason="Absent du CURRENT_STATE ; confirmation humaine requise avant retrait.",
            references=references,
        )
        payload["absent_mcr_with_account" if users else "absent_mcr_without_account"].append(item)
        if item["physical_deletion_blocked"]:
            payload["physical_deletion_blocked"].append(item)

    active_agent_ids = {agent.id for agent in active_agents}
    for user in portfolio_users:
        if user.agent_id not in active_agent_ids:
            payload["accounts_without_agent"].append({
                "user_id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "agent_id": user.agent_id,
                "reason": "Aucune fiche agent active directement associee a ce compte GP.",
            })
    return payload


def retire_confirmed_agents(
    db: Session,
    *,
    agent_ids: list[int],
    expected_current_state_batch_id: int,
    actor: User,
) -> dict:
    preview = build_agent_lifecycle_preview(db)
    batch = preview["import_batch"]
    if batch is None or batch["id"] != expected_current_state_batch_id:
        raise AgentLifecycleError("stale_current_state", "Le CURRENT_STATE a change. Actualisez l'apercu avant de confirmer.")
    if not preview["current_state_valid"]:
        raise AgentLifecycleError("current_state_not_safe", preview["safety_message"])
    requested = list(dict.fromkeys(agent_id for agent_id in agent_ids if agent_id > 0))
    if not requested:
        raise AgentLifecycleError("no_agents_selected", "Selectionnez au moins une fiche agent a retirer.")
    eligible = {
        item["agent_id"]: item
        for item in [*preview["absent_mcr_with_account"], *preview["absent_mcr_without_account"]]
    }
    unsafe = [agent_id for agent_id in requested if agent_id not in eligible]
    if unsafe:
        raise AgentLifecycleError(
            "agent_not_retirement_candidate",
            "Certaines fiches ne sont pas des candidats certains du CURRENT_STATE : " + ", ".join(map(str, unsafe)),
        )

    now = datetime.now(timezone.utc)
    disabled_user_ids: list[int] = []
    for agent_id in requested:
        agent = db.get(Agent, agent_id)
        if agent is None or not agent.is_active:
            continue
        agent.is_active = False
        agent.retired_at = now
        agent.retired_from_import_batch_id = expected_current_state_batch_id
        agent.retired_by_user_id = actor.id
        for user in db.scalars(
            select(User).where(User.agent_id == agent.id, User.role == UserRole.PORTFOLIO_MANAGER)
        ).all():
            revoke_all_refresh_tokens(db, user.id)
            user.is_active = False
            user.session_nonce = int(user.session_nonce or 0) + 1
            user.temporary_password = None
            user.must_change_password = True
            disabled_user_ids.append(user.id)
    db.flush()
    db.add(AgentLifecycleSyncAudit(
        current_state_batch_id=expected_current_state_batch_id,
        actor_user_id=actor.id,
        action="RETIRE_CONFIRMED",
        agent_ids=requested,
        disabled_user_ids=disabled_user_ids,
        details_json={
            "historical_data_preserved": True,
            "mode": "retire_and_revoke_access",
        },
    ))
    db.flush()
    return {
        "retired_agent_ids": requested,
        "disabled_user_ids": disabled_user_ids,
        "current_state_batch_id": expected_current_state_batch_id,
        "historical_data_preserved": True,
    }
