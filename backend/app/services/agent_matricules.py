from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.models.entities import Agency, Agent, User
from app.models.planning_entities import AgentMatricule, MissionOrder
from app.services.mission_orders import MISSING_MATRICULE_VALUES, normalized_source_name


class MatriculeError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


_MATRICULE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def clean_matricule(value: str | None, *, clear: bool) -> str | None:
    value = str(value or "").strip()
    if not value:
        if clear:
            return None
        raise MatriculeError("matricule_empty_confirmation_required", "Cochez l'effacement explicite pour supprimer un matricule.")
    if value.upper() in MISSING_MATRICULE_VALUES or not _MATRICULE_PATTERN.fullmatch(value):
        raise MatriculeError("invalid_matricule", "Le matricule doit contenir uniquement lettres, chiffres, point, tiret, souligné ou barre oblique.")
    return value


def _source_label(mapping: AgentMatricule | None) -> str | None:
    if mapping is None or not mapping.matricule:
        return None
    if mapping.source_sheet == "MANUAL":
        return "Saisie manuelle"
    if mapping.source_sheet:
        return f"Référentiel Excel · {mapping.source_sheet}"
    return "Source non documentée"


def _row(agent: Agent, agency: Agency, mapping: AgentMatricule | None) -> dict:
    return {
        "agent_id": agent.id,
        "agent_name": agent.name,
        "agency_id": agency.id,
        "agency_name": agency.name,
        "matricule": mapping.matricule if mapping else None,
        "source": _source_label(mapping),
        "source_row": mapping.source_row if mapping else None,
        "status": mapping.status if mapping else "MISSING",
        "anomaly": mapping.anomaly if mapping else "Aucune correspondance de matricule enregistrée.",
        "updated_at": mapping.updated_at if mapping else None,
        "updated_by_user_id": mapping.updated_by_user_id if mapping else None,
    }


def list_agent_matricules(
    db: Session, *, query_text: str | None = None, agency_id: int | None = None,
    missing_only: bool = False, limit: int = 50, offset: int = 0,
) -> dict:
    base = select(Agent, Agency, AgentMatricule).join(Agency, Agency.id == Agent.agency_id).outerjoin(
        AgentMatricule, AgentMatricule.agent_id == Agent.id
    )
    # The management table is a current-workforce view.  Retired identities
    # remain queryable through their historical relations, but must not be
    # mixed into the active matricule counts or pagination.
    filters = [Agent.is_active.is_(True)]
    if agency_id is not None:
        filters.append(Agent.agency_id == agency_id)
    if query_text and query_text.strip():
        needle = f"%{query_text.strip()}%"
        filters.append(or_(Agent.name.ilike(needle), AgentMatricule.matricule.ilike(needle), cast(Agent.id, String).ilike(needle)))
    if missing_only:
        filters.append(or_(AgentMatricule.id.is_(None), AgentMatricule.matricule.is_(None), func.trim(AgentMatricule.matricule) == ""))
    rows = db.execute(base.where(*filters).order_by(Agency.name, Agent.name, Agent.id).limit(limit).offset(offset)).all()
    total = db.scalar(
        select(func.count(Agent.id)).select_from(Agent).outerjoin(
            AgentMatricule, AgentMatricule.agent_id == Agent.id
        ).where(*filters)
    ) or 0
    agents_total = db.scalar(select(func.count(Agent.id)).where(Agent.is_active.is_(True))) or 0
    agents_without_matricule = db.scalar(
        select(func.count(Agent.id)).outerjoin(AgentMatricule, AgentMatricule.agent_id == Agent.id).where(
            Agent.is_active.is_(True),
            or_(AgentMatricule.id.is_(None), AgentMatricule.matricule.is_(None), func.trim(AgentMatricule.matricule) == "")
        )
    ) or 0
    duplicate_values = (
        select(func.lower(func.trim(AgentMatricule.matricule)))
        .join(Agent, Agent.id == AgentMatricule.agent_id)
        .where(Agent.is_active.is_(True))
        .where(AgentMatricule.matricule.is_not(None), func.trim(AgentMatricule.matricule) != "")
        .group_by(func.lower(func.trim(AgentMatricule.matricule)))
        .having(func.count(AgentMatricule.id) > 1)
        .subquery()
    )
    duplicate_matricules = db.scalar(select(func.count()).select_from(duplicate_values)) or 0
    orphan_mappings = db.scalar(select(func.count(AgentMatricule.id)).where(AgentMatricule.agent_id.is_(None))) or 0
    return {
        "items": [_row(agent, agency, mapping) for agent, agency, mapping in rows],
        "total": total, "limit": limit, "offset": offset,
        "agents_total": agents_total, "agents_without_matricule": agents_without_matricule,
        "duplicate_matricules": duplicate_matricules, "orphan_mappings": orphan_mappings,
    }


def update_agent_matricule(
    db: Session, *, agent_id: int, matricule: str | None, clear: bool,
    expected_updated_at: datetime | None, actor: User,
) -> dict:
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise MatriculeError("agent_not_found", "Agent introuvable.")
    value = clean_matricule(matricule, clear=clear)
    mapping = db.scalar(select(AgentMatricule).where(AgentMatricule.agent_id == agent.id))
    if mapping is not None and expected_updated_at is not None and mapping.updated_at != expected_updated_at:
        raise MatriculeError("matricule_concurrent_update", "Le matricule a été modifié par un autre utilisateur. Actualisez la ligne avant de réessayer.")
    if value:
        duplicate = db.scalar(
            select(AgentMatricule).where(
                func.lower(func.trim(AgentMatricule.matricule)) == value.lower(),
                or_(AgentMatricule.agent_id != agent.id, AgentMatricule.agent_id.is_(None)),
            )
        )
        if duplicate is not None:
            raise MatriculeError("matricule_duplicate", "Ce matricule est déjà attribué à un autre agent.")
    if mapping is None:
        mapping = AgentMatricule(agent_id=agent.id, agent_name=agent.name, normalized_name=normalized_source_name(agent.name))
        db.add(mapping)
    mapping.agent_name = agent.name
    mapping.normalized_name = normalized_source_name(agent.name)
    mapping.matricule = value
    mapping.status = "MATCHED" if value else "MISSING"
    mapping.source_sheet = "MANUAL" if value else None
    mapping.source_row = None
    mapping.anomaly = "Correction manuelle" if value else "Matricule effacé manuellement"
    mapping.updated_by_user_id = actor.id
    for order in db.scalars(select(MissionOrder).where(MissionOrder.agent_id == agent.id, MissionOrder.status == "DRAFT")).all():
        order.generated_file_path = None
        order.generated_at = None
    db.flush()
    agency = db.get(Agency, agent.agency_id)
    return _row(agent, agency, mapping)
