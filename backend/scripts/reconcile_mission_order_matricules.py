"""Import/reconcile the GP matricules from the configured Excel source."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.session import SessionLocal
from app.services.mission_orders import reconcile_agent_matricules


def main() -> int:
    parser = argparse.ArgumentParser(description="Rapproche les GP avec agent-mat.xlsx")
    parser.add_argument("--source", type=Path, help="Chemin explicite du fichier Excel")
    args = parser.parse_args()

    with SessionLocal() as db:
        try:
            report = reconcile_agent_matricules(db, args.source)
            db.commit()
        except Exception:
            db.rollback()
            raise

    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
