"""Authorized durable job queue endpoints including Phase 01 platform diagnostic job."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from stratum_api.dependencies import (
    AuthContext,
    get_app_settings,
    get_auth_context,
    get_db,
    require_csrf_if_cookie,
)
from stratum_api.schemas.common import PaginatedResponse
from stratum_api.schemas.jobs import DiagnosticJobRequest, JobResponse
from stratum_core.authz import can_access_job, is_admin
from stratum_core.config import Settings
from stratum_core.errors import ConflictError, NotFoundError, ValidationError
from stratum_core.logging import correlation_id_var
from stratum_core.storage.models import AuditEvent, Job
from stratum_core.types import TERMINAL_JOB_STATUSES, AuditOutcome, JobStatus, JobType

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


def _to_job_response(job: Job) -> JobResponse:
    return JobResponse(
        id=job.id,
        owner_id=job.owner_id,
        repository_id=job.repository_id,
        job_type=job.job_type,
        status=job.status,
        idempotency_key=job.idempotency_key,
        progress_pct=job.progress_pct,
        progress_message=job.progress_message,
        attempt=job.attempt,
        max_attempts=job.max_attempts,
        cancel_requested=job.cancel_requested,
        result=job.result_json,
        error_code=job.error_code,
        error_message_sanitized=job.error_message_sanitized,
        correlation_id=job.correlation_id,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _validate_idempotency_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) > 128 or not all(32 < ord(ch) < 127 for ch in cleaned):
        raise ValidationError("Idempotency-Key must be 1-128 printable ASCII characters.")
    return cleaned


@router.get("", response_model=PaginatedResponse[JobResponse])
def list_jobs(
    status: JobStatus | None = None,
    limit: int = Query(default=25, ge=1, le=100),  # noqa: B008
    offset: int = Query(default=0, ge=0),  # noqa: B008
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PaginatedResponse[JobResponse]:
    """List durable jobs authorized for the caller."""
    base = select(Job)
    count_stmt = select(func.count(Job.id))
    if not is_admin(ctx.user):
        base = base.where(Job.owner_id == ctx.user.id)
        count_stmt = count_stmt.where(Job.owner_id == ctx.user.id)
    if status is not None:
        base = base.where(Job.status == status.value)
        count_stmt = count_stmt.where(Job.status == status.value)

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(base.order_by(Job.created_at.desc()).offset(offset).limit(limit)).all()
    )
    return PaginatedResponse(
        items=[_to_job_response(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/diagnostics", response_model=JobResponse, status_code=202)
def enqueue_diagnostic_job(
    payload: DiagnosticJobRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> JobResponse:
    """Enqueue a bounded safe platform diagnostic job (Phase 01 ADR-0006)."""
    idem = _validate_idempotency_key(idempotency_key)
    if idem is not None:
        existing = db.scalar(
            select(Job).where(
                Job.owner_id == ctx.user.id,
                Job.job_type == JobType.PLATFORM_DIAGNOSTIC.value,
                Job.idempotency_key == idem,
            )
        )
        if existing is not None:
            ep = existing.request_payload_json or {}
            if (
                str(ep.get("note", "")) != payload.note
                or int(ep.get("simulated_steps", -1)) != payload.simulated_steps
            ):
                raise ConflictError(
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency-Key already used with a different diagnostic payload.",
                )
            response.status_code = 200
            return _to_job_response(existing)

    raw_cid = correlation_id_var.get()
    try:
        cid = uuid.UUID(raw_cid)
    except ValueError:
        cid = uuid.uuid4()

    job = Job(
        owner_id=ctx.user.id,
        repository_id=None,
        job_type=JobType.PLATFORM_DIAGNOSTIC.value,
        status=JobStatus.QUEUED.value,
        idempotency_key=idem,
        request_payload_json={
            "note": payload.note,
            "simulated_steps": payload.simulated_steps,
        },
        progress_pct=0,
        progress_message="Queued.",
        attempt=0,
        max_attempts=settings.job_max_attempts,
        cancel_requested=False,
        correlation_id=cid,
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if idem is not None:
            existing = db.scalar(
                select(Job).where(
                    Job.owner_id == ctx.user.id,
                    Job.job_type == JobType.PLATFORM_DIAGNOSTIC.value,
                    Job.idempotency_key == idem,
                )
            )
            if existing is not None:
                response.status_code = 200
                return _to_job_response(existing)
        raise

    db.refresh(job)
    db.add(
        AuditEvent(
            actor_user_id=ctx.user.id,
            action="job.diagnostic_enqueued",
            resource_type="job",
            resource_id=str(job.id),
            outcome=AuditOutcome.ALLOW.value,
            correlation_id=cid,
            metadata_json={"job_type": job.job_type},
        )
    )
    db.commit()
    return _to_job_response(job)


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: uuid.UUID,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> JobResponse:
    """Return durable state for one authorized job (404 when absent or unauthorized)."""
    job = db.get(Job, job_id)
    if job is None or not can_access_job(db, ctx.user, job):
        raise NotFoundError("Job not found.")
    return _to_job_response(job)


@router.post("/{job_id}/cancel", response_model=JobResponse, status_code=202)
def cancel_job(
    job_id: uuid.UUID,
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> JobResponse:
    """Cancel a queued job immediately or request cooperative cancellation if running."""
    job = db.get(Job, job_id)
    if job is None or not can_access_job(db, ctx.user, job):
        raise NotFoundError("Job not found.")
    current_status = JobStatus(job.status)
    if current_status in TERMINAL_JOB_STATUSES:
        raise ConflictError(
            code="JOB_ALREADY_TERMINAL",
            message=f"Job is already in terminal state '{current_status.value}'.",
        )
    job.cancel_requested = True
    if current_status == JobStatus.QUEUED:
        job.status = JobStatus.CANCELLED.value
        job.progress_message = "Cancelled before execution."
        job.finished_at = datetime.now(UTC)
    else:
        job.progress_message = "Cancellation requested."
    db.commit()
    db.refresh(job)
    return _to_job_response(job)


_RETRYABLE_JOB_TYPES: frozenset[str] = frozenset(
    {
        JobType.PLATFORM_DIAGNOSTIC.value,
        JobType.INGEST.value,
        JobType.SYNC.value,
        JobType.EVALUATION.value,
    }
)


@router.post("/{job_id}/retry", response_model=JobResponse, status_code=202)
def retry_job(
    job_id: uuid.UUID,
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> JobResponse:
    """Safely re-enqueue a new job from a terminal failed/cancelled retryable job."""
    orig = db.get(Job, job_id)
    if orig is None or not can_access_job(db, ctx.user, orig):
        raise NotFoundError("Job not found.")
    current_status = JobStatus(orig.status)
    if current_status not in (JobStatus.FAILED, JobStatus.CANCELLED):
        raise ConflictError(
            code="JOB_NOT_RETRYABLE_STATUS",
            message=f"Only failed or cancelled jobs may be retried (got '{current_status.value}').",
        )
    if orig.job_type not in _RETRYABLE_JOB_TYPES:
        raise ConflictError(
            code="JOB_TYPE_NOT_RETRYABLE",
            message=f"Job type '{orig.job_type}' requires explicit re-submission.",
        )

    raw_cid = correlation_id_var.get()
    try:
        cid = uuid.UUID(raw_cid)
    except ValueError:
        cid = uuid.uuid4()

    new_payload = dict(orig.request_payload_json or {})
    new_payload["retried_from_job_id"] = str(orig.id)
    new_job = Job(
        owner_id=ctx.user.id,
        repository_id=orig.repository_id,
        job_type=orig.job_type,
        status=JobStatus.QUEUED.value,
        idempotency_key=None,
        request_payload_json=new_payload,
        progress_pct=0,
        progress_message=f"Retry queued from job {str(orig.id)[:8]}.",
        attempt=0,
        max_attempts=settings.job_max_attempts,
        cancel_requested=False,
        correlation_id=cid,
    )
    db.add(new_job)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=ctx.user.id,
            action="job.retried",
            resource_type="job",
            resource_id=str(new_job.id),
            repository_id=orig.repository_id,
            outcome=AuditOutcome.ALLOW.value,
            correlation_id=cid,
            metadata_json={"retried_from_job_id": str(orig.id), "job_type": orig.job_type},
        )
    )
    db.commit()
    db.refresh(new_job)
    return _to_job_response(new_job)
