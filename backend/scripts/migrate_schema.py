"""Explicit, operator-confirmed schema migration command.

This command is deliberately not called by FastAPI, Docker Compose or seed.py.
Use it only against an approved, backed-up environment.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))

from app.db.base import Base
from app.db.migrations import add_missing_columns
from app.db.schema_check import SchemaCompatibilityError, assert_schema_compatible, schema_compatibility_issues
from app.db.session import engine
from app.models import *  # noqa: F403


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect or explicitly migrate the MicroCred schema.")
    parser.add_argument("--check", action="store_true", help="Read schema metadata only (default).")
    parser.add_argument("--apply", action="store_true", help="Apply the existing migration procedure.")
    parser.add_argument("--confirm", action="store_true", help="Acknowledge that a reviewed backup exists.")
    parser.add_argument("--allow-destructive", action="store_true", help="Acknowledge legacy migration paths may contain destructive DDL.")
    args = parser.parse_args()

    if not args.apply:
        issues = schema_compatibility_issues(engine)
        if issues:
            print("Schema incompatible:")
            print("\n".join(f"- {issue}" for issue in issues))
            return 1
        print("Schema compatible; no write was performed.")
        return 0

    if not (args.confirm and args.allow_destructive):
        parser.error("--apply requires both --confirm and --allow-destructive after backup review")

    # These are intentionally explicit: they must never run during API startup.
    Base.metadata.create_all(bind=engine)
    add_missing_columns(engine)
    try:
        assert_schema_compatible(engine)
    except SchemaCompatibilityError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print("Migration completed and schema verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
