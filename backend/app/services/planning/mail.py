import logging
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.entities import User
from app.models.enums import UserRole
from app.models.planning_entities import PlanningAlert, PlanningAlertSettings, PlanningWeek, PlanningWeekItem
from app.services.agent_identity import normalized_agent_name_key

logger = logging.getLogger(__name__)


def send_alert_email(alert_id: int) -> None:
    settings = get_settings()
    if not all((settings.smtp_host, settings.smtp_from)):
        logger.warning("Planning alert email is not configured (alert_id=%s)", alert_id)
        return
    with SessionLocal() as db:
        alert = db.get(PlanningAlert, alert_id)
        if not alert or alert.email_status in {"SENT", "SKIPPED"} or alert.email_attempts >= 3:
            return
        config_row = db.get(PlanningAlertSettings, 1)
        override = config_row.config.get("alert_email_override") if config_row else settings.alert_email_override
        candidates = db.scalars(select(User).where(User.role == UserRole.PORTFOLIO_MANAGER, User.is_active.is_(True))).all()
        agent = next((u for u in candidates if normalized_agent_name_key(u.full_name) == normalized_agent_name_key(alert.agent_name)), None)
        recipient = override or (agent.email if agent else None)
        if not recipient:
            alert.email_status = "SKIPPED"
            alert.email_error = "Destinataire non configuré"
            db.commit()
            return
        week = db.get(PlanningWeek, alert.week_id)
        items = db.scalars(select(PlanningWeekItem).where(PlanningWeekItem.week_id == alert.week_id, PlanningWeekItem.agent_name == alert.agent_name)).all()
        high_priority_remaining = sum(i.priority_planned in {"P1", "P2"} and i.status not in {"DONE", "REGULARIZED"} for i in items)
        real_recipient = agent.email if agent else "destinataire GP indisponible"
        subject_prefix = f"[Pour : {real_recipient}] " if override else ""
        message = EmailMessage()
        message["Subject"] = f"{subject_prefix}Planning DAO · {alert.alert_type} · {week.week_start if week else ''}"
        message["From"] = settings.smtp_from
        message["To"] = recipient
        message.set_content(
            f"Agent : {alert.agent_name}\nSemaine : {week.week_start if week else '—'} au {week.week_end if week else '—'}\n"
            f"Seuil : {alert.threshold}% · Taux actuel : {alert.completion_rate}%\n"
            f"Dossiers planifiés : {alert.planned_count} · traités : {alert.done_count} · restants : {alert.remaining_count}\n"
            f"Dossiers P1/P2 non traités : {high_priority_remaining}\n"
        )
        now = datetime.utcnow()
        if alert.email_last_attempt_at and now - alert.email_last_attempt_at < timedelta(minutes=30):
            return
        alert.email_attempts += 1
        alert.email_last_attempt_at = now
        try:
            if settings.smtp_use_ssl:
                smtp_connection = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10, context=ssl.create_default_context())
            else:
                smtp_connection = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
            with smtp_connection as smtp:
                if settings.smtp_use_tls and not settings.smtp_use_ssl:
                    smtp.starttls(context=ssl.create_default_context())
                if settings.smtp_username:
                    smtp.login(settings.smtp_username, settings.smtp_password or "")
                smtp.send_message(message)
            alert.email_status = "SENT"
            alert.email_sent_at = __import__("datetime").datetime.utcnow()
            alert.email_error = None
        except Exception as exc:
            alert.email_status = "FAILED"
            alert.email_error = str(exc)[:1000]
            logger.warning("Planning alert email failed (alert_id=%s): %s", alert_id, type(exc).__name__)
        db.commit()
