"""Phase 10 security & hardening verification tests (unit/contract/policy)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_api.auth.rate_limit import LoginRateLimiter  # noqa: E402
from stratum_api.main import create_app  # noqa: E402
from stratum_core.config import Settings  # noqa: E402
from stratum_core.evaluation.fixture_protocol import sanitize_csv_cell  # noqa: E402


def _test_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "env": "test",
        "database_url": "postgresql+psycopg://u:p@127.0.0.1:5439/stratum_test",
        "cookie_secure": False,
        "allow_local_fixture_ingest": False,
        "cors_allowed_origins": "",
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_route_authz_matrix_covers_every_openapi_operation() -> None:
    oa = json.loads((REPO_ROOT / "apps" / "web" / "openapi.json").read_text("utf-8"))
    mat = json.loads((REPO_ROOT / "docs" / "security" / "route-authz-matrix.json").read_text("utf-8"))
    oa_ops = {
        (m.upper(), p)
        for p, d in oa["paths"].items()
        for m in d
        if m.lower() in ("get", "post", "put", "patch", "delete")
    }
    mat_ops = {(e["method"], e["path"]) for e in mat["operations"]}
    assert mat["missing_operations"] == []
    assert oa_ops == mat_ops
    assert len(oa_ops) == 34


def test_security_headers_and_no_store_on_api() -> None:
    class _DummyCM:
        def close(self) -> None:
            return None

    app = create_app(settings=_test_settings(), session_factory=lambda: _DummyCM())  # type: ignore[arg-type,return-value]
    with TestClient(app) as client:
        r_live = client.get("/health/live")
        assert r_live.status_code == 200
        assert r_live.headers["X-Content-Type-Options"] == "nosniff"
        assert r_live.headers["X-Frame-Options"] == "DENY"
        assert r_live.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert r_live.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
        assert r_live.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert "Strict-Transport-Security" not in r_live.headers

        # Unauthenticated /api/v1/auth/me MUST fail closed (401) + Cache-Control: no-store
        r_api = client.get("/api/v1/auth/me")
        assert r_api.status_code == 401
        assert r_api.headers.get("Cache-Control") == "no-store"

    # Production settings enforce HSTS header
    prod_app = create_app(
        settings=_test_settings(env="production", cookie_secure=True, allow_local_fixture_ingest=False),
        session_factory=lambda: _DummyCM(),  # type: ignore[arg-type,return-value]
    )
    with TestClient(prod_app) as prod_client:
        r_prod = prod_client.get("/health/live")
        assert "max-age=31536000" in r_prod.headers.get("Strict-Transport-Security", "")
        assert prod_client.get("/docs").status_code == 404


def test_production_config_fails_closed_on_unsafe_options() -> None:
    with pytest.raises(ValidationError):
        _test_settings(env="production", cookie_secure=False)
    with pytest.raises(ValidationError):
        _test_settings(env="production", cookie_secure=True, allow_local_fixture_ingest=True)
    with pytest.raises(ValueError, match="Wildcard CORS"):
        _ = _test_settings(cors_allowed_origins="*").cors_origins_list


def test_csv_formula_injection_neutralization() -> None:
    for payload in ("=1+1", "+cmd|' /C calc'!A0", "-2+3", "@SUM(A1:A2)", "\t=1+1", "\r\n+1+1", "  =HYPERLINK()"):
        safe = sanitize_csv_cell(payload)
        assert safe.startswith("'"), f"Failed to neutralize {payload!r} -> {safe!r}"
    assert sanitize_csv_cell("0.5714") == "0.5714"
    assert sanitize_csv_cell(0.5714) == "0.5714"


def test_login_rate_limiter_sliding_window_and_bound() -> None:
    lim = LoginRateLimiter(max_attempts=3, window_seconds=60, max_keys=5)
    for _ in range(3):
        assert not lim.is_limited("user:a")
        lim.record_failure("user:a")
    assert lim.is_limited("user:a")
    lim.reset("user:a")
    assert not lim.is_limited("user:a")
    # Bounded memory eviction
    for i in range(20):
        lim.record_failure(f"k{i}")
    assert len(lim._buckets) <= 5


def test_secret_scan_report_clean_and_sentinel_detected() -> None:
    report_path = REPO_ROOT / "artifacts" / "phase10_secret_scan.json"
    if not report_path.is_file():
        pytest.skip("Gitignored artifacts/phase10_secret_scan.json not present in CI checkout.")
    rep = json.loads(report_path.read_text("utf-8"))
    assert rep["findings_count"] == 0
    assert rep["synthetic_sentinel_detected"] is True
    assert rep["files_scanned"] > 50


def test_compose_hardening_attributes_present() -> None:
    txt = (REPO_ROOT / "compose.yaml").read_text("utf-8")
    assert txt.count("no-new-privileges:true") >= 3
    assert txt.count("cap_drop:") >= 3
    assert "mem_limit:" in txt
    assert "pids_limit:" in txt
    assert "docker.sock" not in txt
    assert "privileged: true" not in txt
