"""Explicit, idempotent runtime-reference initialization command."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))

from app.db.session import SessionLocal
from app.services.geography import ensure_geographic_reference
from app.services.module_visibility import ensure_default_module_visibility
from app.services.planning.config import ensure_default_config


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize missing reference configuration only.")
    parser.add_argument("--apply", action="store_true", help="Perform the idempotent initialization.")
    parser.add_argument("--confirm", action="store_true", help="Acknowledge the target environment was reviewed.")
    args = parser.parse_args()
    if not (args.apply and args.confirm):
        parser.error("Initialization is disabled by default; use --apply --confirm")

    with SessionLocal() as db:
        ensure_geographic_reference(db)
        ensure_default_config(db)
        ensure_default_module_visibility(db)
        db.commit()
    print("Runtime references initialized without overwriting existing settings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
