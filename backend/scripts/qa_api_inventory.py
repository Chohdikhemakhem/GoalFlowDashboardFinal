"""Read-only QA API inventory and smoke probe.

The script deliberately exercises only GET operations without path or required
query parameters.  It records every OpenAPI operation so QA reports can make
the unexecuted write and parameterized endpoints explicit rather than silently
omitting them.  It must only target the isolated QA API.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import httpx


BASE_URL = os.getenv("QA_API_BASE_URL", "http://127.0.0.1:18000").rstrip("/")
OUTPUT = Path(os.getenv("QA_API_INVENTORY_OUTPUT", "qa_api_inventory.json"))
QA_EMAIL = os.getenv("QA_SUPER_ADMIN_EMAIL", "qa.super_admin@invalid.example")
QA_PASSWORD = os.getenv("QA_SUPER_ADMIN_PASSWORD", "QaOnly-Password-2026!")


def request(session: httpx.Client, method: str, url: str, **kwargs: object) -> int:
    response = session.request(method, url, timeout=5, **kwargs)
    return response.status_code


def main() -> None:
    if ":18000" not in BASE_URL and "qa" not in BASE_URL:
        raise SystemExit("Refusing to run outside the QA API; set QA_API_BASE_URL to the QA service.")

    openapi = httpx.get(f"{BASE_URL}/openapi.json", timeout=5).json()
    session = httpx.Client()
    login = session.post(
        f"{BASE_URL}/api/v1/auth/login",
        json={"email": QA_EMAIL, "password": QA_PASSWORD},
        timeout=5,
    )
    login.raise_for_status()

    inventory: list[dict[str, object]] = []
    for path, methods in sorted(openapi["paths"].items()):
        for method, operation in sorted(methods.items()):
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            parameters = operation.get("parameters", [])
            has_path_parameter = "{" in path
            has_required_query = any(
                parameter.get("in") == "query" and parameter.get("required")
                for parameter in parameters
            )
            row: dict[str, object] = {
                "method": method.upper(),
                "path": path,
                "operation_id": operation.get("operationId"),
                "summary": operation.get("summary"),
                "auth_declared": bool(operation.get("security")),
                "has_path_parameter": has_path_parameter,
                "has_required_query": has_required_query,
                "status": "NOT RUN",
                "reason": "Write operation or parameters require an explicit QA scenario.",
                "unauthenticated_http": None,
                "super_admin_http": None,
            }
            if method.lower() == "get" and not has_path_parameter and not has_required_query:
                url = f"{BASE_URL}{path}"
                try:
                    row["unauthenticated_http"] = request(httpx.Client(), "GET", url)
                    row["super_admin_http"] = request(session, "GET", url)
                    row["status"] = "PASS"
                    row["reason"] = "Read-only GET executed once unauthenticated and once as QA SUPER_ADMIN."
                except httpx.HTTPError as exc:
                    row["status"] = "FAIL"
                    row["reason"] = f"Request error: {exc}"
            inventory.append(row)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": BASE_URL,
        "operation_count": len(inventory),
        "executed_read_only_gets": sum(row["status"] != "NOT RUN" for row in inventory),
        "inventory": inventory,
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: payload[key] for key in ("operation_count", "executed_read_only_gets")}, indent=2))


if __name__ == "__main__":
    main()
