from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Agency, Agent
from app.services.agent_identity import normalize_agent_name, normalized_agent_name_expression


def get_or_create_agency(db: Session, name: str) -> Agency:
    agency = db.scalar(select(Agency).where(Agency.name == name))
    if agency:
        return agency
    agency = Agency(name=name)
    db.add(agency)
    db.flush()
    return agency


def get_or_create_agent(
    db: Session,
    name: str,
    agency: Agency,
    *,
    reactivate_existing: bool = False,
    new_agent_active: bool = True,
) -> Agent:
    normalized_name = normalize_agent_name(name)
    agent = db.scalar(
        select(Agent).where(
            normalized_agent_name_expression(Agent.name) == normalized_name.upper(),
            Agent.agency_id == agency.id,
        )
    )
    if agent:
        # A CURRENT_STATE may make a lifecycle-retired (or legacy, unmarked)
        # identity operational again.  A manual SUPER_ADMIN deactivation is a
        # persistent business decision and must never be overridden by an
        # import or by metrics recalculation.
        manually_deactivated = (
            not agent.is_active
            and agent.retired_by_user_id is not None
            and agent.retired_from_import_batch_id is None
        )
        if reactivate_existing and not agent.is_active and not manually_deactivated:
            agent.is_active = True
            agent.retired_at = None
            agent.retired_from_import_batch_id = None
            agent.retired_by_user_id = None
        return agent
    agent = Agent(
        name=normalized_name or name.strip(),
        agency_id=agency.id,
        is_active=new_agent_active,
    )
    db.add(agent)
    db.flush()
    return agent
