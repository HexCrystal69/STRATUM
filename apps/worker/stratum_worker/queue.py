"""Atomic PostgreSQL-backed job queue primitives (at-least-once delivery).

Uses SELECT ... FOR UPDATE SKIP LOCKED on PostgreSQL for safe competing claims.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from stratum_core.storage.models import Job
from stratum_core.types import JobStatus, JobType


def claim_next_job(
    db: Session,
    worker_id: str,
    lease_seconds: int,
    allowed_types: tuple[str, ...] = (
        JobType.PLATFORM_DIAGNOSTIC.value,
        JobType.INGEST.value,
        JobType.SYNC.value,
        JobType.TRAINING_RUN.value,
        JobType.CONSOLIDATION.value,
        JobType.EVALUATION.value,
    ),
) -> Job | None:
    """Atomically claim one eligible queued job or expired-lease running job."""
    now = datetime.now(UTC)
    stmt = (
        select(Job)
        .where(
            Job.job_type.in_(allowed_types),
            or_(
                Job.status == JobStatus.QUEUED.value,
                (
                    (Job.status == JobStatus.RUNNING.value)
                    & (Job.lease_expires_at.is_not(None))
                    & (Job.lease_expires_at < now)
                ),
            ),
        )
        .order_by(Job.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = db.scalar(stmt)
    if job is None:
        db.rollback()
        return None

    if job.attempt >= job.max_attempts:
        job.status = JobStatus.FAILED.value
        job.error_code = "RETRY_EXHAUSTED"
        job.error_message_sanitized = "Job exceeded maximum retry attempts after lease expiry."
        job.lease_owner = None
        job.lease_expires_at = None
        job.finished_at = now
        db.commit()
        return None

    job.status = JobStatus.RUNNING.value
    job.attempt += 1
    job.lease_owner = worker_id
    job.lease_expires_at = now + timedelta(seconds=lease_seconds)
    job.heartbeat_at = now
    if job.started_at is None:
        job.started_at = now
    db.commit()
    return job


def renew_lease(
    db: Session,
    job_id: uuid.UUID,
    worker_id: str,
    lease_seconds: int,
    progress_pct: int | None = None,
    progress_message: str | None = None,
) -> bool:
    """Renew job lease if still owned by worker; returns False if cancel requested or lost."""
    now = datetime.now(UTC)
    job = db.get(Job, job_id)
    if job is None or job.lease_owner != worker_id or job.status != JobStatus.RUNNING.value:
        return False
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=lease_seconds)
    if progress_pct is not None:
        job.progress_pct = max(0, min(100, progress_pct))
    if progress_message is not None:
        job.progress_message = progress_message[:255]
    db.commit()
    return not job.cancel_requested


def mark_cancelled(db: Session, job_id: uuid.UUID, worker_id: str) -> None:
    now = datetime.now(UTC)
    job = db.get(Job, job_id)
    if job is None or job.lease_owner != worker_id:
        return
    job.status = JobStatus.CANCELLED.value
    job.progress_message = "Cancelled by request."
    job.lease_owner = None
    job.lease_expires_at = None
    job.finished_at = now
    db.commit()


def mark_succeeded(
    db: Session, job_id: uuid.UUID, worker_id: str, result: dict[str, Any]
) -> None:
    now = datetime.now(UTC)
    job = db.get(Job, job_id)
    if job is None or job.lease_owner != worker_id:
        return
    job.status = JobStatus.SUCCEEDED.value
    job.progress_pct = 100
    job.progress_message = "Completed."
    job.result_json = result
    job.error_code = None
    job.error_message_sanitized = None
    job.lease_owner = None
    job.lease_expires_at = None
    job.finished_at = now
    db.commit()


def mark_failed(
    db: Session,
    job_id: uuid.UUID,
    worker_id: str,
    error_code: str,
    error_message_sanitized: str,
    retryable: bool = True,
) -> None:
    now = datetime.now(UTC)
    job = db.get(Job, job_id)
    if job is None or job.lease_owner != worker_id:
        return
    job.error_code = error_code[:64]
    job.error_message_sanitized = error_message_sanitized[:500]
    job.lease_owner = None
    job.lease_expires_at = None
    if retryable and job.attempt < job.max_attempts:
        job.status = JobStatus.QUEUED.value
        job.progress_message = f"Scheduled retry ({job.attempt}/{job.max_attempts})."
    else:
        job.status = JobStatus.FAILED.value
        job.progress_message = "Failed."
        job.finished_at = now
    db.commit()
