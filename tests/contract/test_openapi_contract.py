"""Contract tests verifying exported OpenAPI schema matches live FastAPI app."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stratum_api.main import create_app
from stratum_core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMITTED_OPENAPI = REPO_ROOT / "apps" / "web" / "openapi.json"


@pytest.mark.contract
def test_openapi_matches_committed_schema_and_has_only_phase01_routes(
    unit_settings: Settings,
) -> None:
    app = create_app(settings=unit_settings)
    live_schema = app.openapi()
    assert COMMITTED_OPENAPI.exists(), "apps/web/openapi.json missing; run export_openapi.py"
    committed = json.loads(COMMITTED_OPENAPI.read_text(encoding="utf-8"))
    assert live_schema == committed

    expected_paths = {
        "/health/live",
        "/health/ready",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
        "/api/v1/repositories",
        "/api/v1/repositories/{repo_id}",
        "/api/v1/repositories/{repo_id}/sync",
        "/api/v1/repositories/{repo_id}/snapshots",
        "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/structure",
        "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/symbols/{symbol_version_id}",
        "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/dynamic-memory",
        "/api/v1/repositories/{repo_id}/diff",
        "/api/v1/retrieval/modes",
        "/api/v1/retrieval/query",
        "/api/v1/evaluations",
        "/api/v1/evaluations/{run_id}",
        "/api/v1/evaluations/{run_id}/export",
        "/api/v1/models",
        "/api/v1/models/audits",
        "/api/v1/models/checkpoints",
        "/api/v1/models/checkpoints/{checkpoint_key}",
        "/api/v1/models/{checkpoint_id}/promote",
        "/api/v1/models/{checkpoint_id}/rollback",
        "/api/v1/training/runs",
        "/api/v1/training/consolidations",
        "/api/v1/jobs",
        "/api/v1/jobs/diagnostics",
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/{job_id}/cancel",
        "/api/v1/jobs/{job_id}/retry",
    }
    assert set(live_schema["paths"].keys()) == expected_paths


@pytest.mark.contract
def test_health_live_minimal_and_headers(unit_settings: Settings) -> None:
    app = create_app(settings=unit_settings)
    client = TestClient(app)
    res = client.get("/health/live")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}
    assert "x-correlation-id" in res.headers
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"


@pytest.mark.contract
def test_health_ready_reports_not_ready_and_model_false_when_db_down(
    unit_settings: Settings,
) -> None:
    app = create_app(settings=unit_settings)
    with TestClient(app) as client:
        res = client.get("/health/ready")
    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "not_ready"
    assert body["database"]["ready"] is False
    assert body["model_availability"]["available"] is False
    assert body["model_availability"]["status"] == "not_configured"
