from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from time import perf_counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import ImportBatch, LoanRaw, RestructuredScheduleRow
from app.models.enums import ImportBatchType
from app.models.planning_entities import PlanningAction, PlanningGenerationRun, PlanningItem, PlanningRuleConfig
from app.services.data_scope import REGION_NORD_AGENCIES
from app.services.planning.config import ensure_default_config, resolve_config
from app.services.planning.risk_engine import calculate_glp, date_gap, par_level, transition_signals
from app.services.planning.score_engine import score_loan
from app.services.planning.visit_expectations import ensure_post_disbursement_expectation, sync_post_disbursement_action


def _record(row: LoanRaw) -> dict:
    return {
        "contract_no": row.contract_no, "client_id": row.client_id,
        "client_name": " ".join(part for part in (row.client_first_name, row.client_name) if part) or None,
        "agency_name": row.agency_name, "agent_name": row.agent_name,
        "principal_outstanding": row.principal_outstanding, "principal_due": row.principal_due,
        "glp": calculate_glp(row.principal_outstanding, row.principal_due),
        "disbursement_amount": row.disbursement_amount,
        "days_overdue": row.days_overdue, "total_due": row.total_due,
        "total_scheduled_amount": row.total_scheduled_amount if row.total_scheduled_amount_provided else None,
        "total_scheduled_amount_provided": row.total_scheduled_amount_provided,
        "next_schedule_date": row.next_schedule_date, "maturity_date": row.maturity_date,
        "disbursement_date": row.disbursement_date, "client_rating": row.client_rating,
        "pd_indicator": row.pd_indicator, "loan_credit_risk": row.loan_credit_risk,
        "last_repayment_date": row.last_repayment_date,
        "restructuration_indicator": row.restructuration_indicator,
        "max_overdue_days": row.max_overdue_days, "total_overdue_days": row.total_overdue_days,
        "category_desc": row.category_desc, "status": row.status,
    }


def _schedule_context(db: Session, snapshot_date: date) -> dict[str, dict]:
    """Return one overdue partial instalment and the next unpaid due date per contract."""
    row = RestructuredScheduleRow
    remaining = (
        func.coalesce(row.principal_due, 0) + func.coalesce(row.interest_due, 0)
        - func.coalesce(row.principal_paid, 0) - func.coalesce(row.interest_paid, 0)
    )
    overdue = select(
        row.account_number.label("contract_no"), row.due_date,
        remaining.label("remaining"),
        func.row_number().over(
            partition_by=row.account_number,
            order_by=(row.due_date.desc(), row.installment_no.desc()),
        ).label("position"),
    ).join(LoanRaw, LoanRaw.contract_no == row.account_number).where(
        LoanRaw.snapshot_date == snapshot_date, row.due_date <= snapshot_date,
        remaining > 0,
    ).subquery()
    upcoming = select(
        row.account_number.label("contract_no"), row.due_date,
        remaining.label("remaining"),
        func.row_number().over(
            partition_by=row.account_number,
            order_by=(row.due_date.asc(), row.installment_no.asc()),
        ).label("position"),
    ).join(LoanRaw, LoanRaw.contract_no == row.account_number).where(
        LoanRaw.snapshot_date == snapshot_date, row.due_date >= snapshot_date,
        remaining > 0,
    ).subquery()
    result: dict[str, dict] = {}
    for contract_no, due_date, amount in db.execute(
        select(overdue.c.contract_no, overdue.c.due_date, overdue.c.remaining)
        .where(overdue.c.position == 1)
    ):
        result.setdefault(contract_no, {}).update({
            "schedule_remaining": amount,
            "schedule_remaining_due_date": due_date,
        })
    for contract_no, due_date, amount in db.execute(
        select(upcoming.c.contract_no, upcoming.c.due_date, upcoming.c.remaining)
        .where(upcoming.c.position == 1)
    ):
        result.setdefault(contract_no, {}).update({
            "next_schedule_date": due_date,
            "next_schedule_remaining": amount,
        })
    return result


def generate_planning(db: Session, snapshot_date: date, *, trigger="MANUAL", triggered_by_user_id=None, import_batch_id=None, rules: PlanningRuleConfig | None=None) -> PlanningGenerationRun:
    """
    Generate planning items for a snapshot date.
    Always finalizes the PlanningGenerationRun with status SUCCESS/WARNING/FAILED and finished_at.
    Caller is responsible for committing the transaction.
    """
    started = perf_counter()
    run = None
    try:
        config_row = rules or ensure_default_config(db)
        config = resolve_config(config_row.config)
        current_rows = db.scalars(select(LoanRaw).where(LoanRaw.snapshot_date == snapshot_date).order_by(LoanRaw.contract_no)).all()
        if not current_rows:
            raise ValueError("Aucun dossier MCR disponible pour cette date")
        previous_date = db.scalar(select(func.max(LoanRaw.snapshot_date)).where(LoanRaw.snapshot_date < snapshot_date))
        previous_rows = db.scalars(select(LoanRaw).where(LoanRaw.snapshot_date == previous_date)).all() if previous_date else []
        previous_by_contract = {row.contract_no: _record(row) for row in previous_rows}
        schedule_by_contract = _schedule_context(db, snapshot_date)
        recent_actions = db.scalars(select(PlanningAction.contract_no).where(PlanningAction.action_date >= snapshot_date - timedelta(days=30), PlanningAction.action_date <= snapshot_date)).all()
        recent_action_counts = Counter(recent_actions)
        snapshot_actions = db.scalars(select(PlanningAction).where(PlanningAction.snapshot_date == snapshot_date).order_by(PlanningAction.action_date, PlanningAction.id)).all()
        actions_by_contract = {}
        for action in snapshot_actions:
            actions_by_contract.setdefault(action.contract_no, []).append(action)
        warnings = []
        gap = date_gap(snapshot_date, previous_date)
        if gap is not None and gap > int(config.get("comparison_gap_warning_days", 5)):
            warnings.append(f"Comparaison sur {gap} jours, pas sur la veille")
        priorities = Counter()
        unknowns = {"client_rating": set(), "pd_indicator": set(), "loan_credit_risk": set()}
        batch_id = import_batch_id
        if batch_id is None:
            batch_id = db.scalar(select(ImportBatch.id).where(ImportBatch.snapshot_date == snapshot_date).order_by(ImportBatch.imported_at.desc(), ImportBatch.id.desc()).limit(1))
        run = PlanningGenerationRun(snapshot_date=snapshot_date, import_batch_id=batch_id, trigger=trigger, status="RUNNING", items_count=0, priority_counts={}, previous_snapshot_date=previous_date, previous_gap_days=gap, warnings=[], rules_version_id=config_row.id, triggered_by_user_id=triggered_by_user_id)
        db.add(run)
        db.flush()
        existing = {item.contract_no: item for item in db.scalars(select(PlanningItem).where(PlanningItem.snapshot_date == snapshot_date)).all()}
        generated_items = {}
        for raw in current_rows:
            data = _record(raw)
            schedule = schedule_by_contract.get(raw.contract_no, {})
            data["schedule_remaining"] = schedule.get("schedule_remaining")
            data["schedule_remaining_due_date"] = schedule.get("schedule_remaining_due_date")
            data["next_schedule_date"] = schedule.get("next_schedule_date") or data.get("next_schedule_date")
            data["recent_action_count"] = recent_action_counts.get(raw.contract_no, 0)
            previous = previous_by_contract.get(raw.contract_no)
            score = score_loan(data, previous, config, today=snapshot_date)
            delta = raw.days_overdue - previous["days_overdue"] if previous else None
            glp_delta = data["glp"] - previous["glp"] if previous and data["glp"] is not None and previous["glp"] is not None else None
            signals = transition_signals(raw.days_overdue, previous.get("days_overdue") if previous else None)
            if previous is None:
                signals.append("NOUVEAU_DOSSIER")
            if any(
                candidate.get("code") == "SCHEDULE_DUE_TODAY"
                for candidate in score["score_breakdown"].get("candidates", [])
            ):
                signals.append("SCHEDULE_DUE_TODAY")
            for field in unknowns:
                value = data.get(field)
                if value is not None and str(value).upper() not in config.get("mappings", {}).get(field, {}):
                    unknowns[field].add(str(value))
            priorities[score["priority"]] += 1
            region = "NORD" if raw.agency_name.upper() in REGION_NORD_AGENCIES else "SUD"
            item = existing.get(raw.contract_no)
            action_history = actions_by_contract.get(raw.contract_no, [])
            latest_action = action_history[-1] if action_history else None
            if item:
                status = item.status
            elif latest_action and latest_action.action_type in {"PAIEMENT_EFFECTUE", "ESCALADE"}:
                status = "DONE"
            elif latest_action and latest_action.action_type in {"CONTACTE", "PROMESSE_DE_PAIEMENT", "VISITE_EFFECTUEE", "DIFFICULTE_IDENTIFIEE"}:
                status = "IN_PROGRESS"
            else:
                status = "TODO"
            fields = dict(snapshot_date=snapshot_date, contract_no=raw.contract_no, client_id=raw.client_id, client_name=data["client_name"], agency_name=raw.agency_name, agent_name=raw.agent_name, region=region, dpd=raw.days_overdue, glp=data["glp"], total_due=raw.total_due, total_scheduled=data["total_scheduled_amount"], par_level=par_level(raw.days_overdue, config), dpd_evolution=delta, glp_evolution=glp_delta, previous_snapshot_date=previous_date, signals=signals, risk_score=score["risk_score"], final_score=score["final_score"], action_bonus=Decimal("0"), score_breakdown=score["score_breakdown"], priority=score["priority"], risk_reasons=score["risk_reasons"], recommended_action=score["recommended_action"], status=status, is_planning_eligible=score["is_planning_eligible"], planning_exclusion_reason=score["planning_exclusion_reason"], rules_version_id=config_row.id, generation_run_id=run.id, import_batch_id=raw.import_batch_id, generated_at=datetime.now(timezone.utc).replace(tzinfo=None), source_data={**{k: str(v) if isinstance(v, (Decimal, date)) else v for k,v in data.items()}, "total_scheduled_amount_provided": raw.total_scheduled_amount_provided})
            if item:
                for key, value in fields.items():
                    setattr(item, key, value)
                generated_items[raw.contract_no] = item
            else:
                item = PlanningItem(**fields)
                db.add(item)
                generated_items[raw.contract_no] = item
        for field, values in unknowns.items():
            if values:
                warnings.append(f"Valeurs sans mapping ({field}): {', '.join(sorted(values)[:20])}")
        if any(row.principal_outstanding is None or row.principal_due is None or row.principal_outstanding < 0 or row.principal_due < 0 for row in current_rows):
            warnings.append("Montants de principal manquants ou négatifs détectés")
        run.items_count = len(current_rows)
        run.priority_counts = dict(priorities)
        run.warnings = warnings
        run.status = "WARNING" if warnings else "SUCCESS"
        run.duration_ms = round((perf_counter() - started) * 1000)
        run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.flush()
        for raw in current_rows:
            item = generated_items.get(raw.contract_no)
            if item is not None:
                ensure_post_disbursement_expectation(db, raw, item, today=snapshot_date)
        for contract_no, actions in actions_by_contract.items():
            item = generated_items.get(contract_no)
            if item is not None:
                for action in actions:
                    action.planning_item_id = item.id
                    sync_post_disbursement_action(db, action)
        return run
    except Exception as exc:
        if run is not None:
            run.status = "FAILED"
            run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
            run.warnings = (run.warnings or []) + [f"Exception: {type(exc).__name__}: {exc}"]
            run.duration_ms = round((perf_counter() - started) * 1000)
            db.flush()
        raise
