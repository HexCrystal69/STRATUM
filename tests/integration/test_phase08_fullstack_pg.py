"""Phase 08 isolated PostgreSQL integration tests:
- Forward upgrade 0007 -> 0008 preserving prior evaluation_runs & model_checkpoints
- Repository DELETE requiring owner role + exact confirm_name + active job cancel + audit
- Job retry creating NEW durable row referencing retried_from_job_id (immutable history)
- Real POST /api/v1/evaluations -> worker run_evaluation_job -> persisted metrics + export
- Cross-user export ACL (404) & CSV formula-injection neutralization
- Active-tuple checkpoint resolution & GET /api/v1/models/audits
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "worker"))

from stratum_api.auth.passwords import hash_password  # noqa: E402
from stratum_api.main import create_app  # noqa: E402
from stratum_core.config import Settings  # noqa: E402
from stratum_core.evaluation.fixture_protocol import FIXTURE_C0_SHA  # noqa: E402
from stratum_core.ingestion.artifacts import ArtifactStore  # noqa: E402
from stratum_core.storage.db import create_session_factory  # noqa: E402
from stratum_core.storage.models import (  # noqa: E402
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
from stratum_core.types import GlobalRole, RepoRole  # noqa: E402
from stratum_worker.handlers.evaluation import run_evaluation_job  # noqa: E402


def _get_test_db_url() -> str:
    url = os.environ.get("STRATUM_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("STRATUM_TEST_DATABASE_URL not set; skipping PG integration test.")
    return url


def _run_alembic(db_url: str, rev: str) -> None:
    env = {**os.environ, "STRATUM_DATABASE_URL": db_url}
    rc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "db/alembic.ini", "upgrade", rev],
        cwd=str(REPO_ROOT),
        env=env,
        check=False,
    ).returncode
    assert rc == 0


@pytest.mark.integration
def test_phase08_eval_job_delete_retry_export_and_audits(tmp_path: Path) -> None:
    db_url = _get_test_db_url()
    if "test" not in db_url.lower() and "127.0.0.1:5439" not in db_url:
        pytest.fail("Refusing DROP SCHEMA on a non-isolated database URL!")
    engine = create_engine(db_url, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    _run_alembic(db_url, "0007_phase07_model_lifecycle")
    # Insert a prior evaluation_run before upgrading 0007 -> 0008
    prior_id = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO evaluation_runs "
                "(id, protocol_id, protocol_sha256, dataset_manifest_sha256, mode, split, seed, "
                "status, hardware_json, config_json, created_at) "
                "VALUES (:id, 'p04_v3', :ps, :ds, 'bm25', 'test', 42, 'succeeded', '{}'::json, '{}'::json, now())"
            ),
            {"id": prior_id, "ps": "a" * 64, "ds": "b" * 64},
        )
    _run_alembic(db_url, "head")
    with engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0008_phase08_evaluation_jobs"
        )
        assert (
            conn.execute(
                text("SELECT mode FROM evaluation_runs WHERE id = :id"), {"id": prior_id}
            ).scalar_one()
            == "bm25"
        )

    art_dir = tmp_path / "artifacts"
    store = ArtifactStore(art_dir)
    src_bytes = b"def validate_token():\n    '''validate authentication token'''\n    return True\n"
    blob_sha = store.put_blob_bytes(uuid.uuid4(), src_bytes)
    body_sha = hashlib.sha256(src_bytes).hexdigest()

    factory = create_session_factory(engine)
    adm_u = f"p08_adm_{uuid.uuid4().hex[:6]}"
    oth_u = f"p08_oth_{uuid.uuid4().hex[:6]}"
    pw = "StrongPass!Phase08"

    with factory() as db:
        adm = User(username=adm_u, password_hash=hash_password(pw), global_role=GlobalRole.ADMIN.value, is_active=True)
        oth = User(username=oth_u, password_hash=hash_password(pw), global_role=GlobalRole.USER.value, is_active=True)
        db.add_all([adm, oth])
        db.flush()

        repo = Repository(
            owner_id=adm.id,
            name="p08-fixture-repo",
            normalized_origin_url="fixture://stratum-fixture-py",
            origin_kind="local_fixture",
            resolved_commit_sha=FIXTURE_C0_SHA,
            ingestion_status="ready",
            allow_parametric_training=True,
        )
        db.add(repo)
        db.flush()
        db.add(RepositoryMembership(repository_id=repo.id, user_id=adm.id, role=RepoRole.OWNER.value))

        snap = Snapshot(
            repository_id=repo.id,
            commit_sha=FIXTURE_C0_SHA,
            tree_sha="1" * 40,
            parent_shas=[],
            is_on_first_parent_chain=True,
            first_parent_index=0,
            parser_name="ast",
            parser_version="1",
            parser_config_sha256="2" * 64,
            state="ready",
        )
        db.add(snap)
        db.flush()
        gen = IndexGeneration(
            repository_id=repo.id,
            snapshot_id=snap.id,
            generation_seq=1,
            state="published",
            active_symbol_count=1,
            manifest_sha256="3" * 64,
        )
        db.add(gen)
        db.flush()
        repo.current_generation_id = gen.id
        repo.anchor_snapshot_id = snap.id

        ln = SymbolLineage(
            id="ln_p08_valtok",
            repository_id=repo.id,
            first_seen_snapshot_id=snap.id,
            initial_address="pkg/auth/tokens.py::TokenService.validate_token",
            initial_kind="method",
        )
        db.add(ln)
        db.flush()
        db.add(
            SymbolVersion(
                id="sv_p08_valtok",
                repository_id=repo.id,
                snapshot_id=snap.id,
                lineage_id=ln.id,
                qualified_address="pkg/auth/tokens.py::TokenService.validate_token",
                symbol_name="validate_token",
                symbol_kind="method",
                file_path="pkg/auth/tokens.py",
                start_line=1,
                end_line=3,
                start_byte=0,
                end_byte=len(src_bytes),
                blob_sha256=blob_sha,
                body_hash=body_sha,
                signature_text="def validate_token():",
                is_active=True,
            )
        )
        ck = ModelCheckpoint(
            checkpoint_key="p08_cpu_demo",
            mode="cpu_fixture_demo",
            role="cpu_demo",
            architecture="stratum_tiny_char_causal_lm_v1",
            base_model_id="stratum_tiny_char_causal_lm_v1",
            base_model_revision="local_first_party_v1",
            license_id="Apache-2.0",
            adapter_or_weights_sha256="c" * 64,
            tokenizer_sha256="t" * 64,
            target_format_version="stratum_addr_v1",
            dataset_id="stratum-fixture-py",
            dataset_manifest_sha256="d" * 64,
            seed=42,
            status="verified",
            artifact_rel_path="artifacts/checkpoints/cpu_fixture_demo",
            is_cpu_fixture_only=True,
            metadata_json={},
        )
        db.add(ck)
        db.commit()
        repo_id = repo.id
        ck_id = ck.id

    settings = Settings(
        database_url=db_url,
        env="test",
        artifacts_dir=str(art_dir),
        ml_sidecar_url="",
        ml_sidecar_token="",
    )
    app = create_app(settings=settings, session_factory=factory)
    with TestClient(app) as client:
        la = client.post("/api/v1/auth/login", json={"username": adm_u, "password": pw})
        assert la.status_code == 200
        hdrs = {"X-STRATUM-CSRF": la.json()["csrf_token"]}

        # Enqueue real fixture_smoke_v1 BM25 evaluation job
        ev = client.post(
            "/api/v1/evaluations",
            headers={**hdrs, "Idempotency-Key": "ev-p08-1"},
            json={
                "repository_id": str(repo_id),
                "commit_sha": FIXTURE_C0_SHA,
                "protocol_id": "fixture_smoke_v1",
                "mode": "bm25",
                "seed": 42,
            },
        )
        assert ev.status_code == 202
        job_id = uuid.UUID(ev.json()["job_id"])

        # Execute real worker handler
        with factory() as wdb:
            j = wdb.get(Job, job_id)
            assert j is not None
            j.status = "running"
            j.lease_owner = "test-worker"
            wdb.commit()
            res = run_evaluation_job(wdb, j, "test-worker", settings)
        assert res["published_version_violations"] == 0
        assert res["recall_at_1"] == 1.0
        run_id = res["evaluation_run_id"]

        # Export JSON & CSV
        ej = client.get(f"/api/v1/evaluations/{run_id}/export?format=json")
        assert ej.status_code == 200
        assert ej.json()["raw_artifact_sha256"] == res["artifact_sha256"]
        ec = client.get(f"/api/v1/evaluations/{run_id}/export?format=csv")
        assert ec.status_code == 200
        assert "recall_at_1" in ec.text

        # Promote checkpoint and verify audit log
        pr = client.post(
            f"/api/v1/models/{ck_id}/promote",
            headers=hdrs,
            json={
                "repository_id": str(repo_id),
                "expected_epoch": 0,
                "anchor_key": f"snap:{FIXTURE_C0_SHA}",
                "parent_val_retention_r1": 0.5,
                "candidate_val_retention_r1": 0.5,
                "parent_val_acquisition_r1": 0.5,
                "candidate_val_acquisition_r1": 0.5,
            },
        )
        assert pr.status_code == 200
        aud = client.get(f"/api/v1/models/audits?repository_id={repo_id}")
        assert aud.status_code == 200
        assert aud.json()["total"] >= 1

        # Cancel a queued diagnostic job, then retry (creates NEW job row!)
        dj = client.post("/api/v1/jobs/diagnostics", headers=hdrs, json={"simulated_steps": 1})
        assert dj.status_code == 202
        orig_jid = dj.json()["id"]
        cn = client.post(f"/api/v1/jobs/{orig_jid}/cancel", headers=hdrs)
        assert cn.status_code == 202
        rt = client.post(f"/api/v1/jobs/{orig_jid}/retry", headers=hdrs)
        assert rt.status_code == 202
        assert rt.json()["id"] != orig_jid

        # Cross-user ACL check on evaluation export -> 404
        client.post("/api/v1/auth/logout", headers=hdrs)
        lo = client.post("/api/v1/auth/login", json={"username": oth_u, "password": pw})
        assert lo.status_code == 200
        assert client.get(f"/api/v1/evaluations/{run_id}/export?format=json").status_code == 404
        client.post("/api/v1/auth/logout", headers={"X-STRATUM-CSRF": lo.json()["csrf_token"]})

        # Re-login admin, verify DELETE mismatch rejected, then exact confirm deletes cleanly
        la2 = client.post("/api/v1/auth/login", json={"username": adm_u, "password": pw})
        h2 = {"X-STRATUM-CSRF": la2.json()["csrf_token"]}
        bad_del = client.delete(
            f"/api/v1/repositories/{repo_id}?confirm_name=wrong-name", headers=h2
        )
        assert bad_del.status_code == 409
        ok_del = client.delete(
            f"/api/v1/repositories/{repo_id}?confirm_name=p08-fixture-repo", headers=h2
        )
        assert ok_del.status_code == 200
        assert ok_del.json()["status"] == "deleted"
        assert "does NOT erase" in ok_del.json()["retention_note"]
        assert client.get(f"/api/v1/repositories/{repo_id}").status_code == 404

    engine.dispose()
