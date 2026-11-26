import asyncio
import logging
from datetime import datetime, time, timedelta

from fastapi import BackgroundTasks
from sqlalchemy import select, text

from app.db.session import SessionLocal
from app.models.entities import User
from app.models.enums import UserRole
from app.models.planning_entities import PlanningAction, PlanningAlert, PlanningAlertSettings, PlanningWeek, PlanningWeekItem
from app.services.planning.weekly import TUNIS, ensure_week

logger = logging.getLogger(__name__)


async def planning_scheduler() -> None:
    while True:
        try:
            await asyncio.to_thread(_run_once)
        except Exception:
            logger.warning("Planning scheduler pass failed; application remains available", exc_info=True)
        await asyncio.sleep(60)


def _run_once() -> None:
    now = datetime.now(TUNIS)
    with SessionLocal() as db:
        if db.bind.dialect.name == "postgresql":
            acquired = db.scalar(text("SELECT pg_try_advisory_xact_lock(7419283106)"))
            if not acquired:
                db.rollback()
                return
        from app.services.planning.weekly import week_config
        config = week_config(db)
        try:
            hour, minute = (int(part) for part in (config.get("creation_time") or "07:00").split(":", 1))
            creation_time = time(hour, minute)
        except (AttributeError, TypeError, ValueError):
            creation_time = time(7, 0)
        # Close prior open weeks once the next week has begun.
        prior = db.scalars(select(PlanningWeek).where(PlanningWeek.status == "OPEN", PlanningWeek.week_end < now.date())).all()
        for week in prior:
            config_row=db.get(PlanningAlertSettings,1);config=config_row.config if config_row else {}
            eligible=set(config.get("eligible_priorities",["P1","P2","P3","P4"]))
            counted=config.get("counted_action_types")
            items=db.scalars(select(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id)).all()
            actions=db.scalars(select(PlanningAction).where(PlanningAction.action_date>=week.week_start,PlanningAction.action_date<=week.week_end)).all()
            treated={(a.agent_name,a.contract_no) for a in actions if (a.action_type in counted if counted is not None else a.action_type!="NON_CONTACTE")}
            stats={}
            for agent in {i.agent_name for i in items}:
                cohort=[i for i in items if i.agent_name==agent and i.priority_planned in eligible]
                done=sum(i.status in {"DONE","REGULARIZED"} or (agent,i.contract_no) in treated for i in cohort)
                stats[agent]={"planned":len(cohort),"treated":done,"completion_rate":done/len(cohort)*100 if cohort else None}
            week.final_stats={"agents":stats,"closed_at":now.isoformat()}
            week.status = "CLOSED"
            week.closed_at = now.replace(tzinfo=None)
        start = now.date() - timedelta(days=now.weekday())
        if now >= datetime.combine(start, creation_time, tzinfo=TUNIS):
            ensure_week(db, trigger="SCHEDULER")
        db.commit()
        from app.api.v1.planning import evaluate_alerts
        user = db.scalar(select(User).where(User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True)))
        if user:
            tasks = BackgroundTasks()
            evaluate_alerts(False, tasks, db, user)
            asyncio_tasks = tasks.tasks
        else:
            asyncio_tasks = []
        retry_ids = db.scalars(select(PlanningAlert.id).where(PlanningAlert.email_status == "FAILED", PlanningAlert.email_attempts < 3)).all()
        from app.services.planning.mail import send_alert_email
        for alert_id in retry_ids:
            asyncio_tasks.append(type("Task", (), {"func": send_alert_email, "args": (alert_id,), "kwargs": {}})())
    for task in asyncio_tasks:
        task.func(*task.args, **task.kwargs)
