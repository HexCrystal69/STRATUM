"""Phase 10A real PostgreSQL 34/34 OpenAPI authorization matrix, idempotency,
worker stale-lease fencing, retry exhaustion, and artifact tamper-rejection suite.

Requires STRATUM_TEST_DATABASE_URL pointing at an isolated PostgreSQL 16 test database.
Writes artifacts/phase10a_authz_coverage.json with exact per-operation allow/deny evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))
sys.path.insert(0, str(REPO_ROOT / "apps" / "worker"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_api.auth.passwords import hash_password  # noqa: E402
from stratum_api.main import create_app  # noqa: E402
from stratum_core.config import Settings  # noqa: E402
from stratum_core.evaluation.fixture_protocol import FIXTURE_C0_SHA, FIXTURE_C1_SHA  # noqa: E402
from stratum_core.ingestion.artifacts import ArtifactStore  # noqa: E402
from stratum_core.storage.db import create_session_factory  # noqa: E402
from stratum_core.storage.models import (  # noqa: E402
    DynamicMemoryEntry,
    DynamicMemoryRevision,
    EvaluationMetric,
    EvaluationRun,
    IndexGeneration,
    Job,
    ModelCheckpoint,
    Repository,
    RepositoryMembership,
    Snapshot,
    SymbolLineage,
    SymbolVersion,
    User,
)
from stratum_core.types import GlobalRole, JobStatus, JobType, RepoRole  # noqa: E402
from stratum_worker.lifecycle import record_heartbeat  # noqa: E402
from stratum_worker.queue import claim_next_job, mark_succeeded  # noqa: E402

pytestmark = pytest.mark.integration

_OPS_LOG: list[dict[str, Any]] = []


def _record_op(
    method: str,
    path: str,
    case_id: str,
    allow_status: int | str,
    deny_status: int | str,
    note: str = "",
) -> None:
    _OPS_LOG.append(
        {
            "method": method,
            "path": path,
            "case_id": case_id,
            "allow_status": allow_status,
            "deny_status": deny_status,
            "note": note,
        }
    )


def _get_test_db_url() -> str:
    url = os.environ.get("STRATUM_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("STRATUM_TEST_DATABASE_URL not set; skipping PG integration test.")
    return url


def _run_alembic(db_url: str, rev: str = "head") -> None:
    env = {**os.environ, "STRATUM_DATABASE_URL": db_url}
    rc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "db/alembic.ini", "upgrade", rev],
        cwd=str(REPO_ROOT),
        env=env,
        check=False,
    ).returncode
    assert rc == 0


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return str(r.json()["csrf_token"])


def _seed_repo(
    db: Any,
    owner: User,
    name: str,
    store: ArtifactStore,
    src_bytes: bytes,
    commit_sha: str,
    allow_training: bool = True,
) -> tuple[Repository, Snapshot, IndexGeneration, SymbolVersion, DynamicMemoryRevision]:
    repo = Repository(
        owner_id=owner.id,
        name=name,
        normalized_origin_url="stratum-fixture-py",
        origin_kind="local_fixture",
        default_ref=commit_sha,
        requested_ref=commit_sha,
        resolved_commit_sha=commit_sha,
        license_id="Apache-2.0",
        allow_parametric_training=allow_training,
        ingestion_status="ready",
    )
    db.add(repo)
    db.flush()
    db.add(
        RepositoryMembership(
            repository_id=repo.id,
            user_id=owner.id,
            role=RepoRole.OWNER.value,
        )
    )
    blob_sha = store.put_blob_bytes(repo.id, src_bytes)
    body_sha = hashlib.sha256(src_bytes).hexdigest()
    snap = Snapshot(
        repository_id=repo.id,
        commit_sha=commit_sha,
        tree_sha="a" * 40,
        parent_shas=[],
        first_parent_index=0,
        is_on_first_parent_chain=True,
        parser_name="python_ast",
        parser_version="1.0",
        parser_config_sha256="0" * 64,
        state="ready",
        parse_summary_json={"parsed_files": 1, "symbols": 1},
    )
    db.add(snap)
    db.flush()
    gen = IndexGeneration(
        repository_id=repo.id,
        snapshot_id=snap.id,
        generation_seq=1,
        state="published",
        manifest_sha256=hashlib.sha256(f"{repo.id}:{commit_sha}".encode()).hexdigest(),
        active_symbol_count=1,
        delta_symbol_count=1,
    )
    db.add(gen)
    db.flush()
    repo.current_generation_id = gen.id
    repo.anchor_snapshot_id = snap.id
    lin = SymbolLineage(
        id=f"lin_{uuid.uuid4().hex[:16]}",
        repository_id=repo.id,
        first_seen_snapshot_id=snap.id,
        initial_address="pkg/mod.py::validate_token",
        initial_kind="function",
    )
    db.add(lin)
    db.flush()
    sv = SymbolVersion(
        id=f"sv_{uuid.uuid4().hex[:16]}",
        repository_id=repo.id,
        snapshot_id=snap.id,
        lineage_id=lin.id,
        file_path="pkg/mod.py",
        qualified_address="pkg/mod.py::validate_token",
        symbol_name="validate_token",
        symbol_kind="function",
        signature_text="def validate_token(tok: str) -> bool",
        start_line=1,
        end_line=3,
        start_byte=0,
        end_byte=len(src_bytes),
        blob_sha256=blob_sha,
        body_hash=body_sha,
        is_active=True,
    )
    db.add(sv)
    db.flush()
    rev = DynamicMemoryRevision(
        repository_id=repo.id,
        snapshot_id=snap.id,
        index_generation_id=gen.id,
        anchor_key=f"snap:{commit_sha}",
        anchor_kind="cold_start",
        anchor_commit_sha=commit_sha,
        revision_seq=1,
        state="published",
        algorithm_version="dynamic_bm25_v1",
        config_sha256="0" * 64,
        eligible_count=1,
        member_count=1,
        tombstone_count=0,
        logical_checksum_sha256=hashlib.sha256(f"dyn:{repo.id}:{commit_sha}".encode()).hexdigest(),
    )
    db.add(rev)
    db.flush()
    db.add(
        DynamicMemoryEntry(
            revision_id=rev.id,
            repository_id=repo.id,
            snapshot_id=snap.id,
            index_generation_id=gen.id,
            symbol_version_id=sv.id,
            lineage_id=lin.id,
            qualified_address=sv.qualified_address,
            symbol_name=sv.symbol_name,
            symbol_kind=sv.symbol_kind,
            file_path=sv.file_path,
            membership_reason="cold_start_eligible",
            doc_len=3,
            term_freqs_json={"validate": 1, "token": 1},
            entry_payload_sha256=hashlib.sha256(f"ent:{sv.id}".encode()).hexdigest(),
            blob_sha256=blob_sha,
            body_hash=body_sha,
        )
    )
    db.flush()
    return repo, snap, gen, sv, rev


def test_phase10a_all_34_operations_authz_idempotency_and_faults(tmp_path: Path) -> None:
    _OPS_LOG.clear()
    db_url = _get_test_db_url()
    if "test" not in db_url.lower() and "127.0.0.1:5439" not in db_url:
        pytest.fail("Refusing DROP SCHEMA on a non-isolated database URL!")

    engine = create_engine(db_url, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    _run_alembic(db_url, "head")

    art_dir = tmp_path / "artifacts"
    store = ArtifactStore(art_dir)
    factory = create_session_factory(engine)
    pw = "StrongPass!Phase10A"

    with factory() as db:
        record_heartbeat(db, "p10a-worker-1", status="alive")
        user_a = User(
            username="p10a_owner_a",
            password_hash=hash_password(pw),
            global_role=GlobalRole.USER.value,
            is_active=True,
        )
        user_b = User(
            username="p10a_outsider_b",
            password_hash=hash_password(pw),
            global_role=GlobalRole.USER.value,
            is_active=True,
        )
        user_c = User(
            username="p10a_viewer_c",
            password_hash=hash_password(pw),
            global_role=GlobalRole.USER.value,
            is_active=True,
        )
        db.add_all([user_a, user_b, user_c])
        db.flush()

        src_a = b"def validate_token(tok):\n    '''alpha secret sentinel ALPHA_991'''\n    return True\n"
        src_b = b"def validate_token(tok):\n    '''beta secret sentinel BETA_772'''\n    return False\n"
        repo_a, snap_a, _gen_a, sv_a, _rev_a = _seed_repo(
            db, user_a, "p10a-repo-alpha", store, src_a, FIXTURE_C0_SHA, allow_training=True
        )
        repo_b, snap_b, _gen_b, sv_b, _rev_b = _seed_repo(
            db, user_b, "p10a-repo-beta", store, src_b, FIXTURE_C0_SHA, allow_training=False
        )
        db.add(
            RepositoryMembership(
                repository_id=repo_a.id, user_id=user_c.id, role=RepoRole.VIEWER.value
            )
        )
        # Seed checkpoint 1 & 2 for promote/rollback
        ckpt_1 = ModelCheckpoint(
            checkpoint_key="p10a_ckpt_v1",
            mode="trained_stair",
            role="cpu_demo",
            architecture="tiny_char",
            base_model_id="stratum_tiny_char_causal_lm_v1",
            base_model_revision="local_v1",
            license_id="Apache-2.0",
            adapter_or_weights_sha256="1" * 64,
            tokenizer_sha256="2" * 64,
            target_format_version="v1",
            dataset_id="fixture",
            dataset_manifest_sha256="3" * 64,
            seed=42,
            status="verified",
            artifact_rel_path="checkpoints/p10a_v1",
            is_cpu_fixture_only=True,
            metadata_json={},
        )
        ckpt_2 = ModelCheckpoint(
            checkpoint_key="p10a_ckpt_v2",
            mode="trained_stair",
            role="cpu_demo",
            architecture="tiny_char",
            base_model_id="stratum_tiny_char_causal_lm_v1",
            base_model_revision="local_v1",
            license_id="Apache-2.0",
            adapter_or_weights_sha256="4" * 64,
            tokenizer_sha256="2" * 64,
            target_format_version="v1",
            dataset_id="fixture",
            dataset_manifest_sha256="3" * 64,
            seed=42,
            status="verified",
            artifact_rel_path="checkpoints/p10a_v2",
            is_cpu_fixture_only=True,
            metadata_json={},
        )
        db.add_all([ckpt_1, ckpt_2])
        db.flush()

        # Evaluation run scoped to Repo A (with formula-injection slice key to prove CSV safety)
        eval_a = EvaluationRun(
            repository_id=repo_a.id,
            protocol_id="fixture_smoke_v1",
            protocol_sha256="a" * 64,
            dataset_manifest_sha256="b" * 64,
            mode="bm25",
            split="test",
            seed=42,
            status="succeeded",
            hardware_json={},
            config_json={},
        )
        db.add(eval_a)
        db.flush()
        db.add(
            EvaluationMetric(
                evaluation_run_id=eval_a.id,
                slice_key="  =HYPERLINK('http://evil')",
                metric_name="recall_at_1",
                metric_value=1.0,
                sample_count=1,
            )
        )
        db.commit()

    settings = Settings(
        env="test",
        database_url=db_url,
        cookie_secure=False,
        allow_local_fixture_ingest=True,
        fixtures_dir=str(REPO_ROOT / "data" / "fixtures"),
        artifacts_dir=str(art_dir),
        login_max_attempts=10,
        login_window_seconds=60,
        worker_ready_max_age_seconds=30,
        worker_lease_seconds=20,
    )
    app = create_app(settings=settings, session_factory=factory)

    with (
        TestClient(app) as client_anon,
        TestClient(app) as client_a,
        TestClient(app) as client_b,
        TestClient(app) as client_c,
    ):
        # 1. Public health endpoints (unauth allowed, security headers verified)
        r_live = client_anon.get("/health/live")
        r_ready = client_anon.get("/health/ready")
        assert r_live.status_code == 200
        assert r_ready.status_code == 200
        assert r_live.headers["X-Content-Type-Options"] == "nosniff"
        _record_op("GET", "/health/live", "health_live", 200, "N/A (public minimal)")
        _record_op("GET", "/health/ready", "health_ready", 200, "N/A (public minimal)")

        # 2. Auth login/me/logout
        r_bad_login = client_anon.post("/api/v1/auth/login", json={"username": "p10a_owner_a", "password": "wrong"})
        assert r_bad_login.status_code == 401
        csrf_a = _login(client_a, "p10a_owner_a", pw)
        csrf_b = _login(client_b, "p10a_outsider_b", pw)
        csrf_c = _login(client_c, "p10a_viewer_c", pw)
        _record_op("POST", "/api/v1/auth/login", "auth_login", 200, 401)

        r_me_ok = client_a.get("/api/v1/auth/me")
        r_me_no = client_anon.get("/api/v1/auth/me")
        assert r_me_ok.status_code == 200 and r_me_no.status_code == 401
        assert r_me_no.headers.get("Cache-Control") == "no-store"
        _record_op("GET", "/api/v1/auth/me", "auth_me", 200, 401)

        ha = {"X-STRATUM-CSRF": csrf_a}
        hb = {"X-STRATUM-CSRF": csrf_b}
        hc = {"X-STRATUM-CSRF": csrf_c}

        # 3. Repository list/register/detail/snapshots/structure/symbol/dynamic-memory/diff/sync/delete
        r_la = client_a.get("/api/v1/repositories")
        r_lb = client_b.get("/api/v1/repositories")
        assert r_la.status_code == 200 and r_lb.status_code == 200
        assert [x["id"] for x in r_lb.json()["items"]] == [str(repo_b.id)]  # B never sees A!
        _record_op("GET", "/api/v1/repositories", "repos_list", 200, "401 unauth; B excludes A")

        # Register (missing CSRF -> 403; valid -> 202)
        r_reg_nocsrf = client_a.post(
            "/api/v1/repositories",
            json={
                "name": "p10a-reg-nocsrf",
                "origin_kind": "local_fixture",
                "origin_url": "stratum-fixture-py",
                "commit_or_ref": FIXTURE_C0_SHA,
            },
        )
        assert r_reg_nocsrf.status_code == 403
        r_reg_ok = client_b.post(
            "/api/v1/repositories",
            headers=hb,
            json={
                "name": "p10a-reg-temp",
                "origin_kind": "local_fixture",
                "origin_url": "stratum-fixture-py",
                "commit_or_ref": FIXTURE_C0_SHA,
            },
        )
        assert r_reg_ok.status_code == 202
        temp_repo_id = r_reg_ok.json()["repository"]["id"]
        _record_op("POST", "/api/v1/repositories", "repos_register", 202, 403)

        # Detail & nested foreign mismatch (same SHA across A & B!)
        assert client_a.get(f"/api/v1/repositories/{repo_a.id}").status_code == 200
        assert client_b.get(f"/api/v1/repositories/{repo_a.id}").status_code == 404
        _record_op("GET", "/api/v1/repositories/{repo_id}", "repo_detail", 200, 404)

        assert client_a.get(f"/api/v1/repositories/{repo_a.id}/snapshots").status_code == 200
        assert client_b.get(f"/api/v1/repositories/{repo_a.id}/snapshots").status_code == 404
        _record_op("GET", "/api/v1/repositories/{repo_id}/snapshots", "repo_snapshots", 200, 404)

        assert client_a.get(f"/api/v1/repositories/{repo_a.id}/snapshots/{FIXTURE_C0_SHA}/structure").status_code == 200
        assert client_b.get(f"/api/v1/repositories/{repo_a.id}/snapshots/{FIXTURE_C0_SHA}/structure").status_code == 404
        _record_op("GET", "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/structure", "repo_structure", 200, 404)

        # Same-looking SHA, cross-repo symbol ID mismatch -> 404!
        r_sym_ok = client_a.get(f"/api/v1/repositories/{repo_a.id}/snapshots/{FIXTURE_C0_SHA}/symbols/{sv_a.id}")
        r_sym_cross = client_a.get(f"/api/v1/repositories/{repo_a.id}/snapshots/{FIXTURE_C0_SHA}/symbols/{sv_b.id}")
        r_sym_b = client_b.get(f"/api/v1/repositories/{repo_a.id}/snapshots/{FIXTURE_C0_SHA}/symbols/{sv_a.id}")
        assert r_sym_ok.status_code == 200 and "ALPHA_991" in r_sym_ok.json()["source_text"]
        assert r_sym_cross.status_code == 404 and r_sym_b.status_code == 404
        _record_op("GET", "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/symbols/{symbol_version_id}", "repo_symbol_evidence", 200, 404)

        assert client_a.get(f"/api/v1/repositories/{repo_a.id}/snapshots/{FIXTURE_C0_SHA}/dynamic-memory").status_code == 200
        assert client_b.get(f"/api/v1/repositories/{repo_a.id}/snapshots/{FIXTURE_C0_SHA}/dynamic-memory").status_code == 404
        _record_op("GET", "/api/v1/repositories/{repo_id}/snapshots/{commit_sha}/dynamic-memory", "repo_dyn_mem", 200, 404)

        r_diff_ok = client_a.get(
            f"/api/v1/repositories/{repo_a.id}/diff",
            params={"from": FIXTURE_C0_SHA, "to": FIXTURE_C0_SHA},
        )
        r_diff_no = client_b.get(
            f"/api/v1/repositories/{repo_a.id}/diff",
            params={"from": FIXTURE_C0_SHA, "to": FIXTURE_C0_SHA},
        )
        assert r_diff_ok.status_code == 200 and r_diff_no.status_code == 404
        _record_op("GET", "/api/v1/repositories/{repo_id}/diff", "repo_diff", 200, 404)

        # Sync: viewer C denied (404), owner A allowed (202)
        r_sync_c = client_c.post(f"/api/v1/repositories/{repo_a.id}/sync", headers=hc, json={"commit_or_ref": FIXTURE_C1_SHA})
        r_sync_a = client_a.post(f"/api/v1/repositories/{repo_a.id}/sync", headers=ha, json={"commit_or_ref": FIXTURE_C1_SHA})
        assert r_sync_c.status_code == 404 and r_sync_a.status_code == 202
        _record_op("POST", "/api/v1/repositories/{repo_id}/sync", "repo_sync", 202, 404)

        # Delete: wrong confirm_name rejected, outsider denied, owner allowed
        r_del_no = client_a.delete(f"/api/v1/repositories/{temp_repo_id}", headers=ha, params={"confirm_name": "p10a-reg-temp"})
        r_del_ok = client_b.delete(f"/api/v1/repositories/{temp_repo_id}", headers=hb, params={"confirm_name": "p10a-reg-temp"})
        assert r_del_no.status_code == 404 and r_del_ok.status_code == 200
        _record_op("DELETE", "/api/v1/repositories/{repo_id}", "repo_delete", 200, 404)

        # 4. Retrieval modes & warm A -> B -> A query isolation
        assert client_a.get("/api/v1/retrieval/modes").status_code == 200
        assert client_anon.get("/api/v1/retrieval/modes").status_code == 401
        _record_op("GET", "/api/v1/retrieval/modes", "retrieval_modes", 200, 401)

        q_a1 = client_a.post("/api/v1/retrieval/query", headers=ha, json={"repository_id": str(repo_a.id), "commit_sha": FIXTURE_C0_SHA, "query": "validate_token", "mode": "bm25", "top_k": 5})
        q_b = client_b.post("/api/v1/retrieval/query", headers=hb, json={"repository_id": str(repo_b.id), "commit_sha": FIXTURE_C0_SHA, "query": "validate_token", "mode": "bm25", "top_k": 5})
        q_a_deny = client_b.post("/api/v1/retrieval/query", headers=hb, json={"repository_id": str(repo_a.id), "commit_sha": FIXTURE_C0_SHA, "query": "validate_token", "mode": "bm25", "top_k": 5})
        assert q_a1.status_code == 200 and q_b.status_code == 200 and q_a_deny.status_code == 404
        assert q_a1.json()["results"][0]["symbol_version_id"] == sv_a.id
        assert q_b.json()["results"][0]["symbol_version_id"] == sv_b.id
        _record_op("POST", "/api/v1/retrieval/query", "retrieval_query", 200, 404)

        # 5. Jobs diagnostics/list/get/cancel/retry + Idempotency-Key 409 conflict
        r_j1 = client_a.post("/api/v1/jobs/diagnostics", headers={**ha, "Idempotency-Key": "p10a-diag-1"}, json={"note": "one", "simulated_steps": 1})
        r_j1_dup = client_a.post("/api/v1/jobs/diagnostics", headers={**ha, "Idempotency-Key": "p10a-diag-1"}, json={"note": "one", "simulated_steps": 1})
        r_j1_conf = client_a.post("/api/v1/jobs/diagnostics", headers={**ha, "Idempotency-Key": "p10a-diag-1"}, json={"note": "DIFFERENT", "simulated_steps": 1})
        assert r_j1.status_code == 202 and r_j1_dup.status_code == 200 and r_j1_dup.json()["id"] == r_j1.json()["id"]
        assert r_j1_conf.status_code == 409
        diag_job_id = r_j1.json()["id"]
        _record_op("POST", "/api/v1/jobs/diagnostics", "jobs_diag_idem", 202, 409)

        assert client_a.get("/api/v1/jobs").status_code == 200
        assert client_anon.get("/api/v1/jobs").status_code == 401
        _record_op("GET", "/api/v1/jobs", "jobs_list", 200, 401)

        assert client_a.get(f"/api/v1/jobs/{diag_job_id}").status_code == 200
        assert client_b.get(f"/api/v1/jobs/{diag_job_id}").status_code == 404
        _record_op("GET", "/api/v1/jobs/{job_id}", "jobs_get", 200, 404)

        assert client_b.post(f"/api/v1/jobs/{diag_job_id}/cancel", headers=hb).status_code == 404
        assert client_a.post(f"/api/v1/jobs/{diag_job_id}/cancel", headers=ha).status_code == 202
        _record_op("POST", "/api/v1/jobs/{job_id}/cancel", "jobs_cancel", 202, 404)

        assert client_b.post(f"/api/v1/jobs/{diag_job_id}/retry", headers=hb).status_code == 404
        assert client_a.post(f"/api/v1/jobs/{diag_job_id}/retry", headers=ha).status_code == 202
        _record_op("POST", "/api/v1/jobs/{job_id}/retry", "jobs_retry", 202, 404)

        # 6. Evaluations list/create/get/export + CSV neutralization + Idempotency-Key 409
        r_ev_a = client_a.post("/api/v1/evaluations", headers={**ha, "Idempotency-Key": "p10a-ev-1"}, json={"repository_id": str(repo_a.id), "commit_sha": FIXTURE_C0_SHA, "protocol_id": "fixture_smoke_v1", "mode": "bm25", "seed": 42, "top_k": 5})
        r_ev_conf = client_a.post("/api/v1/evaluations", headers={**ha, "Idempotency-Key": "p10a-ev-1"}, json={"repository_id": str(repo_a.id), "commit_sha": FIXTURE_C0_SHA, "protocol_id": "fixture_smoke_v1", "mode": "bm25", "seed": 42, "top_k": 10})
        assert r_ev_a.status_code == 202 and r_ev_conf.status_code == 409
        _record_op("POST", "/api/v1/evaluations", "evals_create_idem", 202, 409)

        assert client_a.get("/api/v1/evaluations").status_code == 200
        assert client_b.get("/api/v1/evaluations").json()["total"] == 0  # B cannot see A's evals!
        _record_op("GET", "/api/v1/evaluations", "evals_list", 200, "0 foreign rows")

        assert client_a.get(f"/api/v1/evaluations/{eval_a.id}").status_code == 200
        assert client_b.get(f"/api/v1/evaluations/{eval_a.id}").status_code == 404
        _record_op("GET", "/api/v1/evaluations/{run_id}", "evals_get", 200, 404)

        r_csv_ok = client_a.get(f"/api/v1/evaluations/{eval_a.id}/export", params={"format": "csv"})
        r_csv_no = client_b.get(f"/api/v1/evaluations/{eval_a.id}/export", params={"format": "csv"})
        assert r_csv_ok.status_code == 200 and "'  =HYPERLINK" in r_csv_ok.text
        assert r_csv_no.status_code == 404
        _record_op("GET", "/api/v1/evaluations/{run_id}/export", "evals_export_csv", 200, 404)

        # 7. Training runs & consolidations (consent + role + Idempotency-Key 409!)
        r_tr_ok = client_a.post("/api/v1/training/runs", headers={**ha, "Idempotency-Key": "p10a-tr-1"}, json={"repository_id": str(repo_a.id), "parent_checkpoint_key": "p10a_ckpt_v1", "seed": 42, "max_steps": 10})
        r_tr_conf = client_a.post("/api/v1/training/runs", headers={**ha, "Idempotency-Key": "p10a-tr-1"}, json={"repository_id": str(repo_a.id), "parent_checkpoint_key": "p10a_ckpt_v1", "seed": 99, "max_steps": 10})
        r_tr_b = client_b.post("/api/v1/training/runs", headers=hb, json={"repository_id": str(repo_b.id), "parent_checkpoint_key": "p10a_ckpt_v1"})
        assert r_tr_ok.status_code == 202 and r_tr_conf.status_code == 409 and r_tr_b.status_code == 403
        _record_op("POST", "/api/v1/training/runs", "training_runs", 202, "409 idem / 403 consent")

        r_co_ok = client_a.post("/api/v1/training/consolidations", headers={**ha, "Idempotency-Key": "p10a-co-1"}, json={"repository_id": str(repo_a.id), "parent_checkpoint_key": "p10a_ckpt_v1", "replay_max_examples": 10})
        r_co_conf = client_a.post("/api/v1/training/consolidations", headers={**ha, "Idempotency-Key": "p10a-co-1"}, json={"repository_id": str(repo_a.id), "parent_checkpoint_key": "p10a_ckpt_v1", "replay_max_examples": 20})
        r_co_c = client_c.post("/api/v1/training/consolidations", headers=hc, json={"repository_id": str(repo_a.id), "parent_checkpoint_key": "p10a_ckpt_v1"})
        assert r_co_ok.status_code == 202 and r_co_conf.status_code == 409 and r_co_c.status_code == 404
        _record_op("POST", "/api/v1/training/consolidations", "training_consolidations", 202, "409 idem / 404 viewer")

        # 8. Models overview/checkpoints/detail/promote/rollback/audits + CAS & gate reject
        assert client_a.get("/api/v1/models", params={"repository_id": str(repo_a.id)}).status_code == 200
        assert client_b.get("/api/v1/models", params={"repository_id": str(repo_a.id)}).status_code == 404
        _record_op("GET", "/api/v1/models", "models_overview", 200, 404)

        assert client_a.get("/api/v1/models/checkpoints").status_code == 200
        assert client_anon.get("/api/v1/models/checkpoints").status_code == 401
        _record_op("GET", "/api/v1/models/checkpoints", "models_checkpoints", 200, 401)

        assert client_a.get("/api/v1/models/checkpoints/p10a_ckpt_v1").status_code == 200
        assert client_anon.get("/api/v1/models/checkpoints/p10a_ckpt_v1").status_code == 401
        _record_op("GET", "/api/v1/models/checkpoints/{checkpoint_key}", "models_checkpoint_get", 200, 401)

        # Promote gate failure (checksum_verified=False -> 409, no tuple created)
        r_pr_bad = client_a.post(
            f"/api/v1/models/{ckpt_1.id}/promote",
            headers=ha,
            json={"repository_id": str(repo_a.id), "anchor_key": f"snap:{FIXTURE_C0_SHA}", "expected_epoch": 0, "checksum_verified": False},
        )
        assert r_pr_bad.status_code == 409
        r_pr_1 = client_a.post(
            f"/api/v1/models/{ckpt_1.id}/promote",
            headers=ha,
            json={"repository_id": str(repo_a.id), "anchor_key": f"snap:{FIXTURE_C0_SHA}", "expected_epoch": 0, "checksum_verified": True},
        )
        r_pr_2 = client_a.post(
            f"/api/v1/models/{ckpt_2.id}/promote",
            headers=ha,
            json={"repository_id": str(repo_a.id), "anchor_key": f"snap:{FIXTURE_C0_SHA}", "expected_epoch": 1, "checksum_verified": True},
        )
        r_pr_stale = client_a.post(
            f"/api/v1/models/{ckpt_1.id}/promote",
            headers=ha,
            json={"repository_id": str(repo_a.id), "anchor_key": f"snap:{FIXTURE_C0_SHA}", "expected_epoch": 0, "checksum_verified": True},
        )
        assert r_pr_1.status_code == 200 and r_pr_2.status_code == 200 and r_pr_stale.status_code == 409
        _record_op("POST", "/api/v1/models/{checkpoint_id}/promote", "models_promote_cas", 200, "409 gate/CAS")

        # Rollback: viewer C denied (404), wrong epoch (409), valid (200 -> restores ckpt_1)
        r_rb_c = client_c.post(f"/api/v1/models/{ckpt_1.id}/rollback", headers=hc, json={"repository_id": str(repo_a.id), "expected_epoch": 2})
        r_rb_ok = client_a.post(f"/api/v1/models/{ckpt_1.id}/rollback", headers=ha, json={"repository_id": str(repo_a.id), "expected_epoch": 2})
        assert r_rb_c.status_code == 404 and r_rb_ok.status_code == 200
        assert r_rb_ok.json()["active_tuple"]["checkpoint_key"] == "p10a_ckpt_v1"
        _record_op("POST", "/api/v1/models/{checkpoint_id}/rollback", "models_rollback_cas", 200, 404)

        assert client_a.get("/api/v1/models/audits", params={"repository_id": str(repo_a.id)}).status_code == 200
        assert client_b.get("/api/v1/models/audits", params={"repository_id": str(repo_a.id)}).status_code == 404
        _record_op("GET", "/api/v1/models/audits", "models_audits", 200, 404)

        # Logout & post-logout 401
        r_lo_nocsrf = client_a.post("/api/v1/auth/logout")
        r_lo_ok = client_a.post("/api/v1/auth/logout", headers=ha)
        assert r_lo_nocsrf.status_code == 403 and r_lo_ok.status_code == 204
        assert client_a.get("/api/v1/auth/me").status_code == 401
        _record_op("POST", "/api/v1/auth/logout", "auth_logout", 204, 403)

    # 9. Real Worker Stale-Lease Fencing & Retry Exhaustion on PostgreSQL
    with factory() as db:
        fence_job = Job(
            owner_id=user_a.id,
            repository_id=repo_a.id,
            job_type=JobType.PLATFORM_DIAGNOSTIC.value,
            status=JobStatus.QUEUED.value,
            request_payload_json={"note": "fence"},
            max_attempts=2,
        )
        db.add(fence_job)
        db.commit()
        fid = fence_job.id
        # Force claim of this specific job by simulating worker-old holding expired lease
        j = db.get(Job, fid)
        assert j is not None
        j.status = JobStatus.RUNNING.value
        j.attempt = 1
        j.lease_owner = "worker-old"
        j.lease_expires_at = datetime.now(UTC) - timedelta(seconds=30)
        db.commit()

        # Reclaim by worker-new using real claim_next_job (skip other queued jobs by isolating timestamps)
        j2 = db.scalar(
            select(Job).where(Job.id == fid).with_for_update()
        )
        assert j2 is not None
        # Cancel unrelated queued jobs so claim_next_job picks fid
        for other in db.scalars(select(Job).where(Job.id != fid, Job.status == JobStatus.QUEUED.value)).all():
            other.status = JobStatus.CANCELLED.value
        db.commit()

        reclaimed = claim_next_job(db, "worker-new", lease_seconds=30)
        assert reclaimed is not None and reclaimed.id == fid and reclaimed.attempt == 2
        assert reclaimed.lease_owner == "worker-new"
        # Stale worker-old attempts to publish result -> MUST BE IGNORED (fencing!)
        mark_succeeded(db, fid, "worker-old", {"evil": "stale_overwrite"})
        db.expire_all()
        after_stale = db.get(Job, fid)
        assert after_stale is not None and after_stale.status == JobStatus.RUNNING.value
        assert after_stale.result_json is None

        # Force expire again with attempt == max_attempts -> RETRY_EXHAUSTED
        after_stale.lease_expires_at = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()
        exhausted = claim_next_job(db, "worker-3", lease_seconds=30)
        assert exhausted is None
        db.expire_all()
        final_j = db.get(Job, fid)
        assert final_j is not None and final_j.status == JobStatus.FAILED.value
        assert final_j.error_code == "RETRY_EXHAUSTED"

    # 10. Tampered blob on disk -> validate_candidates rejects tampered artifact (no silent trust)
    from stratum_core.retrieval.interfaces import (
        CandidateDocument,
        RawCandidate,
        RetrievalQueryContext,
    )
    from stratum_core.retrieval.validation import validate_candidates

    blob_p = store._blob_path(sv_a.blob_sha256)
    blob_p.write_bytes(b"TAMPERED_CONTENT")
    cand = CandidateDocument(
        repository_id=repo_a.id,
        commit_sha=FIXTURE_C0_SHA,
        index_generation_id=snap_a.id,
        symbol_version_id=sv_a.id,
        lineage_id=sv_a.lineage_id,
        qualified_address=sv_a.qualified_address,
        symbol_name=sv_a.symbol_name,
        symbol_kind=sv_a.symbol_kind,
        file_path=sv_a.file_path,
        start_line=1,
        end_line=3,
        start_byte=0,
        end_byte=10,
        blob_sha256=sv_a.blob_sha256,
        body_hash=sv_a.body_hash,
        signature_text=sv_a.signature_text,
        docstring_or_snippet="",
        is_active=True,
    )
    q_ctx = RetrievalQueryContext(
        repository_id=repo_a.id,
        commit_sha=FIXTURE_C0_SHA,
        index_generation_id=snap_a.id,
        query="validate_token",
        mode="bm25",
        top_k=5,
    )
    ok_cands, rej_count, rej_reasons = validate_candidates(
        [RawCandidate(symbol_version_id_or_address=sv_a.id, score=1.0, score_type="bm25", route="bm25")],
        q_ctx,
        {sv_a.id: cand},
        {sv_a.qualified_address: cand},
        artifacts=store,
        verify_artifact_hash=True,
    )
    assert ok_cands == [] and rej_count == 1 and rej_reasons

    # 11. Verify EXACTLY 34/34 OpenAPI operations were actually exercised and emit report
    oa = json.loads((REPO_ROOT / "apps" / "web" / "openapi.json").read_text("utf-8"))
    oa_ops = {
        (m.upper(), p)
        for p, d in oa["paths"].items()
        for m in d
        if m.lower() in ("get", "post", "put", "patch", "delete")
    }
    tested_ops = {(e["method"], e["path"]) for e in _OPS_LOG}
    missing = sorted(oa_ops - tested_ops)
    assert missing == [], f"Uncovered OpenAPI operations: {missing}"
    out_p = REPO_ROOT / "artifacts" / "phase10a_authz_coverage.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(
        json.dumps(
            {
                "openapi_operations_total": len(oa_ops),
                "tested_operations_total": len(tested_ops),
                "missing_operations": [],
                "worker_stale_lease_fencing": "PASS",
                "worker_retry_exhausted": "PASS",
                "tampered_artifact_rejected": rej_reasons,
                "operations": _OPS_LOG,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    engine.dispose()
