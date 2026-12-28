"""PostgreSQL integration test for Phase 06 migration 0006, atomic dynamic memory & ACL."""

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
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.memory.dynamic import build_dynamic_revision_in_db
from stratum_core.storage.db import create_session_factory
from stratum_core.storage.models import (
    IndexGeneration,
    Repository,
    RepositoryMembership,
    Snapshot,
    SymbolLineage,
    SymbolVersion,
    User,
)
from stratum_core.types import GlobalRole, RepoRole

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


def test_phase06_migration_incremental_reuse_equivalence_and_scope(tmp_path: Path) -> None:
    import hashlib

    db_url = _get_test_db_url()
    engine = create_engine(db_url, pool_pre_ping=True)
    store = ArtifactStore(tmp_path / "artifacts")
    inv_bytes = b"def invoice_calc(): return 42\n"
    inv_blob = store.put_blob_bytes(uuid.uuid4(), inv_bytes)
    inv_body = hashlib.sha256(inv_bytes).hexdigest()
    lower_url = db_url.lower()
    if "test" not in lower_url and "127.0.0.1:5439" not in lower_url:
        pytest.fail("Refusing DROP SCHEMA on a non-isolated database URL!")
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    _run_alembic(db_url, "0005_phase05_model_checkpoints")
    _run_alembic(db_url, "head")
    with engine.connect() as conn:
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0008_phase08_evaluation_jobs"
        )

    factory = create_session_factory(engine)
    u1_name = f"p06_u1_{uuid.uuid4().hex[:6]}"
    u2_name = f"p06_u2_{uuid.uuid4().hex[:6]}"
    pw = "StrongPass!Phase06"
    c0_sha = "1" * 40
    c1_sha = "2" * 40
    c2_sha = "3" * 40

    with factory() as db:
        u1 = User(username=u1_name, password_hash=hash_password(pw), global_role=GlobalRole.USER.value, is_active=True)
        u2 = User(username=u2_name, password_hash=hash_password(pw), global_role=GlobalRole.USER.value, is_active=True)
        db.add_all([u1, u2])
        db.flush()

        repo = Repository(
            owner_id=u1.id,
            name="p06-dyn-repo",
            normalized_origin_url="fixture://p06-dyn-repo",
            origin_kind="local_fixture",
            ingestion_status="ready",
            resolved_commit_sha=c0_sha,
        )
        db.add(repo)
        db.flush()
        db.add(RepositoryMembership(repository_id=repo.id, user_id=u1.id, role=RepoRole.OWNER.value))

        s0 = Snapshot(
            repository_id=repo.id, commit_sha=c0_sha, tree_sha="a" * 40,
            parent_shas=[], first_parent_index=0, is_on_first_parent_chain=True,
            parser_name="ts", parser_version="1", parser_config_sha256="p" * 64, state="ready",
        )
        s1 = Snapshot(
            repository_id=repo.id, commit_sha=c1_sha, tree_sha="b" * 40,
            parent_shas=[c0_sha], first_parent_index=1, is_on_first_parent_chain=True,
            parser_name="ts", parser_version="1", parser_config_sha256="p" * 64, state="ready",
        )
        s2 = Snapshot(
            repository_id=repo.id, commit_sha=c2_sha, tree_sha="c" * 40,
            parent_shas=[c1_sha], first_parent_index=2, is_on_first_parent_chain=True,
            parser_name="ts", parser_version="1", parser_config_sha256="p" * 64, state="ready",
        )
        db.add_all([s0, s1, s2])
        db.flush()
        repo.anchor_snapshot_id = s0.id

        g0 = IndexGeneration(repository_id=repo.id, snapshot_id=s0.id, generation_seq=1, state="superseded", active_symbol_count=1, manifest_sha256="m0" + "0" * 62)
        g1 = IndexGeneration(repository_id=repo.id, snapshot_id=s1.id, generation_seq=2, state="superseded", active_symbol_count=2, manifest_sha256="m1" + "0" * 62)
        g2 = IndexGeneration(repository_id=repo.id, snapshot_id=s2.id, generation_seq=3, state="published", active_symbol_count=1, manifest_sha256="m2" + "0" * 62)
        db.add_all([g0, g1, g2])
        db.flush()
        repo.current_generation_id = g2.id

        l_old = SymbolLineage(id="ln_old_" + uuid.uuid4().hex[:8], repository_id=repo.id, first_seen_snapshot_id=s0.id, initial_address="pkg/a.py::legacy_fn", initial_kind="function")
        l_new = SymbolLineage(id="ln_new_" + uuid.uuid4().hex[:8], repository_id=repo.id, first_seen_snapshot_id=s1.id, initial_address="pkg/b.py::invoice_calc", initial_kind="function")
        db.add_all([l_old, l_new])
        db.flush()

        # C0: legacy_fn active
        sv_old_0 = SymbolVersion(id="sv_old0_" + uuid.uuid4().hex[:6], repository_id=repo.id, snapshot_id=s0.id, lineage_id=l_old.id, qualified_address="pkg/a.py::legacy_fn", symbol_name="legacy_fn", symbol_kind="function", file_path="pkg/a.py", start_line=1, end_line=2, start_byte=0, end_byte=10, blob_sha256="x" * 64, body_hash="h_old", signature_text="def legacy_fn():", is_active=True)
        # C1: legacy_fn + invoice_calc added
        sv_old_1 = SymbolVersion(id="sv_old1_" + uuid.uuid4().hex[:6], repository_id=repo.id, snapshot_id=s1.id, lineage_id=l_old.id, qualified_address="pkg/a.py::legacy_fn", symbol_name="legacy_fn", symbol_kind="function", file_path="pkg/a.py", start_line=1, end_line=2, start_byte=0, end_byte=10, blob_sha256="x" * 64, body_hash="h_old", signature_text="def legacy_fn():", is_active=True)
        sv_new_1 = SymbolVersion(id="sv_new1_" + uuid.uuid4().hex[:6], repository_id=repo.id, snapshot_id=s1.id, lineage_id=l_new.id, qualified_address="pkg/b.py::invoice_calc", symbol_name="invoice_calc", symbol_kind="function", file_path="pkg/b.py", start_line=1, end_line=1, start_byte=0, end_byte=len(inv_bytes), blob_sha256=inv_blob, body_hash=inv_body, signature_text="def invoice_calc():", is_active=True)
        # C2: legacy_fn deleted, invoice_calc unchanged (MUST stay in cumulative dynamic memory & be reused!)
        sv_new_2 = SymbolVersion(id="sv_new2_" + uuid.uuid4().hex[:6], repository_id=repo.id, snapshot_id=s2.id, lineage_id=l_new.id, qualified_address="pkg/b.py::invoice_calc", symbol_name="invoice_calc", symbol_kind="function", file_path="pkg/b.py", start_line=1, end_line=1, start_byte=0, end_byte=len(inv_bytes), blob_sha256=inv_blob, body_hash=inv_body, signature_text="def invoice_calc():", is_active=True)
        db.add_all([sv_old_0, sv_old_1, sv_new_1, sv_new_2])
        db.flush()

        r0 = build_dynamic_revision_in_db(db, repository_id=repo.id, snapshot=s0, generation=g0, anchor_snapshot=s0)
        assert r0.member_count == 0
        r1 = build_dynamic_revision_in_db(db, repository_id=repo.id, snapshot=s1, generation=g1, anchor_snapshot=s0)
        assert r1.member_count == 1
        assert r1.computed_entry_count == 1
        r2 = build_dynamic_revision_in_db(db, repository_id=repo.id, snapshot=s2, generation=g2, anchor_snapshot=s0)
        assert r2.member_count == 1
        assert r2.reused_entry_count == 1
        assert r2.computed_entry_count == 0
        assert r2.tombstone_count == 1
        # Rebuild equivalence check via separate anchor_key
        r2_reb = build_dynamic_revision_in_db(
            db, repository_id=repo.id, snapshot=s2, generation=g2, anchor_snapshot=s0,
            force_full_rebuild=True, anchor_key_override="verify_rebuild_c2",
        )
        assert r2_reb.logical_checksum_sha256 == r2.logical_checksum_sha256
        db.commit()
        repo_id = repo.id

    settings = Settings(
        database_url=db_url,
        env="test",
        artifacts_dir=str(tmp_path / "artifacts"),
        ml_sidecar_url="",
        ml_sidecar_token="",
    )
    app = create_app(settings=settings, session_factory=factory)
    with TestClient(app) as client:
        # u1 sees dynamic memory status & retrieves invoice_calc live without ML sidecar
        l1 = client.post("/api/v1/auth/login", json={"username": u1_name, "password": pw})
        assert l1.status_code == 200
        csrf1 = l1.json()["csrf_token"]

        st = client.get(f"/api/v1/repositories/{repo_id}/snapshots/{c2_sha}/dynamic-memory")
        assert st.status_code == 200
        assert st.json()["status"] == "ready"
        assert st.json()["member_count"] == 1
        assert st.json()["tombstone_count"] == 1
        assert st.json()["reused_entry_count"] == 1

        q_inv = client.post(
            "/api/v1/retrieval/query",
            headers={"X-STRATUM-CSRF": csrf1},
            json={"repository_id": str(repo_id), "commit_sha": c2_sha, "query": "invoice calc", "mode": "dynamic_memory"},
        )
        assert q_inv.status_code == 200
        assert q_inv.json()["results"][0]["qualified_address"] == "pkg/b.py::invoice_calc"

        # Deleted symbol must NOT appear in dynamic memory at C2
        q_del = client.post(
            "/api/v1/retrieval/query",
            headers={"X-STRATUM-CSRF": csrf1},
            json={"repository_id": str(repo_id), "commit_sha": c2_sha, "query": "legacy fn", "mode": "dynamic_memory"},
        )
        assert q_del.status_code == 200
        assert q_del.json()["abstained"] is True

        # Combined prototype returns honest 503 when sidecar disabled (zero silent fallback!)
        q_proto = client.post(
            "/api/v1/retrieval/query",
            headers={"X-STRATUM-CSRF": csrf1},
            json={"repository_id": str(repo_id), "commit_sha": c2_sha, "query": "invoice calc", "mode": "stair_dynamic_prototype"},
        )
        assert q_proto.status_code == 503

        # u2 MUST get 404 (strict cross-user isolation!)
        client.post("/api/v1/auth/logout", headers={"X-STRATUM-CSRF": csrf1})
        l2 = client.post("/api/v1/auth/login", json={"username": u2_name, "password": pw})
        assert l2.status_code == 200
        assert client.get(f"/api/v1/repositories/{repo_id}/snapshots/{c2_sha}/dynamic-memory").status_code == 404

    engine.dispose()
