from copy import deepcopy
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.planning_defaults import DEFAULT_PLANNING_CONFIG
from app.db.base import Base
from app.models.entities import User
from app.models.planning_entities import PlanningRuleAudit
from app.services.planning.config import create_config_version, ensure_default_config


def test_rule_changes_are_versioned_and_audited_transactionally():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(
            email="super-admin@example.test",
            full_name="Super Admin",
            hashed_password="x",
            role="super_admin",
            is_active=True,
        )
        db.add(user)
        db.flush()
        active = ensure_default_config(db)
        db.commit()

        changed = deepcopy(DEFAULT_PLANNING_CONFIG)
        changed["comparison_gap_warning_days"] = 7
        version = create_config_version(db, changed, user.id, "Ajustement contrôlé")
        db.commit()

        audit = db.scalar(select(PlanningRuleAudit).order_by(PlanningRuleAudit.id.desc()))
        assert version.is_active is True
        assert audit is not None
        assert audit.operation == "UPDATE"
        assert audit.changed_by_user_id == user.id
        assert audit.previous_config["comparison_gap_warning_days"] == active.config["comparison_gap_warning_days"]
        assert audit.new_config["comparison_gap_warning_days"] == 7

