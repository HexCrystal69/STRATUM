"""Scoped Phase 07 training & selective consolidation job endpoints (202 durable jobs)."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from stratum_api.dependencies import AuthContext, get_db, require_csrf_if_cookie
from stratum_api.routes.jobs import _to_job_response, _validate_idempotency_key
from stratum_api.routes.repositories import _require_repo_or_404
from stratum_api.schemas.jobs import JobResponse
from stratum_core.errors import ConflictError, ForbiddenError
from stratum_core.memory.consolidation import (
    CONSOLIDATION_POLICY_VERSION,
    ConsolidationObservedState,
    ConsolidationPolicy,
    evaluate_consolidation_trigger,
)
from stratum_core.storage.models import (
    DynamicMemoryRevision,
    Job,
    ModelCheckpoint,
    ModelLifecycleAudit,
)
from stratum_core.types import JobStatus, JobType, RepoRole

router = APIRouter(prefix="/api/v1/training", tags=["training"])


class TrainingRunRequest(BaseModel):
    repository_id: uuid.UUID
    parent_checkpoint_key: str = Field(default="b6_stair_v3_seed42", min_length=1, max_length=128)
    protocol_addendum_id: Literal["stratum_eval_v1_addendum_p07"] = "stratum_eval_v1_addendum_p07"
    seed: int = Field(default=42, ge=0, le=100000)
    max_steps: int = Field(default=200, ge=1, le=2000)
    max_examples: int = Field(default=500, ge=1, le=5000)


class ConsolidationRunRequest(BaseModel):
    repository_id: uuid.UUID
    parent_checkpoint_key: str = Field(default="b6_stair_v3_seed42", min_length=1, max_length=128)
    replay_max_examples: int = Field(default=120, ge=0, le=1000)
    replay_max_tokens: int = Field(default=16384, ge=0, le=131072)
    seed: int = Field(default=42, ge=0, le=100000)


@router.post("/runs", response_model=JobResponse, status_code=202)
def enqueue_training_run(
    payload: TrainingRunRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> JobResponse:
    """Enqueue an allowlisted bounded training job (admin/maintainer + repo consent required)."""
    idem = _validate_idempotency_key(idempotency_key)
    repo = _require_repo_or_404(db, ctx, payload.repository_id, min_role=RepoRole.MAINTAINER)
    if not repo.allow_parametric_training:
        raise ForbiddenError("Repository does not permit parametric training.")

    parent = db.scalar(
        select(ModelCheckpoint).where(
            ModelCheckpoint.checkpoint_key == payload.parent_checkpoint_key
        )
    )
    if parent is None:
        raise ConflictError("PARENT_CHECKPOINT_NOT_FOUND", "Referenced parent checkpoint missing.")

    if idem is not None:
        existing = db.scalar(
            select(Job).where(
                Job.owner_id == ctx.user.id,
                Job.job_type == JobType.TRAINING_RUN.value,
                Job.idempotency_key == idem,
            )
        )
        if existing is not None:
            ep = existing.request_payload_json or {}
            mismatch = (
                existing.repository_id != repo.id
                or str(ep.get("parent_checkpoint_key")) != payload.parent_checkpoint_key
                or str(ep.get("protocol_addendum_id")) != payload.protocol_addendum_id
                or int(ep.get("seed", -1)) != payload.seed
                or int(ep.get("max_steps", -1)) != payload.max_steps
                or int(ep.get("max_examples", -1)) != payload.max_examples
            )
            if mismatch:
                raise ConflictError(
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency-Key already used with a different training payload.",
                )
            response.status_code = 200
            return _to_job_response(existing)

    job = Job(
        owner_id=ctx.user.id,
        repository_id=repo.id,
        job_type=JobType.TRAINING_RUN.value,
        status=JobStatus.QUEUED.value,
        idempotency_key=idem,
        request_payload_json={
            "parent_checkpoint_key": payload.parent_checkpoint_key,
            "protocol_addendum_id": payload.protocol_addendum_id,
            "seed": payload.seed,
            "max_steps": payload.max_steps,
            "max_examples": payload.max_examples,
        },
        progress_pct=0,
        progress_message="Queued bounded training run",
        max_attempts=1,
    )
    db.add(job)
    db.flush()
    db.add(
        ModelLifecycleAudit(
            actor_user_id=ctx.user.id,
            repository_id=repo.id,
            checkpoint_id=parent.id,
            action="training_enqueued",
            outcome="allow",
            reason=f"addendum={payload.protocol_addendum_id} seed={payload.seed}",
            metadata_json={"job_id": str(job.id), "max_steps": payload.max_steps},
        )
    )
    db.commit()
    db.refresh(job)
    return _to_job_response(job)


@router.post("/consolidations", response_model=JobResponse, status_code=202)
def enqueue_consolidation_job(
    payload: ConsolidationRunRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> JobResponse:
    """Enqueue a selective replay-backed consolidation job with trigger policy metadata."""
    idem = _validate_idempotency_key(idempotency_key)
    repo = _require_repo_or_404(db, ctx, payload.repository_id, min_role=RepoRole.MAINTAINER)
    if not repo.allow_parametric_training:
        raise ForbiddenError("Repository does not permit parametric training.")

    parent = db.scalar(
        select(ModelCheckpoint).where(
            ModelCheckpoint.checkpoint_key == payload.parent_checkpoint_key
        )
    )
    if parent is None:
        raise ConflictError("PARENT_CHECKPOINT_NOT_FOUND", "Referenced parent checkpoint missing.")

    if idem is not None:
        existing = db.scalar(
            select(Job).where(
                Job.owner_id == ctx.user.id,
                Job.job_type == JobType.CONSOLIDATION.value,
                Job.idempotency_key == idem,
            )
        )
        if existing is not None:
            ep = existing.request_payload_json or {}
            mismatch = (
                existing.repository_id != repo.id
                or str(ep.get("parent_checkpoint_key")) != payload.parent_checkpoint_key
                or int(ep.get("replay_max_examples", -1)) != payload.replay_max_examples
                or int(ep.get("replay_max_tokens", -1)) != payload.replay_max_tokens
                or int(ep.get("seed", -1)) != payload.seed
            )
            if mismatch:
                raise ConflictError(
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency-Key already used with a different consolidation payload.",
                )
            response.status_code = 200
            return _to_job_response(existing)

    rev = db.scalar(
        select(DynamicMemoryRevision)
        .where(
            DynamicMemoryRevision.repository_id == repo.id,
            DynamicMemoryRevision.state == "published",
        )
        .order_by(DynamicMemoryRevision.revision_seq.desc())
        .limit(1)
    )
    decision = evaluate_consolidation_trigger(
        ConsolidationObservedState(
            dynamic_member_count=rev.member_count if rev else 0,
            eligible_symbol_count=rev.eligible_count if rev else 0,
            tombstone_count=rev.tombstone_count if rev else 0,
            gpu_lease_busy=False,
            has_consented_repo=repo.allow_parametric_training,
        ),
        ConsolidationPolicy(),
    )

    job = Job(
        owner_id=ctx.user.id,
        repository_id=repo.id,
        job_type=JobType.CONSOLIDATION.value,
        status=JobStatus.QUEUED.value,
        idempotency_key=idem,
        request_payload_json={
            "parent_checkpoint_key": payload.parent_checkpoint_key,
            "replay_max_examples": payload.replay_max_examples,
            "replay_max_tokens": payload.replay_max_tokens,
            "seed": payload.seed,
            "policy_version": CONSOLIDATION_POLICY_VERSION,
            "pre_enqueue_decision": decision.decision,
            "pre_enqueue_reasons": decision.reasons,
        },
        progress_pct=0,
        progress_message=f"Queued consolidation ({decision.decision})",
        max_attempts=1,
    )
    db.add(job)
    db.flush()
    db.add(
        ModelLifecycleAudit(
            actor_user_id=ctx.user.id,
            repository_id=repo.id,
            checkpoint_id=parent.id,
            action="consolidation_enqueued",
            outcome="allow",
            reason=f"pre_decision={decision.decision}: {'; '.join(decision.reasons)}",
            metadata_json={"job_id": str(job.id), "policy_sha256": decision.policy_sha256},
        )
    )
    db.commit()
    db.refresh(job)
    return _to_job_response(job)
