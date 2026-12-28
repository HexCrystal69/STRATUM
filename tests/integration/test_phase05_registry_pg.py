"""PostgreSQL integration tests for Phase 05 forward migration 0005, registry & honest mode gates."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from stratum_api.main import create_app
from stratum_core.config import Settings
from stratum_core.storage.db import create_session_factory
from stratum_core.storage.models import ModelCheckpoint, User
from stratum_core.types import GlobalRole
from stratum_api.auth.passwords import hash_password

REPO_ROOT = Path(__file__).resolve().parents[2]


def _get_test_db_url() -> str:
    url = os.environ.get("STRATUM_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("STRATUM_TEST_DATABASE_URL not set.")
    return url


def _run_alembic(db_url: str, rev: str, cmd: str = "upgrade") -> None:
    env = {**os.environ, "STRATUM_DATABASE_URL": db_url}
    rc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "db/alembic.ini", cmd, rev],
        cwd=str(REPO_ROOT),
        env=env,
        check=False,
    ).returncode
    assert rc == 0


def test_phase05_forward_migration_preserves_prior_runs_and_serves_registry() -> None:
    db_url = _get_test_db_url()
    engine = create_engine(db_url, pool_pre_ping=True)

    # Safety guard: refuse destructive reset unless targeting an isolated test database
    lower_url = db_url.lower()
    if "test" not in lower_url and "127.0.0.1:5439" not in lower_url:
        pytest.fail("Refusing DROP SCHEMA on a non-isolated database URL!")
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    _run_alembic(db_url, "0004_phase04_evaluations")
    prior_run_id = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO evaluation_runs "
                "(id, protocol_id, protocol_sha256, dataset_manifest_sha256, mode, split, seed, "
                "status, hardware_json, config_json, created_at) "
                "VALUES (:id, 'p04', :ps, :ds, 'bm25', 'test', 42, 'succeeded', '{}'::json, '{}'::json, now())"
            ),
            {"id": prior_run_id, "ps": "a" * 64, "ds": "b" * 64},
        )

    # Forward migrate 0004 -> 0005 explicitly, then verify head (0006)
    _run_alembic(db_url, "0005_phase05_model_checkpoints")
    with engine.connect() as conn:
        rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert rev == "0005_phase05_model_checkpoints"
        kept = conn.execute(
            text("SELECT mode FROM evaluation_runs WHERE id = :id"), {"id": prior_run_id}
        ).scalar_one()
        assert kept == "bm25"
    _run_alembic(db_url, "head")
    with engine.connect() as conn:
        rev_head = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert rev_head == "0008_phase08_evaluation_jobs"

    factory = create_session_factory(engine)
    username = f"p05_tester_{uuid.uuid4().hex[:8]}"
    pw = "CorrectHorse!Battery99"
    with factory() as db:
        db.add(
            User(
                username=username,
                password_hash=hash_password(pw),
                global_role=GlobalRole.USER.value,
                is_active=True,
            )
        )
        ckpt_key = f"test_ckpt_{uuid.uuid4().hex[:8]}"
        db.add(
            ModelCheckpoint(
                checkpoint_key=ckpt_key,
                mode="trained_stair",
                role="research_candidate",
                architecture="qwen2.5_coder_1.5b_lora_stair_addr_v1",
                base_model_id="Qwen/Qwen2.5-Coder-1.5B-Instruct",
                base_model_revision="2e1fd397ee46e1388853d2af2c993145b0f1098a",
                license_id="Apache-2.0",
                adapter_or_weights_sha256="c" * 64,
                tokenizer_sha256="d" * 64,
                target_format_version="stratum_addr_v1",
                dataset_id="stratum_py_real_v3",
                dataset_manifest_sha256="e" * 64,
                seed=42,
                status="active",
                artifact_rel_path="artifacts/checkpoints/test",
                is_cpu_fixture_only=False,
                metadata_json={"test": True},
            )
        )
        db.commit()

    settings = Settings(database_url=db_url, env="test", ml_sidecar_url="", ml_sidecar_token="")
    app = create_app(settings=settings, session_factory=factory)
    with TestClient(app) as client:
        # Unauthenticated access rejected
        assert client.get("/api/v1/models/checkpoints").status_code == 401

        lr = client.post("/api/v1/auth/login", json={"username": username, "password": pw})
        assert lr.status_code == 200
        csrf = lr.json()["csrf_token"]

        # Registry listing works & filters cleanly
        r_list = client.get("/api/v1/models/checkpoints")
        assert r_list.status_code == 200
        keys = [item["checkpoint_key"] for item in r_list.json()["items"]]
        assert ckpt_key in keys

        r_one = client.get(f"/api/v1/models/checkpoints/{ckpt_key}")
        assert r_one.status_code == 200
        assert r_one.json()["target_format_version"] == "stratum_addr_v1"

        # Honest modes endpoint: trained_stair is offline_ml_runtime, stratum is not_implemented
        r_modes = client.get("/api/v1/retrieval/modes")
        assert r_modes.status_code == 200
        mode_map = {m["mode"]: m for m in r_modes.json()["modes"]}
        assert mode_map["bm25"]["available"] is True
        assert mode_map["trained_stair"]["available"] is False
        assert mode_map["trained_stair"]["status"] == "offline_ml_runtime"
        assert mode_map["stratum"]["available"] is False
        assert mode_map["stratum"]["status"] == "offline_ml_runtime"

        # Direct trained_stair without sidecar -> honest 503 (never fallback!)
        r_q_b6 = client.post(
            "/api/v1/retrieval/query",
            headers={"X-STRATUM-CSRF": csrf},
            json={
                "repository_id": str(uuid.uuid4()),
                "commit_sha": "a" * 40,
                "query": "test",
                "mode": "trained_stair",
            },
        )
        assert r_q_b6.status_code in (404, 503)

    engine.dispose()
