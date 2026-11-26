from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select

from app.api.deps import get_db, require_module_visible, require_non_support_user, require_roles
from app.models.entities import Agency, Agent, User
from app.models.enums import UserRole
from app.models.planning_entities import AgentMatricule, MissionOrder, MissionOrderLine, MissionOrderLineAudit, PlanningAction, PlanningWeek
from app.services.agent_identity import normalized_agent_name_key
from app.services.data_scope import custom_agency_name_scope_condition, get_user_data_scope, region_scope_condition
from app.services.mission_orders import (
    MISSION_VISIT_REASON_SET,
    make_mission_order_document_standalone,
    mapping_report,
    order_completeness,
    persist_generated_document,
    reconcile_agent_matricules,
)


router = APIRouter(
    prefix="/mission-orders",
    tags=["mission-orders"],
    dependencies=[Depends(require_module_visible("planning"))],
)


class MatriculeCorrection(BaseModel):
    matricule: str = Field(min_length=1, max_length=64)


class MissionOrderLineCompletion(BaseModel):
    id: int
    travel_address: str | None = Field(default=None, max_length=512)
    governorate_code: int | None = Field(default=None, ge=1, le=99)
    delegation_code: int | None = Field(default=None, ge=1, le=999)
    client_phone: str | None = Field(default=None, min_length=8, max_length=8, pattern=r"^\d{8}$")
    visit_reason: str | None = Field(default=None, max_length=64)


class MissionOrderCompletion(BaseModel):
    lines: list[MissionOrderLineCompletion] = Field(min_length=1, max_length=100)


class MissionOrderLineUpdate(BaseModel):
    travel_date: date | None = None
    travel_address: str | None = Field(default=None, min_length=1, max_length=512)
    governorate_code: int | None = Field(default=None, ge=1, le=99)
    delegation_code: int | None = Field(default=None, ge=1, le=999)
    client_phone: str | None = Field(default=None, min_length=8, max_length=8, pattern=r"^\d{8}$")
    action_type: str | None = Field(default=None, pattern=r"^(CONTACTER|VISITER)$")
    visit_type: str | None = Field(default=None, pattern=r"^(PROSPECTION|EVALUATION)$")


class MissionOrderLineDecision(BaseModel):
    status: str = Field(pattern=r"^(APPROVED|REJECTED)$")
    comment: str | None = Field(default=None, max_length=1000)


APPROVER_ROLES = {
    UserRole.AGENCY_MANAGER,
    UserRole.REGIONAL_MANAGER_NORD,
    UserRole.REGIONAL_MANAGER_SUD,
}
IMPORTANT_LINE_FIELDS = {
    "travel_date", "travel_address", "governorate_code", "delegation_code",
    "client_phone", "action_type", "visit_type",
}


def _audit_value(value) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _add_line_audit(db, line: MissionOrderLine, user: User, event_type: str, field: str, old_value, new_value) -> None:
    db.add(MissionOrderLineAudit(
        mission_order_id=line.mission_order_id,
        mission_order_line_id=line.id,
        event_type=event_type,
        field_name=field,
        old_value=_audit_value(old_value),
        new_value=_audit_value(new_value),
        actor_user_id=user.id,
        actor_name=user.full_name,
        actor_role=user.role.value if hasattr(user.role, "value") else str(user.role),
    ))


def _active_lines(db, order_id: int) -> list[MissionOrderLine]:
    return list(db.scalars(select(MissionOrderLine).where(
        MissionOrderLine.mission_order_id == order_id,
        MissionOrderLine.status == "ACTIVE",
    ).order_by(MissionOrderLine.travel_date, MissionOrderLine.id)).all())


def _all_lines_approved(lines: list[MissionOrderLine]) -> bool:
    return bool(lines) and all(line.validation_status == "APPROVED" for line in lines)


def _scoped_orders_query(db, user: User):
    scope = get_user_data_scope(user)
    query = select(MissionOrder)
    if scope.region:
        query = query.where(region_scope_condition(MissionOrder.agency_name, scope.region))
    custom_condition = custom_agency_name_scope_condition(MissionOrder.agency_name, scope)
    if custom_condition is not None:
        query = query.where(custom_condition)
    if scope.role == UserRole.AGENCY_MANAGER:
        agency = db.get(Agency, scope.agency_id) if scope.agency_id else None
        query = query.where(MissionOrder.agency_id == scope.agency_id) if agency else query.where(False)
    elif scope.role == UserRole.PORTFOLIO_MANAGER:
        identity = normalized_agent_name_key(user.full_name)
        if user.agent_id:
            query = query.where(or_(MissionOrder.agent_id == user.agent_id, and_(MissionOrder.agent_id.is_(None), MissionOrder.normalized_gp_name == identity, MissionOrder.agency_id == user.agency_id)))
        else:
            query = query.where(MissionOrder.normalized_gp_name == identity)
    return query


def _scoped_matricule_agent_ids(db, user: User) -> set[int] | None:
    """Return the agents visible to a caller, or ``None`` for global scope.

    Matricule mappings are operational data: a custom profile must narrow
    them just as it narrows mission orders, reports and exports.
    """
    scope = get_user_data_scope(user)
    query = select(Agent.id).join(Agency, Agency.id == Agent.agency_id)
    restricted = False
    if scope.region:
        query = query.where(region_scope_condition(Agency.name, scope.region))
        restricted = True
    custom_condition = custom_agency_name_scope_condition(Agency.name, scope)
    if custom_condition is not None:
        query = query.where(custom_condition)
        restricted = True
    if scope.role == UserRole.AGENCY_MANAGER:
        query = query.where(Agent.agency_id == scope.agency_id) if scope.agency_id else query.where(False)
        restricted = True
    elif scope.role == UserRole.PORTFOLIO_MANAGER:
        query = query.where(Agent.id == scope.agent_id) if scope.agent_id else query.where(False)
        restricted = True
    return set(db.scalars(query).all()) if restricted else None


def _order_payload(db, order: MissionOrder) -> dict:
    lines = db.scalars(select(MissionOrderLine).where(MissionOrderLine.mission_order_id == order.id).order_by(MissionOrderLine.travel_date, MissionOrderLine.id)).all()
    complete, missing, mapping = order_completeness(db, order, [line for line in lines if line.status == "ACTIVE"])
    active_lines = [line for line in lines if line.status == "ACTIVE"]
    pending_validation = [line.id for line in active_lines if line.validation_status != "APPROVED"]
    return {
        "id": order.id,
        "gp_name": order.gp_name,
        "agency_name": order.agency_name,
        "agency_id": order.agency_id,
        "agent_id": order.agent_id,
        "matricule": mapping.matricule if mapping and mapping.status == "MATCHED" else None,
        "matricule_status": mapping.status if mapping else "MISSING",
        "week_start": order.week_start,
        "status": order.status,
        "version": order.version,
        "generated_at": order.generated_at,
        "download_available": complete and not pending_validation and order.status != "CANCELLED",
        "complete": complete,
        "missing": missing,
        "pending_validation_line_ids": pending_validation,
        "all_lines_approved": not pending_validation and bool(active_lines),
        "lines": [
            {"id": line.id, "planning_action_id": line.planning_action_id, "travel_date": line.travel_date, "client_name": line.client_name, "travel_address": line.travel_address, "governorate_code": line.governorate_code, "delegation_code": line.delegation_code, "client_phone": line.client_phone, "visit_reason": line.visit_reason, "action_type": line.action_type, "visit_type": line.visit_type, "validation_status": line.validation_status, "validated_by_user_id": line.validated_by_user_id, "validated_by_role": line.validated_by_role, "validated_at": line.validated_at, "validation_comment": line.validation_comment, "status": line.status}
            for line in lines
        ],
    }


@router.get("")
def list_mission_orders(
    status: str | None = None,
    agency: str | None = None,
    gp: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db=Depends(get_db),
    user: User = Depends(require_non_support_user),
):
    query = _scoped_orders_query(db, user)
    if status:
        query = query.where(MissionOrder.status == status)
    if agency:
        query = query.where(MissionOrder.agency_name == agency)
    if gp:
        query = query.where(MissionOrder.gp_name.ilike(f"%{gp.strip()}%"))
    if date_from:
        query = query.where(MissionOrder.week_start >= date_from)
    if date_to:
        query = query.where(MissionOrder.week_start <= date_to)
    orders = db.scalars(query.order_by(MissionOrder.week_start.desc(), MissionOrder.id.desc())).all()
    return {"items": [_order_payload(db, order) for order in orders], "total": len(orders)}


@router.get("/matricules/report")
def get_matricules_report(db=Depends(get_db), user: User = Depends(require_non_support_user)):
    return mapping_report(db, agent_ids=_scoped_matricule_agent_ids(db, user))


@router.get("/{order_id}")
def get_mission_order(order_id: int, db=Depends(get_db), user: User = Depends(require_non_support_user)):
    order = db.scalar(_scoped_orders_query(db, user).where(MissionOrder.id == order_id))
    if order is None:
        raise HTTPException(404, detail={"code": "mission_order_not_found", "message": "Ordre de mission introuvable"})
    return _order_payload(db, order)


@router.patch("/{order_id}/complete")
def complete_mission_order(
    order_id: int,
    payload: MissionOrderCompletion,
    db=Depends(get_db),
    user: User = Depends(require_non_support_user),
):
    """Fill only missing travel data on a draft within the caller's scope."""
    order = db.scalar(_scoped_orders_query(db, user).where(MissionOrder.id == order_id))
    if order is None:
        raise HTTPException(404, detail={"code": "mission_order_not_found", "message": "Ordre de mission introuvable"})
    if order.status != "DRAFT":
        raise HTTPException(409, detail={"code": "mission_order_locked", "message": "Un ordre validé ou annulé ne peut pas être modifié"})

    lines = {line.id: line for line in db.scalars(select(MissionOrderLine).where(MissionOrderLine.mission_order_id == order.id)).all()}
    for update in payload.lines:
        line = lines.get(update.id)
        if line is None or line.status != "ACTIVE":
            raise HTTPException(404, detail={"code": "mission_order_line_not_found", "message": "Ligne de déplacement introuvable"})
        values = update.model_dump(exclude_unset=True, exclude={"id"})
        for field, value in values.items():
            if value is None:
                continue
            current = getattr(line, field)
            if current not in (None, "") and current != value:
                raise HTTPException(409, detail={"code": "mission_order_field_already_set", "message": f"Le champ {field} est déjà renseigné; il n'est pas écrasé automatiquement."})
            new_value = value.strip() if isinstance(value, str) else value
            setattr(line, field, new_value)
            _add_line_audit(db, line, user, "EDIT", field, current, new_value)
            if field in IMPORTANT_LINE_FIELDS and line.validation_status != "PENDING":
                _add_line_audit(db, line, user, "VALIDATION_RESET", "validation_status", line.validation_status, "PENDING")
                line.validation_status = "PENDING"
                line.validated_by_user_id = None
                line.validated_by_role = None
                line.validated_at = None
                line.validation_comment = None
        if line.visit_reason and line.visit_reason not in MISSION_VISIT_REASON_SET:
            raise HTTPException(422, detail={"code": "invalid_visit_reason", "message": "Le motif du déplacement est invalide"})
        action = db.get(PlanningAction, line.planning_action_id)
        if action is not None:
            for field in ("travel_address", "governorate_code", "delegation_code", "client_phone", "visit_reason"):
                setattr(action, field, getattr(line, field))
    complete, missing, _ = order_completeness(db, order)
    order.generated_file_path = None
    order.generated_at = None
    db.commit()
    result = _order_payload(db, order)
    result["complete"] = complete
    result["missing"] = missing
    return result


@router.patch("/{order_id}/lines/{line_id}")
def update_mission_order_line(
    order_id: int,
    line_id: int,
    payload: MissionOrderLineUpdate,
    db=Depends(get_db),
    user: User = Depends(require_non_support_user),
):
    order = db.scalar(_scoped_orders_query(db, user).where(MissionOrder.id == order_id))
    if order is None:
        raise HTTPException(404, detail={"code": "mission_order_not_found", "message": "Ordre de mission introuvable"})
    if order.status == "CANCELLED":
        raise HTTPException(409, detail={"code": "mission_order_cancelled", "message": "Cet ordre de mission est annulé"})
    line = db.scalar(select(MissionOrderLine).where(
        MissionOrderLine.id == line_id,
        MissionOrderLine.mission_order_id == order.id,
        MissionOrderLine.status == "ACTIVE",
    ))
    if line is None:
        raise HTTPException(404, detail={"code": "mission_order_line_not_found", "message": "Mission introuvable"})
    values = payload.model_dump(exclude_unset=True)
    if not values:
        return _order_payload(db, order)
    action = db.get(PlanningAction, line.planning_action_id)
    changed_important = False
    for field, raw_value in values.items():
        value = raw_value.strip() if isinstance(raw_value, str) else raw_value
        old_value = getattr(line, field)
        if old_value == value:
            continue
        setattr(line, field, value)
        _add_line_audit(db, line, user, "EDIT", field, old_value, value)
        changed_important = changed_important or field in IMPORTANT_LINE_FIELDS
        if action is not None:
            action_field = "action_date" if field == "travel_date" else field
            if hasattr(action, action_field):
                setattr(action, action_field, value)
    if changed_important and line.validation_status != "PENDING":
        _add_line_audit(db, line, user, "VALIDATION_RESET", "validation_status", line.validation_status, "PENDING")
        line.validation_status = "PENDING"
        line.validated_by_user_id = None
        line.validated_by_role = None
        line.validated_at = None
        line.validation_comment = None
    order.generated_file_path = None
    order.generated_at = None
    order.status = "DRAFT"
    db.commit()
    return _order_payload(db, order)


@router.post("/{order_id}/lines/{line_id}/validation")
def validate_mission_order_line(
    order_id: int,
    line_id: int,
    payload: MissionOrderLineDecision,
    db=Depends(get_db),
    user: User = Depends(require_roles(list(APPROVER_ROLES))),
):
    order = db.scalar(_scoped_orders_query(db, user).where(MissionOrder.id == order_id))
    if order is None:
        raise HTTPException(404, detail={"code": "mission_order_not_found", "message": "Ordre de mission introuvable"})
    line = db.scalar(select(MissionOrderLine).where(
        MissionOrderLine.id == line_id,
        MissionOrderLine.mission_order_id == order.id,
        MissionOrderLine.status == "ACTIVE",
    ))
    if line is None:
        raise HTTPException(404, detail={"code": "mission_order_line_not_found", "message": "Mission introuvable"})
    complete, missing, _ = order_completeness(db, order, [line])
    if payload.status == "APPROVED" and not complete:
        raise HTTPException(409, detail={"code": "mission_order_line_incomplete", "message": "La mission est incomplète", "missing": missing})
    previous = line.validation_status
    line.validation_status = payload.status
    line.validated_by_user_id = user.id
    line.validated_by_role = user.role.value if hasattr(user.role, "value") else str(user.role)
    line.validated_at = datetime.now()
    line.validation_comment = payload.comment.strip() if payload.comment else None
    _add_line_audit(db, line, user, "VALIDATION" if payload.status == "APPROVED" else "REJECTION", "validation_status", previous, payload.status)
    if payload.comment:
        _add_line_audit(db, line, user, "COMMENT", "validation_comment", None, line.validation_comment)
    order.generated_file_path = None
    order.generated_at = None
    db.commit()
    return _order_payload(db, order)


@router.get("/{order_id}/lines/{line_id}/audit")
def mission_order_line_audit(order_id: int, line_id: int, db=Depends(get_db), user: User = Depends(require_non_support_user)):
    order = db.scalar(_scoped_orders_query(db, user).where(MissionOrder.id == order_id))
    if order is None:
        raise HTTPException(404, detail={"code": "mission_order_not_found", "message": "Ordre de mission introuvable"})
    line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.id == line_id, MissionOrderLine.mission_order_id == order.id))
    if line is None:
        raise HTTPException(404, detail={"code": "mission_order_line_not_found", "message": "Mission introuvable"})
    rows = db.scalars(select(MissionOrderLineAudit).where(
        MissionOrderLineAudit.mission_order_line_id == line.id,
    ).order_by(MissionOrderLineAudit.created_at.desc(), MissionOrderLineAudit.id.desc())).all()
    return {"items": [{
        "id": row.id, "event_type": row.event_type, "field_name": row.field_name,
        "old_value": row.old_value, "new_value": row.new_value,
        "actor_user_id": row.actor_user_id, "actor_name": row.actor_name,
        "actor_role": row.actor_role, "created_at": row.created_at,
    } for row in rows]}


@router.get("/{order_id}/download.docx")
def download_mission_order(order_id: int, db=Depends(get_db), user: User = Depends(require_non_support_user)):
    order = db.scalar(_scoped_orders_query(db, user).where(MissionOrder.id == order_id))
    if order is None:
        raise HTTPException(404, detail={"code": "mission_order_not_found", "message": "Ordre de mission introuvable"})
    if order.status == "CANCELLED":
        raise HTTPException(409, detail={"code": "mission_order_cancelled", "message": "Cet ordre de mission est annulé"})
    active_lines = _active_lines(db, order.id)
    pending = [line.id for line in active_lines if line.validation_status != "APPROVED"]
    if pending:
        raise HTTPException(409, detail={
            "code": "mission_order_validation_required",
            "message": "Toutes les missions doivent être approuvées avant le téléchargement",
            "pending_line_ids": pending,
        })
    if order.status == "VALIDATED":
        if not order.generated_file_path or not Path(order.generated_file_path).is_file():
            raise HTTPException(409, detail={"code": "validated_document_unavailable", "message": "Le document validé n'est plus disponible"})
        target = Path(order.generated_file_path)
    else:
        try:
            target = persist_generated_document(db, order)
            db.commit()
        except (FileNotFoundError, ValueError) as exc:
            db.rollback()
            raise HTTPException(409, detail={"code": "mission_order_incomplete", "message": str(exc)}) from exc
    week = db.scalar(select(PlanningWeek).where(PlanningWeek.week_start == order.week_start))
    week_end = week.week_end if week else order.week_start + timedelta(days=6)
    filename = f"Ordres_Mission_Semaine_{order.week_start}_{week_end}_v{order.version}.docx"
    data = make_mission_order_document_standalone(target.read_bytes())
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/matricules/reconcile")
def reconcile_matricules(db=Depends(get_db), user: User = Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN]))):
    report = reconcile_agent_matricules(db, agent_ids=_scoped_matricule_agent_ids(db, user))
    db.commit()
    return report


@router.put("/matricules/{mapping_id}")
def correct_matricule(mapping_id: int, payload: MatriculeCorrection, db=Depends(get_db), user: User = Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN]))):
    mapping = db.get(AgentMatricule, mapping_id)
    if mapping is None:
        raise HTTPException(404, detail={"code": "matricule_mapping_not_found", "message": "Correspondance introuvable"})
    agent_ids = _scoped_matricule_agent_ids(db, user)
    if agent_ids is not None and mapping.agent_id not in agent_ids:
        raise HTTPException(404, detail={"code": "matricule_mapping_not_found", "message": "Correspondance introuvable"})
    mapping.matricule = payload.matricule.strip()
    mapping.status = "MATCHED"
    mapping.anomaly = "Correction manuelle autorisée"
    for order in db.scalars(select(MissionOrder).where(MissionOrder.agent_id == mapping.agent_id, MissionOrder.status == "DRAFT")).all():
        order.generated_file_path = None
        order.generated_at = None
    db.commit()
    return {"id": mapping.id, "agent_id": mapping.agent_id, "matricule": mapping.matricule, "status": mapping.status}
