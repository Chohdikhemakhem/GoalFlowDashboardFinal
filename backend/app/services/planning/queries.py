from sqlalchemy import select

from app.models.entities import Agency
from app.models.enums import UserRole
from app.models.planning_entities import PlanningAction, PlanningItem
from app.services.agent_identity import normalized_agent_name_expression
from app.services.data_scope import custom_agency_name_scope_condition, get_user_data_scope, region_scope_condition
from app.services.portfolio_identity import user_portfolio_identity_key


def scoped_items_query(db, user):
    scope = get_user_data_scope(user)
    query = select(PlanningItem)
    if scope.region:
        region = "NORD" if scope.region.value == "NORD" else "SUD"
        query = query.where(PlanningItem.region == region)
    custom_condition = custom_agency_name_scope_condition(PlanningItem.agency_name, scope)
    if custom_condition is not None:
        query = query.where(custom_condition)
    if scope.role == UserRole.AGENCY_MANAGER:
        if scope.agency_id is None:
            return query.where(False)
        agency = db.get(Agency, scope.agency_id)
        if agency is None:
            return query.where(False)
        query = query.where(PlanningItem.agency_name == agency.name)
    elif scope.role == UserRole.PORTFOLIO_MANAGER:
        identity = user_portfolio_identity_key(db, user)
        if not identity:
            return query.where(False)
        query = query.where(normalized_agent_name_expression(PlanningItem.agent_name) == identity)
    return query


def scoped_actions_query(db, user):
    scope = get_user_data_scope(user)
    query = select(PlanningAction)
    if scope.region:
        query = query.where(region_scope_condition(PlanningAction.agency_name, scope.region))
    custom_condition = custom_agency_name_scope_condition(PlanningAction.agency_name, scope)
    if custom_condition is not None:
        query = query.where(custom_condition)
    if scope.role == UserRole.AGENCY_MANAGER:
        if scope.agency_id is None:
            return query.where(False)
        agency = db.get(Agency, scope.agency_id)
        if agency is None:
            return query.where(False)
        query = query.where(PlanningAction.agency_name == agency.name)
    elif scope.role == UserRole.PORTFOLIO_MANAGER:
        identity = user_portfolio_identity_key(db, user)
        if not identity:
            return query.where(False)
        query = query.where(normalized_agent_name_expression(PlanningAction.agent_name) == identity)
    return query
