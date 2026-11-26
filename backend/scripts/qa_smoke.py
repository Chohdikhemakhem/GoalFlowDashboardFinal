"""Read-only HTTP smoke checks for the isolated QA environment.

The script deliberately targets the exposed QA port only and writes a JSON
result to the path supplied by QA_RESULT_PATH. It never calls mutation routes.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

BASE_URL = os.getenv("QA_BASE_URL", "http://127.0.0.1:18000")
PASSWORD = "QaOnly-Password-2026!"
ROLES = [
    "super_admin", "admin", "support", "committee_member", "portfolio_manager",
    "agency_manager", "regional_manager_nord", "regional_manager_sud",
]
ROLE_EMAILS = {"portfolio_manager": "gp.qa@microcred.com.tn"}


def probe(client: httpx.Client, label: str, path: str, expected: set[int]) -> dict:
    started = time.perf_counter()
    response = client.get(path)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    return {
        "label": label,
        "path": path,
        "status": response.status_code,
        "expected": sorted(expected),
        "passed": response.status_code in expected,
        "elapsed_ms": elapsed_ms,
        "response_bytes": len(response.content),
    }


def main() -> int:
    results: list[dict] = []
    with httpx.Client(base_url=BASE_URL, timeout=20, follow_redirects=False) as client:
        results.append(probe(client, "health", "/health", {200}))
        for role in ROLES:
            email = "qa.super_admin@invalid.example" if role == "super_admin" else ROLE_EMAILS.get(role, f"qa.{role}@invalid.example")
            login = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
            results.append({"label": f"login:{role}", "path": "/api/v1/auth/login", "status": login.status_code, "expected": [200], "passed": login.status_code == 200, "elapsed_ms": None, "response_bytes": len(login.content)})
            if login.status_code != 200:
                continue
            results.append(probe(client, f"me:{role}", "/api/v1/auth/me", {200}))
            results.append(probe(client, f"savings-summary:{role}", "/api/v1/savings/summary", {200, 403}))
            results.append(probe(client, f"planning-rules:{role}", "/api/v1/planning/rules", {200, 403}))
            client.post("/api/v1/auth/logout")

    document = {
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "base_url": BASE_URL,
        "results": results,
        "passed": sum(1 for result in results if result["passed"]),
        "failed": sum(1 for result in results if not result["passed"]),
    }
    destination = Path(os.getenv("QA_RESULT_PATH", "qa_smoke_results.json"))
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(document, ensure_ascii=False))
    return 1 if document["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
