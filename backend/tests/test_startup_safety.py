from __future__ import annotations

from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent


def test_fastapi_startup_has_no_automatic_schema_or_data_writes():
    source = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
    forbidden = (
        "Base.metadata.create_all",
        "add_missing_columns(",
        "ensure_agent_accounts(",
        "normalize_existing_accounts(",
        "ensure_default_config(",
        "ensure_default_module_visibility(",
        "ensure_geographic_reference(",
    )
    assert all(token not in source for token in forbidden)
    assert "assert_schema_compatible(engine)" in source


def test_normal_compose_startup_never_invokes_seed():
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "scripts/seed.py" not in compose
    assert "PLANNING_SCHEDULER_ENABLED: ${PLANNING_SCHEDULER_ENABLED:-false}" in compose


def test_deployment_preparation_requires_explicit_demo_seed_opt_in():
    source = (BACKEND_ROOT / "scripts" / "prepare_deployment.py").read_text(encoding="utf-8")
    assert 'parser.add_argument(\n        "--seed-demo"' in source
    assert "if not self.seed_demo:" in source
    assert 'if self.env_name == "prod":' in source


# Keep this file intentionally source-only: importing app.main would create an
# engine and is outside the safety property verified here.
