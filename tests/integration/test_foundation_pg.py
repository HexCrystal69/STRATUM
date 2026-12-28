"""Real PostgreSQL integration tests for migrations, auth, RBAC, and durable job queue.

Requires STRATUM_TEST_DATABASE_URL pointing at an isolated PostgreSQL 16 test database.
"""

import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from stratum_api.auth.passwords import hash_password
from stratum_api.main import create_app
from stratum_core.config import Settings
from stratum_core.storage.models import (
    Job,
    Repository,
    RepositoryMembership,
    User,
    UserSession,
    WorkerHeartbeat,
)
from stratum_core.types import GlobalRole, JobStatus, JobType, RepoRole
from stratum_worker.handlers.diagnostic import JobCancelledError, run_platform_diagnostic
from stratum_worker.lifecycle import record_heartbeat
from stratum_worker.main import process_one_job
from stratum_worker.queue import claim_next_job, mark_cancelled, mark_failed

TEST_DB_URL = os.environ.get("STRATUM_TEST_DATABASE_URL", "").strip()

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not TEST_DB_URL,
        reason="STRATUM_TEST_DATABASE_URL not configured (requires isolated PostgreSQL DB).",
    ),
]


@pytest.fixture(scope="module")
def pg_engine():
    env = os.environ.copy()
    env["STRATUM_DATABASE_URL"] = TEST_DB_URL
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "db/alembic.ini", "upgrade", "head"],
        env=env,
        check=True,
    )
    engine = create_engine(TEST_DB_URL, future=True)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_factory(pg_engine):
    factory = sessionmaker(
        bind=pg_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    with pg_engine.begin() as conn:
        for tbl in (
            "audit_events",
            "worker_heartbeats",
            "jobs",
            "repository_memberships",
            "repositories",
            "sessions",
            "users",
        ):
            conn.execute(text(f"TRUNCATE TABLE {tbl} CASCADE"))
    return factory


@pytest.fixture()
def test_settings() -> Settings:
    return Settings(
        env="test",
        database_url=TEST_DB_URL,
        cookie_secure=False,
        login_max_attempts=3,
        login_window_seconds=60,
        worker_ready_max_age_seconds=30,
        worker_lease_seconds=20,
    )


def _create_user(factory, username: str, password: str, role: GlobalRole = GlobalRole.USER) -> User:
    with factory() as db:
        u = User(
            username=username,
            password_hash=hash_password(password),
            global_role=role.value,
            is_active=True,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        return u


def test_alembic_head_and_ready_transitions(db_factory, test_settings: Settings) -> None:
    app = create_app(settings=test_settings, session_factory=db_factory)
    with TestClient(app) as client:
        # No worker heartbeat yet -> 503 not_ready (DB & migrations OK, worker down)
        r1 = client.get("/health/ready")
        assert r1.status_code == 503
        b1 = r1.json()
        assert b1["database"]["ready"] is True
        assert b1["migrations"]["ready"] is True
        assert b1["worker"]["ready"] is False
        assert b1["model_availability"]["available"] is False

        # Record fresh heartbeat -> 200 ready (model still false)
        with db_factory() as db:
            record_heartbeat(db, "worker-test-1", status="alive")
        r2 = client.get("/health/ready")
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["status"] == "ready"
        assert b2["worker"]["ready"] is True
        assert b2["model_availability"]["available"] is False

        # Stale worker heartbeat -> 503 not_ready again
        with db_factory() as db:
            hb = db.get(WorkerHeartbeat, "worker-test-1")
            assert hb is not None
            hb.last_heartbeat_at = datetime.now(UTC) - timedelta(seconds=120)
            db.commit()
        r3 = client.get("/health/ready")
        assert r3.status_code == 503
        assert r3.json()["worker"]["ready"] is False


def test_auth_csrf_revocation_and_cross_user_isolation(db_factory, test_settings: Settings) -> None:
    alice = _create_user(db_factory, "alice", "AliceSecurePass123!")
    _create_user(db_factory, "bob", "BobSecurePass456!")

    with db_factory() as db:
        repo = Repository(
            owner_id=alice.id,
            name="alice-private",
            normalized_origin_url="https://example.com/alice/repo.git",
            origin_kind="local_fixture",
        )
        db.add(repo)
        db.flush()
        db.add(
            RepositoryMembership(
                repository_id=repo.id,
                user_id=alice.id,
                role=RepoRole.OWNER.value,
                granted_by=alice.id,
            )
        )
        db.commit()

    app = create_app(settings=test_settings, session_factory=db_factory)
    with TestClient(app) as client:
        assert client.get("/api/v1/auth/me").status_code == 401
        assert client.get("/api/v1/repositories").status_code == 401
        assert client.get("/api/v1/jobs").status_code == 401

        # Invalid login
        bad = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "wrong"}
        )
        assert bad.status_code == 401

        # Trigger rate limit (max_attempts=3) then reset via separate username
        client.post("/api/v1/auth/login", json={"username": "rl_user", "password": "wrong"})
        client.post("/api/v1/auth/login", json={"username": "rl_user", "password": "wrong"})
        client.post("/api/v1/auth/login", json={"username": "rl_user", "password": "wrong"})
        limited = client.post(
            "/api/v1/auth/login", json={"username": "rl_user", "password": "wrong"}
        )
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "RATE_LIMITED"

        # Alice login
        res = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "AliceSecurePass123!"}
        )
        assert res.status_code == 200
        csrf_alice = res.json()["csrf_token"]

        # Mutating cookie request without CSRF fails 403
        no_csrf = client.post("/api/v1/jobs/diagnostics", json={"simulated_steps": 1})
        assert no_csrf.status_code == 403

        # With CSRF + Idempotency-Key succeeds and deduplicates
        hdrs = {"X-STRATUM-CSRF": csrf_alice, "Idempotency-Key": "idem-001"}
        j1 = client.post(
            "/api/v1/jobs/diagnostics",
            json={"note": "a", "simulated_steps": 1},
            headers=hdrs,
        )
        assert j1.status_code == 202
        j2 = client.post(
            "/api/v1/jobs/diagnostics",
            json={"note": "a", "simulated_steps": 1},
            headers=hdrs,
        )
        assert j2.status_code == 200
        assert j1.json()["id"] == j2.json()["id"]
        alice_job_id = j1.json()["id"]

        # Alice sees her repo
        assert client.get("/api/v1/repositories").json()["total"] == 1

        # Bob logs in using separate client -> cannot see Alice's repo or job
        with TestClient(app) as bob_client:
            rb = bob_client.post(
                "/api/v1/auth/login", json={"username": "bob", "password": "BobSecurePass456!"}
            )
            assert rb.status_code == 200
            csrf_bob = rb.json()["csrf_token"]
            assert bob_client.get("/api/v1/repositories").json()["total"] == 0
            assert bob_client.get("/api/v1/jobs").json()["total"] == 0
            assert bob_client.get(f"/api/v1/jobs/{alice_job_id}").status_code == 404
            assert (
                bob_client.post(
                    f"/api/v1/jobs/{alice_job_id}/cancel",
                    headers={"X-STRATUM-CSRF": csrf_bob},
                ).status_code
                == 404
            )
            assert (
                bob_client.post(
                    "/api/v1/auth/logout", headers={"X-STRATUM-CSRF": csrf_bob}
                ).status_code
                == 204
            )
            assert bob_client.get("/api/v1/auth/me").status_code == 401

        # Expired session is rejected with 401
        with db_factory() as db:
            sess = db.query(UserSession).filter(UserSession.user_id == alice.id).first()
            assert sess is not None
            sess.expires_at = datetime.now(UTC) - timedelta(seconds=10)
            db.commit()
        assert client.get("/api/v1/auth/me").status_code == 401


def test_worker_competing_claims_retry_cancel_and_lease_recovery(
    db_factory, test_settings: Settings
) -> None:
    user = _create_user(db_factory, "worker_user", "WorkerTestPass123!")

    with db_factory() as db:
        j = Job(
            owner_id=user.id,
            job_type=JobType.PLATFORM_DIAGNOSTIC.value,
            status=JobStatus.QUEUED.value,
            request_payload_json={"note": "exec", "simulated_steps": 1},
            max_attempts=2,
            correlation_id=uuid.uuid4(),
        )
        db.add(j)
        db.commit()
        jid = j.id

    # Claim once, second competing claim returns None
    with db_factory() as d1, db_factory() as d2:
        c1 = claim_next_job(d1, "w1", lease_seconds=20)
        c2 = claim_next_job(d2, "w2", lease_seconds=20)
        assert c1 is not None and c1.id == jid
        assert c2 is None

    # Simulate retryable failure -> re-queued (attempt 1/2)
    with db_factory() as db:
        mark_failed(db, jid, "w1", "TEMP_ERR", "Transient failure", retryable=True)
        row = db.get(Job, jid)
        assert row is not None and row.status == JobStatus.QUEUED.value

    # Simulate stale lease expiry on attempt 2 -> re-claimed then retry exhausted
    with db_factory() as db:
        c = claim_next_job(db, "w2", lease_seconds=1)
        assert c is not None and c.attempt == 2
        row = db.get(Job, jid)
        assert row is not None
        row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()
    with db_factory() as db:
        assert claim_next_job(db, "w3", lease_seconds=20) is None
        row = db.get(Job, jid)
        assert row is not None and row.status == JobStatus.FAILED.value
        assert row.error_code == "RETRY_EXHAUSTED"

    # End-to-end diagnostic execution persists succeeded result
    with db_factory() as db:
        j_ok = Job(
            owner_id=user.id,
            job_type=JobType.PLATFORM_DIAGNOSTIC.value,
            status=JobStatus.QUEUED.value,
            request_payload_json={"note": "happy", "simulated_steps": 1},
            max_attempts=3,
            correlation_id=uuid.uuid4(),
        )
        db.add(j_ok)
        db.commit()
        j_ok_id = j_ok.id

    handled = process_one_job(db_factory, "w-happy", test_settings, step_delay_seconds=0.0)
    assert handled is True
    with db_factory() as db:
        done = db.get(Job, j_ok_id)
        assert done is not None and done.status == JobStatus.SUCCEEDED.value
        assert done.result_json is not None
        assert done.result_json["db_ping_ok"] is True
        assert done.result_json["alembic_revision"] == test_settings.expected_alembic_head

    # Cooperative cancellation of a running diagnostic job
    with db_factory() as db:
        j_cancel = Job(
            owner_id=user.id,
            job_type=JobType.PLATFORM_DIAGNOSTIC.value,
            status=JobStatus.QUEUED.value,
            request_payload_json={"note": "cancel-me", "simulated_steps": 2},
            max_attempts=3,
            correlation_id=uuid.uuid4(),
        )
        db.add(j_cancel)
        db.commit()
        jc_id = j_cancel.id

    with db_factory() as db:
        claimed = claim_next_job(db, "w-cancel", lease_seconds=20)
        assert claimed is not None and claimed.id == jc_id
        claimed.cancel_requested = True
        db.commit()
        with pytest.raises(JobCancelledError):
            run_platform_diagnostic(
                db, claimed, "w-cancel", lease_seconds=20, step_delay_seconds=0.0
            )
        mark_cancelled(db, jc_id, "w-cancel")
        row = db.get(Job, jc_id)
        assert row is not None and row.status == JobStatus.CANCELLED.value

    # API queued-job cancel + terminal 409 conflict
    app = create_app(settings=test_settings, session_factory=db_factory)
    with TestClient(app) as client:
        login_r = client.post(
            "/api/v1/auth/login", json={"username": "worker_user", "password": "WorkerTestPass123!"}
        )
        csrf = login_r.json()["csrf_token"]
        enq = client.post(
            "/api/v1/jobs/diagnostics",
            json={"note": "api-cancel", "simulated_steps": 1},
            headers={"X-STRATUM-CSRF": csrf},
        )
        assert enq.status_code == 202
        api_jid = enq.json()["id"]
        c_ok = client.post(
            f"/api/v1/jobs/{api_jid}/cancel", headers={"X-STRATUM-CSRF": csrf}
        )
        assert c_ok.status_code == 202
        assert c_ok.json()["status"] == JobStatus.CANCELLED.value
        c_dup = client.post(
            f"/api/v1/jobs/{api_jid}/cancel", headers={"X-STRATUM-CSRF": csrf}
        )
        assert c_dup.status_code == 409
        assert c_dup.json()["error"]["code"] == "JOB_ALREADY_TERMINAL"
