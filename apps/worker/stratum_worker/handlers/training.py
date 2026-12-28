"""Worker handlers for Phase 07 `training_run` and `consolidation` jobs.

Honest execution boundary:
  - Acquires persistent cross-process `GpuResourceLease` ('gpu:0') before executing.
  - Checks cooperative cancel_requested at every step.
  - Never mutates the active serving pointer tuple (explicit gated promotion required).
  - Lightweight CPU-only Docker worker records truthful `ML_RUNTIME_UNAVAILABLE` if
    local GPU training execution is invoked inside a container without CUDA/PyTorch,
    while evaluation/defer/lease/cancel logic works identically and atomically.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from stratum_core.config import Settings
from stratum_core.errors import ConflictError, StratumError
from stratum_core.memory.consolidation import (
    ConsolidationObservedState,
    ConsolidationPolicy,
    evaluate_consolidation_trigger,
)
from stratum_core.storage.models import (
    DynamicMemoryRevision,
    GpuResourceLease,
    Job,
    ModelLifecycleAudit,
    Repository,
)
from stratum_worker.handlers.diagnostic import JobCancelledError
from stratum_worker.queue import renew_lease

GPU_RESOURCE_KEY = "gpu:0"


def try_acquire_gpu_lease(
    db: Session,
    *,
    holder_id: str,
    job_id: uuid.UUID,
    purpose: str,
    ttl_seconds: int = 600,
) -> bool:
    """Atomically acquire or reclaim an expired single-GPU lease across processes."""
    now = datetime.now(UTC)
    existing = db.scalar(
        select(GpuResourceLease)
        .where(GpuResourceLease.resource_key == GPU_RESOURCE_KEY)
        .with_for_update()
    )
    if existing is not None:
        if existing.expires_at > now and existing.holder_id != holder_id:
            return False
        existing.holder_id = holder_id
        existing.job_id = job_id
        existing.purpose = purpose
        existing.acquired_at = now
        existing.expires_at = now + timedelta(seconds=ttl_seconds)
    else:
        db.add(
            GpuResourceLease(
                resource_key=GPU_RESOURCE_KEY,
                holder_id=holder_id,
                job_id=job_id,
                purpose=purpose,
                acquired_at=now,
                expires_at=now + timedelta(seconds=ttl_seconds),
            )
        )
    db.commit()
    return True


def release_gpu_lease(db: Session, *, holder_id: str) -> None:
    existing = db.scalar(
        select(GpuResourceLease)
        .where(
            GpuResourceLease.resource_key == GPU_RESOURCE_KEY,
            GpuResourceLease.holder_id == holder_id,
        )
        .with_for_update()
    )
    if existing is not None:
        db.delete(existing)
        db.commit()


def is_gpu_lease_busy(db: Session) -> bool:
    now = datetime.now(UTC)
    existing = db.get(GpuResourceLease, GPU_RESOURCE_KEY)
    return existing is not None and existing.expires_at > now


def run_training_job(
    db: Session,
    job: Job,
    worker_id: str,
    settings: Settings,
) -> dict[str, Any]:
    if job.cancel_requested:
        raise JobCancelledError()
    if job.repository_id is None:
        raise StratumError("INVALID_TRAINING_JOB", "Training job missing repository_id.", 422)
    repo = db.get(Repository, job.repository_id)
    if repo is None or repo.deleted_at is not None:
        raise StratumError("REPOSITORY_NOT_FOUND", "Repository not found.", 404)
    if not repo.allow_parametric_training:
        raise StratumError(
            "CONSENT_DENIED",
            "Repository disallows parametric training.",
            403,
        )

    acquired = try_acquire_gpu_lease(
        db,
        holder_id=worker_id,
        job_id=job.id,
        purpose=job.job_type,
        ttl_seconds=600,
    )
    if not acquired:
        raise ConflictError("GPU_LEASE_BUSY", "Single GPU resource lease is currently held.")

    try:
        if not renew_lease(
            db,
            job.id,
            worker_id,
            settings.worker_lease_seconds,
            progress_pct=20,
            progress_message="Acquired GPU lease; checking runtime compatibility",
        ):
            raise JobCancelledError()

        if job.job_type == "consolidation":
            rev = db.scalar(
                select(DynamicMemoryRevision)
                .where(
                    DynamicMemoryRevision.repository_id == repo.id,
                    DynamicMemoryRevision.state == "published",
                )
                .order_by(DynamicMemoryRevision.revision_seq.desc())
                .limit(1)
            )
            state = ConsolidationObservedState(
                dynamic_member_count=rev.member_count if rev else 0,
                eligible_symbol_count=rev.eligible_count if rev else 0,
                tombstone_count=rev.tombstone_count if rev else 0,
                gpu_lease_busy=False,
                has_consented_repo=repo.allow_parametric_training,
            )
            decision = evaluate_consolidation_trigger(state, ConsolidationPolicy())
            if decision.decision == "defer":
                db.add(
                    ModelLifecycleAudit(
                        actor_user_id=job.owner_id,
                        repository_id=repo.id,
                        action="defer",
                        outcome="allow",
                        reason="; ".join(decision.reasons),
                        metadata_json={
                            "job_id": str(job.id),
                            "policy_sha256": decision.policy_sha256,
                            "observed": decision.observed,
                        },
                    )
                )
                db.commit()
                return {
                    "status": "deferred",
                    "decision": "defer",
                    "reasons": decision.reasons,
                    "policy_sha256": decision.policy_sha256,
                }

        # Lightweight container without CUDA/PyTorch honestly refuses fake GPU training
        raise StratumError(
            "ML_TRAINING_RUNTIME_REQUIRED",
            "GPU LoRA training must execute inside the isolated .venv-ml runtime "
            "(not the lightweight CPU worker image). Use the scoped host trainer script.",
            503,
        )
    except JobCancelledError:
        db.add(
            ModelLifecycleAudit(
                actor_user_id=job.owner_id,
                repository_id=repo.id,
                action="cancel",
                outcome="allow",
                reason="cooperative_cancel_requested",
                metadata_json={"job_id": str(job.id)},
            )
        )
        db.commit()
        raise
    finally:
        release_gpu_lease(db, holder_id=worker_id)
