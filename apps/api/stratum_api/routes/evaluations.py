"""Routes for persisted evaluations, durable fixture evaluation jobs, and safe export."""

import csv
import io
import json
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import Response as RawResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stratum_api.dependencies import (
    AuthContext,
    get_app_settings,
    get_auth_context,
    get_db,
    require_csrf_if_cookie,
)
from stratum_api.routes.jobs import _validate_idempotency_key
from stratum_api.routes.repositories import _require_repo_or_404
from stratum_api.schemas.common import PaginatedResponse
from stratum_api.schemas.retrieval import (
    EvaluationCreateRequest,
    EvaluationEnqueueResponse,
    EvaluationMetricItem,
    EvaluationRunDetail,
    EvaluationRunSummary,
)
from stratum_core.authz import get_authorized_repository_ids
from stratum_core.config import Settings
from stratum_core.errors import ConflictError, NotFoundError, StratumError
from stratum_core.evaluation.fixture_protocol import (
    ALLOWED_EVAL_PROTOCOLS,
    sanitize_csv_cell,
)
from stratum_core.ingestion.policy import validate_commit_or_ref
from stratum_core.logging import correlation_id_var
from stratum_core.storage.models import (
    AuditEvent,
    EvaluationMetric,
    EvaluationRun,
    Job,
    ModelCheckpoint,
    Snapshot,
)
from stratum_core.types import AuditOutcome, JobStatus, JobType, RepoRole

router = APIRouter(prefix="/api/v1/evaluations", tags=["evaluations"])


@router.post("", response_model=EvaluationEnqueueResponse, status_code=202)
def enqueue_evaluation(
    payload: EvaluationCreateRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> EvaluationEnqueueResponse:
    """Enqueue an allowlisted durable evaluation job (no arbitrary scripts or paths)."""
    if payload.protocol_id not in ALLOWED_EVAL_PROTOCOLS:
        raise StratumError("UNSUPPORTED_PROTOCOL", "Evaluation protocol not allowlisted.", 400)
    idem = _validate_idempotency_key(idempotency_key)
    repo = _require_repo_or_404(db, ctx, payload.repository_id, min_role=RepoRole.VIEWER)
    validated_sha = validate_commit_or_ref(payload.commit_sha, require_exact_sha=True)

    snap = db.scalar(
        select(Snapshot).where(
            Snapshot.repository_id == repo.id,
            Snapshot.commit_sha == validated_sha.raw,
            Snapshot.state == "ready",
        )
    )
    if snap is None:
        raise NotFoundError("Snapshot not found or not ready.")

    if payload.checkpoint_key is not None:
        ck = db.scalar(
            select(ModelCheckpoint).where(
                ModelCheckpoint.checkpoint_key == payload.checkpoint_key
            )
        )
        if ck is None:
            raise ConflictError("CHECKPOINT_NOT_FOUND", "Requested checkpoint_key not registered.")

    if idem is not None:
        existing = db.scalar(
            select(Job).where(
                Job.owner_id == ctx.user.id,
                Job.job_type == JobType.EVALUATION.value,
                Job.idempotency_key == idem,
            )
        )
        if existing is not None:
            ep = existing.request_payload_json or {}
            mismatch = (
                existing.repository_id != repo.id
                or str(ep.get("protocol_id")) != payload.protocol_id
                or str(ep.get("commit_sha")) != validated_sha.raw
                or str(ep.get("mode")) != payload.mode
                or int(ep.get("seed", -1)) != payload.seed
                or int(ep.get("top_k", -1)) != payload.top_k
                or bool(ep.get("allow_degraded", False)) != payload.allow_degraded
                or ep.get("checkpoint_key") != payload.checkpoint_key
            )
            if mismatch:
                raise ConflictError(
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency-Key already used with a different evaluation payload.",
                )
            response.status_code = 200
            return EvaluationEnqueueResponse(
                job_id=existing.id,
                status=existing.status,
                protocol_id=str(ep.get("protocol_id", payload.protocol_id)),
                repository_id=repo.id,
                commit_sha=str(ep.get("commit_sha", validated_sha.raw)),
                mode=str(ep.get("mode", payload.mode)),
                seed=int(ep.get("seed", payload.seed)),
                checkpoint_key=ep.get("checkpoint_key"),
            )

    raw_cid = correlation_id_var.get()
    try:
        cid = uuid.UUID(raw_cid)
    except ValueError:
        cid = uuid.uuid4()

    job = Job(
        owner_id=ctx.user.id,
        repository_id=repo.id,
        job_type=JobType.EVALUATION.value,
        status=JobStatus.QUEUED.value,
        idempotency_key=idem,
        request_payload_json={
            "protocol_id": payload.protocol_id,
            "commit_sha": validated_sha.raw,
            "mode": payload.mode,
            "checkpoint_key": payload.checkpoint_key,
            "seed": payload.seed,
            "top_k": payload.top_k,
            "allow_degraded": payload.allow_degraded,
        },
        progress_pct=0,
        progress_message=f"Queued {payload.protocol_id} ({payload.mode})",
        attempt=0,
        max_attempts=settings.job_max_attempts,
        cancel_requested=False,
        correlation_id=cid,
    )
    db.add(job)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=ctx.user.id,
            action="evaluation.enqueued",
            resource_type="job",
            resource_id=str(job.id),
            repository_id=repo.id,
            outcome=AuditOutcome.ALLOW.value,
            correlation_id=cid,
            metadata_json={
                "protocol_id": payload.protocol_id,
                "mode": payload.mode,
                "seed": payload.seed,
            },
        )
    )
    db.commit()
    db.refresh(job)
    return EvaluationEnqueueResponse(
        job_id=job.id,
        status=job.status,
        protocol_id=payload.protocol_id,
        repository_id=repo.id,
        commit_sha=validated_sha.raw,
        mode=payload.mode,
        seed=payload.seed,
        checkpoint_key=payload.checkpoint_key,
    )


@router.get("", response_model=PaginatedResponse[EvaluationRunSummary])
def list_evaluations(
    repository_id: uuid.UUID | None = None,
    protocol_id: str | None = None,
    split: str | None = None,
    mode: str | None = None,
    status: str | None = None,
    seed: int | None = None,
    limit: int = Query(default=50, ge=1, le=100),  # noqa: B008
    offset: int = Query(default=0, ge=0),  # noqa: B008
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PaginatedResponse[EvaluationRunSummary]:
    """List persisted evaluation runs scoped to caller's authorized repositories (or public)."""
    repo_ids = get_authorized_repository_ids(db, ctx.user)
    base = select(EvaluationRun)
    count_stmt = select(func.count(EvaluationRun.id))
    if repo_ids is not None:
        if repo_ids:
            cond = (EvaluationRun.repository_id.is_(None)) | (
                EvaluationRun.repository_id.in_(repo_ids)
            )
            base = base.where(cond)
            count_stmt = count_stmt.where(cond)
        else:
            null_cond = EvaluationRun.repository_id.is_(None)
            base = base.where(null_cond)
            count_stmt = count_stmt.where(null_cond)
    if repository_id is not None:
        _require_repo_or_404(db, ctx, repository_id, min_role=RepoRole.VIEWER)
        base = base.where(EvaluationRun.repository_id == repository_id)
        count_stmt = count_stmt.where(EvaluationRun.repository_id == repository_id)
    if protocol_id:
        base = base.where(EvaluationRun.protocol_id == protocol_id)
        count_stmt = count_stmt.where(EvaluationRun.protocol_id == protocol_id)
    if split:
        base = base.where(EvaluationRun.split == split)
        count_stmt = count_stmt.where(EvaluationRun.split == split)
    if mode:
        base = base.where(EvaluationRun.mode == mode)
        count_stmt = count_stmt.where(EvaluationRun.mode == mode)
    if status:
        base = base.where(EvaluationRun.status == status)
        count_stmt = count_stmt.where(EvaluationRun.status == status)
    if seed is not None:
        base = base.where(EvaluationRun.seed == seed)
        count_stmt = count_stmt.where(EvaluationRun.seed == seed)

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            base.order_by(EvaluationRun.created_at.desc()).offset(offset).limit(limit)
        ).all()
    )
    items = [
        EvaluationRunSummary(
            id=r.id,
            repository_id=r.repository_id,
            job_id=r.job_id,
            protocol_id=r.protocol_id,
            protocol_sha256=r.protocol_sha256,
            dataset_manifest_sha256=r.dataset_manifest_sha256,
            mode=r.mode,
            model_id=r.model_id,
            model_revision=r.model_revision,
            split=r.split,
            seed=r.seed,
            status=r.status,
            raw_artifact_sha256=r.raw_artifact_sha256,
            limitations_note=r.limitations_note,
            created_at=r.created_at,
            finished_at=r.finished_at,
        )
        for r in rows
    ]
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


def _load_authorized_run(db: Session, ctx: AuthContext, run_id: uuid.UUID) -> EvaluationRun:
    run = db.get(EvaluationRun, run_id)
    if run is None:
        raise NotFoundError("Evaluation run not found.")
    if run.repository_id is not None:
        repo_ids = get_authorized_repository_ids(db, ctx.user)
        if repo_ids is not None and run.repository_id not in repo_ids:
            raise NotFoundError("Evaluation run not found.")
    return run


@router.get("/{run_id}", response_model=EvaluationRunDetail)
def get_evaluation(
    run_id: uuid.UUID,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EvaluationRunDetail:
    """Return full persisted evaluation run manifest and per-slice measured metrics."""
    run = _load_authorized_run(db, ctx, run_id)
    metrics = list(
        db.scalars(
            select(EvaluationMetric)
            .where(EvaluationMetric.evaluation_run_id == run.id)
            .order_by(EvaluationMetric.slice_key.asc(), EvaluationMetric.metric_name.asc())
        ).all()
    )
    return EvaluationRunDetail(
        id=run.id,
        repository_id=run.repository_id,
        job_id=run.job_id,
        protocol_id=run.protocol_id,
        protocol_sha256=run.protocol_sha256,
        dataset_manifest_sha256=run.dataset_manifest_sha256,
        mode=run.mode,
        model_id=run.model_id,
        model_revision=run.model_revision,
        split=run.split,
        seed=run.seed,
        status=run.status,
        raw_artifact_sha256=run.raw_artifact_sha256,
        limitations_note=run.limitations_note,
        created_at=run.created_at,
        finished_at=run.finished_at,
        hardware_json=run.hardware_json,
        config_json=run.config_json,
        metrics=[
            EvaluationMetricItem(
                metric_name=m.metric_name,
                slice_key=m.slice_key,
                metric_value=m.metric_value,
                ci_low=m.ci_low,
                ci_high=m.ci_high,
                sample_count=m.sample_count,
            )
            for m in metrics
        ],
    )


@router.get("/{run_id}/export")
def export_evaluation(
    run_id: uuid.UUID,
    format: Literal["json", "csv"] = Query(default="json"),  # noqa: B008
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> RawResponse:
    """Export safe authorized metrics/provenance (CSV neutralizes formula injection)."""
    run = _load_authorized_run(db, ctx, run_id)
    metrics = list(
        db.scalars(
            select(EvaluationMetric)
            .where(EvaluationMetric.evaluation_run_id == run.id)
            .order_by(EvaluationMetric.slice_key.asc(), EvaluationMetric.metric_name.asc())
        ).all()
    )
    safe_name = f"stratum_eval_{run.id.hex[:12]}.{format}"
    headers = {
        "Content-Disposition": f'attachment; filename="{safe_name}"',
        "X-Content-Type-Options": "nosniff",
    }
    if format == "json":
        payload = {
            "id": str(run.id),
            "job_id": str(run.job_id) if run.job_id else None,
            "repository_id": str(run.repository_id) if run.repository_id else None,
            "protocol_id": run.protocol_id,
            "protocol_sha256": run.protocol_sha256,
            "dataset_manifest_sha256": run.dataset_manifest_sha256,
            "mode": run.mode,
            "model_id": run.model_id,
            "model_revision": run.model_revision,
            "split": run.split,
            "seed": run.seed,
            "status": run.status,
            "raw_artifact_sha256": run.raw_artifact_sha256,
            "limitations_note": run.limitations_note,
            "config_json": run.config_json,
            "metrics": [
                {
                    "slice_key": m.slice_key,
                    "metric_name": m.metric_name,
                    "metric_value": m.metric_value,
                    "ci_low": m.ci_low,
                    "ci_high": m.ci_high,
                    "sample_count": m.sample_count,
                }
                for m in metrics
            ],
        }
        return RawResponse(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers=headers,
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "run_id",
            "protocol_id",
            "mode",
            "split",
            "seed",
            "status",
            "slice_key",
            "metric_name",
            "metric_value",
            "sample_count",
            "raw_artifact_sha256",
        ]
    )
    for m in metrics:
        writer.writerow(
            [
                sanitize_csv_cell(str(run.id)),
                sanitize_csv_cell(run.protocol_id),
                sanitize_csv_cell(run.mode),
                sanitize_csv_cell(run.split),
                sanitize_csv_cell(run.seed),
                sanitize_csv_cell(run.status),
                sanitize_csv_cell(m.slice_key),
                sanitize_csv_cell(m.metric_name),
                "" if m.metric_value is None else sanitize_csv_cell(m.metric_value),
                sanitize_csv_cell(m.sample_count),
                sanitize_csv_cell(run.raw_artifact_sha256 or ""),
            ]
        )
    return RawResponse(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )
