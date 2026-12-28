"""Real PostgreSQL integration tests for Phase 02 ingestion, migration upgrade, and evidence API.

Requires STRATUM_TEST_DATABASE_URL pointing at an isolated ephemeral PostgreSQL 16 DB.
"""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from stratum_api.auth.passwords import hash_password
from stratum_api.main import create_app
from stratum_core.config import Settings
from stratum_core.storage.models import Job, User
from stratum_core.types import GlobalRole, JobStatus, JobType
from stratum_worker.main import process_one_job

TEST_DB_URL = os.environ.get("STRATUM_TEST_DATABASE_URL", "").strip()
REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_MANIFEST = REPO_ROOT / "data" / "manifests" / "fixture_generated_v1.json"
FIXTURES_DIR = REPO_ROOT / "data" / "fixtures"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not TEST_DB_URL,
        reason="STRATUM_TEST_DATABASE_URL not configured (requires isolated PostgreSQL DB).",
    ),
]


def _run_alembic(target: str) -> None:
    env = os.environ.copy()
    env["STRATUM_DATABASE_URL"] = TEST_DB_URL
    subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "-c", "db/alembic.ini", "upgrade", target],
        env=env,
        check=True,
    )


def _create_user(factory, username: str, password: str) -> User:
    with factory() as db:
        u = User(
            username=username,
            password_hash=hash_password(password),
            global_role=GlobalRole.USER.value,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        return u


def test_upgrade_0001_to_0002_preserves_phase01_users_and_jobs(tmp_path: Path) -> None:
    # Start fresh at 0001_phase01_foundation
    engine = create_engine(TEST_DB_URL, future=True)
    with engine.begin() as conn:
        for tbl in (
            "gpu_resource_leases",
            "model_lifecycle_audits",
            "active_model_tuples",
            "dynamic_memory_tombstones",
            "dynamic_memory_entries",
            "dynamic_memory_revisions",
            "model_checkpoints",
            "metrics",
            "evaluation_runs",
            "changes",
            "index_generations",
            "structural_edges",
            "symbol_versions",
            "symbol_lineages",
            "snapshot_files",
            "snapshots",
            "audit_events",
            "worker_heartbeats",
            "jobs",
            "repository_memberships",
            "repositories",
            "sessions",
            "users",
            "alembic_version",
        ):
            conn.execute(text(f"DROP TABLE IF EXISTS {tbl} CASCADE"))

    _run_alembic("0001_phase01_foundation")
    uid = uuid.uuid4()
    jid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, username, password_hash, global_role, is_active, "
                "created_at, updated_at) "
                "VALUES (:id, :u, :ph, 'admin', true, now(), now())"
            ),
            {"id": uid, "u": "p1_preserved_admin", "ph": hash_password("KeepMeSafe123!")},
        )
        conn.execute(
            text(
                "INSERT INTO jobs (id, owner_id, job_type, status, request_payload_json, "
                "progress_pct, attempt, max_attempts, cancel_requested, correlation_id, "
                "created_at) "
                "VALUES (:jid, :uid, 'platform_diagnostic', 'succeeded', '{}'::json, "
                "100, 1, 3, false, :cid, now())"
            ),
            {"jid": jid, "uid": uid, "cid": uuid.uuid4()},
        )

    # Upgrade forward to head (0008_phase08_evaluation_jobs)
    _run_alembic("head")
    with engine.connect() as conn:
        rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert rev == "0008_phase08_evaluation_jobs"
        preserved_u = conn.execute(
            text("SELECT username FROM users WHERE id = :id"), {"id": uid}
        ).scalar_one()
        preserved_j = conn.execute(
            text("SELECT status FROM jobs WHERE id = :jid"), {"jid": jid}
        ).scalar_one()
        assert preserved_u == "p1_preserved_admin"
        assert preserved_j == "succeeded"
    engine.dispose()


def test_real_fixture_c0_c4_ingestion_isolation_and_evidence_verification(tmp_path: Path) -> None:
    assert FIXTURE_MANIFEST.exists(), "Run scripts/generate_fixture.py first."
    manifest = json.loads(FIXTURE_MANIFEST.read_text(encoding="utf-8"))
    commits = {c["logical_id"]: c["commit_sha"] for c in manifest["commits"]}

    _run_alembic("head")
    engine = create_engine(TEST_DB_URL, future=True)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with engine.begin() as conn:
        for tbl in (
            "gpu_resource_leases",
            "model_lifecycle_audits",
            "active_model_tuples",
            "dynamic_memory_tombstones",
            "dynamic_memory_entries",
            "dynamic_memory_revisions",
            "model_checkpoints",
            "metrics",
            "evaluation_runs",
            "changes",
            "index_generations",
            "structural_edges",
            "symbol_versions",
            "symbol_lineages",
            "snapshot_files",
            "snapshots",
            "audit_events",
            "worker_heartbeats",
            "jobs",
            "repository_memberships",
            "repositories",
            "sessions",
            "users",
        ):
            conn.execute(text(f"TRUNCATE TABLE {tbl} CASCADE"))

    _create_user(factory, "ing_alice", "AliceIngest123!")
    _create_user(factory, "ing_bob", "BobIngest456!")

    settings = Settings(
        env="test",
        database_url=TEST_DB_URL,
        cookie_secure=False,
        allow_local_fixture_ingest=True,
        fixtures_dir=str(FIXTURES_DIR),
        artifacts_dir=str(tmp_path / "artifacts"),
        require_exact_commit_sha=True,
        ingestion_check_dns=False,
    )
    app = create_app(settings=settings, session_factory=factory)

    with TestClient(app) as alice:
        lr = alice.post(
            "/api/v1/auth/login",
            json={"username": "ing_alice", "password": "AliceIngest123!"},
        )
        assert lr.status_code == 200
        csrf = lr.json()["csrf_token"]
        hdrs = {"X-STRATUM-CSRF": csrf, "Idempotency-Key": "fixture-c0-1"}

        # Disallowed origin rejected 422 before enqueue
        bad = alice.post(
            "/api/v1/repositories",
            json={
                "name": "evil",
                "origin_kind": "https_allowlisted",
                "origin_url": "https://127.0.0.1/evil/repo",
                "commit_or_ref": commits["C0"],
            },
            headers={"X-STRATUM-CSRF": csrf},
        )
        assert bad.status_code == 422

        # Register fixture at exact commit C0
        reg = alice.post(
            "/api/v1/repositories",
            json={
                "name": "fixture-py",
                "origin_kind": "local_fixture",
                "origin_url": "stratum-fixture-py",
                "commit_or_ref": commits["C0"],
            },
            headers=hdrs,
        )
        assert reg.status_code == 202
        repo_id = reg.json()["repository"]["id"]
        job_id = reg.json()["job"]["id"]

        # Idempotent retry returns same repo & job
        reg_dup = alice.post(
            "/api/v1/repositories",
            json={
                "name": "fixture-py",
                "origin_kind": "local_fixture",
                "origin_url": "stratum-fixture-py",
                "commit_or_ref": commits["C0"],
            },
            headers=hdrs,
        )
        assert reg_dup.status_code == 200
        assert reg_dup.json()["job"]["id"] == job_id

        # Worker processes real ingest job
        assert process_one_job(factory, "w-ingest-1", settings, step_delay_seconds=0.0) is True
        job_res = alice.get(f"/api/v1/jobs/{job_id}")
        assert job_res.status_code == 200
        assert job_res.json()["status"] == JobStatus.SUCCEEDED.value

        # Verify expected C0 symbols & verified source evidence
        struct = alice.get(
            f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/structure?limit=100"
        )
        assert struct.status_code == 200
        items = struct.json()["items"]
        addrs = {s["qualified_address"] for s in items}
        assert "pkg/auth/tokens.py::TokenService.validate_token" in addrs
        assert "pkg/auth/tokens.py::TokenService.value#property_getter-1" in addrs
        assert "pkg/auth/tokens.py::TokenService.value#property_setter-1" in addrs
        assert "pkg/validators.py::make_validator.check" in addrs
        assert "pkg/validators.py::parse#overload-1" in addrs
        assert "pkg/auth/legacy.py::old_verify" in addrs
        assert "pkg/async_io.py::fetch_record" in addrs

        legacy_sym = next(
            s for s in items if s["qualified_address"] == "pkg/auth/legacy.py::old_verify"
        )
        ev = alice.get(
            f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/symbols/{legacy_sym['id']}"
        )
        assert ev.status_code == 200
        assert ev.json()["hash_verified"] is True
        assert "def old_verify(sig: str)" in ev.json()["source_text"]

        # Cross-user Bob cannot see repo, structure, or evidence
        with TestClient(app) as bob:
            br = bob.post(
                "/api/v1/auth/login",
                json={"username": "ing_bob", "password": "BobIngest456!"},
            )
            assert br.status_code == 200
            assert bob.get(f"/api/v1/repositories/{repo_id}").status_code == 404
            assert (
                bob.get(
                    f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/structure"
                ).status_code
                == 404
            )
            assert (
                bob.get(
                    f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/symbols/{legacy_sym['id']}"
                ).status_code
                == 404
            )

        # Ingest exact commit C4 (broken partial, binary excluded, lfs_stub, dup_cond)
        reg_c4 = alice.post(
            "/api/v1/repositories",
            json={
                "name": "fixture-py",
                "origin_kind": "local_fixture",
                "origin_url": "stratum-fixture-py",
                "commit_or_ref": commits["C4"],
            },
            headers={"X-STRATUM-CSRF": csrf},
        )
        assert reg_c4.status_code == 202
        assert process_one_job(factory, "w-ingest-2", settings, step_delay_seconds=0.0) is True

        detail_c4 = alice.get(f"/api/v1/repositories/{repo_id}").json()
        assert detail_c4["resolved_commit_sha"] == commits["C4"]
        assert detail_c4["parse_summary"]["partial_files"] >= 1
        statuses = {f["file_path"]: f["status"] for f in detail_c4["excluded_or_error_files"]}
        assert statuses.get("pkg/broken.py") == "partial"
        assert statuses.get("pkg/lfs_stub.py") == "excluded_lfs"
        assert statuses.get("pkg/assets/sample.bin") == "excluded_unsupported"

        struct_c4 = alice.get(
            f"/api/v1/repositories/{repo_id}/snapshots/{commits['C4']}/structure?limit=100"
        ).json()["items"]
        addrs_c4 = {s["qualified_address"] for s in struct_c4}
        assert "pkg/auth/legacy.py::old_verify" not in addrs_c4
        assert "pkg/dup_cond.py::choose#def-1" in addrs_c4
        assert "pkg/dup_cond.py::choose#def-2" in addrs_c4

        # Ensure C0 historical snapshot remains immutable & untouched
        struct_c0_after = alice.get(
            f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/structure?limit=100"
        ).json()["items"]
        assert any(
            s["qualified_address"] == "pkg/auth/legacy.py::old_verify" for s in struct_c0_after
        )

        # Ensure ingest job type stored accurately
        with factory() as db:
            cnt = db.query(Job).filter(Job.job_type == JobType.INGEST.value).count()
            assert cnt == 2

    engine.dispose()
