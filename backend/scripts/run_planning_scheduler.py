"""Run the Planning scheduler as an explicit, separate worker process."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))

from app.db.schema_check import assert_schema_compatible
from app.db.session import engine
from app.services.planning.scheduler import planning_scheduler


def main() -> int:
    assert_schema_compatible(engine)
    asyncio.run(planning_scheduler())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
