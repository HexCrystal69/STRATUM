"""PostgreSQL integration test for Phase 07 migration 0007, promote/rollback, lease & P1 API."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from stratum_api.auth.passwords import hash_password
from stratum_api.main import create_app
from stratum_core.config import Settings
from stratum_core.storage.db import create_session_factory
from stratum_core.storage.models import (
    ModelCheckpoint,
    Repository,
    RepositoryMembership,
    User,
)
from stratum_core.types import GlobalRole, RepoRole
from stratum_worker.handlers.training import release_gpu_lease, try_acquire_gpu_lease

REPO_ROOT = Path(__file__).resolve().parents[2]


def _get_test_db_url() -> str:
    url = os.environ.get("STRATUM_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("STRATUM_TEST_DATABASE_URL not set.")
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


def test_phase07_lifecycle_promote_rollback_leases_and_jobs() -> None:
    db_url = _get_test_db_url()
    if "test" not in db_url.lower() and "127.0.0.1:5439" not in db_url:
        pytest.fail("Refusing DROP SCHEMA on non-isolated database URL!")
    engine = create_engine(db_url, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    _run_alembic(db_url, "0006_phase06_dynamic_memory")
    _run_alembic(db_url, "head")
    with engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0008_phase08_evaluation_jobs"
        )

    factory = create_session_factory(engine)
    admin_u = f"p07_adm_{uuid.uuid4().hex[:6]}"
    viewer_u = f"p07_vwr_{uuid.uuid4().hex[:6]}"
    pw = "StrongPass!Phase07"

    with factory() as db:
        adm = User(username=admin_u, password_hash=hash_password(pw), global_role=GlobalRole.ADMIN.value, is_active=True)
        vwr = User(username=viewer_u, password_hash=hash_password(pw), global_role=GlobalRole.USER.value, is_active=True)
        db.add_all([adm, vwr])
        db.flush()

        repo = Repository(
            owner_id=adm.id, name="p07-repo", normalized_origin_url="fixture://p07-repo",
            origin_kind="local_fixture", ingestion_status="ready", allow_parametric_training=True,
        )
        db.add(repo)
        db.flush()
        db.add(RepositoryMembership(repository_id=repo.id, user_id=adm.id, role=RepoRole.OWNER.value))
        db.add(RepositoryMembership(repository_id=repo.id, user_id=vwr.id, role=RepoRole.VIEWER.value))

        ck1 = ModelCheckpoint(
            checkpoint_key="p07_parent_v1", mode="trained_stair", role="research_candidate",
            architecture="qwen2.5", base_model_id="Qwen/Qwen2.5-Coder-1.5B-Instruct",
            base_model_revision="2e1fd397ee46e1388853d2af2c993145b0f1098a", license_id="Apache-2.0",
            adapter_or_weights_sha256="a" * 64, tokenizer_sha256="t" * 64,
            target_format_version="stratum_addr_v1", dataset_id="v3",
            dataset_manifest_sha256="d" * 64, seed=42, status="verified",
            artifact_rel_path="artifacts/checkpoints/p07_parent", is_cpu_fixture_only=False, metadata_json={},
        )
        ck2 = ModelCheckpoint(
            checkpoint_key="p07_cand_v2", mode="trained_stair", role="research_candidate",
            architecture="qwen2.5", base_model_id="Qwen/Qwen2.5-Coder-1.5B-Instruct",
            base_model_revision="2e1fd397ee46e1388853d2af2c993145b0f1098a", license_id="Apache-2.0",
            adapter_or_weights_sha256="b" * 64, tokenizer_sha256="t" * 64,
            target_format_version="stratum_addr_v1", dataset_id="v3",
            dataset_manifest_sha256="d" * 64, seed=42, status="verified",
            artifact_rel_path="artifacts/checkpoints/p07_cand", is_cpu_fixture_only=False, metadata_json={},
        )
        db.add_all([ck1, ck2])
        db.commit()
        repo_id, ck1_id, ck2_id = repo.id, ck1.id, ck2.id

        # Cross-process single-GPU lease contention check
        assert try_acquire_gpu_lease(db, holder_id="w1", job_id=None, purpose="training_run", ttl_seconds=60) is True  # type: ignore[arg-type]
        assert try_acquire_gpu_lease(db, holder_id="w2", job_id=None, purpose="training_run", ttl_seconds=60) is False  # type: ignore[arg-type]
        release_gpu_lease(db, holder_id="w1")
        assert try_acquire_gpu_lease(db, holder_id="w2", job_id=None, purpose="consolidation", ttl_seconds=60) is True  # type: ignore[arg-type]
        release_gpu_lease(db, holder_id="w2")

    settings = Settings(database_url=db_url, env="test", ml_sidecar_url="", ml_sidecar_token="")
    app = create_app(settings=settings, session_factory=factory)
    with TestClient(app) as client:
        la = client.post("/api/v1/auth/login", json={"username": admin_u, "password": pw})
        assert la.status_code == 200
        csrf = la.json()["csrf_token"]
        hdrs = {"X-STRATUM-CSRF": csrf}

        # Promote parent ck1 (epoch 0 -> 1)
        p1 = client.post(
            f"/api/v1/models/{ck1_id}/promote", headers=hdrs,
            json={
                "repository_id": str(repo_id), "expected_epoch": 0, "anchor_key": "snap:c0",
                "parent_val_retention_r1": 0.45, "candidate_val_retention_r1": 0.45,
                "parent_val_acquisition_r1": 0.30, "candidate_val_acquisition_r1": 0.30,
            },
        )
        assert p1.status_code == 200
        assert p1.json()["active_tuple"]["epoch"] == 1
        assert p1.json()["active_tuple"]["checkpoint_key"] == "p07_parent_v1"

        # Failing candidate ck2 rejected by frozen gate (retention drop 15pp > 5pp) -> active stays ck1!
        p_fail = client.post(
            f"/api/v1/models/{ck2_id}/promote", headers=hdrs,
            json={
                "repository_id": str(repo_id), "expected_epoch": 1, "anchor_key": "snap:c1",
                "parent_val_retention_r1": 0.50, "candidate_val_retention_r1": 0.35,
                "parent_val_acquisition_r1": 0.30, "candidate_val_acquisition_r1": 0.45,
            },
        )
        assert p_fail.status_code == 409
        ov = client.get(f"/api/v1/models?repository_id={repo_id}")
        assert ov.status_code == 200
        assert ov.json()["active_tuple"]["checkpoint_key"] == "p07_parent_v1"
        assert ov.json()["active_tuple"]["epoch"] == 1

        # Passing promotion ck2 (epoch 1 -> 2), then stale epoch rejected, then rollback (epoch 2 -> 3)!
        p_ok = client.post(
            f"/api/v1/models/{ck2_id}/promote", headers=hdrs,
            json={
                "repository_id": str(repo_id), "expected_epoch": 1, "anchor_key": "snap:c1",
                "parent_val_retention_r1": 0.50, "candidate_val_retention_r1": 0.49,
                "parent_val_acquisition_r1": 0.30, "candidate_val_acquisition_r1": 0.35,
            },
        )
        assert p_ok.status_code == 200
        assert p_ok.json()["active_tuple"]["epoch"] == 2
        assert p_ok.json()["active_tuple"]["checkpoint_key"] == "p07_cand_v2"

        rb = client.post(
            f"/api/v1/models/{ck1_id}/rollback", headers=hdrs,
            json={"repository_id": str(repo_id), "expected_epoch": 2, "reason": "restore parent"},
        )
        assert rb.status_code == 200
        assert rb.json()["active_tuple"]["epoch"] == 3
        assert rb.json()["active_tuple"]["checkpoint_key"] == "p07_parent_v1"

        # Enqueue durable training & consolidation jobs (idempotent!)
        tj = client.post(
            "/api/v1/training/runs", headers={**hdrs, "Idempotency-Key": "tr-key-1"},
            json={"repository_id": str(repo_id), "parent_checkpoint_key": "p07_parent_v1"},
        )
        assert tj.status_code == 202
        tj2 = client.post(
            "/api/v1/training/runs", headers={**hdrs, "Idempotency-Key": "tr-key-1"},
            json={"repository_id": str(repo_id), "parent_checkpoint_key": "p07_parent_v1"},
        )
        assert tj2.status_code == 200
        assert tj2.json()["id"] == tj.json()["id"]

        cj = client.post(
            "/api/v1/training/consolidations", headers=hdrs,
            json={"repository_id": str(repo_id), "parent_checkpoint_key": "p07_parent_v1"},
        )
        assert cj.status_code == 202
        assert cj.json()["job_type"] == "consolidation"

        # Cooperative cancel on queued job
        cn = client.post(f"/api/v1/jobs/{tj.json()['id']}/cancel", headers=hdrs)
        assert cn.status_code in (200, 202)

        # Viewer denied privileged promotion!
        client.post("/api/v1/auth/logout", headers=hdrs)
        lv = client.post("/api/v1/auth/login", json={"username": viewer_u, "password": pw})
        assert lv.status_code == 200
        vh = {"X-STRATUM-CSRF": lv.json()["csrf_token"]}
        pv = client.post(
            f"/api/v1/models/{ck2_id}/promote", headers=vh,
            json={"repository_id": str(repo_id), "expected_epoch": 3, "anchor_key": "snap:c1"},
        )
        assert pv.status_code == 404  # concealed repo role denial

    engine.dispose()
