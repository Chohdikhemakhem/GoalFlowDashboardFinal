from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.models.entities import Agent, AgentLifecycleSyncAudit, Agency, User
from app.models.planning_entities import AgentMatricule
from app.services.agent_identity import normalize_agent_name, normalized_agent_name_expression, normalized_agent_name_key
from app.services.agent_matricules import MatriculeError, clean_matricule


class GpActiveAgentError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _source_label(mapping: AgentMatricule | None) -> str | None:
    if mapping is None or not mapping.matricule:
        return None
    if mapping.source_sheet == "MANUAL":
        return "Saisie manuelle"
    if mapping.source_sheet:
        return f"Référentiel Excel · {mapping.source_sheet}"
    return "Source non documentée"


def _serialize(agent: Agent, agency: Agency, mapping: AgentMatricule | None, users: list[User]) -> dict:
    return {
        "agent_id": agent.id,
        "agent_name": agent.name,
        "agency_id": agency.id,
        "agency_name": agency.name,
        "matricule": mapping.matricule if mapping else None,
        "source": _source_label(mapping),
        "user_ids": [user.id for user in users],
        "logins": [user.email for user in users],
        "account_statuses": ["Actif" if user.is_active else "Inactif" for user in users],
        "is_active": bool(agent.is_active),
        "updated_at": mapping.updated_at if mapping else agent.created_at,
    }


def _users_by_agent(db: Session, agent_ids: list[int]) -> dict[int, list[User]]:
    if not agent_ids:
        return {}
    result: dict[int, list[User]] = {}
    for user in db.scalars(select(User).where(User.agent_id.in_(agent_ids)).order_by(User.id)).all():
        if user.agent_id is not None:
            result.setdefault(user.agent_id, []).append(user)
    return result


def list_active_gp_agents(
    db: Session,
    *,
    query_text: str | None = None,
    agency_id: int | None = None,
    is_active: bool | None = True,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    filters = []
    if is_active is not None:
        filters.append(Agent.is_active.is_(is_active))
    if agency_id is not None:
        filters.append(Agent.agency_id == agency_id)
    if query_text and query_text.strip():
        needle = f"%{query_text.strip()}%"
        filters.append(
            or_(
                Agent.name.ilike(needle),
                AgentMatricule.matricule.ilike(needle),
                cast(Agent.id, String).ilike(needle),
                select(User.id).where(User.agent_id == Agent.id, User.email.ilike(needle)).exists(),
            )
        )
    base = (
        select(Agent, Agency, AgentMatricule)
        .join(Agency, Agency.id == Agent.agency_id)
        .outerjoin(AgentMatricule, AgentMatricule.agent_id == Agent.id)
        .where(*filters)
        .order_by(Agency.name, Agent.name, Agent.id)
    )
    rows = db.execute(base.limit(limit).offset(offset)).all()
    total = db.scalar(
        select(func.count(Agent.id))
        .select_from(Agent)
        .join(Agency, Agency.id == Agent.agency_id)
        .outerjoin(AgentMatricule, AgentMatricule.agent_id == Agent.id)
        .where(*filters)
    ) or 0
    users_by_agent = _users_by_agent(db, [agent.id for agent, _agency, _mapping in rows])
    return {
        "items": [_serialize(agent, agency, mapping, users_by_agent.get(agent.id, [])) for agent, agency, mapping in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


def list_all_active_gp_agents(
    db: Session,
    *,
    query_text: str | None = None,
    agency_id: int | None = None,
) -> list[dict]:
    """Return the complete active directory, independently of UI pagination."""
    first_page = list_active_gp_agents(
        db,
        query_text=query_text,
        agency_id=agency_id,
        is_active=True,
        limit=500,
        offset=0,
    )
    if first_page["total"] <= len(first_page["items"]):
        return first_page["items"]
    complete_page = list_active_gp_agents(
        db,
        query_text=query_text,
        agency_id=agency_id,
        is_active=True,
        limit=first_page["total"],
        offset=0,
    )
    return complete_page["items"]


def _ensure_unique_identity(db: Session, *, name: str, agency_id: int, agent_id: int | None = None) -> None:
    key = normalized_agent_name_key(name)
    query = select(Agent).where(
        Agent.agency_id == agency_id,
        normalized_agent_name_expression(Agent.name) == key,
    )
    if agent_id is not None:
        query = query.where(Agent.id != agent_id)
    if db.scalar(query.limit(1)) is not None:
        raise GpActiveAgentError("duplicate_agent", "Une fiche GP portant ce nom existe déjà dans cette agence.")


def _ensure_unique_matricule(db: Session, *, matricule: str | None, agent_id: int | None = None) -> None:
    if not matricule:
        return
    query = select(AgentMatricule).where(func.lower(func.trim(AgentMatricule.matricule)) == matricule.lower())
    if agent_id is not None:
        query = query.where(AgentMatricule.agent_id != agent_id)
    if db.scalar(query.limit(1)) is not None:
        raise GpActiveAgentError("matricule_duplicate", "Ce matricule est déjà attribué à un autre agent.")


def _normalise_inputs(db: Session, *, agent_name: str, agency_id: int, matricule: str | None, agent_id: int | None = None) -> tuple[str, Agency, str | None]:
    name = normalize_agent_name(agent_name)
    if not name:
        raise GpActiveAgentError("invalid_agent_name", "Le nom complet du GP est obligatoire.")
    agency = db.get(Agency, agency_id)
    if agency is None:
        raise GpActiveAgentError("invalid_agency", "Agence introuvable.")
    try:
        clean_value = clean_matricule(matricule, clear=True)
    except MatriculeError as exc:
        raise GpActiveAgentError(exc.code, str(exc)) from exc
    _ensure_unique_identity(db, name=name, agency_id=agency.id, agent_id=agent_id)
    _ensure_unique_matricule(db, matricule=clean_value, agent_id=agent_id)
    return name, agency, clean_value


def _audit(db: Session, *, actor: User, action: str, agent_id: int, details: dict) -> None:
    db.add(
        AgentLifecycleSyncAudit(
            action=action,
            agent_ids=[agent_id],
            disabled_user_ids=[],
            details_json=details,
            actor_user_id=actor.id,
        )
    )


def _mapping_for(db: Session, agent_id: int) -> AgentMatricule | None:
    return db.scalar(select(AgentMatricule).where(AgentMatricule.agent_id == agent_id))


def create_active_gp(db: Session, *, actor: User, agent_name: str, agency_id: int, matricule: str | None) -> dict:
    name, agency, clean_value = _normalise_inputs(db, agent_name=agent_name, agency_id=agency_id, matricule=matricule)
    agent = Agent(name=name, agency_id=agency.id, is_active=True)
    db.add(agent)
    db.flush()
    mapping = None
    if clean_value:
        mapping = AgentMatricule(
            agent_id=agent.id,
            agent_name=name,
            normalized_name=normalized_agent_name_key(name),
            matricule=clean_value,
            status="MATCHED",
            source_sheet="MANUAL",
            anomaly="Création manuelle",
            updated_by_user_id=actor.id,
        )
        db.add(mapping)
    _audit(db, actor=actor, action="MANUAL_CREATE", agent_id=agent.id, details={"agency_id": agency.id, "matricule": clean_value})
    db.flush()
    return _serialize(agent, agency, mapping, [])


def update_active_gp(db: Session, *, actor: User, agent_id: int, agent_name: str, agency_id: int, matricule: str | None, expected_updated_at=None) -> dict:
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise GpActiveAgentError("agent_not_found", "Fiche GP introuvable.")
    if not agent.is_active:
        raise GpActiveAgentError("agent_inactive", "Une fiche inactive doit être réactivée par le cycle de vie validé.")
    name, agency, clean_value = _normalise_inputs(db, agent_name=agent_name, agency_id=agency_id, matricule=matricule, agent_id=agent.id)
    mapping = _mapping_for(db, agent.id)
    if mapping is not None and expected_updated_at is not None and mapping.updated_at is not None:
        stored_updated_at = mapping.updated_at
        incoming_updated_at = expected_updated_at
        if stored_updated_at.tzinfo is None:
            stored_updated_at = stored_updated_at.replace(tzinfo=timezone.utc)
        if incoming_updated_at.tzinfo is None:
            incoming_updated_at = incoming_updated_at.replace(tzinfo=timezone.utc)
        if stored_updated_at != incoming_updated_at:
            raise GpActiveAgentError("concurrent_update", "La fiche a été modifiée par un autre utilisateur. Actualisez-la avant de réessayer.")
    linked_users = db.scalars(select(User).where(User.agent_id == agent.id)).all()
    if any(user.agency_id != agency.id for user in linked_users):
        raise GpActiveAgentError(
            "agency_account_mismatch",
            "L'agence demandée ne correspond pas à celle d'un compte utilisateur lié ; vérifiez le compte avant de modifier la fiche.",
        )
    previous = {"name": agent.name, "agency_id": agent.agency_id, "matricule": mapping.matricule if mapping else None}
    agent.name = name
    agent.agency_id = agency.id
    if mapping is None:
        mapping = AgentMatricule(agent_id=agent.id)
        db.add(mapping)
    mapping.agent_name = name
    mapping.normalized_name = normalized_agent_name_key(name)
    mapping.matricule = clean_value
    mapping.status = "MATCHED" if clean_value else "MISSING"
    mapping.source_sheet = "MANUAL" if clean_value else None
    mapping.source_row = None
    mapping.anomaly = "Modification manuelle"
    mapping.updated_by_user_id = actor.id
    _audit(db, actor=actor, action="MANUAL_UPDATE", agent_id=agent.id, details={"previous": previous, "agency_id": agency.id, "matricule": clean_value})
    db.flush()
    return _serialize(agent, agency, mapping, _users_by_agent(db, [agent.id]).get(agent.id, []))


def deactivate_active_gp(db: Session, *, actor: User, agent_id: int, confirmation: str) -> dict:
    if confirmation.strip() != "DESACTIVER LE GP":
        raise GpActiveAgentError("confirmation_required", "Saisissez exactement « DESACTIVER LE GP » pour confirmer.")
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise GpActiveAgentError("agent_not_found", "Fiche GP introuvable.")
    if not agent.is_active:
        raise GpActiveAgentError("already_inactive", "Cette fiche GP est déjà inactive.")
    agency = db.get(Agency, agent.agency_id)
    mapping = _mapping_for(db, agent.id)
    agent.is_active = False
    agent.retired_at = datetime.now(timezone.utc)
    agent.retired_by_user_id = actor.id
    _audit(db, actor=actor, action="MANUAL_DEACTIVATE", agent_id=agent.id, details={"matricule": mapping.matricule if mapping else None, "agency_id": agent.agency_id})
    db.flush()
    return _serialize(agent, agency, mapping, _users_by_agent(db, [agent.id]).get(agent.id, []))


def reactivate_gp(db: Session, *, actor: User, agent_id: int, confirmation: str) -> dict:
    """Reactivate an agent only after an explicit SUPER_ADMIN decision.

    Imports deliberately never call this function.  Keeping the transition in
    this administrative service makes ``Agent.is_active`` a persisted business
    decision instead of a derived property of an Excel directory.
    """
    if confirmation.strip() != "REACTIVER LE GP":
        raise GpActiveAgentError("confirmation_required", "Saisissez exactement « REACTIVER LE GP » pour confirmer.")
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise GpActiveAgentError("agent_not_found", "Fiche GP introuvable.")
    if agent.is_active:
        raise GpActiveAgentError("already_active", "Cette fiche GP est déjà active.")
    agency = db.get(Agency, agent.agency_id)
    mapping = _mapping_for(db, agent.id)
    agent.is_active = True
    agent.retired_at = None
    agent.retired_from_import_batch_id = None
    agent.retired_by_user_id = None
    _audit(
        db,
        actor=actor,
        action="MANUAL_REACTIVATE",
        agent_id=agent.id,
        details={"matricule": mapping.matricule if mapping else None, "agency_id": agent.agency_id},
    )
    db.flush()
    return _serialize(agent, agency, mapping, _users_by_agent(db, [agent.id]).get(agent.id, []))
