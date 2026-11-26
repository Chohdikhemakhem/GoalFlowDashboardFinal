from datetime import date, datetime, time as time_type, timedelta
from decimal import Decimal
from io import BytesIO
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from sqlalchemy import Integer, String, case, cast, desc, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.api.deps import get_current_user, get_db, pagination, require_module_visible, require_non_support_user, require_roles
from app.models.entities import Agency, Agent, ImportBatch, LoanRaw, User
from app.models.enums import UserRole
from app.models.planning_entities import MissionOrder, MissionOrderLine, MissionOrderLineAudit, PlanningAction, PlanningAlert, PlanningAlertSettings, PlanningCalendarEntry, PlanningItem, PlanningRuleAudit, PlanningRuleConfig, PlanningScheduleEvent, PlanningVisitExpectation, PlanningWeek, PlanningWeekItem
from app.schemas.planning import PlanningActionCreate, PlanningActionUpdate, PlanningGenerateRequest, PlanningRulesUpdate, ProspectionCreate, ProspectionUpdate
from app.services.planning.config import create_config_version, ensure_default_config, resolve_config
from app.services.planning.generator import generate_planning
from app.services.planning.queries import scoped_actions_query, scoped_items_query
from app.services.planning.rule_scenarios import run_rule_scenarios
from app.services.planning.weekly import TUNIS, attach_post_disbursement_expectations, ensure_week, is_working_day, week_config, week_end_for, week_item_from_planning_item, week_start_for
from app.services.agent_identity import normalized_agent_name_expression, normalized_agent_name_key
from app.services.data_scope import custom_agency_name_scope_condition, get_user_data_scope, region_scope_condition
from app.services.portfolio_identity import user_portfolio_identity_key
from app.services.agent_identity import normalized_agent_name_expression
from app.api.v1.metrics import _latest_current_batch
from app.services.committee_access import normalize_committee_historical_request
from app.services.geography import geography_payload
from app.services.mission_orders import MISSION_VISIT_REASONS, TRAVEL_ACTION_TYPES, ensure_mission_order_line, is_travel_action, mission_location, validate_visit_reason
from app.services.planning.visit_expectations import sync_post_disbursement_action

router = APIRouter(
    prefix="/planning",
    tags=["planning"],
    dependencies=[Depends(require_module_visible("planning"))],
)

PLANNING_SIGNALS = frozenset({
    "NOUVEAU_DOSSIER",
    "NOUVEAU_PAR30",
    "NOUVEAU_PAR60",
    "NOUVEAU_PAR90",
    "RISQUE_BASCULEMENT_PAR30",
    "AGGRAVATION_DPD",
    "SORTIE_PAR",
    "ABSENT_DERNIER_MCR",
    "VISITE_POST_DECAISSEMENT",
    "SCHEDULE_DUE_TODAY",
})

ACTION_CREATOR_ROLES = [
    UserRole.SUPER_ADMIN,
    UserRole.ADMIN,
    UserRole.REGIONAL_MANAGER_NORD,
    UserRole.REGIONAL_MANAGER_SUD,
    UserRole.AGENCY_MANAGER,
    UserRole.PORTFOLIO_MANAGER,
]
PROSPECTION_ACTION_TYPES = frozenset({"CONTACTER", "VISITER"})


def _latest_comparison_batch(db: Session, user: User):
    if user.role == UserRole.COMMITTEE_MEMBER:
        try:
            _, _, batch = normalize_committee_historical_request(db, user, None, None)
        except ValueError:
            return None
        return batch
    return _latest_current_batch(db)


def _raw_scope_filters(db: Session, user: User):
    scope = get_user_data_scope(user)
    filters = []
    regional = region_scope_condition(LoanRaw.agency_name, scope.region)
    if regional is not None:
        filters.append(regional)
    custom_profile_condition = custom_agency_name_scope_condition(LoanRaw.agency_name, scope)
    if custom_profile_condition is not None:
        filters.append(custom_profile_condition)
    if scope.role == UserRole.AGENCY_MANAGER:
        agency = db.get(Agency, scope.agency_id) if scope.agency_id else None
        filters.append(LoanRaw.agency_name == agency.name if agency else False)
    elif scope.role == UserRole.PORTFOLIO_MANAGER:
        identity = user_portfolio_identity_key(db, user)
        filters.append(
            normalized_agent_name_expression(LoanRaw.agent_name) == identity
            if identity
            else False
        )
    return filters


def _metric_delta(reference, current):
    if reference is None or current is None:
        return {"reference": reference, "current": current, "delta": None, "delta_pct": None}
    reference_value = Decimal(str(reference))
    current_value = Decimal(str(current))
    delta = current_value - reference_value
    delta_pct = (delta / reference_value * Decimal("100")) if reference_value else None
    return {
        "reference": reference_value,
        "current": current_value,
        "delta": delta,
        "delta_pct": delta_pct,
    }


def _comparison_for_week(db: Session, user: User, week: PlanningWeek):
    batch = _latest_comparison_batch(db, user)
    reference_query = _week_item_query(db, user).where(
        PlanningWeekItem.week_id == week.id
    )
    reference_columns = [
        func.count(PlanningWeekItem.id).label("credits"),
        func.count(func.distinct(PlanningWeekItem.client_id)).label("clients"),
        func.sum(PlanningWeekItem.start_glp).label("glp"),
        func.count(
            case((PlanningWeekItem.start_dpd > 30, PlanningWeekItem.id))
        ).label("at_risk_credits"),
        func.count(
            func.distinct(
                case(
                    (PlanningWeekItem.start_dpd > 30, PlanningWeekItem.client_id)
                )
            )
        ).label("at_risk_clients"),
        func.coalesce(
            func.sum(
                case(
                    (PlanningWeekItem.start_dpd > 30, PlanningWeekItem.start_glp),
                    else_=0,
                )
            ),
            0,
        ).label("at_risk_glp"),
    ]
    par_bands = (
        ("PAR30", 31, 60),
        ("PAR60", 61, 90),
        ("PAR90", 91, 120),
        ("PAR120", 121, 180),
        ("PAR180", 181, 364),
        ("PAR365+", 365, None),
    )
    for band, lower, upper in par_bands:
        key = band.lower().replace("+", "plus")
        band_condition = PlanningWeekItem.start_par_level == band
        dpd_condition = PlanningWeekItem.start_dpd >= lower
        if upper is not None:
            dpd_condition &= PlanningWeekItem.start_dpd <= upper
        reference_columns.extend((
            func.count(
                case((band_condition, PlanningWeekItem.id))
            ).label(f"{key}_stored_count"),
            func.coalesce(
                func.sum(
                    case((band_condition, PlanningWeekItem.start_glp), else_=0)
                ),
                0,
            ).label(f"{key}_stored_glp"),
            func.count(
                case((dpd_condition, PlanningWeekItem.id))
            ).label(f"{key}_fallback_count"),
            func.coalesce(
                func.sum(
                    case((dpd_condition, PlanningWeekItem.start_glp), else_=0)
                ),
                0,
            ).label(f"{key}_fallback_glp"),
        ))
    for index in range(1, 6):
        reference_columns.append(
            func.count(
                case(
                    (
                        PlanningWeekItem.priority_planned == f"P{index}",
                        PlanningWeekItem.id,
                    )
                )
            ).label(f"p{index}")
        )
    reference_row = db.execute(
        reference_query.with_only_columns(*reference_columns)
    ).mappings().one()
    reference = {
        "credits": reference_row["credits"],
        "clients": reference_row["clients"],
        "glp": (
            Decimal(0)
            if reference_row["credits"] == 0
            else Decimal(str(reference_row["glp"]))
            if reference_row["glp"] is not None
            else None
        ),
        "at_risk_credits": reference_row["at_risk_credits"],
        "at_risk_clients": reference_row["at_risk_clients"],
        "at_risk_glp": Decimal(str(reference_row["at_risk_glp"])),
    }
    for band, _lower, _upper in par_bands:
        key = band.lower().replace("+", "plus")
        use_stored = reference_row[f"{key}_stored_count"] > 0
        reference[f"{key}_credits"] = reference_row[
            f"{key}_{'stored' if use_stored else 'fallback'}_count"
        ]
        reference[f"{key}_glp"] = Decimal(str(reference_row[
            f"{key}_{'stored' if use_stored else 'fallback'}_glp"
        ]))
    for index in range(1, 6):
        reference[f"p{index}"] = reference_row[f"p{index}"]
    reference["priority_p1_p2"] = reference["p1"] + reference["p2"]
    current = None
    current_by_dao = {}
    current_by_agency = {}
    if batch is not None:
        exposure = (
            func.coalesce(LoanRaw.principal_outstanding, 0)
            + func.coalesce(LoanRaw.principal_due, 0)
        )
        risk_condition = LoanRaw.days_overdue > 30
        raw_filters = _raw_scope_filters(db, user)
        row = db.execute(
            select(
                func.count(LoanRaw.id),
                func.count(func.distinct(LoanRaw.client_id)),
                func.coalesce(func.sum(exposure), 0),
                func.count(case((risk_condition, LoanRaw.id), else_=None)),
                func.count(func.distinct(case((risk_condition, LoanRaw.client_id), else_=None))),
                func.coalesce(func.sum(case((risk_condition, exposure), else_=0)), 0),
            ).where(
                LoanRaw.import_batch_id == batch.id,
                *raw_filters,
            )
        ).one()
        current = {
            "credits": row[0],
            "clients": row[1],
            "glp": Decimal(str(row[2])),
            "at_risk_credits": row[3],
            "at_risk_clients": row[4],
            "at_risk_glp": Decimal(str(row[5])),
        }
        current_planning = scoped_items_query(db, user).where(
            PlanningItem.snapshot_date == batch.snapshot_date,
            PlanningItem.import_batch_id == batch.id,
        )
        current_plan_groups = list(db.execute(
            current_planning.with_only_columns(
                PlanningItem.par_level,
                func.count(PlanningItem.id),
                func.coalesce(func.sum(PlanningItem.glp), 0),
            ).group_by(PlanningItem.par_level)
        ))
        current_plan_count = sum(group[1] for group in current_plan_groups)
        current_plan_complete = current_plan_count == current["credits"]
        if current_plan_complete:
            for par_level, count, amount in current_plan_groups:
                if par_level:
                    key = par_level.lower().replace("+", "plus")
                    current[f"{key}_credits"] = count
                    current[f"{key}_glp"] = Decimal(str(amount))
        for priority, count in (
            db.execute(
            current_planning.with_only_columns(
                PlanningItem.priority,
                func.count(PlanningItem.id),
            ).group_by(PlanningItem.priority)
            ) if current_plan_complete else []
        ):
            if priority:
                current[priority.lower()] = count
        if current_plan_complete:
            for priority in ("p1", "p2", "p3", "p4", "p5"):
                current.setdefault(priority, 0)
            current["priority_p1_p2"] = current["p1"] + current["p2"]
        for agency_name, agent_name, credits, clients, glp, risk_glp in db.execute(
            select(
                LoanRaw.agency_name,
                LoanRaw.agent_name,
                func.count(LoanRaw.id),
                func.count(func.distinct(LoanRaw.client_id)),
                func.coalesce(func.sum(exposure), 0),
                func.coalesce(func.sum(case((risk_condition, exposure), else_=0)), 0),
            ).where(
                LoanRaw.import_batch_id == batch.id,
                *raw_filters,
            ).group_by(LoanRaw.agency_name, LoanRaw.agent_name)
        ):
            current_by_dao[(agent_name, agency_name)] = {
                "credits": credits, "clients": clients,
                "glp": Decimal(str(glp)), "at_risk_glp": Decimal(str(risk_glp)),
            }
        for agency_name, credits, clients, glp, risk_glp in db.execute(
            select(
                LoanRaw.agency_name,
                func.count(LoanRaw.id),
                func.count(func.distinct(LoanRaw.client_id)),
                func.coalesce(func.sum(exposure), 0),
                func.coalesce(func.sum(case((risk_condition, exposure), else_=0)), 0),
            ).where(
                LoanRaw.import_batch_id == batch.id,
                *raw_filters,
            ).group_by(LoanRaw.agency_name)
        ):
            current_by_agency[agency_name] = {
                "credits": credits, "clients": clients,
                "glp": Decimal(str(glp)), "at_risk_glp": Decimal(str(risk_glp)),
            }
    metrics = {
        key: _metric_delta(value, current.get(key) if current is not None else None)
        for key, value in reference.items()
    }
    reference_by_dao = {
        (agent_name, agency_name): {
            "credits": credits,
            "clients": clients,
            "glp": Decimal(str(glp)),
            "at_risk_glp": Decimal(str(risk_glp)),
        }
        for agent_name, agency_name, credits, clients, glp, risk_glp in db.execute(
            reference_query.with_only_columns(
                PlanningWeekItem.agent_name,
                PlanningWeekItem.agency_name,
                func.count(PlanningWeekItem.id),
                func.count(func.distinct(PlanningWeekItem.client_id)),
                func.coalesce(func.sum(PlanningWeekItem.start_glp), 0),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                PlanningWeekItem.start_dpd > 30,
                                PlanningWeekItem.start_glp,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
            ).group_by(PlanningWeekItem.agent_name, PlanningWeekItem.agency_name)
        )
    }
    reference_by_agency = {
        agency_name: {
            "credits": credits,
            "clients": clients,
            "glp": Decimal(str(glp)),
            "at_risk_glp": Decimal(str(risk_glp)),
        }
        for agency_name, credits, clients, glp, risk_glp in db.execute(
            reference_query.with_only_columns(
                PlanningWeekItem.agency_name,
                func.count(PlanningWeekItem.id),
                func.count(func.distinct(PlanningWeekItem.client_id)),
                func.coalesce(func.sum(PlanningWeekItem.start_glp), 0),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                PlanningWeekItem.start_dpd > 30,
                                PlanningWeekItem.start_glp,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
            ).group_by(PlanningWeekItem.agency_name)
        )
    }

    def group_deltas(reference_groups, current_groups, key_builder):
        keys = set(reference_groups)
        if current is not None:
            keys.update(current_groups)
        return [
            {
                **key_builder(key),
                "metrics": {
                    metric: _metric_delta(
                        reference_groups.get(key, {}).get(metric, 0),
                        current_groups.get(key, {}).get(metric) if current is not None else None,
                    )
                    for metric in ("credits", "clients", "glp", "at_risk_glp")
                },
            }
            for key in sorted(keys, key=lambda value: str(value))
        ]

    return {
        "reference": {
            "snapshot_date": week.baseline_snapshot_date,
            "batch_id": week.baseline_import_batch_id,
        },
        "current": {
            "snapshot_date": batch.snapshot_date if batch else None,
            "batch_id": batch.id if batch else None,
            "available": batch is not None,
        },
        "same_snapshot_date": bool(batch and batch.snapshot_date == week.baseline_snapshot_date),
        "perimeter": {
            "reference_credits": reference["credits"],
            "current_credits": current["credits"] if current is not None else None,
            "reference_clients": reference["clients"],
            "current_clients": current["clients"] if current is not None else None,
        },
        "metrics": metrics,
        "by_dao": group_deltas(
            reference_by_dao,
            current_by_dao,
            lambda key: {"dao": key[0], "agency": key[1]},
        ),
        "by_agency": group_deltas(
            reference_by_agency,
            current_by_agency,
            lambda key: {"agency": key},
        ),
    }


def _latest_mcr_by_contract(db: Session, user: User, contract_nos):
    if not contract_nos:
        return {}
    batch = _latest_comparison_batch(db, user)
    if batch is None:
        return {}
    rows = db.scalars(
        select(LoanRaw).where(
            LoanRaw.import_batch_id == batch.id,
            LoanRaw.contract_no.in_(contract_nos),
            *_raw_scope_filters(db, user),
        )
    ).all()
    current_planning = db.scalars(
        scoped_items_query(db, user).where(
            PlanningItem.snapshot_date == batch.snapshot_date,
            PlanningItem.import_batch_id == batch.id,
            PlanningItem.contract_no.in_(contract_nos),
        )
    ).all()
    planning_by_contract = {item.contract_no: item for item in current_planning}
    return {
        row.contract_no: {
            "snapshot_date": batch.snapshot_date,
            "batch_id": batch.id,
            "glp": Decimal(row.principal_outstanding or 0) + Decimal(row.principal_due or 0),
            "dpd": row.days_overdue,
            "client_id": row.client_id,
            "par_level": planning_by_contract.get(row.contract_no).par_level
            if planning_by_contract.get(row.contract_no)
            else None,
            "priority": planning_by_contract.get(row.contract_no).priority
            if planning_by_contract.get(row.contract_no)
            else None,
            "score": planning_by_contract.get(row.contract_no).final_score
            if planning_by_contract.get(row.contract_no)
            else None,
        }
        for row in rows
    }


def _with_latest_mcr(item, latest):
    result = _item(item)
    current = latest.get(item.contract_no)
    result["latest_mcr"] = current
    if current is not None:
        result["comparison"] = {
            "glp": _metric_delta(item.glp, current["glp"]),
            "dpd": _metric_delta(item.dpd, current["dpd"]),
            "score": _metric_delta(item.final_score, current["score"]),
        }
    else:
        result["comparison"] = {
            "glp": _metric_delta(item.glp, None),
            "dpd": _metric_delta(item.dpd, None),
            "score": _metric_delta(item.final_score, None),
        }
    return result


def _week_item_with_latest_mcr(item, latest):
    result = _week_item(item)
    current = latest.get(item.contract_no)
    result["latest_mcr"] = current
    result["comparison"] = {
        "glp": _metric_delta(item.start_glp, current.get("glp") if current else None),
        "dpd": _metric_delta(item.start_dpd, current.get("dpd") if current else None),
        "score": _metric_delta(
            item.final_score_planned,
            current.get("score") if current else None,
        ),
    }
    return result


def _comparison_batch_meta(db: Session, user: User):
    batch = _latest_comparison_batch(db, user)
    return {
        "snapshot_date": batch.snapshot_date if batch else None,
        "batch_id": batch.id if batch else None,
        "available": batch is not None,
    }


def _get_scoped_item(db, user, contract_no: str, snapshot_date: date):
    item = db.scalar(scoped_items_query(db, user).where(PlanningItem.contract_no == contract_no, PlanningItem.snapshot_date == snapshot_date))
    if item is None:
        raise HTTPException(404, detail={"code":"planning_item_not_found","message":"Dossier introuvable"})
    return item


def _item(item):
    signals = [signal for signal in (item.signals or []) if signal in PLANNING_SIGNALS]
    reasons = [reason for reason in (item.risk_reasons or []) if not str(reason.get("code", "")).startswith("EXIT_RULE")]
    return {"id":item.id,"snapshot_date":item.snapshot_date,"contract_no":item.contract_no,"client_id":item.client_id,"client_name":item.client_name,"agency_name":item.agency_name,"agent_name":item.agent_name,"region":item.region,"dpd":item.dpd,"glp":item.glp,"total_due":item.total_due,"total_scheduled":item.total_scheduled,"par_level":item.par_level,"dpd_evolution":item.dpd_evolution,"glp_evolution":item.glp_evolution,"previous_snapshot_date":item.previous_snapshot_date,"signals":signals,"risk_score":item.risk_score,"final_score":item.final_score,"score_breakdown":item.score_breakdown or {},"priority":item.priority,"risk_reasons":reasons,"recommended_action":item.recommended_action,"status":item.status,"is_planning_eligible":item.is_planning_eligible,"planning_exclusion_reason":item.planning_exclusion_reason,"rules_version_id":item.rules_version_id,"source_data":item.source_data or {}}


def _filters(query, *, snapshot_date=None, region=None, agency=None, dao=None, priority=None, par_level=None, status=None, signal=None, search=None):
    query=query.where(PlanningItem.is_planning_eligible.is_(True))
    if snapshot_date: query=query.where(PlanningItem.snapshot_date == snapshot_date)
    if region and region not in {"NORD", "SUD"}:
        raise HTTPException(422,detail={"code":"invalid_region","message":"La région doit être NORD ou SUD"})
    if region in {"NORD", "SUD"}: query=query.where(PlanningItem.region == region)
    if agency: query=query.where(PlanningItem.agency_name == agency)
    if dao: query=query.where(PlanningItem.agent_name == dao)
    if priority: query=query.where(PlanningItem.priority == priority)
    if par_level: query=query.where(PlanningItem.par_level == par_level)
    if status: query=query.where(PlanningItem.status == status)
    if signal:
        if signal not in PLANNING_SIGNALS:
            raise HTTPException(422, detail={"code": "invalid_signal", "message": "Signal de planning non reconnu"})
        query=query.where(PlanningItem.signals.cast(String).ilike(f'%"{signal}"%'))
    if search:
        term=f"%{search.strip()}%"
        query=query.where(or_(PlanningItem.contract_no.ilike(term),PlanningItem.client_name.ilike(term),PlanningItem.client_id.ilike(term)))
    return query


def _filter_values(value):
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def _dashboard_for_snapshot(db: Session, user: User, snapshot_date: date):
    """Build the legacy snapshot dashboard using database aggregates.

    The previous implementation materialised the complete snapshot and its
    previous snapshot as ORM objects before calculating the same aggregates in
    Python.  Keeping the expressions here equivalent avoids changing the
    dashboard contract while transferring only grouped/aggregated rows.
    """
    base = scoped_items_query(db, user).where(PlanningItem.snapshot_date == snapshot_date, PlanningItem.is_planning_eligible.is_(True))
    glp = func.coalesce(PlanningItem.glp, 0)
    dpd = func.coalesce(PlanningItem.dpd, 0)
    summary = db.execute(base.with_only_columns(
        func.count(PlanningItem.id).label("credits"),
        func.coalesce(func.sum(glp), 0).label("glp"),
        func.coalesce(func.sum(case((dpd > 30, glp), else_=0)), 0).label("glp_at_risk"),
        func.count(case((PlanningItem.priority == "P1", PlanningItem.id))).label("p1"),
        func.count(case((cast(PlanningItem.signals, String).like('%"NOUVEAU_PAR30"%'), PlanningItem.id))).label("new_par30"),
        func.count(case((cast(PlanningItem.signals, String).like('%"RISQUE_BASCULEMENT_PAR30"%'), PlanningItem.id))).label("par30_transition_risk"),
    )).mappings().one()
    total = Decimal(str(summary["glp"]))
    kpis = {
        "credits": summary["credits"],
        "glp": total,
        "glp_at_risk": Decimal(str(summary["glp_at_risk"])),
        "priority_count": summary["p1"],
        "new_par30": summary["new_par30"],
        "par30_transition_risk": summary["par30_transition_risk"],
    }
    par_conditions = {
        "PAR30": ((PlanningItem.par_level == "PAR30") | ((PlanningItem.dpd >= 31) & (PlanningItem.dpd <= 60))),
        "PAR60": PlanningItem.par_level == "PAR60",
        "PAR90": PlanningItem.par_level == "PAR90",
        "PAR120": PlanningItem.par_level == "PAR120",
        "PAR180": PlanningItem.par_level == "PAR180",
        "PAR365+": PlanningItem.par_level == "PAR365+",
    }
    for band, condition in par_conditions.items():
        amount = db.scalar(base.where(condition).with_only_columns(func.coalesce(func.sum(glp), 0))) or 0
        amount = Decimal(str(amount))
        key = band.lower().replace("+", "plus")
        kpis[f"{key}_glp"] = amount
        kpis[f"{key}_pct"] = float(amount / total * 100) if total else None

    priority_counts = dict(db.execute(
        base.with_only_columns(PlanningItem.priority, func.count(PlanningItem.id)).group_by(PlanningItem.priority)
    ).all())
    priorities = {f"P{i}": priority_counts.get(f"P{i}", 0) for i in range(1, 6)}
    par_distribution = []
    for level in ("PREVENTIF", "EARLY_WARNING", "EARLY_PAR", "PAR30", "PAR60", "PAR90", "PAR120", "PAR180", "PAR365+"):
        amount = db.scalar(base.where(PlanningItem.par_level == level).with_only_columns(func.coalesce(func.sum(glp), 0))) or 0
        par_distribution.append({"par_level": level, "glp": float(amount)})

    dao_rows = []
    for first_id, agent_name, agency_name, credits, dao_glp, par30, par60, par90, p1, p2, p3 in db.execute(
        base.with_only_columns(
            func.min(PlanningItem.id), PlanningItem.agent_name, PlanningItem.agency_name,
            func.count(PlanningItem.id), func.coalesce(func.sum(glp), 0),
            func.coalesce(func.sum(case((PlanningItem.dpd >= 31, glp), else_=0)), 0),
            func.coalesce(func.sum(case((PlanningItem.dpd >= 61, glp), else_=0)), 0),
            func.coalesce(func.sum(case((PlanningItem.dpd >= 91, glp), else_=0)), 0),
            func.count(case((PlanningItem.priority == "P1", 1))),
            func.count(case((PlanningItem.priority == "P2", 1))),
            func.count(case((PlanningItem.priority == "P3", 1))),
        ).group_by(PlanningItem.agent_name, PlanningItem.agency_name)
    ):
        dao_rows.append({
            "_first_item_id": first_id, "dao": agent_name, "agency": agency_name,
            "credits": credits, "glp": Decimal(str(dao_glp)),
            "par30": Decimal(str(par30)), "par60": Decimal(str(par60)), "par90": Decimal(str(par90)),
            "p1": p1, "p2": p2, "p3": p3,
        })
    dao_rows.sort(key=lambda row: row["_first_item_id"])
    dao_rows.sort(key=lambda row: row["par30"], reverse=True)
    for row in dao_rows:
        del row["_first_item_id"]

    batch = db.scalar(select(ImportBatch).where(ImportBatch.snapshot_date == snapshot_date)
                      .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc()).limit(1))
    previous_date = db.scalar(select(func.max(PlanningItem.snapshot_date)).where(PlanningItem.snapshot_date < snapshot_date))
    actions_previous = improved_count = promises_kept = promises_not_kept = 0
    if previous_date is not None:
        previous_scope = scoped_items_query(db, user).where(PlanningItem.snapshot_date == previous_date)
        current_scope = base
        previous_ids = previous_scope.with_only_columns(PlanningItem.id)
        action_filter = PlanningAction.planning_item_id.in_(previous_ids)
        actions_previous = db.scalar(select(func.count(PlanningAction.id)).where(action_filter)) or 0
        acted_contracts = select(PlanningAction.contract_no).where(action_filter).distinct().subquery()
        previous_contracts = previous_scope.with_only_columns(PlanningItem.contract_no, PlanningItem.dpd).subquery()
        current_contracts = current_scope.with_only_columns(PlanningItem.contract_no, PlanningItem.dpd).subquery()
        improved_count = db.scalar(select(func.count()).select_from(acted_contracts)
            .join(previous_contracts, previous_contracts.c.contract_no == acted_contracts.c.contract_no)
            .join(current_contracts, current_contracts.c.contract_no == acted_contracts.c.contract_no)
            .where(func.coalesce(current_contracts.c.dpd, 0) < func.coalesce(previous_contracts.c.dpd, 0))) or 0
        promise = aliased(PlanningAction)
        payment = aliased(PlanningAction)
        payment_in_window = select(payment.id).where(
            payment.contract_no == promise.contract_no,
            payment.action_type == "PAIEMENT_EFFECTUE",
            payment.action_date >= promise.action_date,
            payment.action_date <= promise.promise_date,
        ).correlate(promise).exists()
        promises = select(promise.id).where(
            promise.planning_item_id.in_(previous_ids), promise.promise_flag.is_(True), promise.promise_date.is_not(None)
        )
        promises_kept = db.scalar(select(func.count()).select_from(promises.where(payment_in_window).subquery())) or 0
        promises_not_kept = db.scalar(select(func.count()).select_from(promises.where(
            promise.promise_date < snapshot_date, ~payment_in_window
        ).subquery())) or 0
    return {
        "snapshot_date": snapshot_date,
        "kpis": kpis,
        "priorities": [{"priority": key, "count": value} for key, value in priorities.items()],
        "par_distribution": par_distribution,
        "dao": dao_rows,
        "effectiveness": {
            "actions_previous": actions_previous,
            "improved_count": improved_count,
            "improved_rate": improved_count / actions_previous * 100 if actions_previous else None,
            "promises_kept": promises_kept,
            "promises_not_kept": promises_not_kept,
        },
        "source_batch": {
            "id": batch.id, "snapshot_date": batch.snapshot_date, "file_name": batch.file_name,
            "imported_at": batch.imported_at, "rows": summary["credits"],
        } if batch else None,
    }


@router.get("/dashboard")
def dashboard(snapshot_date:date|None=None, week_start:date|None=None, db:Session=Depends(get_db), user:User=Depends(require_non_support_user)):
    if week_start is not None:
        week=db.scalar(select(PlanningWeek).where(PlanningWeek.week_start==week_start))
        if week is None:
            return {"snapshot_date":None,"week_start":week_start,"week":None,"current_snapshot_date":None,"kpis":{},"priorities":[],"par_distribution":[],"dao":[],"effectiveness":{},"source_batch":None,"evolution":[]}
        return _dashboard_for_week(db,user,week)
    if snapshot_date is None: snapshot_date=db.scalar(select(func.max(PlanningItem.snapshot_date)))
    if snapshot_date is None: return {"snapshot_date":None,"kpis":{},"priorities":[],"par_distribution":[],"dao":[],"effectiveness":{},"source_batch":None}
    return _dashboard_for_snapshot(db, user, snapshot_date)


@router.get("/items")
def list_items(snapshot_date:date|None=None, region:str|None=None, agency:str|None=None, dao:str|None=None, priority:str|None=None, par_level_value:str|None=Query(default=None,alias="par_level"), status:str|None=None, signal:str|None=None, search:str|None=None, limit_offset:tuple[int,int]=Depends(pagination), sort:str="score", db:Session=Depends(get_db), user:User=Depends(require_non_support_user)):
    if snapshot_date is None: snapshot_date=db.scalar(select(func.max(PlanningItem.snapshot_date)))
    query=_filters(scoped_items_query(db,user),snapshot_date=snapshot_date,region=region,agency=agency,dao=dao,priority=priority,par_level=par_level_value,status=status,signal=signal,search=search)
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    order=(PlanningItem.final_score.desc(),PlanningItem.priority.asc(),PlanningItem.dpd.desc(),PlanningItem.glp.desc(),PlanningItem.contract_no.asc()) if sort=="score" else (PlanningItem.snapshot_date.desc(),PlanningItem.contract_no.asc())
    limit,offset=limit_offset
    rows=db.scalars(query.order_by(*order).limit(limit).offset(offset)).all()
    latest = _latest_mcr_by_contract(db, user, [row.contract_no for row in rows])
    return {
        "items":[_with_latest_mcr(row,latest) for row in rows],
        "total":total,"limit":limit,"offset":offset,"snapshot_date":snapshot_date,
        "current_mcr":_comparison_batch_meta(db,user),
    }


@router.get("/export.xlsx")
def export_items(snapshot_date:date|None=None,region:str|None=None,agency:str|None=None,dao:str|None=None,priority:str|None=None,par_level_value:str|None=Query(default=None,alias="par_level"),status:str|None=None,signal:str|None=None,search:str|None=None,db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    if snapshot_date is None:snapshot_date=db.scalar(select(func.max(PlanningItem.snapshot_date)))
    rows=db.scalars(_filters(scoped_items_query(db,user),snapshot_date=snapshot_date,region=region,agency=agency,dao=dao,priority=priority,par_level=par_level_value,status=status,signal=signal,search=search).order_by(PlanningItem.final_score.desc())).all()
    wb=Workbook();ws=wb.active;ws.title="Planning DAO"
    ws.append(["Priorité","Client","Contrat","DAO","Agence","DPD","PAR","GLP (DT)","Dû (DT)","Score","Motif","Action recommandée","Statut"])
    for x in rows:ws.append([x.priority,x.client_name,x.contract_no,x.agent_name,x.agency_name,x.dpd,x.par_level,float(x.glp or 0),float(x.total_due or 0),float(x.final_score),"; ".join(r.get("label","") for r in x.risk_reasons or []),x.recommended_action,x.status])
    for col in ws.columns:ws.column_dimensions[col[0].column_letter].width=min(40,max(12,max(len(str(c.value or "")) for c in col)+2))
    buffer=BytesIO();wb.save(buffer);buffer.seek(0)
    return StreamingResponse(buffer,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f"attachment; filename=planning_dao_{snapshot_date or 'latest'}.xlsx"})


@router.get("/items/{contract_no}")
def item_detail(contract_no:str,snapshot_date:date,db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    item=_get_scoped_item(db,user,contract_no,snapshot_date)
    previous=db.scalar(scoped_items_query(db,user).where(PlanningItem.contract_no==contract_no,PlanningItem.snapshot_date<snapshot_date).order_by(PlanningItem.snapshot_date.desc()).limit(1))
    actions=db.scalars(select(PlanningAction).where(PlanningAction.planning_item_id==item.id).order_by(PlanningAction.action_date.desc(),PlanningAction.id.desc())).all()
    latest = _latest_mcr_by_contract(db, user, [contract_no])
    return {**_with_latest_mcr(item,latest),"previous":_item(previous) if previous else None,"actions":[_action(x) for x in actions]}


def _action(x):
    return {"id":x.id,"contract_no":x.contract_no,"client_name":x.client_name,"snapshot_date":x.snapshot_date,"agent_name":x.agent_name,"agency_name":x.agency_name,"action_date":x.action_date,"action_type":x.action_type,"result":x.result,"comment":x.comment,"promise_flag":x.promise_flag,"promise_amount":x.promise_amount,"promise_date":x.promise_date,"next_action":x.next_action,"next_action_date":x.next_action_date,"created_by_user_id":x.created_by_user_id,"created_by_user_name":x.created_by_user_name,"created_at":x.created_at,"travel_address":x.travel_address,"governorate_code":x.governorate_code,"delegation_code":x.delegation_code,"client_phone":x.client_phone,"visit_reason":x.visit_reason,"visit_type":x.visit_type,"prospect_activity":x.prospect_activity,"prospection_object":x.prospection_object,"prospection_description":x.prospection_description,"status":x.status}


MISSION_AUDIT_FIELDS = ("travel_date", "travel_address", "governorate_code", "delegation_code", "client_phone", "action_type", "visit_type")


def _mission_line_state(line: MissionOrderLine | None) -> dict:
    return {field: getattr(line, field) for field in MISSION_AUDIT_FIELDS} if line else {}


def _audit_synced_mission_line(db: Session, line: MissionOrderLine | None, before: dict, user: User) -> None:
    if line is None or not before:
        return
    changed = False
    for field in MISSION_AUDIT_FIELDS:
        old_value = before.get(field)
        new_value = getattr(line, field)
        if old_value == new_value:
            continue
        changed = True
        db.add(MissionOrderLineAudit(
            mission_order_id=line.mission_order_id, mission_order_line_id=line.id,
            event_type="EDIT", field_name=field,
            old_value=old_value.isoformat() if hasattr(old_value, "isoformat") else str(old_value) if old_value is not None else None,
            new_value=new_value.isoformat() if hasattr(new_value, "isoformat") else str(new_value) if new_value is not None else None,
            actor_user_id=user.id, actor_name=user.full_name,
            actor_role=user.role.value if hasattr(user.role, "value") else str(user.role),
        ))
    if changed and line.validation_status != "PENDING":
        db.add(MissionOrderLineAudit(
            mission_order_id=line.mission_order_id, mission_order_line_id=line.id,
            event_type="VALIDATION_RESET", field_name="validation_status",
            old_value=line.validation_status, new_value="PENDING",
            actor_user_id=user.id, actor_name=user.full_name,
            actor_role=user.role.value if hasattr(user.role, "value") else str(user.role),
        ))
        line.validation_status = "PENDING"
        line.validated_by_user_id = None
        line.validated_by_role = None
        line.validated_at = None
        line.validation_comment = None


def _validate_prospection_constraints(user: User, action_type: str, visit_reason: str | None, *, existing_reason: str | None = None) -> None:
    is_prospection = str(visit_reason or "").strip() == "Prospection"
    was_prospection = str(existing_reason or "").strip() == "Prospection"
    if not is_prospection and not was_prospection:
        return
    raise HTTPException(422, detail={"code":"dedicated_prospection_endpoint","message":"Utilisez le sous-module Déplacements de prospection"})


@router.get("/geography")
def planning_geography(db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    return geography_payload(db)


@router.get("/action-rules")
def planning_action_rules(db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    return {"mission_action_types": sorted(TRAVEL_ACTION_TYPES), "mission_visit_reasons": list(MISSION_VISIT_REASONS)}


@router.get("/history/{contract_no}")
def history(contract_no:str,db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    query=scoped_items_query(db,user).where(PlanningItem.contract_no==contract_no).order_by(PlanningItem.snapshot_date.desc())
    rows=db.scalars(query).all()
    actions=db.scalars(scoped_actions_query(db,user).where(PlanningAction.contract_no==contract_no).order_by(PlanningAction.action_date.desc())).all()
    if not rows and not actions: raise HTTPException(404,detail={"code":"planning_item_not_found","message":"Dossier introuvable"})
    return {"items":[_item(x) for x in rows],"actions":[_action(x) for x in actions]}


@router.get("/dao")
def dao_list(snapshot_date:date|None=None,db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    if snapshot_date is None: snapshot_date=db.scalar(select(func.max(PlanningItem.snapshot_date)))
    rows=db.scalars(scoped_items_query(db,user).where(PlanningItem.snapshot_date==snapshot_date)).all() if snapshot_date else []
    summary={}
    for x in rows:
        d=summary.setdefault(x.agent_name,{"dao":x.agent_name,"agency":x.agency_name,"credits":0,"glp":0,"par30":0,"priorities":{}})
        d["credits"]+=1;d["glp"]+=float(x.glp or 0);d["par30"]+=float(x.glp or 0) if x.dpd and x.dpd>30 else 0;d["priorities"][x.priority]=d["priorities"].get(x.priority,0)+1
    return {"snapshot_date":snapshot_date,"items":list(summary.values())}


@router.get("/dao/{dao_name}")
def dao_detail(dao_name:str,snapshot_date:date|None=None,db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    query=scoped_items_query(db,user).where(PlanningItem.agent_name==dao_name)
    if snapshot_date is None:snapshot_date=db.scalar(select(func.max(PlanningItem.snapshot_date)))
    rows=db.scalars(query.where(PlanningItem.snapshot_date==snapshot_date).order_by(PlanningItem.final_score.desc())).all()
    if not rows:raise HTTPException(404,detail={"code":"dao_not_found","message":"DAO introuvable"})
    ids=[x.id for x in rows]
    actions=db.scalars(select(PlanningAction).where(PlanningAction.planning_item_id.in_(ids))).all()
    prioritized=[x for x in rows if x.priority in {"P1","P2","P3"}]
    contacted=sum(a.action_type in {"CONTACTE","VISITE_EFFECTUEE"} for a in actions)
    promises=sum(a.promise_flag for a in actions)
    return {"snapshot_date":snapshot_date,"dao":dao_name,"agency":rows[0].agency_name,"credits":len(rows),"glp":sum(float(x.glp or 0) for x in rows),"par30":sum(float(x.glp or 0) for x in rows if x.dpd and x.dpd>30),"priority_count":len(prioritized),"treatment_rate":sum(bool([a for a in actions if a.planning_item_id==x.id]) for x in prioritized)/len(prioritized)*100 if prioritized else None,"contact_rate":contacted/len(prioritized)*100 if prioritized else None,"promise_rate":promises/contacted*100 if contacted else None,"realization_rate":sum(a.result=="PAIEMENT_EFFECTUE" for a in actions)/promises*100 if promises else None,"items":[_item(x) for x in prioritized]}


@router.post("/actions")
def create_action(payload:PlanningActionCreate,db:Session=Depends(get_db),user:User=Depends(require_roles(ACTION_CREATOR_ROLES))):
    _validate_prospection_constraints(user, payload.action_type, payload.visit_reason)
    if payload.idempotency_key:
        existing = db.scalar(scoped_actions_query(db, user).where(PlanningAction.idempotency_key == payload.idempotency_key))
        if existing is not None:
            response = _action(existing)
            existing_line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == existing.id))
            if existing_line is not None:
                response["mission_order"] = {"id": existing_line.mission_order_id, "line_id": existing_line.id, "created": False}
            return response
    try:
        validated_visit_reason = validate_visit_reason(payload.action_type, payload.visit_reason)
    except ValueError as exc:
        raise HTTPException(422, detail={"code":"invalid_visit_reason","message":str(exc)}) from exc
    mission_data = None
    if is_travel_action(payload.action_type):
        try:
            mission_data = mission_location(db, payload.action_type, payload.governorate_code, payload.delegation_code, payload.client_phone, payload.visit_reason)
        except ValueError as exc:
            raise HTTPException(422, detail={"code":"invalid_mission_location","message":str(exc)}) from exc
        if not str(payload.travel_address or "").strip():
            raise HTTPException(422, detail={"code":"invalid_mission_address","message":"L’adresse du déplacement est obligatoire"})
    item=db.scalar(scoped_items_query(db,user).where(PlanningItem.contract_no==payload.contract_no,PlanningItem.snapshot_date==payload.snapshot_date))
    if item is not None and not item.is_planning_eligible:
        raise HTTPException(409, detail={"code":"planning_item_excluded","message":"Ce crédit est sorti du Planning opérationnel"})
    week_item=None
    week=None
    if payload.week_item_id is not None:
        week_item=db.scalar(_week_item_query(db,user).where(PlanningWeekItem.id==payload.week_item_id,PlanningWeekItem.contract_no==payload.contract_no))
        if week_item is None:raise HTTPException(404,detail={"code":"planning_item_not_found","message":"Dossier introuvable"})
        week=db.get(PlanningWeek,week_item.week_id)
        if week is None or week.status!="OPEN":raise HTTPException(409,detail={"code":"week_closed","message":"Cette semaine est fermée"})
        if not week.week_start<=payload.action_date<=week.week_end:raise HTTPException(422,detail={"code":"action_date_outside_week","message":"La date d’action doit appartenir à la semaine ouverte"})
    else:
        week=db.scalar(select(PlanningWeek).where(PlanningWeek.week_start==week_start_for(payload.action_date)))
        week_item=db.scalar(_week_item_query(db,user).where(PlanningWeekItem.week_id==week.id,PlanningWeekItem.contract_no==payload.contract_no)) if week else None
    if item is None and week_item is None:
        raise HTTPException(404,detail={"code":"planning_item_not_found","message":"Dossier introuvable"})
    if payload.action_type=="PROMESSE_DE_PAIEMENT" and (not payload.promise_amount or not payload.promise_date or payload.promise_date<payload.action_date):
        raise HTTPException(422,detail={"code":"invalid_promise","message":"Montant et date de promesse (au moins égale à la date d’action) obligatoires"})
    action_week_start=week_start_for(payload.action_date)
    week=db.scalar(select(PlanningWeek).where(PlanningWeek.week_start==action_week_start))
    week_item=db.scalar(select(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id,PlanningWeekItem.contract_no==payload.contract_no)) if week else None
    action_values = payload.model_dump(exclude={"contract_no","snapshot_date","week_item_id"})
    if mission_data:
        action_values["travel_address"] = str(payload.travel_address).strip()
        action_values["visit_reason"] = validated_visit_reason
    else:
        action_values.update({"travel_address": None, "governorate_code": None, "delegation_code": None, "client_phone": None, "visit_reason": None})
    row=PlanningAction(planning_item_id=item.id if item else None,week_id=week.id if week_item else None,week_item_id=week_item.id if week_item else None,client_name=item.client_name if item else week_item.client_name,created_by_user_name=user.full_name,contract_no=payload.contract_no,snapshot_date=item.snapshot_date if item else week.baseline_snapshot_date,agent_name=item.agent_name if item else week_item.agent_name,agency_name=item.agency_name if item else week_item.agency_name,created_by_user_id=user.id,**action_values)
    db.add(row)
    db.flush()
    mission_order = None
    mission_line = None
    if is_travel_action(row.action_type):
        try:
            mission_order, mission_line, _ = ensure_mission_order_line(db, row)
        except ValueError as exc:
            db.rollback()
            raise HTTPException(422, detail={"code":"mission_order_context_missing","message":str(exc)}) from exc
        sync_post_disbursement_action(db, row)
    latest=db.scalar(select(PlanningAction).where(PlanningAction.planning_item_id==item.id).order_by(PlanningAction.action_date.desc(),PlanningAction.id.desc()).limit(1)) if item else row
    if item and latest and latest.action_type in {"PAIEMENT_EFFECTUE","ESCALADE"}: item.status="DONE"
    elif item and latest and latest.action_type in {"CONTACTE","PROMESSE_DE_PAIEMENT","VISITE_EFFECTUEE","DIFFICULTE_IDENTIFIEE"}: item.status="IN_PROGRESS"
    elif item and latest and latest.action_type in {"NON_CONTACTE","CLIENT_INJOIGNABLE"}: item.status="TODO"
    if week_item and week and week.week_start <= payload.action_date <= week.week_end:
        if week_item.selected_for_week_at is None:
            week_item.selected_for_week_at = datetime.now(TUNIS).replace(tzinfo=None)
            week_item.selected_by_user_id = user.id
        settings_row=db.get(PlanningAlertSettings,1)
        counted=(settings_row.config if settings_row else {}).get("counted_action_types")
        is_counted=payload.action_type in counted if counted is not None else payload.action_type!="NON_CONTACTE"
        if is_counted:
            week_item.status="DONE"
        elif week_item.status not in {"REGULARIZED","DONE"}:
            week_item.status="IN_PROGRESS" if payload.action_type not in {"NON_CONTACTE","CLIENT_INJOIGNABLE"} else "TODO"
    db.commit();db.refresh(row)
    response = _action(row)
    if mission_order is not None:
        response["mission_order"] = {"id": mission_order.id, "line_id": mission_line.id, "created": True, "status": mission_order.status}
    return response


@router.patch("/actions/{action_id}")
def update_action(action_id:int,payload:PlanningActionUpdate,db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    row = db.scalar(scoped_actions_query(db, user).where(PlanningAction.id == action_id))
    if row is None:
        raise HTTPException(404, detail={"code":"planning_action_not_found","message":"Action introuvable"})
    if row.status == "CANCELLED":
        raise HTTPException(409, detail={"code":"planning_action_cancelled","message":"Une action annulée est conservée dans l'historique et ne peut plus être modifiée"})
    line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == row.id))
    line_before = _mission_line_state(line)
    order = db.get(MissionOrder, line.mission_order_id) if line else None
    if order and order.status != "DRAFT":
        raise HTTPException(409, detail={"code":"mission_order_locked","message":"Cet ordre de mission est déjà validé ou annulé"})
    values = payload.model_dump(exclude_unset=True)
    next_type = values.get("action_type", row.action_type)
    next_visit_reason = values.get("visit_reason", row.visit_reason)
    next_governorate = values.get("governorate_code", row.governorate_code)
    next_delegation = values.get("delegation_code", row.delegation_code)
    next_phone = values.get("client_phone", row.client_phone)
    next_address = values.get("travel_address", row.travel_address)
    _validate_prospection_constraints(user, next_type, next_visit_reason, existing_reason=row.visit_reason)
    try:
        validated_visit_reason = validate_visit_reason(next_type, next_visit_reason)
    except ValueError as exc:
        raise HTTPException(422, detail={"code":"invalid_visit_reason","message":str(exc)}) from exc
    try:
        mission_data = mission_location(db, next_type, next_governorate, next_delegation, next_phone, next_visit_reason)
    except ValueError as exc:
        raise HTTPException(422, detail={"code":"invalid_mission_location","message":str(exc)}) from exc
    if mission_data:
        if not str(next_address or "").strip():
            raise HTTPException(422, detail={"code":"invalid_mission_address","message":"L’adresse du déplacement est obligatoire"})
        values.update({"travel_address": str(next_address).strip(), "governorate_code": next_governorate, "delegation_code": next_delegation, "client_phone": next_phone})
        values["visit_reason"] = validated_visit_reason
    else:
        values.update({"travel_address": None, "governorate_code": None, "delegation_code": None, "client_phone": None, "visit_reason": None})
    for key, value in values.items():
        setattr(row, key, value)
    if is_travel_action(row.action_type):
        db.flush()
        try:
            order, line, _ = ensure_mission_order_line(db, row)
        except ValueError as exc:
            db.rollback()
            raise HTTPException(422, detail={"code":"mission_order_context_missing","message":str(exc)}) from exc
        sync_post_disbursement_action(db, row)
        _audit_synced_mission_line(db, line, line_before, user)
    elif line is not None:
        line.status = "CANCELLED"
        if order is not None and order.status == "DRAFT":
            order.generated_file_path = None
            order.generated_at = None
    sync_post_disbursement_action(db, row)
    db.commit(); db.refresh(row)
    return _action(row)


def _prospection_agent_context(db: Session, user: User) -> tuple[Agent, Agency]:
    agent = db.get(Agent, user.agent_id) if user.agent_id else None
    agency = db.get(Agency, agent.agency_id) if agent is not None else None
    if agent is None or agency is None:
        raise HTTPException(422, detail={"code":"prospection_gp_context_missing","message":"Le compte GP doit être rattaché à une fiche agent et à une agence"})
    return agent, agency


@router.post("/prospections")
def create_prospection(
    payload: ProspectionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles([UserRole.PORTFOLIO_MANAGER])),
):
    if payload.idempotency_key:
        existing = db.scalar(scoped_actions_query(db, user).where(
            or_(PlanningAction.visit_type.in_(("PROSPECTION", "EVALUATION")), PlanningAction.visit_reason == "Prospection"),
            PlanningAction.idempotency_key == payload.idempotency_key,
        ))
        if existing is not None:
            response = _action(existing)
            line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == existing.id))
            if line is not None:
                response["mission_order"] = {"id": line.mission_order_id, "line_id": line.id, "created": False}
            return response
    agent, agency = _prospection_agent_context(db, user)
    visit_label = "Prospection" if payload.visit_type == "PROSPECTION" else "Évaluation"
    if payload.action_type == "VISITER":
        try:
            mission_location(
                db, payload.action_type, payload.governorate_code, payload.delegation_code,
                payload.prospect_phone, visit_label,
            )
        except ValueError as exc:
            raise HTTPException(422, detail={"code":"invalid_mission_location","message":str(exc)}) from exc
    row = PlanningAction(
        planning_item_id=None,
        contract_no=None,
        snapshot_date=payload.action_date,
        agent_name=agent.name,
        agency_name=agency.name,
        action_date=payload.action_date,
        action_type=payload.action_type,
        result=payload.object[:80],
        comment=payload.observations,
        client_name=payload.prospect_name,
        travel_address=payload.travel_address.strip(),
        governorate_code=payload.governorate_code,
        delegation_code=payload.delegation_code,
        client_phone=payload.prospect_phone,
        visit_reason=visit_label,
        visit_type=payload.visit_type,
        prospect_activity=payload.prospect_activity,
        prospection_object=payload.object.strip(),
        prospection_description=payload.description,
        idempotency_key=payload.idempotency_key,
        created_by_user_id=user.id,
        created_by_user_name=user.full_name,
    )
    db.add(row)
    db.flush()
    order = line = None
    created = False
    if payload.action_type == "VISITER":
        try:
            order, line, created = ensure_mission_order_line(db, row)
        except ValueError as exc:
            db.rollback()
            raise HTTPException(422, detail={"code":"mission_order_context_missing","message":str(exc)}) from exc
    db.commit()
    db.refresh(row)
    response = _action(row)
    if order is not None:
        response["mission_order"] = {"id": order.id, "line_id": line.id, "created": created, "status": order.status}
    return response


@router.patch("/prospections/{action_id}")
def update_prospection(
    action_id: int,
    payload: ProspectionUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles([UserRole.PORTFOLIO_MANAGER])),
):
    row = db.scalar(scoped_actions_query(db, user).where(
        PlanningAction.id == action_id,
        or_(PlanningAction.visit_type.in_(("PROSPECTION", "EVALUATION")), PlanningAction.visit_reason == "Prospection"),
        PlanningAction.contract_no.is_(None),
    ))
    if row is None:
        raise HTTPException(404, detail={"code":"prospection_not_found","message":"Déplacement de prospection introuvable"})
    if row.status == "CANCELLED":
        raise HTTPException(409, detail={"code":"planning_action_cancelled","message":"Une prospection annulée ne peut plus être modifiée"})
    line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == row.id))
    line_before = _mission_line_state(line)
    current_order = db.get(MissionOrder, line.mission_order_id) if line else None
    if current_order is not None and current_order.status != "DRAFT":
        raise HTTPException(409, detail={"code":"mission_order_locked","message":"Cet ordre de mission est déjà validé ou annulé"})
    values = payload.model_dump(exclude_unset=True)
    next_type = values.get("action_type", row.action_type)
    next_governorate = values.get("governorate_code", row.governorate_code)
    next_delegation = values.get("delegation_code", row.delegation_code)
    next_phone = values.get("prospect_phone", row.client_phone)
    next_address = values.get("travel_address", row.travel_address)
    next_visit_type = values.get("visit_type", row.visit_type or "PROSPECTION")
    visit_label = "Prospection" if next_visit_type == "PROSPECTION" else "Évaluation"
    if next_type == "VISITER":
        try:
            mission_location(db, next_type, next_governorate, next_delegation, next_phone, visit_label)
        except ValueError as exc:
            raise HTTPException(422, detail={"code":"invalid_mission_location","message":str(exc)}) from exc
    if not str(next_address or "").strip():
        raise HTTPException(422, detail={"code":"invalid_mission_address","message":"L’adresse du déplacement est obligatoire"})
    field_map = {
        "prospect_name": "client_name",
        "prospect_phone": "client_phone",
        "object": "prospection_object",
        "description": "prospection_description",
        "observations": "comment",
    }
    for key, value in values.items():
        setattr(row, field_map.get(key, key), value.strip() if isinstance(value, str) else value)
    row.result = (row.prospection_object or "")[:80] or None
    row.snapshot_date = row.action_date
    row.visit_reason = visit_label
    row.visit_type = next_visit_type
    db.flush()
    order = None
    if row.action_type == "VISITER":
        try:
            order, line, _ = ensure_mission_order_line(db, row)
        except ValueError as exc:
            db.rollback()
            raise HTTPException(422, detail={"code":"mission_order_context_missing","message":str(exc)}) from exc
    elif line is not None:
        line.status = "CANCELLED"
        if current_order is not None:
            current_order.generated_file_path = None
            current_order.generated_at = None
    _audit_synced_mission_line(db, line, line_before, user)
    db.commit()
    db.refresh(row)
    response = _action(row)
    if order is not None:
        response["mission_order"] = {"id": order.id, "line_id": line.id, "created": False, "status": order.status}
    return response


@router.post("/actions/{action_id}/cancel")
def cancel_action(action_id:int,db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    row = db.scalar(scoped_actions_query(db, user).where(PlanningAction.id == action_id))
    if row is None:
        raise HTTPException(404, detail={"code":"planning_action_not_found","message":"Action introuvable"})
    line = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == row.id))
    order = db.get(MissionOrder, line.mission_order_id) if line else None
    if order and order.status != "DRAFT":
        raise HTTPException(409, detail={"code":"mission_order_locked","message":"Cet ordre de mission est déjà validé ou annulé"})
    row.status = "CANCELLED"
    if line:
        line.status = "CANCELLED"
        order.generated_file_path = None
        order.generated_at = None
    sync_post_disbursement_action(db, row)
    db.commit(); db.refresh(row)
    return _action(row)


@router.get("/actions")
def list_actions(snapshot_date:date|None=None,dao:str|None=None,agency:str|None=None,contract_no:str|None=None,action_type:str|None=None,visit_reason:str|None=None,visit_type:str|None=None,prospection_visits:bool=False,without_contract:bool=False,governorate_code:int|None=None,delegation_code:int|None=None,week_id:int|None=None,from_date:date|None=None,to_date:date|None=None,limit_offset:tuple[int,int]=Depends(pagination),db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    query=scoped_actions_query(db,user)
    if snapshot_date:query=query.where(PlanningAction.snapshot_date==snapshot_date)
    if dao:query=query.where(PlanningAction.agent_name==dao)
    if agency:query=query.where(PlanningAction.agency_name==agency)
    if contract_no:query=query.where(PlanningAction.contract_no==contract_no)
    if action_type:query=query.where(PlanningAction.action_type==action_type)
    if visit_reason:query=query.where(PlanningAction.visit_reason==visit_reason)
    if visit_type:query=query.where(PlanningAction.visit_type==visit_type)
    if prospection_visits:
        query=query.where(or_(PlanningAction.visit_type.in_(("PROSPECTION","EVALUATION")),PlanningAction.visit_reason=="Prospection"))
    if without_contract:query=query.where(PlanningAction.contract_no.is_(None))
    if governorate_code:query=query.where(PlanningAction.governorate_code==governorate_code)
    if delegation_code:query=query.where(PlanningAction.delegation_code==delegation_code)
    if week_id:query=query.where(PlanningAction.week_id==week_id)
    if from_date:query=query.where(PlanningAction.action_date>=from_date)
    if to_date:query=query.where(PlanningAction.action_date<=to_date)
    limit,offset=limit_offset
    rows=db.scalars(query.order_by(PlanningAction.action_date.desc(),PlanningAction.id.desc()).limit(limit).offset(offset)).all()
    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    all_actions=query.subquery()
    treated=db.scalar(select(func.count(func.distinct(all_actions.c.contract_no))).where(all_actions.c.action_type!="NON_CONTACTE")) or 0
    today=datetime.now(TUNIS).date()
    promises=db.scalar(select(func.count()).select_from(query.where(PlanningAction.promise_flag.is_(True),PlanningAction.promise_date>=today).subquery())) or 0
    line_rows = db.execute(
        select(MissionOrderLine, MissionOrder)
        .join(MissionOrder, MissionOrder.id == MissionOrderLine.mission_order_id)
        .where(MissionOrderLine.planning_action_id.in_([row.id for row in rows]))
    ).all() if rows else []
    mission_by_action = {
        line.planning_action_id: {
            "id": order.id,
            "line_id": line.id,
            "status": order.status,
            "week_start": order.week_start,
        }
        for line, order in line_rows
    }
    items=[]
    for row in rows:
        item=_action(row)
        item["mission_order"]=mission_by_action.get(row.id)
        items.append(item)
    return {"items":items,"total":total,"summary":{"actions":total,"treated_contracts":treated,"active_promises":promises}}


@router.get("/rules")
def get_rules(db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.SUPER_ADMIN]))):
    active=ensure_default_config(db);db.commit()
    versions=db.scalars(select(PlanningRuleConfig).order_by(PlanningRuleConfig.version.desc())).all()
    audit_rows=db.execute(select(PlanningRuleAudit,User).outerjoin(User,User.id==PlanningRuleAudit.changed_by_user_id).order_by(desc(PlanningRuleAudit.created_at),desc(PlanningRuleAudit.id)).limit(100)).all()
    return {"active":{"id":active.id,"version":active.version,"config":resolve_config(active.config),"comment":active.comment,"created_at":active.created_at,"created_by_user_id":active.created_by_user_id},"versions":[{"id":x.id,"version":x.version,"is_active":x.is_active,"created_at":x.created_at,"comment":x.comment,"created_by_user_id":x.created_by_user_id} for x in versions],"audit":[{"id":audit.id,"rule_config_id":audit.rule_config_id,"operation":audit.operation,"previous_config":audit.previous_config,"new_config":audit.new_config,"changed_by_user_id":audit.changed_by_user_id,"changed_by_name":actor.full_name if actor else None,"changed_by_email":actor.email if actor else None,"created_at":audit.created_at,"comment":audit.comment} for audit,actor in audit_rows],"provisional_mapping":True}


@router.put("/rules")
def update_rules(payload:PlanningRulesUpdate,db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.SUPER_ADMIN]))):
    try: row=create_config_version(db,payload.config,user.id,payload.comment)
    except ValueError as exc: raise HTTPException(422,detail={"code":"invalid_planning_rules","message":str(exc)}) from exc
    db.commit();db.refresh(row)
    return {"id":row.id,"version":row.version,"config":row.config,"is_active":row.is_active}


@router.get("/rules/tests")
def rule_tests(db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.SUPER_ADMIN]))):
    config=ensure_default_config(db);db.commit()
    return run_rule_scenarios(resolve_config(config.config))


@router.post("/generate")
def generate(payload:PlanningGenerateRequest,db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.SUPER_ADMIN]))):
    snapshot=payload.snapshot_date or db.scalar(select(func.max(LoanRaw.snapshot_date)))
    if not snapshot:raise HTTPException(404,detail={"code":"snapshot_not_found","message":"Aucun snapshot MCR disponible"})
    run=generate_planning(db,snapshot,trigger="MANUAL",triggered_by_user_id=user.id);db.commit();db.refresh(run)
    return {"id":run.id,"snapshot_date":run.snapshot_date,"status":run.status,"items_count":run.items_count,"warnings":run.warnings}


def _week_item_query(db, user):
    query = select(PlanningWeekItem).where(PlanningWeekItem.status != "EXCLUDED")
    scope = get_user_data_scope(user)
    if scope.region:
        query = query.where(PlanningWeekItem.region == ("NORD" if scope.region.value == "NORD" else "SUD"))
    if scope.role == UserRole.AGENCY_MANAGER:
        agency = db.get(Agency, scope.agency_id) if scope.agency_id else None
        query = query.where(PlanningWeekItem.agency_name == agency.name if agency else False)
    elif scope.role == UserRole.PORTFOLIO_MANAGER:
        identity = user_portfolio_identity_key(db, user)
        query = query.where(normalized_agent_name_expression(PlanningWeekItem.agent_name) == identity if identity else False)
    return query


def _dashboard_for_week(db, user, week):
    result = {
        "snapshot_date": week.baseline_snapshot_date,
        **_weekly_baseline_metadata(db, user, week.baseline_snapshot_date),
    }
    base = _week_item_query(db, user).where(PlanningWeekItem.week_id == week.id)
    current_glp = func.coalesce(
        PlanningWeekItem.current_glp,
        PlanningWeekItem.start_glp,
        0,
    )
    current_dpd = func.coalesce(
        PlanningWeekItem.current_dpd,
        PlanningWeekItem.start_dpd,
        0,
    )
    effective_par = func.coalesce(
        func.nullif(PlanningWeekItem.current_par_level, ""),
        PlanningWeekItem.start_par_level,
    )
    summary_columns = [
        func.count(PlanningWeekItem.id).label("credits"),
        func.coalesce(func.sum(current_glp), 0).label("glp"),
        func.coalesce(
            func.sum(case((current_dpd > 30, current_glp), else_=0)),
            0,
        ).label("glp_at_risk"),
        func.count(
            case((current_dpd > 30, PlanningWeekItem.id))
        ).label("glp_at_risk_count"),
        func.max(PlanningWeekItem.current_snapshot_date).label("current_snapshot_date"),
        func.coalesce(
            func.sum(func.coalesce(PlanningWeekItem.start_glp, 0)),
            0,
        ).label("start_glp"),
        *(
            func.count(
                case((
                    PlanningWeekItem.priority_planned == f"P{index}",
                    PlanningWeekItem.id,
                ))
            ).label(f"p{index}")
            for index in range(1, 6)
        ),
    ]
    for signal, key in (
        ("NOUVEAU_PAR30", "new_par30"),
        ("RISQUE_BASCULEMENT_PAR30", "par30_transition_risk"),
        ("AGGRAVATION_DPD", "aggravated_since_baseline"),
    ):
        summary_columns.append(
            func.count(
                case((
                    cast(PlanningWeekItem.signals, String).like(f'%"{signal}"%'),
                    PlanningWeekItem.id,
                ))
            ).label(key)
        )
    totals = db.execute(base.with_only_columns(*summary_columns)).mappings().one()
    total = Decimal(str(totals["glp"]))
    priorities = {
        f"P{index}": totals[f"p{index}"]
        for index in range(1, 6)
    }
    kpis={
        "credits":totals["credits"],
        "glp":total,
        "glp_at_risk":Decimal(str(totals["glp_at_risk"])),
        "glp_at_risk_count":totals["glp_at_risk_count"],
        "priority_count":priorities["P1"],
        "priority_p1_p2":priorities["P1"]+priorities["P2"],
        "new_par30":totals["new_par30"],
        "par30_transition_risk":totals["par30_transition_risk"],
        "aggravated_since_baseline":totals["aggravated_since_baseline"],
    }
    par_bands=("PAR30","PAR60","PAR90","PAR120","PAR180","PAR365+")
    par_groups = {
        par_level: (count, Decimal(str(glp)))
        for par_level, count, glp in db.execute(
            base.with_only_columns(
                effective_par,
                func.count(PlanningWeekItem.id),
                func.coalesce(func.sum(current_glp), 0),
            ).group_by(effective_par)
        )
    }
    for band in par_bands:
        count, amount = par_groups.get(band, (0, Decimal(0)))
        key=band.lower().replace("+","plus")
        kpis[f"{key}_glp"]=amount
        kpis[f"{key}_pct"]=float(amount/total*100) if total else None
        kpis[f"{key}_count"]=count

    dao_rows = []
    for first_item_id, agent_name, agency_name, credits, glp, par30, par60, par90, p1, p2, p3, start_glp, start_count in db.execute(
        base.with_only_columns(
            func.min(PlanningWeekItem.id),
            PlanningWeekItem.agent_name,
            PlanningWeekItem.agency_name,
            func.count(PlanningWeekItem.id),
            func.coalesce(func.sum(current_glp), 0),
            func.coalesce(func.sum(case((current_dpd >= 31, current_glp), else_=0)), 0),
            func.coalesce(func.sum(case((current_dpd >= 61, current_glp), else_=0)), 0),
            func.coalesce(func.sum(case((current_dpd >= 91, current_glp), else_=0)), 0),
            func.count(case((PlanningWeekItem.priority_planned == "P1", 1))),
            func.count(case((PlanningWeekItem.priority_planned == "P2", 1))),
            func.count(case((PlanningWeekItem.priority_planned == "P3", 1))),
            func.coalesce(func.sum(PlanningWeekItem.start_glp), 0),
            func.count(PlanningWeekItem.start_glp),
        ).group_by(PlanningWeekItem.agent_name, PlanningWeekItem.agency_name)
    ):
        current_amount = Decimal(str(glp))
        dao_rows.append({
            "_first_item_id": first_item_id,
            "dao": agent_name,
            "agency": agency_name,
            "credits": credits,
            "glp": current_amount,
            "par30": Decimal(str(par30)),
            "par60": Decimal(str(par60)),
            "par90": Decimal(str(par90)),
            "p1": p1,
            "p2": p2,
            "p3": p3,
            "glp_change": (
                current_amount - Decimal(str(start_glp))
                if start_count
                else None
            ),
        })
    dao_rows.sort(key=lambda row: row["_first_item_id"])
    dao_rows.sort(key=lambda row:row["par30"],reverse=True)
    for row in dao_rows:
        del row["_first_item_id"]
    par_distribution=[
        {"par_level":band,"glp":par_groups.get(band,(0,Decimal(0)))[1]}
        for band in ("PREVENTIF","EARLY_WARNING","EARLY_PAR",*par_bands)
    ]
    current_snapshot_date=totals["current_snapshot_date"] or week.baseline_snapshot_date
    start_total=Decimal(str(totals["start_glp"]))
    result.update({
        "week_start":week.week_start,
        "week":_week_summary(week),
        "current_snapshot_date":current_snapshot_date,
        "kpis":kpis,
        "priorities":[{"priority":key,"count":value} for key,value in priorities.items()],
        "par_distribution":par_distribution,
        "dao":dao_rows,
        "evolution":[{"label":"Base","glp":start_total},{"label":"Actuel","glp":total}]
            if current_snapshot_date is not None and week.baseline_snapshot_date is not None and current_snapshot_date>week.baseline_snapshot_date else [],
        "comparison":_comparison_for_week(db,user,week),
    })
    return result


def _week_summary(week):
    current_start=week_start_for(datetime.now(TUNIS).date())
    return {"id": week.id, "week_start": week.week_start, "week_end": week.week_end, "status": week.status,
            "read_only":week.status!="OPEN" or week.week_start!=current_start,
            "baseline_snapshot_date": week.baseline_snapshot_date,
            "baseline_requested_date": week.baseline_requested_date,
            "baseline_is_exact": week.baseline_is_exact,
            "created_trigger": week.created_trigger,"final_stats":week.final_stats}


def _week_working_days(db,week):
    days=[];day=week.week_start
    while day<=week.week_end:
        if is_working_day(db,day):days.append(day)
        day+=timedelta(days=1)
    return days


def _weekly_baseline_metadata(db, user, snapshot_date):
    if snapshot_date is None:
        return {
            "source_batch": None,
            "effectiveness": {
                "actions_previous": 0,
                "improved_count": 0,
                "improved_rate": None,
                "promises_kept": 0,
                "promises_not_kept": 0,
            },
        }

    batch = db.scalar(
        select(ImportBatch)
        .where(ImportBatch.snapshot_date == snapshot_date)
        .order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc())
        .limit(1)
    )
    scoped_snapshot = scoped_items_query(db, user).where(
        PlanningItem.snapshot_date == snapshot_date
    )
    scoped_snapshot_ids = scoped_snapshot.with_only_columns(PlanningItem.id)
    source_rows = db.scalar(
        select(func.count()).select_from(scoped_snapshot_ids.subquery())
    ) or 0

    previous_date = db.scalar(
        select(func.max(PlanningItem.snapshot_date)).where(
            PlanningItem.snapshot_date < snapshot_date
        )
    )
    if previous_date is None:
        return {
            "source_batch": {
                "id": batch.id,
                "snapshot_date": batch.snapshot_date,
                "file_name": batch.file_name,
                "imported_at": batch.imported_at,
                "rows": source_rows,
            } if batch else None,
            "effectiveness": {
                "actions_previous": 0,
                "improved_count": 0,
                "improved_rate": None,
                "promises_kept": 0,
                "promises_not_kept": 0,
            },
        }

    previous_scope = scoped_items_query(db, user).where(
        PlanningItem.snapshot_date == previous_date
    )
    previous_ids = previous_scope.with_only_columns(PlanningItem.id)
    previous_action_filter = PlanningAction.planning_item_id.in_(previous_ids)
    actions_previous = db.scalar(
        select(func.count(PlanningAction.id)).where(previous_action_filter)
    ) or 0

    acted_contracts = (
        select(PlanningAction.contract_no)
        .where(previous_action_filter)
        .distinct()
        .subquery()
    )
    previous_by_contract = (
        previous_scope.with_only_columns(
            PlanningItem.contract_no,
            PlanningItem.dpd,
        )
        .subquery()
    )
    current_by_contract = (
        scoped_snapshot.with_only_columns(
            PlanningItem.contract_no,
            PlanningItem.dpd,
        )
        .subquery()
    )
    improved_count = db.scalar(
        select(func.count())
        .select_from(acted_contracts)
        .join(
            previous_by_contract,
            previous_by_contract.c.contract_no == acted_contracts.c.contract_no,
        )
        .join(
            current_by_contract,
            current_by_contract.c.contract_no == acted_contracts.c.contract_no,
        )
        .where(
            func.coalesce(current_by_contract.c.dpd, 0)
            < func.coalesce(previous_by_contract.c.dpd, 0)
        )
    ) or 0

    promise = aliased(PlanningAction)
    payment = aliased(PlanningAction)
    payment_in_promise_window = (
        select(payment.id)
        .where(
            payment.contract_no == promise.contract_no,
            payment.action_type == "PAIEMENT_EFFECTUE",
            payment.action_date >= promise.action_date,
            payment.action_date <= promise.promise_date,
        )
        .correlate(promise)
        .exists()
    )
    promises = (
        select(promise.id)
        .where(
            promise.planning_item_id.in_(previous_ids),
            promise.promise_flag.is_(True),
            promise.promise_date.is_not(None),
        )
    )
    promises_kept = db.scalar(
        select(func.count())
        .select_from(promises.where(payment_in_promise_window).subquery())
    ) or 0
    promises_not_kept = db.scalar(
        select(func.count())
        .select_from(
            promises.where(
                promise.promise_date < snapshot_date,
                ~payment_in_promise_window,
            ).subquery()
        )
    ) or 0

    return {
        "source_batch": {
            "id": batch.id,
            "snapshot_date": batch.snapshot_date,
            "file_name": batch.file_name,
            "imported_at": batch.imported_at,
            "rows": source_rows,
        } if batch else None,
        "effectiveness": {
            "actions_previous": actions_previous,
            "improved_count": improved_count,
            "improved_rate": improved_count / actions_previous * 100 if actions_previous else None,
            "promises_kept": promises_kept,
            "promises_not_kept": promises_not_kept,
        },
    }


@router.get("/weeks")
def weeks(limit_offset:tuple[int,int]=Depends(pagination), db:Session=Depends(get_db), user:User=Depends(require_non_support_user)):
    limit, offset = limit_offset
    rows = db.scalars(select(PlanningWeek).order_by(PlanningWeek.week_start.desc()).limit(limit).offset(offset)).all()
    return {"items": [_week_summary(w) for w in rows]}


@router.post("/weeks/generate")
def manual_week_generation(payload:dict,db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.SUPER_ADMIN]))):
    if payload.get("confirm") is not True:
        raise HTTPException(422,detail={"code":"confirmation_required","message":"Confirmez la création manuelle du planning de la semaine"})
    snap=payload.get("snapshot_date")
    if isinstance(snap,str):snap=date.fromisoformat(snap)
    start=payload.get("week_start")
    if isinstance(start,str):start=date.fromisoformat(start)
    week=ensure_week(db,snap,trigger="MANUAL",user_id=user.id,week_start=start)
    if week is None:raise HTTPException(404,detail={"code":"snapshot_not_found","message":"Aucun planning source disponible"})
    db.commit();return _week_summary(week)


def _weekly_progress_summary(db, user, week, agent_key=None):
    config_row = db.get(PlanningAlertSettings, 1)
    alert_config = config_row.config if config_row else {}
    eligible = alert_config.get("eligible_priorities", ["P1", "P2", "P3", "P4"])
    counted = alert_config.get("counted_action_types")
    actions = scoped_actions_query(db, user).where(
        PlanningAction.action_date >= week.week_start,
        PlanningAction.action_date <= week.week_end,
    )
    if counted is None:
        actions = actions.where(PlanningAction.action_type != "NON_CONTACTE")
    else:
        actions = actions.where(PlanningAction.action_type.in_(counted))
    if agent_key:
        actions = actions.where(
            normalized_agent_name_expression(PlanningAction.agent_name) == agent_key
        )
    treated = actions.where(
        PlanningAction.agent_name == PlanningWeekItem.agent_name,
        PlanningAction.contract_no == PlanningWeekItem.contract_no,
    ).with_only_columns(PlanningAction.id).exists()
    eligible_item = PlanningWeekItem.priority_planned.in_(eligible)
    base = _week_item_query(db, user).where(PlanningWeekItem.week_id == week.id)
    if agent_key:
        base = base.where(
            normalized_agent_name_expression(PlanningWeekItem.agent_name) == agent_key
        )
    row = db.execute(
        base.with_only_columns(
            func.count(case((eligible_item, 1))).label("planned"),
            func.count(
                case((
                    eligible_item
                    & ((PlanningWeekItem.status == "REGULARIZED") | treated),
                    1,
                ))
            ).label("treated"),
            func.count(
                case((
                    eligible_item
                    & (PlanningWeekItem.expected_visit_status == "OVERDUE")
                    & ~((PlanningWeekItem.status == "REGULARIZED") | treated),
                    1,
                ))
            ).label("overdue"),
            *(
                func.count(
                    case((PlanningWeekItem.priority_planned == f"P{index}", 1))
                ).label(f"p{index}")
                for index in range(1, 6)
            ),
        )
    ).one()
    planned, done, overdue = row[0], row[1], row[2]
    return {
        "planned": planned,
        "treated": done,
        "remaining": max(0, planned - done),
        "overdue": overdue,
        "completion_rate": done / planned * 100 if planned else None,
        "priorities": {f"P{index}": row[index + 2] for index in range(1, 6)},
    }


MONTHLY_TERMINAL_ACTION_TYPES = frozenset({"PAIEMENT_EFFECTUE", "ESCALADE"})


def _month_bounds(month: str | None) -> tuple[date, date]:
    if month:
        try:
            start = datetime.strptime(month, "%Y-%m").date().replace(day=1)
        except ValueError as exc:
            raise HTTPException(
                422,
                detail={"code": "invalid_month", "message": "Le mois doit respecter le format AAAA-MM"},
            ) from exc
    else:
        today = datetime.now(TUNIS).date()
        start = today.replace(day=1)
    next_month = date(start.year + (1 if start.month == 12 else 0), 1 if start.month == 12 else start.month + 1, 1)
    return start, next_month - timedelta(days=1)


def _monthly_snapshot(db: Session, month_start: date, month_end: date) -> date | None:
    return db.scalar(
        select(func.max(PlanningItem.snapshot_date)).where(
            PlanningItem.snapshot_date >= month_start,
            PlanningItem.snapshot_date <= month_end,
        )
    )


def _monthly_actions_query(db: Session, user: User, month_start: date, month_end: date):
    return scoped_actions_query(db, user).where(
        PlanningAction.action_date >= month_start,
        PlanningAction.action_date <= month_end,
        or_(PlanningAction.status.is_(None), PlanningAction.status != "CANCELLED"),
    )


def _monthly_action_predicates(db: Session, user: User, month_start: date, month_end: date):
    action_query = _monthly_actions_query(db, user, month_start, month_end).where(
        PlanningAction.contract_no == PlanningItem.contract_no,
        normalized_agent_name_expression(PlanningAction.agent_name)
        == normalized_agent_name_expression(PlanningItem.agent_name),
    )
    has_action = action_query.with_only_columns(PlanningAction.id).correlate(PlanningItem).exists()
    has_terminal_action = action_query.where(
        PlanningAction.action_type.in_(MONTHLY_TERMINAL_ACTION_TYPES)
    ).with_only_columns(PlanningAction.id).correlate(PlanningItem).exists()
    is_complete = or_(
        PlanningItem.status.in_(("DONE", "REGULARIZED")),
        has_terminal_action,
    )
    has_realization = or_(has_action, is_complete)
    return has_action, is_complete, has_realization


def _monthly_base_query(
    db: Session,
    user: User,
    month_start: date,
    month_end: date,
    *,
    agent: str | None,
    priority: str | None,
    par_level: str | None,
    signal: str | None,
    search: str | None,
):
    candidate = aliased(PlanningItem)
    latest_contract_snapshot = select(func.max(candidate.snapshot_date)).where(
        candidate.contract_no == PlanningItem.contract_no,
        candidate.snapshot_date >= month_start,
        candidate.snapshot_date <= month_end,
    ).correlate(PlanningItem).scalar_subquery()
    query = scoped_items_query(db, user).where(
        PlanningItem.snapshot_date >= month_start,
        PlanningItem.snapshot_date <= month_end,
        PlanningItem.snapshot_date == latest_contract_snapshot,
        PlanningItem.is_planning_eligible.is_(True),
    )
    agent_key = normalized_agent_name_key(agent) if agent else None
    if agent_key:
        query = query.where(normalized_agent_name_expression(PlanningItem.agent_name) == agent_key)
    priorities = _filter_values(priority)
    if len(priorities) == 1:
        query = query.where(PlanningItem.priority == priorities[0])
    elif priorities:
        query = query.where(PlanningItem.priority.in_(priorities))
    par_levels = _filter_values(par_level)
    if "PAR30+" in par_levels:
        par_levels = [level for level in par_levels if level != "PAR30+"] + [
            "PAR30", "PAR60", "PAR90", "PAR120", "PAR180", "PAR365+",
        ]
    if len(par_levels) == 1:
        query = query.where(PlanningItem.par_level == par_levels[0])
    elif par_levels:
        query = query.where(PlanningItem.par_level.in_(par_levels))
    if signal:
        if signal not in PLANNING_SIGNALS:
            raise HTTPException(422, detail={"code": "invalid_signal", "message": "Signal de planning non reconnu"})
        query = query.where(cast(PlanningItem.signals, String).like(f'%"{signal}"%'))
    if search:
        term = f"%{search.strip()}%"
        query = query.where(or_(
            PlanningItem.contract_no.ilike(term),
            PlanningItem.client_name.ilike(term),
            PlanningItem.client_id.ilike(term),
            PlanningItem.agent_name.ilike(term),
            PlanningItem.agency_name.ilike(term),
        ))
    return query


def _monthly_item_payload(
    item: PlanningItem,
    latest: dict,
    *,
    action_count: int,
    complete: bool,
    expectation: PlanningVisitExpectation | None,
    selected_week_item: PlanningWeekItem | None,
):
    result = _with_latest_mcr(item, latest)
    realization_state = "DONE" if complete else "PARTIAL" if action_count else "TODO"
    result.update({
        "priority_planned": "P1" if expectation else item.priority,
        "priority_current": latest.get(item.contract_no, {}).get("priority") or item.priority,
        "final_score_planned": item.final_score,
        "start_dpd": item.dpd,
        "current_dpd": latest.get(item.contract_no, {}).get("dpd", item.dpd),
        "start_glp": item.glp,
        "current_glp": latest.get(item.contract_no, {}).get("glp", item.glp),
        "current_par_level": latest.get(item.contract_no, {}).get("par_level") or item.par_level,
        "dpd_change_since_baseline": None,
        "glp_change_since_baseline": None,
        "par_level_changed_since_baseline": False,
        "absent_from_latest_mcr": item.contract_no not in latest,
        "status": "DONE" if complete else "IN_PROGRESS" if action_count else "TODO",
        "realization_state": realization_state,
        "action_count": action_count,
        "selected_for_current_week": selected_week_item is not None,
        "planning_item_id": item.id,
        "week_item_id": selected_week_item.id if selected_week_item else None,
        "weekly_item": False,
        "expected_visit_type": expectation.visit_type if expectation else None,
        "expected_visit_due_date": expectation.due_date if expectation else None,
        "expected_visit_deadline_date": expectation.due_date if expectation else None,
        "expected_visit_disbursement_date": expectation.source_disbursement_date if expectation else None,
        "expected_visit_status": expectation.status if expectation else None,
        "recommended_action": "Visite post décaissement" if expectation else item.recommended_action,
    })
    return result


@router.get("/months")
def planning_months(
    db: Session = Depends(get_db),
    user: User = Depends(require_non_support_user),
):
    dates = db.scalars(
        scoped_items_query(db, user)
        .with_only_columns(PlanningItem.snapshot_date)
        .distinct()
        .order_by(PlanningItem.snapshot_date.desc())
    ).all()
    latest_by_month = {}
    for snapshot_date in dates:
        key = snapshot_date.strftime("%Y-%m")
        latest_by_month.setdefault(key, snapshot_date)
    return {
        "items": [
            {"month": key, "snapshot_date": snapshot_date}
            for key, snapshot_date in latest_by_month.items()
        ]
    }


def _monthly_response(
    db: Session,
    user: User,
    *,
    month: str | None,
    half: str | None,
    view: str,
    agent: str | None,
    priority: str | None,
    par_level: str | None,
    signal: str | None,
    status: str | None,
    search: str | None,
    limit: int,
    offset: int,
):
    month_start, month_end = _month_bounds(month)
    if half not in {None, "FIRST", "SECOND"}:
        raise HTTPException(422, detail={"code": "invalid_month_half", "message": "Période mensuelle inconnue"})
    period_start = month_start if half != "SECOND" else month_start.replace(day=16)
    period_end = month_end if half != "FIRST" else month_start.replace(day=15)
    snapshot_date = _monthly_snapshot(db, month_start, month_end)
    if snapshot_date is None:
        return {
            "month": month_start.strftime("%Y-%m"), "month_start": month_start,
            "month_end": month_end, "period_start": period_start, "period_end": period_end, "half": half, "snapshot_date": None, "items": [], "total": 0,
            "limit": limit, "offset": offset,
            "summary": {"todo": 0, "with_actions": 0, "partial": 0, "done": 0},
            "current_mcr": _comparison_batch_meta(db, user),
        }
    base = _monthly_base_query(
        db, user, month_start, month_end, agent=agent, priority=priority,
        par_level=par_level, signal=signal, search=search,
    )
    if half:
        schedule_date_text = func.coalesce(
            PlanningItem.source_data["next_schedule_date"].as_string(),
            cast(PlanningItem.snapshot_date, String),
        )
        schedule_day = cast(func.substr(schedule_date_text, 9, 2), Integer)
        base = base.where(schedule_day <= 15 if half == "FIRST" else schedule_day >= 16)
    has_action, is_complete, has_realization = _monthly_action_predicates(db, user, month_start, month_end)
    def count_from(query):
        return db.scalar(select(func.count()).select_from(query.subquery())) or 0
    summary = {
        "todo": count_from(base.where(~has_realization)),
        "with_actions": count_from(base.where(has_realization)),
        "partial": count_from(base.where(has_action, ~is_complete)),
        "done": count_from(base.where(is_complete)),
    }
    filtered = base
    if view == "todo":
        filtered = filtered.where(~has_realization)
    elif view == "with_actions":
        filtered = filtered.where(has_realization)
    else:
        raise HTTPException(422, detail={"code": "invalid_month_view", "message": "Vue mensuelle inconnue"})
    if status:
        if status == "TODO":
            filtered = filtered.where(~has_realization)
        elif status == "IN_PROGRESS":
            filtered = filtered.where(has_action, ~is_complete)
        elif status in {"DONE", "REGULARIZED"}:
            filtered = filtered.where(is_complete)
        else:
            raise HTTPException(422, detail={"code": "invalid_status", "message": "Statut de planning inconnu"})
    total = count_from(filtered)
    page = db.scalars(
        filtered.order_by(PlanningItem.priority, PlanningItem.final_score.desc())
        .limit(limit).offset(offset)
    ).all()
    contracts = [item.contract_no for item in page]
    latest = _latest_mcr_by_contract(db, user, contracts)
    actions = db.scalars(
        _monthly_actions_query(db, user, month_start, month_end).where(
            PlanningAction.contract_no.in_(contracts),
        )
    ).all() if contracts else []
    actions_by_key = {}
    for action in actions:
        key = (action.contract_no, normalized_agent_name_key(action.agent_name))
        actions_by_key.setdefault(key, []).append(action)
    expectations = db.scalars(
        select(PlanningVisitExpectation).where(
            PlanningVisitExpectation.contract_no.in_(contracts),
            PlanningVisitExpectation.due_date >= month_start,
            PlanningVisitExpectation.due_date <= month_end,
            PlanningVisitExpectation.status != "CANCELLED",
        ).order_by(PlanningVisitExpectation.due_date)
    ).all() if contracts else []
    expectation_by_key = {}
    for expectation in expectations:
        key = (expectation.contract_no, normalized_agent_name_key(expectation.agent_name))
        expectation_by_key.setdefault(key, expectation)
    current_week_start = week_start_for(datetime.now(TUNIS).date())
    current_week = db.scalar(select(PlanningWeek).where(PlanningWeek.week_start == current_week_start))
    selected_by_key = {}
    if current_week and contracts:
        selected_rows = db.scalars(
            _week_item_query(db, user).where(
                PlanningWeekItem.week_id == current_week.id,
                PlanningWeekItem.contract_no.in_(contracts),
                or_(
                    PlanningWeekItem.selected_for_week_at.is_not(None),
                    PlanningWeekItem.scheduled_date.is_not(None),
                    PlanningWeekItem.status != "TODO",
                ),
            )
        ).all()
        selected_by_key = {
            (row.contract_no, normalized_agent_name_key(row.agent_name)): row
            for row in selected_rows
        }
    payload = []
    for item in page:
        key = (item.contract_no, normalized_agent_name_key(item.agent_name))
        item_actions = actions_by_key.get(key, [])
        complete = item.status in {"DONE", "REGULARIZED"} or any(
            action.action_type in MONTHLY_TERMINAL_ACTION_TYPES for action in item_actions
        )
        payload.append(_monthly_item_payload(
            item, latest, action_count=len(item_actions), complete=complete,
            expectation=expectation_by_key.get(key),
            selected_week_item=selected_by_key.get(key),
        ))
    return {
        "month": month_start.strftime("%Y-%m"), "month_start": month_start,
        "month_end": month_end, "period_start": period_start, "period_end": period_end, "half": half, "snapshot_date": snapshot_date,
        "items": payload, "total": total, "limit": limit, "offset": offset,
        "summary": summary, "current_mcr": _comparison_batch_meta(db, user),
    }


@router.get("/months/current")
def current_month(
    month: str | None = None,
    half: str | None = None,
    view: str = "todo",
    agent: str | None = None,
    priority: str | None = None,
    par_level: str | None = None,
    signal: str | None = None,
    status: str | None = None,
    search: str | None = None,
    limit_offset: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
    user: User = Depends(require_non_support_user),
):
    limit, offset = limit_offset
    return _monthly_response(
        db, user, month=month, half=half, view=view, agent=agent, priority=priority,
        par_level=par_level, signal=signal, status=status, search=search,
        limit=limit, offset=offset,
    )


@router.get("/months/current/export.xlsx")
def export_current_month(
    month: str | None = None,
    half: str | None = None,
    view: str = "todo",
    agent: str | None = None,
    priority: str | None = None,
    par_level: str | None = None,
    signal: str | None = None,
    status: str | None = None,
    search: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_non_support_user),
):
    response = _monthly_response(
        db, user, month=month, half=half, view=view, agent=agent, priority=priority,
        par_level=par_level, signal=signal, status=status, search=search,
        limit=100_000, offset=0,
    )
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Planning mois"
    sheet.append(["Mois", response["month"], "Snapshot MCR", response["snapshot_date"]])
    sheet.append([
        "Contrat", "Client", "Agence", "GP", "Priorité", "Score",
        "DPD", "GLP", "PAR", "État de réalisation", "Nombre d'actions",
        "Sélection semaine actuelle", "Action recommandée",
    ])
    for item in response["items"]:
        sheet.append([
            item["contract_no"], item["client_name"], item["agency_name"], item["agent_name"],
            item["priority_planned"], float(item["final_score_planned"] or 0),
            item["current_dpd"], float(item["current_glp"] or 0), item["current_par_level"],
            item["realization_state"], item["action_count"],
            "Oui" if item["selected_for_current_week"] else "Non", item["recommended_action"],
        ])
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    filename = f'planning_mois_{response["month"]}_{view}.xlsx'
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/months/current/select-week")
def select_month_item_for_current_week(
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles([UserRole.PORTFOLIO_MANAGER])),
):
    try:
        planning_item_id = int(payload.get("planning_item_id"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, detail={"code": "planning_item_required", "message": "Action mensuelle obligatoire"}) from exc
    month_start, month_end = _month_bounds(payload.get("month"))
    today = datetime.now(TUNIS).date()
    if not month_start <= today <= month_end:
        raise HTTPException(409, detail={"code": "historical_month_read_only", "message": "Seul le mois courant peut alimenter la semaine actuelle"})
    snapshot_date = _monthly_snapshot(db, month_start, month_end)
    item = db.scalar(
        _monthly_base_query(
            db, user, month_start, month_end, agent=None, priority=None,
            par_level=None, signal=None, search=None,
        ).where(PlanningItem.id == planning_item_id)
    ) if snapshot_date else None
    if item is None:
        raise HTTPException(404, detail={"code": "planning_item_not_found", "message": "Action mensuelle introuvable"})
    realization = db.scalar(
        _monthly_actions_query(db, user, month_start, month_end).where(
            PlanningAction.contract_no == item.contract_no,
            normalized_agent_name_expression(PlanningAction.agent_name)
            == normalized_agent_name_key(item.agent_name),
        ).with_only_columns(PlanningAction.id).limit(1)
    )
    if item.status in {"DONE", "REGULARIZED"} or realization is not None:
        raise HTTPException(409, detail={"code": "monthly_item_already_realized", "message": "Cette action mensuelle possède déjà une réalisation"})
    week = ensure_week(db, trigger="SELECTION", user_id=user.id)
    if week is None:
        raise HTTPException(409, detail={"code": "planning_week_unavailable", "message": "La semaine actuelle ne peut pas encore être ouverte faute de MCR de référence valide"})
    week_item = db.scalar(
        _week_item_query(db, user).where(
            PlanningWeekItem.week_id == week.id,
            PlanningWeekItem.contract_no == item.contract_no,
        ).with_for_update()
    )
    created = False
    if week_item is None:
        week_item = week_item_from_planning_item(week, item, selected_by_user_id=user.id)
        db.add(week_item)
        db.flush()
        created = True
    was_selected = week_item.selected_for_week_at is not None
    week_item.planning_item_id = item.id
    if not was_selected:
        week_item.selected_for_week_at = datetime.now(TUNIS).replace(tzinfo=None)
        week_item.selected_by_user_id = user.id
    db.commit()
    db.refresh(week_item)
    return {
        "selected": True,
        "created": created,
        "already_selected": was_selected,
        "week": _week_summary(week),
        "item": _week_item(week_item),
    }


@router.get("/weeks/current")
def current_week(week_start:date|None=None, agent:str|None=None, priority:str|None=None, par_level:str|None=None, signal:str|None=None,
                status:str|None=None, search:str|None=None, summary_only:bool=False,
                limit_offset:tuple[int,int]=Depends(pagination),
                db:Session=Depends(get_db), user:User=Depends(require_non_support_user)):
    start = week_start or week_start_for(datetime.now(TUNIS).date())
    week = db.scalar(select(PlanningWeek).where(PlanningWeek.week_start == start))
    if week is None:
        config=week_config(db)
        requested=start-timedelta(days=int(config.get("baseline_offset_days",2)))
        exists=db.scalar(select(LoanRaw.contract_no).where(LoanRaw.snapshot_date==requested).limit(1)) is not None
        return {"week": None, "items": [], "baseline_requested_date":requested,
                "baseline_missing_policy":config.get("baseline_missing_policy","WAIT"),"baseline_available":exists}
    # The legacy attachment helper updates persisted rows.  Keep its exact
    # projection for this read endpoint, but roll the savepoint back so a GET
    # cannot commit those mutations.
    projection = db.begin_nested()
    try:
        if attach_post_disbursement_expectations(db, week):
            db.flush()
        response = _current_week_response(
            db, user, week, agent, priority, par_level, signal, status, search,
            summary_only, limit_offset,
        )
    finally:
        projection.rollback()
    return response


def _current_week_response(db, user, week, agent, priority, par_level, signal, status, search, summary_only, limit_offset):
    base_query=_week_item_query(db,user).where(PlanningWeekItem.week_id==week.id)
    agent_key=normalized_agent_name_key(agent) if agent else None
    if agent_key:base_query=base_query.where(normalized_agent_name_expression(PlanningWeekItem.agent_name)==agent_key)
    if agent_key and db.scalar(base_query.with_only_columns(PlanningWeekItem.id).limit(1)) is None:
        raise HTTPException(404,detail={"code":"agent_not_found","message":"Agent introuvable"})
    summary = _weekly_progress_summary(db, user, week, agent_key)
    week_data={**_week_summary(week),"working_days":_week_working_days(db,week)}
    if summary_only:
        return {
            "week": week_data,
            "items": [],
            "total": 0,
            "limit": 0,
            "offset": 0,
            "new_risks": [],
            "summary": summary,
            "current_mcr": _comparison_batch_meta(db,user),
        }
    latest=db.scalar(select(func.max(PlanningItem.snapshot_date)).where(PlanningItem.snapshot_date<=week.week_end))
    planned_contracts=base_query.with_only_columns(PlanningWeekItem.contract_no)
    outside=[]
    if latest:
        outside_query=scoped_items_query(db,user).where(PlanningItem.snapshot_date==latest,PlanningItem.priority!="P5",PlanningItem.contract_no.not_in(planned_contracts))
        if agent_key:outside_query=outside_query.where(normalized_agent_name_expression(PlanningItem.agent_name)==agent_key)
        outside=db.scalars(outside_query.order_by(PlanningItem.final_score.desc()).limit(200)).all()
    filtered=base_query
    priorities=_filter_values(priority)
    if len(priorities)==1:filtered=filtered.where(PlanningWeekItem.priority_planned==priorities[0])
    elif priorities:filtered=filtered.where(PlanningWeekItem.priority_planned.in_(priorities))
    par_levels=_filter_values(par_level)
    if "PAR30+" in par_levels:
        par_levels=[level for level in par_levels if level!="PAR30+"]+["PAR30","PAR60","PAR90","PAR120","PAR180","PAR365+"]
    if len(par_levels)==1:filtered=filtered.where(PlanningWeekItem.current_par_level==par_levels[0])
    elif par_levels:filtered=filtered.where(PlanningWeekItem.current_par_level.in_(par_levels))
    if signal:
        if signal not in PLANNING_SIGNALS:
            raise HTTPException(422, detail={"code": "invalid_signal", "message": "Signal de planning non reconnu"})
        filtered=filtered.where(cast(PlanningWeekItem.signals,String).like(f'%"{signal}"%'))
    if status:filtered=filtered.where(PlanningWeekItem.status==status)
    if search:
        term=f"%{search.strip()}%"
        filtered=filtered.where(or_(PlanningWeekItem.contract_no.ilike(term),PlanningWeekItem.client_name.ilike(term),PlanningWeekItem.agent_name.ilike(term),PlanningWeekItem.agency_name.ilike(term)))
    total=db.scalar(select(func.count()).select_from(filtered.subquery())) or 0
    limit,offset=limit_offset
    page=db.scalars(filtered.order_by(PlanningWeekItem.priority_planned,PlanningWeekItem.final_score_planned.desc()).limit(limit).offset(offset)).all()
    latest = _latest_mcr_by_contract(db, user, [item.contract_no for item in page])
    return {"week": week_data, "items": [{**_week_item_with_latest_mcr(x,latest),"snapshot_date":week.baseline_snapshot_date} for x in page], "total":total,"limit":limit,"offset":offset,
            "new_risks":[_item(x) for x in outside],"summary":summary,"current_mcr":_comparison_batch_meta(db,user)}


@router.get("/weeks/current/export.xlsx")
def export_current_week(week_start:date|None=None,agent:str|None=None,priority:str|None=None,par_level:str|None=None,signal:str|None=None,
                        status:str|None=None,search:str|None=None,db:Session=Depends(get_db),
                        user:User=Depends(require_non_support_user)):
    start=week_start or week_start_for(datetime.now(TUNIS).date())
    week=db.scalar(select(PlanningWeek).where(PlanningWeek.week_start==start))
    if week is None:raise HTTPException(404,detail={"code":"planning_week_not_found","message":"Semaine introuvable"})
    query=_week_item_query(db,user).where(PlanningWeekItem.week_id==week.id)
    if agent:query=query.where(normalized_agent_name_expression(PlanningWeekItem.agent_name)==normalized_agent_name_key(agent))
    priorities=_filter_values(priority)
    if len(priorities)==1:query=query.where(PlanningWeekItem.priority_planned==priorities[0])
    elif priorities:query=query.where(PlanningWeekItem.priority_planned.in_(priorities))
    par_levels=_filter_values(par_level)
    if "PAR30+" in par_levels:
        par_levels=[level for level in par_levels if level!="PAR30+"]+["PAR30","PAR60","PAR90","PAR120","PAR180","PAR365+"]
    if len(par_levels)==1:query=query.where(PlanningWeekItem.current_par_level==par_levels[0])
    elif par_levels:query=query.where(PlanningWeekItem.current_par_level.in_(par_levels))
    if signal:
        if signal not in PLANNING_SIGNALS:
            raise HTTPException(422, detail={"code": "invalid_signal", "message": "Signal de planning non reconnu"})
        query=query.where(cast(PlanningWeekItem.signals,String).like(f'%"{signal}"%'))
    if status:query=query.where(PlanningWeekItem.status==status)
    if search:
        term=f"%{search.strip()}%"
        query=query.where(or_(PlanningWeekItem.contract_no.ilike(term),PlanningWeekItem.client_name.ilike(term),PlanningWeekItem.agent_name.ilike(term),PlanningWeekItem.agency_name.ilike(term)))
    rows=db.scalars(query.order_by(PlanningWeekItem.priority_planned,PlanningWeekItem.final_score_planned.desc())).all()
    workbook=Workbook();sheet=workbook.active;sheet.title="Planning semaine"
    sheet.append(["Semaine",week.week_start,week.week_end]);sheet.append(["Base MCR",week.baseline_snapshot_date,"Exacte" if week.baseline_is_exact else "Approximative"])
    sheet.append(["Contrat","Client","Agence","DAO","Priorité planifiée","Score planifié","Type visite attendue","Date décaissement","Échéance visite","Statut visite","DPD base","DPD courant","ΔDPD","GLP base","GLP courant","ΔGLP","PAR courant","Statut","Date planifiée","Action recommandée"])
    for item in rows:
        sheet.append([item.contract_no,item.client_name,item.agency_name,item.agent_name,item.priority_planned,float(item.final_score_planned or 0),item.expected_visit_type,item.expected_visit_disbursement_date,item.expected_visit_due_date,item.expected_visit_status,item.start_dpd,item.current_dpd,item.dpd_change_since_monday,float(item.start_glp) if item.start_glp is not None else None,float(item.current_glp) if item.current_glp is not None else None,float(item.glp_change_since_monday) if item.glp_change_since_monday is not None else None,item.current_par_level,item.status,item.scheduled_date,item.recommended_action])
    output=BytesIO();workbook.save(output);output.seek(0)
    return StreamingResponse(output,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f'attachment; filename="planning_semaine_{week.week_start}.xlsx"'})


def _week_item(item):
    return {"id":item.id,"planning_item_id":item.planning_item_id,"contract_no":item.contract_no,"client_id":item.client_id,"client_name":item.client_name,
        "agency_name":item.agency_name,"agent_name":item.agent_name,"region":item.region,"start_dpd":item.start_dpd,
        "start_glp":item.start_glp,"current_dpd":item.current_dpd,"current_glp":item.current_glp,
        "current_par_level":item.current_par_level,"dpd_change_since_baseline":item.dpd_change_since_monday,
        "glp_change_since_baseline":item.glp_change_since_monday,
        "par_level_changed_since_baseline":item.par_level_changed_since_baseline,
        "absent_from_latest_mcr":item.absent_from_latest_mcr,
        "start_total_due":item.start_total_due,"current_total_due":item.current_total_due,
        "priority_planned":item.priority_planned,
        "priority_current":item.priority_current,"final_score_planned":item.final_score_planned,
        "recommended_action":item.recommended_action,"status":item.status,
        "selected_for_week_at":item.selected_for_week_at,
        "selected_by_user_id":item.selected_by_user_id,
        "selected_for_current_week":bool(item.selected_for_week_at or item.scheduled_date or item.status != "TODO"),
        "weekly_item":True,
        "signals":[signal for signal in (item.signals or []) if signal in PLANNING_SIGNALS],
        "scheduled_date":item.scheduled_date,"scheduled_at":item.scheduled_at,
        "visit_expectation_id":item.visit_expectation_id,
        "expected_visit_type":item.expected_visit_type,
        "expected_visit_due_date":item.expected_visit_due_date,
        "expected_visit_deadline_date":item.expected_visit_deadline_date,
        "expected_visit_disbursement_date":item.expected_visit_disbursement_date,
        "expected_visit_status":item.expected_visit_status}


@router.get("/calendar")
def calendar(week_start:date|None=None, month:str|None=None, agent:str|None=None, db:Session=Depends(get_db), user:User=Depends(require_non_support_user)):
    week_start=week_start or week_start_for(datetime.now(TUNIS).date())
    week=db.scalar(select(PlanningWeek).where(PlanningWeek.week_start==week_start))
    if week is None:
        config=week_config(db)
        requested=week_start-timedelta(days=int(config.get("baseline_offset_days",2)))
        return {"week":None,"jours":[],"liste":[],"baseline_requested_date":requested}
    selected_month = month or week.week_start.strftime("%Y-%m")
    query=_week_item_query(db,user).where(
        PlanningWeekItem.week_id==week.id,
        or_(
            PlanningWeekItem.selected_for_week_at.is_not(None),
            PlanningWeekItem.scheduled_date.is_not(None),
            PlanningWeekItem.status!="TODO",
        ),
    )
    if agent:
        identity=normalized_agent_name_key(agent)
        query=query.where(normalized_agent_name_expression(PlanningWeekItem.agent_name)==identity)
    items=db.scalars(query.order_by(PlanningWeekItem.priority_planned,PlanningWeekItem.final_score_planned.desc())).all()
    if agent and not items:
        month_start,month_end=_month_bounds(selected_month)
        agent_exists=db.scalar(
            _monthly_base_query(
                db,user,month_start,month_end,agent=agent,priority=None,
                par_level=None,signal=None,search=None,
            ).with_only_columns(PlanningItem.id).limit(1)
        )
        if agent_exists is None:raise HTTPException(404,detail={"code":"agent_not_found","message":"Agent introuvable"})
    latest = _latest_mcr_by_contract(db, user, [item.contract_no for item in items])
    days=_week_working_days(db,week);today=datetime.now(TUNIS).date()
    selected_unplanned=[];by_day={day:[] for day in days}
    for item in items:
        card=_week_item_with_latest_mcr(item,latest)
        card["locked"]=item.status in {"DONE","REGULARIZED"}
        card["display_status"]="FAIT" if card["locked"] else "NON_REALISE" if item.scheduled_date and item.scheduled_date<today else "A_FAIRE"
        if item.scheduled_date:
            if item.scheduled_date in by_day:by_day[item.scheduled_date].append(card)
        elif item.status not in {"DONE","REGULARIZED"}:selected_unplanned.append(card)
    monthly = _monthly_response(
        db, user, month=selected_month, half=None, view="todo", agent=agent,
        priority=None, par_level=None, signal=None, status=None, search=None,
        limit=100_000, offset=0,
    )
    liste=[]
    for item in monthly["items"]:
        if item["selected_for_current_week"]:
            continue
        liste.append({
            **item,
            "locked":False,
            "display_status":"A_FAIRE",
            "scheduled_date":None,
            "weekly_item":False,
        })
    visits_query = scoped_actions_query(db,user).where(
        PlanningAction.contract_no.is_(None),
        PlanningAction.action_date >= week.week_start,
        PlanningAction.action_date <= week.week_end,
        or_(PlanningAction.visit_type.in_(("PROSPECTION","EVALUATION")),PlanningAction.visit_reason=="Prospection"),
        PlanningAction.status != "CANCELLED",
    )
    if agent:
        visits_query = visits_query.where(
            normalized_agent_name_expression(PlanningAction.agent_name)==normalized_agent_name_key(agent)
        )
    visits = [_action(row) for row in db.scalars(visits_query.order_by(PlanningAction.action_date,PlanningAction.id)).all()]
    week_data={**_week_summary(week),"working_days":days}
    cards=[card for day in days for card in by_day[day]]
    return {"week":week_data,"month":monthly["month"],"month_snapshot_date":monthly["snapshot_date"],"jours":[{"date":day,"cartes":by_day[day]} for day in days],"liste":liste,"selected_unplanned":selected_unplanned,"entries":cards,"unplanned":liste,"visits":visits,"daily_capacity":int(week_config(db).get("daily_capacity",15)),"current_mcr":_comparison_batch_meta(db,user)}


@router.get("/calendar/team")
def calendar_team(week_start:date|None=None,db:Session=Depends(get_db),user:User=Depends(require_non_support_user)):
    week_start=week_start or week_start_for(datetime.now(TUNIS).date())
    week=db.scalar(select(PlanningWeek).where(PlanningWeek.week_start==week_start))
    if not week:return {"week":None,"days":[],"agents":[]}
    days=_week_working_days(db,week)
    base=_week_item_query(db,user).where(
        PlanningWeekItem.week_id==week.id,
        or_(
            PlanningWeekItem.selected_for_week_at.is_not(None),
            PlanningWeekItem.scheduled_date.is_not(None),
            PlanningWeekItem.status!="TODO",
        ),
    )
    config=week_config(db);counted=config.get("counted_action_types")
    actions=scoped_actions_query(db,user).where(
        PlanningAction.action_date>=week.week_start,
        PlanningAction.action_date<=week.week_end,
    )
    if counted is None:
        actions=actions.where(PlanningAction.action_type!="NON_CONTACTE")
    else:
        actions=actions.where(PlanningAction.action_type.in_(counted))
    treated=actions.where(
        PlanningAction.agent_name==PlanningWeekItem.agent_name,
        PlanningAction.contract_no==PlanningWeekItem.contract_no,
    ).with_only_columns(PlanningAction.id).exists()
    treated_item=(PlanningWeekItem.status.in_(("DONE","REGULARIZED"))|treated)
    rows=db.execute(
        base.with_only_columns(
            PlanningWeekItem.agent_name,
            func.count(PlanningWeekItem.id),
            func.count(case((PlanningWeekItem.scheduled_date.is_not(None),1))),
            func.count(case((treated_item,1))),
        ).group_by(PlanningWeekItem.agent_name)
    )
    counts={}
    for agent_name,total,scheduled,treated_count in rows:
        counts[agent_name]={
            "agent_name":agent_name,
            "agency_name":None,
            "total":total,
            "scheduled":scheduled,
            "treated":treated_count,
            "daily":{day.isoformat():{"planned":0,"done":0} for day in days},
        }
    first_item_by_agent=(
        base.with_only_columns(
            PlanningWeekItem.agent_name,
            func.min(PlanningWeekItem.id).label("first_item_id"),
        )
        .group_by(PlanningWeekItem.agent_name)
        .subquery()
    )
    for agent_name,agency_name in db.execute(
        select(first_item_by_agent.c.agent_name,PlanningWeekItem.agency_name)
        .join(PlanningWeekItem,PlanningWeekItem.id==first_item_by_agent.c.first_item_id)
    ):
        counts[agent_name]["agency_name"]=agency_name
    daily_rows=db.execute(
        base.where(PlanningWeekItem.scheduled_date.is_not(None))
        .with_only_columns(
            PlanningWeekItem.agent_name,
            PlanningWeekItem.scheduled_date,
            func.count(PlanningWeekItem.id),
            func.count(case((treated_item,1))),
        )
        .group_by(PlanningWeekItem.agent_name,PlanningWeekItem.scheduled_date)
    )
    for agent_name,scheduled_date,planned,done in daily_rows:
        counts[agent_name]["daily"].setdefault(
            scheduled_date.isoformat(),{"planned":0,"done":0}
        )
        counts[agent_name]["daily"][scheduled_date.isoformat()]={"planned":planned,"done":done}
    agents=[]
    for rec in counts.values():
        rec["planning_rate"]=rec["scheduled"]/rec["total"]*100 if rec["total"] else None
        rec["completion_rate"]=rec["treated"]/rec["total"]*100 if rec["total"] else None
        agents.append(rec)
    return {"week":_week_summary(week),"days":days,"agents":agents}


@router.put("/calendar/schedule")
def schedule_week_item(payload:dict,db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.PORTFOLIO_MANAGER]))):
    if "expected_scheduled_date" not in payload or "scheduled_date" not in payload:
        raise HTTPException(422,detail={"code":"expected_state_required","message":"L’état attendu du placement est obligatoire"})
    item=db.scalar(_week_item_query(db,user).where(PlanningWeekItem.id==payload.get("week_item_id")).with_for_update())
    if item is None:raise HTTPException(404,detail={"code":"planning_item_not_found","message":"Dossier introuvable"})
    week=db.get(PlanningWeek,item.week_id)
    if week is None or week.status!="OPEN" or week.week_start<week_start_for(datetime.now(TUNIS).date()):raise HTTPException(409,detail={"code":"week_closed","message":"Cette semaine est fermée ou en lecture seule"})
    target=payload.get("scheduled_date")
    try:
        if isinstance(target,str) and target:target=date.fromisoformat(target)
    except ValueError as exc:
        raise HTTPException(422,detail={"code":"invalid_calendar_date","message":"Date invalide"}) from exc
    if target is not None and not isinstance(target,date):
        raise HTTPException(422,detail={"code":"invalid_calendar_date","message":"Date invalide"})
    if target==item.scheduled_date:
        db.commit()
        return {**_week_item(item),"event_created":False,"capacity_warning":False}
    expected=payload.get("expected_scheduled_date")
    try:
        if isinstance(expected,str) and expected:expected=date.fromisoformat(expected)
    except ValueError as exc:
        raise HTTPException(422,detail={"code":"invalid_expected_date","message":"Date attendue invalide"}) from exc
    if item.scheduled_date!=expected:
        raise HTTPException(409,detail={"code":"schedule_changed","message":"Le placement a changé dans une autre session"})
    if item.status in {"DONE","REGULARIZED"}:
        raise HTTPException(409,detail={"code":"planning_item_locked","message":"Ce dossier traité est verrouillé"})
    today=datetime.now(TUNIS).date()
    if target is not None and (target<today or target<week.week_start or target>week.week_end or not is_working_day(db,target)):
        raise HTTPException(422,detail={"code":"invalid_calendar_date","message":"La date doit être un jour ouvré futur ou actuel de cette semaine"})
    previous=item.scheduled_date
    if previous==target:
        db.commit()
        return {**_week_item(item),"event_created":False,"capacity_warning":False}
    event_type="PLACED" if previous is None else "UNPLACED" if target is None else "MOVED"
    item.scheduled_date=target
    item.scheduled_by_user_id=user.id if target else None
    item.scheduled_at=datetime.now(TUNIS).replace(tzinfo=None) if target else None
    if target is not None and item.selected_for_week_at is None:
        item.selected_for_week_at = item.scheduled_at
        item.selected_by_user_id = user.id
    if item.visit_expectation_id:
        expectation = db.get(PlanningVisitExpectation, item.visit_expectation_id)
        if expectation is not None and expectation.status not in {"REALIZED", "CANCELLED"}:
            expectation.scheduled_date = target
            expectation.status = "PLANNED" if target else "OVERDUE" if expectation.due_date < today else "TO_PLAN"
    db.add(PlanningScheduleEvent(week_item_id=item.id,contract_no=item.contract_no,agent_name=item.agent_name,event_type=event_type,from_date=previous,to_date=target,user_id=user.id))
    config=week_config(db);capacity=int(config.get("daily_capacity",15))
    count=db.scalar(select(func.count()).select_from(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id,PlanningWeekItem.scheduled_date==target)) if target else 0
    warning=bool(target and count is not None and count+1>capacity)
    db.commit();db.refresh(item)
    return {**_week_item(item),"event_created":True,"capacity_warning":warning,"daily_capacity":capacity}

@router.post("/alerts/evaluate")
def evaluate_alerts(force:bool=False,background_tasks:BackgroundTasks=None,db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.SUPER_ADMIN]))):
    from datetime import datetime as dt
    week=db.scalar(select(PlanningWeek).where(PlanningWeek.week_start==week_start_for(dt.now(TUNIS).date())))
    if week is None: return {"created":0}
    items=db.scalars(select(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id)).all()
    actions=db.scalars(select(PlanningAction).where(PlanningAction.action_date>=week.week_start,PlanningAction.action_date<=week.week_end)).all()
    config_row=db.get(PlanningAlertSettings,1)
    config=config_row.config if config_row else {"j3_threshold":70,"j1_threshold":90,"j3_workdays":3,"j1_workdays":1,"working_weekdays":[0,1,2,3,4],"eligible_priorities":["P1","P2","P3","P4"],"counted_action_types":None,"alert_email_override":None}
    counted_types=config.get("counted_action_types")
    done={(a.agent_name,a.contract_no) for a in actions if (a.action_type in counted_types if counted_types is not None else a.action_type!="NON_CONTACTE")}
    def workday_offset(end,n):
        day=end
        while n:
            day-=timedelta(days=1)
            if day.weekday() in config.get("working_weekdays",[0,1,2,3,4]) and day.isoformat() not in config.get("holidays",[]):n-=1
        return day
    alert_now=dt.now(TUNIS)
    today=alert_now.date()
    try:evaluation_time=time_type.fromisoformat(config.get("evaluation_time","17:00"))
    except ValueError:evaluation_time=time_type(17,0)
    time_due=alert_now.time().replace(tzinfo=None)>=evaluation_time
    due_types=[]
    if force or (time_due and today==workday_offset(week.week_end,int(config.get("j3_workdays",3)))):due_types.append(("J3_BELOW_70",float(config.get("j3_threshold",70))))
    if force or (time_due and today==workday_offset(week.week_end,int(config.get("j1_workdays",1)))):due_types.append(("J1_BELOW_90",float(config.get("j1_threshold",90))))
    created=0
    for agent in {i.agent_name for i in items}:
        rows=[i for i in items if i.agent_name==agent and i.priority_planned in config.get("eligible_priorities",["P1","P2","P3","P4"])]
        if not rows: continue
        complete=sum(i.status=="REGULARIZED" or (agent,i.contract_no) in done for i in rows)
        rate=complete/len(rows)*100
        for typ,threshold in due_types:
            if rate>=threshold or db.scalar(select(PlanningAlert.id).where(PlanningAlert.week_id==week.id,PlanningAlert.agent_name==agent,PlanningAlert.alert_type==typ)): continue
            row=rows[0]
            from app.core.config import get_settings
            smtp=get_settings()
            configured=bool(smtp.smtp_host and smtp.smtp_from)
            alert=PlanningAlert(week_id=week.id,agent_name=agent,agency_name=row.agency_name,region=row.region,alert_type=typ,threshold=threshold,completion_rate=rate,planned_count=len(rows),done_count=complete,remaining_count=len(rows)-complete,email_status="PENDING" if configured else "NOT_CONFIGURED")
            try:
                with db.begin_nested():db.add(alert);db.flush()
            except IntegrityError:
                continue
            if configured:background_tasks.add_task(__import__("app.services.planning.mail",fromlist=["send_alert_email"]).send_alert_email,alert.id)
            created+=1
    for alert in db.scalars(select(PlanningAlert).where(PlanningAlert.week_id==week.id,PlanningAlert.resolved_at.is_(None))).all():
        rows=[i for i in items if i.agent_name==alert.agent_name and i.priority_planned in config.get("eligible_priorities",["P1","P2","P3","P4"])]
        if rows:
            done_count=sum(i.status=="REGULARIZED" or (alert.agent_name,i.contract_no) in done for i in rows)
            if done_count/len(rows)*100>=float(alert.threshold):alert.resolved_at=dt.now(TUNIS).replace(tzinfo=None)
    db.commit();return {"created":created}


@router.get("/alerts/config")
def get_alert_config(db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.SUPER_ADMIN]))):
    from app.core.config import get_settings
    row=db.get(PlanningAlertSettings,1)
    defaults={"j3_threshold":70,"j1_threshold":90,"j3_workdays":3,"j1_workdays":1,"evaluation_time":"17:00","working_weekdays":[0,1,2,3,4],"holidays":[],"eligible_priorities":["P1","P2","P3","P4"],"counted_action_types":None,"alert_email_override":get_settings().alert_email_override,**week_config(db)}
    return {"config":{**defaults,**(row.config if row else {})}}


@router.put("/alerts/config")
def update_alert_config(payload:dict,db:Session=Depends(get_db),user:User=Depends(require_roles([UserRole.SUPER_ADMIN]))):
    config=payload.get("config")
    if not isinstance(config,dict) or not 0<float(config.get("j3_threshold",70))<=100 or not 0<float(config.get("j1_threshold",90))<=100:
        raise HTTPException(422,detail={"code":"invalid_alert_config","message":"Configuration d’alerte invalide"})
    try:
        config["baseline_offset_days"]=int(config.get("baseline_offset_days",2))
        config["daily_capacity"]=int(config.get("daily_capacity",15))
        time_type.fromisoformat(config.get("creation_time","07:00"))
    except (TypeError,ValueError):
        raise HTTPException(422,detail={"code":"invalid_week_config","message":"Paramètres hebdomadaires invalides"})
    if not 1<=config["baseline_offset_days"]<=14 or config["daily_capacity"]<1 or config.get("baseline_missing_policy","WAIT") not in {"WAIT","USE_LATEST_BEFORE"}:
        raise HTTPException(422,detail={"code":"invalid_week_config","message":"Décalage, politique de base ou capacité invalide"})
    weekdays=config.get("working_weekdays",[0,1,2,3,4])
    if not isinstance(weekdays,list) or not weekdays or any(not isinstance(day,int) or day<0 or day>6 for day in weekdays):
        raise HTTPException(422,detail={"code":"invalid_working_days","message":"Les jours ouvrés doivent être une liste de 0 à 6"})
    config["creation_time"]=time_type.fromisoformat(config.get("creation_time","07:00")).strftime("%H:%M")
    config["baseline_missing_policy"]=config.get("baseline_missing_policy","WAIT")
    config["daily_capacity"]=config.get("daily_capacity",15)
    row=db.get(PlanningAlertSettings,1)
    if row is None:row=PlanningAlertSettings(id=1,config=config,updated_by_user_id=user.id);db.add(row)
    else:row.config=config;row.updated_by_user_id=user.id;row.updated_at=datetime.now(TUNIS).replace(tzinfo=None)
    db.commit();return {"config":row.config}
