"""Explicit maintenance for GP-account normalization and stale Planning runs."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))

from app.db.session import SessionLocal
from app.models.entities import Agent, User
from app.models.planning_entities import PlanningGenerationRun
from app.services.user_accounts import ensure_agent_accounts, normalize_existing_accounts


def _report(db) -> dict:
    stale = list(db.scalars(select(PlanningGenerationRun).where(PlanningGenerationRun.status.in_(["RUNNING", "PENDING"]))).all())
    return {
        "active_agents": db.scalar(select(func.count()).select_from(Agent).where(Agent.is_active.is_(True))) or 0,
        "users_with_agent": db.scalar(select(func.count()).select_from(User).where(User.agent_id.is_not(None))) or 0,
        "stale_planning_runs": [{"id": row.id, "status": row.status, "snapshot_date": str(row.snapshot_date)} for row in stale],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Report or explicitly maintain runtime state.")
    parser.add_argument("--report", action="store_true", help="Read-only report (default).")
    parser.add_argument("--apply-gp-normalization", action="store_true")
    parser.add_argument("--apply-stale-planning-runs", action="store_true")
    parser.add_argument("--confirm", action="store_true", help="Acknowledge reviewed report and approval.")
    args = parser.parse_args()
    apply = args.apply_gp_normalization or args.apply_stale_planning_runs
    if apply and not args.confirm:
        parser.error("Maintenance writes require --confirm after reviewing --report")

    with SessionLocal() as db:
        before = _report(db)
        if not apply:
            print(json.dumps(before, ensure_ascii=False, indent=2))
            return 0
        if args.apply_gp_normalization:
            ensure_agent_accounts(db, create_missing=False)
            normalize_existing_accounts(db)
        if args.apply_stale_planning_runs:
            for row in db.scalars(select(PlanningGenerationRun).where(PlanningGenerationRun.status.in_(["RUNNING", "PENDING"]))).all():
                row.status = "FAILED"
                row.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
                row.warnings = (row.warnings or []) + ["interrompue avant maintenance explicite"]
        db.commit()
        print(json.dumps({"before": before, "after": _report(db)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
