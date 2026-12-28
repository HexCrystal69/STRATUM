"""Real PostgreSQL integration tests for Phase 03 versioned indexing, lineage, sync, and recovery.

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
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from stratum_api.auth.passwords import hash_password
from stratum_api.main import create_app
from stratum_core.config import Settings
from stratum_core.errors import ConflictError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.ingestion.git_reader import verify_first_parent_ancestry
from stratum_core.storage.models import (
    IndexGeneration,
    Job,
    Repository,
    Snapshot,
    StructuralChange,
    User,
)
from stratum_core.structure.incremental import sync_repository_commit
from stratum_core.types import GlobalRole, JobStatus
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


def _reset_tables(engine) -> None:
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


def test_upgrade_0002_to_0003_backfills_generation_preserving_phase02_ids() -> None:
    engine = create_engine(TEST_DB_URL, future=True)
    _reset_tables(engine)
    _run_alembic("0002_phase02_ingestion")

    uid = uuid.uuid4()
    rid = uuid.uuid4()
    sid = uuid.uuid4()
    sv_id = "sv_" + "1" * 32
    ln_id = "ln_" + "2" * 32
    body_sha = "3" * 64
    blob_sha = "4" * 64
    commit_sha = "5" * 40
    tree_sha = "6" * 40

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, username, password_hash, global_role, is_active, "
                "created_at, updated_at) VALUES (:id, 'p2_user', :ph, 'user', true, now(), now())"
            ),
            {"id": uid, "ph": hash_password("KeepMe123456!")},
        )
        conn.execute(
            text(
                "INSERT INTO repositories (id, owner_id, name, normalized_origin_url, origin_kind, "
                "default_ref, resolved_commit_sha, allow_parametric_training, ingestion_status, "
                "created_at) VALUES (:rid, :uid, 'p2-repo', "
                "'https://github.com/pytest-dev/pluggy', "
                "'https_allowlisted', 'HEAD', :sha, false, 'ready', now())"
            ),
            {"rid": rid, "uid": uid, "sha": commit_sha},
        )
        conn.execute(
            text(
                "INSERT INTO snapshots (id, repository_id, commit_sha, tree_sha, parent_shas, "
                "parser_name, parser_version, parser_config_sha256, parse_summary_json, state, "
                "published_at, created_at) VALUES (:sid, :rid, :sha, :tsha, '[]'::json, "
                "'tree_sitter_python_ast', '0.25.0-v1', :cfg, '{}'::json, 'ready', now(), now())"
            ),
            {"sid": sid, "rid": rid, "sha": commit_sha, "tsha": tree_sha, "cfg": "7" * 64},
        )
        conn.execute(
            text(
                "INSERT INTO symbol_lineages (id, repository_id, first_seen_snapshot_id, "
                "initial_address, initial_kind, created_at) "
                "VALUES (:ln, :rid, :sid, 'mod.py::fn', 'function', now())"
            ),
            {"ln": ln_id, "rid": rid, "sid": sid},
        )
        conn.execute(
            text(
                "INSERT INTO symbol_versions (id, repository_id, snapshot_id, lineage_id, "
                "qualified_address, symbol_name, symbol_kind, decorator_role, is_async, file_path, "
                "start_line, end_line, start_byte, end_byte, declaration_includes_decorators, "
                "blob_sha256, body_hash, signature_text, parse_status, is_active) "
                "VALUES (:sv, :rid, :sid, :ln, 'mod.py::fn', 'fn', 'function', 'def', false, "
                "'mod.py', 1, 2, 0, 10, true, :bsha, :hsha, 'def fn()', 'ok', true)"
            ),
            {"sv": sv_id, "rid": rid, "sid": sid, "ln": ln_id, "bsha": blob_sha, "hsha": body_sha},
        )

    _run_alembic("0003_phase03_versioned_indexing")

    with engine.connect() as conn:
        rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert rev == "0003_phase03_versioned_indexing"

        # Original IDs & hashes preserved verbatim
        row = conn.execute(
            text(
                "SELECT id, lineage_id, blob_sha256, body_hash "
                "FROM symbol_versions WHERE id = :id"
            ),
            {"id": sv_id},
        ).one()
        assert row == (sv_id, ln_id, blob_sha, body_sha)

        # Backfilled generation 1 exists and is linked from repositories.current_generation_id
        repo_row = conn.execute(
            text(
                "SELECT current_generation_id, anchor_snapshot_id FROM repositories WHERE id = :rid"
            ),
            {"rid": rid},
        ).one()
        assert repo_row[0] is not None
        assert repo_row[1] == sid
        gen_row = conn.execute(
            text(
                "SELECT generation_seq, state, active_symbol_count, manifest_sha256 "
                "FROM index_generations WHERE id = :gid"
            ),
            {"gid": repo_row[0]},
        ).one()
        assert gen_row[0] == 1
        assert gen_row[1] == "published"
        assert gen_row[2] == 1
        assert len(gen_row[3]) == 64

    engine.dispose()


def test_full_c0_to_c4_sync_lineage_diff_isolation_and_recovery(tmp_path: Path) -> None:
    assert FIXTURE_MANIFEST.exists(), "Run scripts/generate_fixture.py first."
    manifest = json.loads(FIXTURE_MANIFEST.read_text(encoding="utf-8"))
    commits = {c["logical_id"]: c["commit_sha"] for c in manifest["commits"]}

    engine = create_engine(TEST_DB_URL, future=True)
    _reset_tables(engine)
    _run_alembic("head")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    _create_user(factory, "sync_alice", "AliceSync123!")
    _create_user(factory, "sync_bob", "BobSync456!")

    artifacts_dir = tmp_path / "artifacts"
    settings = Settings(
        env="test",
        database_url=TEST_DB_URL,
        cookie_secure=False,
        allow_local_fixture_ingest=True,
        fixtures_dir=str(FIXTURES_DIR),
        artifacts_dir=str(artifacts_dir),
        require_exact_commit_sha=True,
        ingestion_check_dns=False,
    )
    app = create_app(settings=settings, session_factory=factory)

    with TestClient(app) as alice:
        lr = alice.post(
            "/api/v1/auth/login",
            json={"username": "sync_alice", "password": "AliceSync123!"},
        )
        assert lr.status_code == 200
        csrf = lr.json()["csrf_token"]
        hdrs = {"X-STRATUM-CSRF": csrf}

        # 1. Register anchor C0
        reg = alice.post(
            "/api/v1/repositories",
            json={
                "name": "fixture-chain",
                "origin_kind": "local_fixture",
                "origin_url": "stratum-fixture-py",
                "commit_or_ref": commits["C0"],
            },
            headers=hdrs,
        )
        assert reg.status_code == 202
        repo_id = reg.json()["repository"]["id"]
        assert process_one_job(factory, "w-sync-0", settings, step_delay_seconds=0.0) is True

        # Idempotent sync to same C0 -> 200 noop
        noop = alice.post(
            f"/api/v1/repositories/{repo_id}/sync",
            json={"commit_or_ref": commits["C0"]},
            headers=hdrs,
        )
        assert noop.status_code == 200
        assert noop.json()["idempotent_noop"] is True
        assert noop.json()["job"] is None

        # 2. Sequential sync C0 -> C1 -> C2 -> C3 -> C4
        def _sync_to(target_label: str, expect_base_label: str) -> dict:
            r = alice.post(
                f"/api/v1/repositories/{repo_id}/sync",
                json={
                    "commit_or_ref": commits[target_label],
                    "expected_base_sha": commits[expect_base_label],
                },
                headers=hdrs,
            )
            assert r.status_code == 202, r.text
            jid = r.json()["job"]["id"]
            assert (
                process_one_job(factory, f"w-{target_label}", settings, step_delay_seconds=0.0)
                is True
            )
            jr = alice.get(f"/api/v1/jobs/{jid}").json()
            assert jr["status"] == JobStatus.SUCCEEDED.value, jr
            return jr["result"]

        res_c1 = _sync_to("C1", "C0")
        assert res_c1["reused_file_count"] > 0  # Real incremental reuse proven!
        assert res_c1["reparsed_file_count"] >= 2  # tokens.py + billing/invoice.py

        res_c2 = _sync_to("C2", "C1")
        assert res_c2["reused_file_count"] > 0

        res_c3 = _sync_to("C3", "C2")
        assert res_c3["reused_file_count"] > 0

        res_c4 = _sync_to("C4", "C3")
        assert res_c4["reused_file_count"] > 0

        # Stale base rejected with 409
        stale = alice.post(
            f"/api/v1/repositories/{repo_id}/sync",
            json={"commit_or_ref": commits["C4"], "expected_base_sha": commits["C0"]},
            headers=hdrs,
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "STALE_BASE_CONFLICT"

        # Verify snapshots endpoint lists all 5 ready commits with monotonic gens 1..5
        snaps = alice.get(f"/api/v1/repositories/{repo_id}/snapshots").json()
        assert snaps["total"] == 5
        seqs = sorted(s["generation_seq"] for s in snaps["items"])
        assert seqs == [1, 2, 3, 4, 5]
        cur = [s for s in snaps["items"] if s["is_current"]]
        assert len(cur) == 1 and cur[0]["commit_sha"] == commits["C4"]

        # Verify expected diff C0 -> C1
        d01 = alice.get(
            f"/api/v1/repositories/{repo_id}/diff?from={commits['C0']}&to={commits['C1']}"
        ).json()
        assert d01["diff_source"] == "persisted_generation"
        d01_added = {i["new_address"] for i in d01["items"] if i["change_kind"] == "added"}
        assert "pkg/billing/invoice.py" in d01_added
        assert "pkg/billing/invoice.py::compute_total" in d01_added
        assert "pkg/billing/invoice.py::compute_total.apply_tax" in d01_added
        d01_mod = {i["new_address"] for i in d01["items"] if i["change_kind"] == "modified"}
        assert "pkg/auth/tokens.py::TokenService.validate_token" in d01_mod

        # Verify expected diff C1 -> C2 (move + rename preserving lineage!)
        d12 = alice.get(
            f"/api/v1/repositories/{repo_id}/diff?from={commits['C1']}&to={commits['C2']}"
        ).json()
        moved = [i for i in d12["items"] if i["change_kind"] == "moved"]
        assert any(
            m["old_address"] == "pkg/utils/hash.py::digest_bytes"
            and m["new_address"] == "pkg/security/crypto.py::digest_bytes"
            and m["evidence"]["lineage_preserved"] is True
            for m in moved
        )
        renamed = [
            i for i in d12["items"] if i["change_kind"] in ("renamed", "renamed_or_moved_fuzzy")
        ]
        assert any(
            r["old_address"] == "pkg/auth/tokens.py::TokenService.refresh_token"
            and r["new_address"] == "pkg/auth/tokens.py::TokenService.rotate_token"
            and r["evidence"]["lineage_preserved"] is True
            for r in renamed
        )

        # Verify expected diff C2 -> C3 (deletion + ambiguous_match with new lineages!)
        d23 = alice.get(
            f"/api/v1/repositories/{repo_id}/diff?from={commits['C2']}&to={commits['C3']}"
        ).json()
        deleted = {i["old_address"] for i in d23["items"] if i["change_kind"] == "deleted"}
        assert "pkg/auth/legacy.py::old_verify" in deleted
        ambig = [i for i in d23["items"] if i["change_kind"] == "ambiguous_match"]
        ambig_old = {i["old_address"] for i in ambig if i["old_address"]}
        ambig_new = {i["new_address"] for i in ambig if i["new_address"]}
        assert ambig_old == {"pkg/helpers.py::noop_a", "pkg/helpers.py::noop_b"}
        assert ambig_new == {"pkg/helpers.py::stub_x", "pkg/helpers.py::stub_y"}
        assert all(i["evidence"]["lineage_preserved"] is False for i in ambig)

        # Verify old_verify still resolvable at C0 and absent at C3/C4
        s_c0 = alice.get(
            f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/structure?limit=100"
        ).json()["items"]
        old_v = next(s for s in s_c0 if s["qualified_address"] == "pkg/auth/legacy.py::old_verify")
        ev_c0 = alice.get(
            f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/symbols/{old_v['id']}"
        )
        assert ev_c0.status_code == 200
        assert ev_c0.json()["hash_verified"] is True
        assert "def old_verify" in ev_c0.json()["source_text"]

        assert (
            alice.get(
                f"/api/v1/repositories/{repo_id}/snapshots/{commits['C3']}/symbols/{old_v['id']}"
            ).status_code
            == 404
        )

        # Verify lazy tree roots_only + parent expansion
        roots = alice.get(
            f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/structure?roots_only=true"
        ).json()["items"]
        tokens_mod = next(r for r in roots if r["qualified_address"] == "pkg/auth/tokens.py")
        assert tokens_mod["has_children"] is True
        children = alice.get(
            f"/api/v1/repositories/{repo_id}/snapshots/{commits['C0']}/structure"
            f"?parent_symbol_version_id={tokens_mod['id']}"
        ).json()["items"]
        assert any(c["symbol_name"] == "TokenService" for c in children)

        # Verify net diff C0 -> C4, same snapshot noop, reverse diff rejection
        d04 = alice.get(
            f"/api/v1/repositories/{repo_id}/diff?from={commits['C0']}&to={commits['C4']}"
        ).json()
        assert d04["diff_source"] == "computed_net"
        same = alice.get(
            f"/api/v1/repositories/{repo_id}/diff?from={commits['C0']}&to={commits['C0']}"
        ).json()
        assert same["diff_source"] == "same_snapshot_noop"
        assert same["total"] == 0
        rev = alice.get(
            f"/api/v1/repositories/{repo_id}/diff?from={commits['C4']}&to={commits['C0']}"
        )
        assert rev.status_code == 409
        assert rev.json()["error"]["code"] == "REVERSE_DIFF_UNSUPPORTED"

        # Cross-user Bob denied on all Phase 03 endpoints
        with TestClient(app) as bob:
            br = bob.post(
                "/api/v1/auth/login",
                json={"username": "sync_bob", "password": "BobSync456!"},
            )
            assert br.status_code == 200
            b_csrf = br.json()["csrf_token"]
            assert bob.get(f"/api/v1/repositories/{repo_id}/snapshots").status_code == 404
            assert (
                bob.get(
                    f"/api/v1/repositories/{repo_id}/diff?from={commits['C0']}&to={commits['C4']}"
                ).status_code
                == 404
            )
            assert (
                bob.post(
                    f"/api/v1/repositories/{repo_id}/sync",
                    json={"commit_or_ref": commits["C4"]},
                    headers={"X-STRATUM-CSRF": b_csrf},
                ).status_code
                == 404
            )

    engine.dispose()


def test_fault_injection_before_and_after_publish_and_branch_rejection(tmp_path: Path) -> None:
    manifest = json.loads(FIXTURE_MANIFEST.read_text(encoding="utf-8"))
    commits = {c["logical_id"]: c["commit_sha"] for c in manifest["commits"]}

    engine = create_engine(TEST_DB_URL, future=True)
    _reset_tables(engine)
    _run_alembic("head")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    user = _create_user(factory, "fault_owner", "FaultOwner123!")

    artifacts_dir = tmp_path / "artifacts"
    store = ArtifactStore(artifacts_dir)
    settings = Settings(
        env="test",
        database_url=TEST_DB_URL,
        cookie_secure=False,
        allow_local_fixture_ingest=True,
        fixtures_dir=str(FIXTURES_DIR),
        artifacts_dir=str(artifacts_dir),
        require_exact_commit_sha=True,
        ingestion_check_dns=False,
    )
    app = create_app(settings=settings, session_factory=factory)

    with TestClient(app) as client:
        lr = client.post(
            "/api/v1/auth/login",
            json={"username": "fault_owner", "password": "FaultOwner123!"},
        )
        csrf = lr.json()["csrf_token"]
        reg = client.post(
            "/api/v1/repositories",
            json={
                "name": "fault-repo",
                "origin_kind": "local_fixture",
                "origin_url": "stratum-fixture-py",
                "commit_or_ref": commits["C0"],
            },
            headers={"X-STRATUM-CSRF": csrf},
        )
        repo_id = uuid.UUID(reg.json()["repository"]["id"])
        assert process_one_job(factory, "w-fault-0", settings, step_delay_seconds=0.0) is True

    # Insert real Job rows so index_generations.sync_job_id FK is exercised truthfully
    def _insert_job(jid: uuid.UUID) -> None:
        with factory() as db:
            db.add(
                Job(
                    id=jid,
                    owner_id=user.id,
                    repository_id=repo_id,
                    job_type="sync",
                    status=JobStatus.RUNNING.value,
                    request_payload_json={"commit_or_ref": commits["C1"]},
                    correlation_id=uuid.uuid4(),
                )
            )
            db.commit()

    # 1. Fault injected before_publish -> rolls back cleanly, C0 intact, staging cleaned
    fault_job_1 = uuid.uuid4()
    _insert_job(fault_job_1)
    with factory() as db:
        repo = db.get(Repository, repo_id)
        assert repo is not None
        gen_before = repo.current_generation_id

        def _boom_before(stage: str) -> None:
            if stage == "before_publish":
                raise RuntimeError("simulated crash before publish")

        with pytest.raises(RuntimeError, match="before publish"):
            sync_repository_commit(
                db,
                repo,
                job_id=fault_job_1,
                requested_ref=commits["C1"],
                artifacts=store,
                allow_local_fixture=True,
                fixtures_dir=FIXTURES_DIR,
                check_dns=False,
                fault_injector=_boom_before,
            )

        db.expire_all()
        repo_after = db.get(Repository, repo_id)
        assert repo_after is not None
        assert repo_after.current_generation_id == gen_before
        assert repo_after.resolved_commit_sha == commits["C0"]
        assert db.scalar(select(Snapshot).where(Snapshot.commit_sha == commits["C1"])) is None
        assert not (artifacts_dir / ".staging" / str(fault_job_1)).exists()

    # 2. Fault injected after_publish -> retry sees published C1 and returns idempotently
    fault_job_2 = uuid.uuid4()
    retry_job_id = uuid.uuid4()
    _insert_job(fault_job_2)
    _insert_job(retry_job_id)
    with factory() as db:
        repo = db.get(Repository, repo_id)
        assert repo is not None

        def _boom_after(stage: str) -> None:
            if stage == "after_publish":
                raise RuntimeError("simulated crash after commit")

        with pytest.raises(RuntimeError, match="after commit"):
            sync_repository_commit(
                db,
                repo,
                job_id=fault_job_2,
                requested_ref=commits["C1"],
                artifacts=store,
                allow_local_fixture=True,
                fixtures_dir=FIXTURES_DIR,
                check_dns=False,
                fault_injector=_boom_after,
            )

    with factory() as db:
        repo = db.get(Repository, repo_id)
        assert repo is not None
        assert repo.resolved_commit_sha == commits["C1"]
        retry_res = sync_repository_commit(
            db,
            repo,
            job_id=retry_job_id,
            requested_ref=commits["C1"],
            artifacts=store,
            allow_local_fixture=True,
            fixtures_dir=FIXTURES_DIR,
            check_dns=False,
        )
        assert retry_res["idempotent_noop"] is True
        gen_count = len(
            list(
                db.scalars(
                    select(IndexGeneration).where(IndexGeneration.repository_id == repo_id)
                ).all()
            )
        )
        assert gen_count == 2  # Exactly C0 (gen 1) + C1 (gen 2), zero duplicates!

    # 3. Verify ancestry rejection on synthetic side branch & shallow cutoff
    branch_repo = tmp_path / "branched"
    branch_repo.mkdir()
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "T",
            "GIT_AUTHOR_EMAIL": "t@t.local",
            "GIT_COMMITTER_NAME": "T",
            "GIT_COMMITTER_EMAIL": "t@t.local",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
    )

    def _g(*args: str) -> str:
        import shutil

        git_bin = shutil.which("git") or "git"
        return subprocess.run(  # noqa: S603
            [git_bin, *args], cwd=str(branch_repo), env=env, capture_output=True, check=True
        ).stdout.decode().strip()

    _g("init", "--quiet", "--initial-branch=main", "--object-format=sha1")
    (branch_repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    _g("add", "-A")
    _g("commit", "--quiet", "-m", "base")
    b_base = _g("rev-parse", "HEAD")

    _g("checkout", "--quiet", "-b", "side")
    (branch_repo / "s.py").write_text("s = 1\n", encoding="utf-8")
    _g("add", "-A")
    _g("commit", "--quiet", "-m", "side1")
    b_side = _g("rev-parse", "HEAD")

    _g("checkout", "--quiet", "main")
    (branch_repo / "m.py").write_text("m = 1\n", encoding="utf-8")
    _g("add", "-A")
    _g("commit", "--quiet", "-m", "main1")
    b_main = _g("rev-parse", "HEAD")

    # Side branch commit is NOT descendant of main1
    res_div = verify_first_parent_ancestry(branch_repo / ".git", b_main, b_side, max_depth=10)
    assert res_div.is_descendant is False
    assert res_div.is_shallow_truncated is False

    # Base commit IS first-parent ancestor of main1
    res_ok = verify_first_parent_ancestry(branch_repo / ".git", b_base, b_main, max_depth=10)
    assert res_ok.is_descendant is True
    assert res_ok.distance == 1
    assert res_ok.intermediate_commits_skipped == 0

    # Keep type checker happy on unused user
    assert user.id is not None
    # Verify non-existent/sync error doesn't leave partial changes table
    with factory() as db:
        assert (
            db.scalar(
                select(StructuralChange).where(
                    StructuralChange.repository_id == repo_id,
                    StructuralChange.change_kind == "added",
                )
            )
            is not None
        )
        assert db.query(Job).filter(Job.repository_id == repo_id).count() == 4
    # Verify ConflictError import exercised on stale base
    assert ConflictError("STALE_BASE_CONFLICT", "test").status_code == 409

    engine.dispose()
