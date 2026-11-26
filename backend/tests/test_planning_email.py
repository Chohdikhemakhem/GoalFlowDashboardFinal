from datetime import date
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models.entities import Agency, Agent, User
from app.models.enums import UserRole
from app.models.planning_entities import PlanningAlert, PlanningAlertSettings, PlanningWeek
from app.services.planning import mail


def test_alert_email_uses_explicit_override_and_records_smtp_acceptance(monkeypatch):
    """No network: a fake SMTP transport proves only hand-off to SMTP."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        agency = Agency(name="Agence test")
        db.add(agency); db.flush()
        agent = Agent(name="Dao Test", agency_id=agency.id)
        db.add(agent); db.flush()
        db.add(User(email="dao.real@example.test", full_name="Dao Test", hashed_password="x", role=UserRole.PORTFOLIO_MANAGER, agency_id=agency.id, agent_id=agent.id, is_active=True))
        week = PlanningWeek(week_start=date(2026, 10, 12), week_end=date(2026, 10, 16), status="OPEN")
        db.add(week); db.flush()
        db.add(PlanningAlertSettings(id=1, config={"alert_email_override": "authorized.test@example.test"}))
        alert = PlanningAlert(week_id=week.id, agent_name="Dao Test", agency_name=agency.name, alert_type="J3_BELOW_70", threshold=70, completion_rate=10, planned_count=10, done_count=1, remaining_count=9, email_status="PENDING")
        db.add(alert); db.commit()
        alert_id = alert.id

    messages = []
    class FakeSMTP:
        def __init__(self, *_args, **_kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def starttls(self, **_kwargs): pass
        def login(self, *_args): pass
        def send_message(self, message): messages.append(message)

    monkeypatch.setattr(mail, "SessionLocal", factory)
    monkeypatch.setattr(mail, "get_settings", lambda: SimpleNamespace(smtp_host="smtp.test", smtp_port=587, smtp_from="noreply@example.test", smtp_use_ssl=False, smtp_use_tls=True, smtp_username=None, smtp_password=None, alert_email_override=None))
    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    mail.send_alert_email(alert_id)

    with factory() as db:
        alert = db.get(PlanningAlert, alert_id)
        assert alert.email_status == "SENT"
        assert alert.email_attempts == 1
    assert len(messages) == 1
    assert messages[0]["To"] == "authorized.test@example.test"
    assert "dao.real@example.test" in messages[0]["Subject"]
