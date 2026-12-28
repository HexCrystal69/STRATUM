"""Phase 05–07 model checkpoint registry & atomic CAS promotion/rollback APIs."""

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stratum_api.dependencies import (
    AuthContext,
    get_auth_context,
    get_db,
    require_csrf_if_cookie,
)
from stratum_api.routes.repositories import _require_repo_or_404
from stratum_api.schemas.common import PaginatedResponse
from stratum_core.errors import ConflictError, NotFoundError
from stratum_core.memory.dynamic import compute_dynamic_config_sha256
from stratum_core.retrieval.router import ROUTER_POLICY_VERSION, RouterPolicy
from stratum_core.storage.models import (
    ActiveModelTuple,
    ModelCheckpoint,
    ModelLifecycleAudit,
)
from stratum_core.training.promotion import (
    PromotionCandidateMetrics,
    PromotionGateCriteria,
    evaluate_promotion_gates,
)
from stratum_core.types import RepoRole

router = APIRouter(prefix="/api/v1/models", tags=["models"])


class ModelCheckpointItem(BaseModel):
    id: uuid.UUID
    checkpoint_key: str
    mode: str
    role: str
    architecture: str
    base_model_id: str
    base_model_revision: str
    license_id: str
    adapter_or_weights_sha256: str
    tokenizer_sha256: str
    target_format_version: str
    dataset_id: str
    dataset_manifest_sha256: str
    protocol_sha256: str | None = None
    seed: int
    status: str
    artifact_rel_path: str
    is_cpu_fixture_only: bool
    metadata_json: dict[str, Any]
    created_at: datetime


class ActiveModelTupleResponse(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    namespace_key: str
    checkpoint_id: uuid.UUID
    checkpoint_key: str
    anchor_key: str
    anchor_commit_sha: str | None = None
    dynamic_config_sha256: str
    router_policy_version: str
    calibrator_sha256: str
    epoch: int
    previous_tuple_id: uuid.UUID | None = None
    reason: str
    created_at: datetime


class ModelsListResponse(BaseModel):
    checkpoints: list[ModelCheckpointItem]
    total: int
    active_tuple: ActiveModelTupleResponse | None = None


class PromoteModelRequest(BaseModel):
    repository_id: uuid.UUID
    namespace_key: str = Field(default="default", min_length=1, max_length=128)
    expected_epoch: int = Field(default=0, ge=0)
    anchor_key: str = Field(min_length=1, max_length=128)
    anchor_commit_sha: str | None = Field(default=None, min_length=40, max_length=40)
    router_policy_version: str = Field(default=ROUTER_POLICY_VERSION, min_length=1, max_length=64)
    calibrator_sha256: str = Field(
        default_factory=lambda: RouterPolicy().sha256(), min_length=64, max_length=64
    )
    reason: str = Field(default="gated_validation_promotion", min_length=1, max_length=255)
    # Optional explicit validation metrics (must satisfy frozen gates — zero force-promote!)
    checksum_verified: bool = True
    compatibility_match: bool = True
    published_violations: int = Field(default=0, ge=0)
    parent_val_retention_r1: float = Field(default=0.0, ge=0.0, le=1.0)
    candidate_val_retention_r1: float = Field(default=0.0, ge=0.0, le=1.0)
    parent_val_acquisition_r1: float = Field(default=0.0, ge=0.0, le=1.0)
    candidate_val_acquisition_r1: float = Field(default=0.0, ge=0.0, le=1.0)
    val_retention_n: int = Field(default=0, ge=0)
    val_acquisition_n: int = Field(default=0, ge=0)


class RollbackModelRequest(BaseModel):
    repository_id: uuid.UUID
    namespace_key: str = Field(default="default", min_length=1, max_length=128)
    expected_epoch: int = Field(ge=1)
    reason: str = Field(default="operator_rollback", min_length=1, max_length=255)


class LifecycleActionResponse(BaseModel):
    action: str
    active_tuple: ActiveModelTupleResponse
    gate_result: dict[str, Any] | None = None


def _to_ckpt_item(r: ModelCheckpoint) -> ModelCheckpointItem:
    return ModelCheckpointItem(
        id=r.id,
        checkpoint_key=r.checkpoint_key,
        mode=r.mode,
        role=r.role,
        architecture=r.architecture,
        base_model_id=r.base_model_id,
        base_model_revision=r.base_model_revision,
        license_id=r.license_id,
        adapter_or_weights_sha256=r.adapter_or_weights_sha256,
        tokenizer_sha256=r.tokenizer_sha256,
        target_format_version=r.target_format_version,
        dataset_id=r.dataset_id,
        dataset_manifest_sha256=r.dataset_manifest_sha256,
        protocol_sha256=r.protocol_sha256,
        seed=r.seed,
        status=r.status,
        artifact_rel_path=r.artifact_rel_path,
        is_cpu_fixture_only=r.is_cpu_fixture_only,
        metadata_json=r.metadata_json,
        created_at=r.created_at,
    )


def _to_tuple_resp(db: Session, t: ActiveModelTuple) -> ActiveModelTupleResponse:
    ck = db.get(ModelCheckpoint, t.checkpoint_id)
    return ActiveModelTupleResponse(
        id=t.id,
        repository_id=t.repository_id,
        namespace_key=t.namespace_key,
        checkpoint_id=t.checkpoint_id,
        checkpoint_key=ck.checkpoint_key if ck is not None else "unknown",
        anchor_key=t.anchor_key,
        anchor_commit_sha=t.anchor_commit_sha,
        dynamic_config_sha256=t.dynamic_config_sha256,
        router_policy_version=t.router_policy_version,
        calibrator_sha256=t.calibrator_sha256,
        epoch=t.epoch,
        previous_tuple_id=t.previous_tuple_id,
        reason=t.reason,
        created_at=t.created_at,
    )


@router.get("", response_model=ModelsListResponse)
def list_models_overview(
    repository_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    namespace_key: str = Query(default="default", max_length=128),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ModelsListResponse:
    """List checkpoints plus optional scoped active serving tuple."""
    active_tuple: ActiveModelTupleResponse | None = None
    if repository_id is not None:
        _require_repo_or_404(db, ctx, repository_id, min_role=RepoRole.VIEWER)
        cur = db.scalar(
            select(ActiveModelTuple).where(
                ActiveModelTuple.repository_id == repository_id,
                ActiveModelTuple.namespace_key == namespace_key,
                ActiveModelTuple.is_current.is_(True),
            )
        )
        if cur is not None:
            active_tuple = _to_tuple_resp(db, cur)

    total = int(db.scalar(select(func.count()).select_from(ModelCheckpoint)) or 0)
    rows = list(
        db.scalars(
            select(ModelCheckpoint)
            .order_by(ModelCheckpoint.is_cpu_fixture_only.asc(), ModelCheckpoint.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return ModelsListResponse(
        checkpoints=[_to_ckpt_item(r) for r in rows],
        total=total,
        active_tuple=active_tuple,
    )


@router.get("/checkpoints", response_model=PaginatedResponse[ModelCheckpointItem])
def list_model_checkpoints(
    mode: str | None = Query(default=None, max_length=32),
    include_cpu_demo: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PaginatedResponse[ModelCheckpointItem]:
    """List registered checkpoints with integrity hashes & compatibility metadata."""
    filters = []
    if mode:
        filters.append(ModelCheckpoint.mode == mode)
    if not include_cpu_demo:
        filters.append(ModelCheckpoint.is_cpu_fixture_only.is_(False))
    total = int(
        db.scalar(select(func.count()).select_from(ModelCheckpoint).where(*filters)) or 0
    )
    rows = list(
        db.scalars(
            select(ModelCheckpoint)
            .where(*filters)
            .order_by(ModelCheckpoint.is_cpu_fixture_only.asc(), ModelCheckpoint.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return PaginatedResponse(
        items=[_to_ckpt_item(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/checkpoints/{checkpoint_key}", response_model=ModelCheckpointItem)
def get_model_checkpoint(
    checkpoint_key: str,
    _ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ModelCheckpointItem:
    row = db.scalar(
        select(ModelCheckpoint).where(ModelCheckpoint.checkpoint_key == checkpoint_key)
    )
    if row is None:
        raise NotFoundError("Model checkpoint not found.")
    return _to_ckpt_item(row)


@router.post("/{checkpoint_id}/promote", response_model=LifecycleActionResponse)
def promote_checkpoint(
    checkpoint_id: uuid.UUID,
    payload: PromoteModelRequest,
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LifecycleActionResponse:
    """Gate-checked atomic CAS promotion of a compatible checkpoint tuple (no force-promote)."""
    repo = _require_repo_or_404(db, ctx, payload.repository_id, min_role=RepoRole.MAINTAINER)
    ckpt = db.get(ModelCheckpoint, checkpoint_id)
    if ckpt is None:
        raise NotFoundError("Model checkpoint not found.")

    if ckpt.status not in ("verified", "active", "candidate"):
        raise ConflictError(
            "CHECKPOINT_NOT_PROMOTABLE",
            f"Checkpoint status '{ckpt.status}' cannot be promoted.",
        )

    gate = evaluate_promotion_gates(
        PromotionCandidateMetrics(
            checksum_verified=payload.checksum_verified,
            compatibility_match=payload.compatibility_match,
            published_violations=payload.published_violations,
            parent_val_retention_r1=payload.parent_val_retention_r1,
            candidate_val_retention_r1=payload.candidate_val_retention_r1,
            parent_val_acquisition_r1=payload.parent_val_acquisition_r1,
            candidate_val_acquisition_r1=payload.candidate_val_acquisition_r1,
            val_retention_n=payload.val_retention_n,
            val_acquisition_n=payload.val_acquisition_n,
        ),
        PromotionGateCriteria(),
    )
    gate_dict = {
        "passed": gate.passed,
        "gate_version": gate.gate_version,
        "criteria_sha256": gate.criteria_sha256,
        "checks": gate.checks,
        "failed_reasons": gate.failed_reasons,
    }
    if not gate.passed:
        db.add(
            ModelLifecycleAudit(
                actor_user_id=ctx.user.id,
                repository_id=repo.id,
                checkpoint_id=ckpt.id,
                action="reject",
                outcome="deny",
                to_checkpoint_id=ckpt.id,
                reason="; ".join(gate.failed_reasons),
                metadata_json=gate_dict,
            )
        )
        db.commit()
        raise ConflictError(
            "PROMOTION_GATE_FAILED",
            f"Candidate rejected by frozen promotion gates: {', '.join(gate.failed_reasons)}",
        )

    cur = db.scalar(
        select(ActiveModelTuple)
        .where(
            ActiveModelTuple.repository_id == repo.id,
            ActiveModelTuple.namespace_key == payload.namespace_key,
            ActiveModelTuple.is_current.is_(True),
        )
        .with_for_update()
    )
    cur_epoch = cur.epoch if cur is not None else 0
    if payload.expected_epoch != cur_epoch:
        raise ConflictError(
            "PROMOTION_EPOCH_CONFLICT",
            f"Expected active tuple epoch {payload.expected_epoch}, actual is {cur_epoch}.",
        )

    prev_ckpt_id = cur.checkpoint_id if cur is not None else None
    if cur is not None:
        cur.is_current = False

    new_tuple = ActiveModelTuple(
        repository_id=repo.id,
        namespace_key=payload.namespace_key,
        checkpoint_id=ckpt.id,
        anchor_key=payload.anchor_key,
        anchor_commit_sha=payload.anchor_commit_sha,
        dynamic_config_sha256=compute_dynamic_config_sha256(),
        router_policy_version=payload.router_policy_version,
        calibrator_sha256=payload.calibrator_sha256,
        epoch=cur_epoch + 1,
        previous_tuple_id=cur.id if cur is not None else None,
        is_current=True,
        promoted_by=ctx.user.id,
        reason=payload.reason,
    )
    db.add(new_tuple)
    ckpt.status = "active"
    db.add(
        ModelLifecycleAudit(
            actor_user_id=ctx.user.id,
            repository_id=repo.id,
            checkpoint_id=ckpt.id,
            action="promote",
            outcome="allow",
            from_checkpoint_id=prev_ckpt_id,
            to_checkpoint_id=ckpt.id,
            reason=payload.reason,
            metadata_json={"epoch": new_tuple.epoch, "gate": gate_dict},
        )
    )
    db.commit()
    db.refresh(new_tuple)
    return LifecycleActionResponse(
        action="promote",
        active_tuple=_to_tuple_resp(db, new_tuple),
        gate_result=gate_dict,
    )


@router.post("/{checkpoint_id}/rollback", response_model=LifecycleActionResponse)
def rollback_checkpoint(
    checkpoint_id: uuid.UUID,
    payload: RollbackModelRequest,
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LifecycleActionResponse:
    """Atomically restore the previous compatible serving tuple (CAS epoch checked)."""
    repo = _require_repo_or_404(db, ctx, payload.repository_id, min_role=RepoRole.MAINTAINER)
    cur = db.scalar(
        select(ActiveModelTuple)
        .where(
            ActiveModelTuple.repository_id == repo.id,
            ActiveModelTuple.namespace_key == payload.namespace_key,
            ActiveModelTuple.is_current.is_(True),
        )
        .with_for_update()
    )
    if cur is None:
        raise NotFoundError("No active serving tuple exists for rollback.")
    if cur.epoch != payload.expected_epoch:
        raise ConflictError(
            "ROLLBACK_EPOCH_CONFLICT",
            f"Expected active tuple epoch {payload.expected_epoch}, actual is {cur.epoch}.",
        )
    if cur.previous_tuple_id is None:
        raise ConflictError("NO_PREVIOUS_TUPLE", "Active tuple has no prior tuple to roll back to.")

    prev = db.get(ActiveModelTuple, cur.previous_tuple_id)
    if prev is None:
        raise ConflictError("PREVIOUS_TUPLE_MISSING", "Previous tuple record missing.")
    if prev.checkpoint_id != checkpoint_id:
        raise ConflictError(
            "ROLLBACK_TARGET_MISMATCH",
            "Rollback checkpoint_id does not match the immediate previous compatible tuple.",
        )

    old_ckpt_id = cur.checkpoint_id
    cur.is_current = False
    restored = ActiveModelTuple(
        repository_id=repo.id,
        namespace_key=payload.namespace_key,
        checkpoint_id=prev.checkpoint_id,
        anchor_key=prev.anchor_key,
        anchor_commit_sha=prev.anchor_commit_sha,
        dynamic_config_sha256=prev.dynamic_config_sha256,
        router_policy_version=prev.router_policy_version,
        calibrator_sha256=prev.calibrator_sha256,
        epoch=cur.epoch + 1,
        previous_tuple_id=cur.id,
        is_current=True,
        promoted_by=ctx.user.id,
        reason=f"rollback: {payload.reason}",
    )
    db.add(restored)
    db.add(
        ModelLifecycleAudit(
            actor_user_id=ctx.user.id,
            repository_id=repo.id,
            checkpoint_id=prev.checkpoint_id,
            action="rollback",
            outcome="allow",
            from_checkpoint_id=old_ckpt_id,
            to_checkpoint_id=prev.checkpoint_id,
            reason=payload.reason,
            metadata_json={"epoch": restored.epoch, "restored_from_epoch": prev.epoch},
        )
    )
    db.commit()
    db.refresh(restored)
    return LifecycleActionResponse(
        action="rollback",
        active_tuple=_to_tuple_resp(db, restored),
    )


class ModelLifecycleAuditItem(BaseModel):
    id: uuid.UUID
    actor_user_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    checkpoint_id: uuid.UUID | None = None
    action: str
    outcome: str
    from_checkpoint_id: uuid.UUID | None = None
    to_checkpoint_id: uuid.UUID | None = None
    reason: str
    metadata_json: dict[str, Any]
    created_at: datetime


@router.get("/audits", response_model=PaginatedResponse[ModelLifecycleAuditItem])
def list_model_audits(
    repository_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PaginatedResponse[ModelLifecycleAuditItem]:
    """Return scoped append-only model lifecycle audit events."""
    from stratum_core.authz import get_authorized_repository_ids

    filters = []
    if repository_id is not None:
        _require_repo_or_404(db, ctx, repository_id, min_role=RepoRole.VIEWER)
        filters.append(ModelLifecycleAudit.repository_id == repository_id)
    else:
        auth_ids = get_authorized_repository_ids(db, ctx.user)
        if auth_ids is not None:
            if auth_ids:
                filters.append(ModelLifecycleAudit.repository_id.in_(auth_ids))
            else:
                return PaginatedResponse(items=[], total=0, limit=limit, offset=offset)

    total = int(
        db.scalar(select(func.count()).select_from(ModelLifecycleAudit).where(*filters)) or 0
    )
    rows = list(
        db.scalars(
            select(ModelLifecycleAudit)
            .where(*filters)
            .order_by(ModelLifecycleAudit.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return PaginatedResponse(
        items=[
            ModelLifecycleAuditItem(
                id=r.id,
                actor_user_id=r.actor_user_id,
                repository_id=r.repository_id,
                checkpoint_id=r.checkpoint_id,
                action=r.action,
                outcome=r.outcome,
                from_checkpoint_id=r.from_checkpoint_id,
                to_checkpoint_id=r.to_checkpoint_id,
                reason=r.reason,
                metadata_json=r.metadata_json,
                created_at=r.created_at,
            )
            for r in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
