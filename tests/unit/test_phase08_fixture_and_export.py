"""Phase 08 unit tests: fixture eval protocol, CSV injection guard, SDK & CLI security."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
for pkg in ("packages/sdk", "packages/cli"):
    p = str(REPO_ROOT / pkg)
    if p not in sys.path:
        sys.path.insert(0, p)

from stratum_cli.main import main as cli_main  # noqa: E402
from stratum_sdk import StratumClient, StratumClientError  # noqa: E402

from stratum_core.evaluation.fixture_protocol import (  # noqa: E402
    FIXTURE_C0_SHA,
    FIXTURE_C3_SHA,
    fixture_smoke_protocol_sha256,
    sanitize_csv_cell,
    select_fixture_queries_for_commit,
)


def test_fixture_protocol_hash_deterministic_and_commit_scoped() -> None:
    h1 = fixture_smoke_protocol_sha256()
    h2 = fixture_smoke_protocol_sha256()
    assert h1 == h2 and len(h1) == 64

    c0_qs = select_fixture_queries_for_commit(
        FIXTURE_C0_SHA,
        {
            "pkg/auth/tokens.py::TokenService.validate_token",
            "pkg/auth/legacy.py::old_verify",
        },
    )
    ids_c0 = {q["query_id"] for q in c0_qs}
    assert "fs_01_validate_token" in ids_c0
    assert "fs_05_old_verify_c0" in ids_c0
    assert "fs_06_old_verify_deleted_c3" not in ids_c0
    assert "fs_09_ood_no_answer" in ids_c0

    c3_qs = select_fixture_queries_for_commit(
        FIXTURE_C3_SHA,
        {
            "pkg/auth/tokens.py::TokenService.validate_token",
            "pkg/auth/tokens.py::TokenService.rotate_token",
        },
    )
    ids_c3 = {q["query_id"] for q in c3_qs}
    assert "fs_06_old_verify_deleted_c3" in ids_c3
    assert "fs_05_old_verify_c0" not in ids_c3
    neg = next(q for q in c3_qs if q["query_id"] == "fs_06_old_verify_deleted_c3")
    assert neg["is_no_answer"] is True


def test_csv_formula_injection_neutralized() -> None:
    assert sanitize_csv_cell("=CMD|' /C calc'!A0").startswith("'")
    assert sanitize_csv_cell("+1+1").startswith("'")
    assert sanitize_csv_cell("-2+3").startswith("'")
    assert sanitize_csv_cell("@SUM(A1)").startswith("'")
    assert sanitize_csv_cell("\t=1").startswith("'")
    assert sanitize_csv_cell("normal_metric") == "normal_metric"
    assert sanitize_csv_cell(0.5) == "0.5"
    assert sanitize_csv_cell(None) == ""


def test_sdk_enforces_https_non_loopback_and_csrf() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        StratumClient("http://example.com:8001")

    with pytest.raises(ValueError, match="Invalid"):
        StratumClient("ftp://127.0.0.1:8001")

    seen_csrf: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/auth/login":
            return httpx.Response(200, json={"csrf_token": "tok_abc"})
        if req.url.path == "/api/v1/retrieval/query":
            seen_csrf.append(req.headers.get("X-STRATUM-CSRF", ""))
            return httpx.Response(200, json={"abstained": True, "results": []})
        if req.url.path == "/api/v1/auth/logout":
            return httpx.Response(204)
        if req.url.path == "/api/v1/models":
            return httpx.Response(
                403,
                json={"error": {"code": "FORBIDDEN", "message": "denied"}},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with StratumClient("http://127.0.0.1:8001", transport=transport) as client:
        client.login("u", "p")
        out = client.query(
            repository_id="00000000-0000-0000-0000-000000000001",
            commit_sha="a" * 40,
            query="x",
        )
        assert out["abstained"] is True
        assert seen_csrf == ["tok_abc"]
        with pytest.raises(StratumClientError) as exc_info:
            client.list_models()
        assert exc_info.value.status_code == 403
        client.logout()


def test_cli_version_and_no_password_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as se:
        cli_main(["--version"])
    assert se.value.code == 0
    assert "stratum-cli" in capsys.readouterr().out

    with pytest.raises(SystemExit) as se2:
        cli_main(["--password", "secret", "health"])
    assert se2.value.code != 0


def test_cli_invalid_url_exits_nonzero() -> None:
    rc = cli_main(["--base-url", "http://evil.example.org", "health"])
    assert rc == 2


def test_cli_help_lists_expected_commands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as se:
        cli_main(["--help"])
    assert se.value.code == 0
    out = capsys.readouterr().out
    for cmd in ("health", "repos", "import", "sync", "query", "job", "evaluate", "models"):
        assert cmd in out
    _ = json.dumps({"ok": True})
