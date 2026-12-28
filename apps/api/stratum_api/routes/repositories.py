"""Authorized Phase 02–03 repository, snapshot, lineage, evidence, sync, and diff routes."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stratum_api.dependencies import (
    AuthContext,
    get_app_settings,
    get_auth_context,
    get_db,
    require_csrf_if_cookie,
)
from stratum_api.routes.jobs import _to_job_response, _validate_idempotency_key
from stratum_api.schemas.common import PaginatedResponse
from stratum_api.schemas.repositories import (
    DynamicMemoryStatusResponse,
    RepositoryDetailResponse,
    RepositoryRegisterRequest,
    RepositoryRegisterResponse,
    RepositorySummary,
    RepositorySyncRequest,
    RepositorySyncResponse,
    SnapshotDiffResponse,
    SnapshotFileOutcome,
    SnapshotSummary,
    StructuralChangeItem,
    SymbolEvidenceResponse,
    SymbolStructureItem,
)
from stratum_core.authz import get_authorized_repository_ids, require_repository_role
from stratum_core.config import Settings
from stratum_core.errors import ConflictError, ForbiddenError, NotFoundError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.ingestion.limits import DEFAULT_LIMITS
from stratum_core.ingestion.policy import validate_commit_or_ref, validate_repository_origin
from stratum_core.logging import correlation_id_var
from stratum_core.storage.models import (
    AuditEvent,
    DynamicMemoryEntry,
    DynamicMemoryRevision,
    IndexGeneration,
    Job,
    Repository,
    RepositoryMembership,
    Snapshot,
    SnapshotFile,
    StructuralChange,
    SymbolVersion,
)
from stratum_core.structure.lineage import SymbolSnapshotRecord, resolve_lineage_and_diff
from stratum_core.types import AuditOutcome, JobStatus, JobType, RepoRole

router = APIRouter(prefix="/api/v1/repositories", tags=["repositories"])


def _to_repo_summary(repo: Repository) -> RepositorySummary:
    return RepositorySummary(
        id=repo.id,
        name=repo.name,
        origin_kind=repo.origin_kind,
        normalized_origin_url=repo.normalized_origin_url,
        default_ref=repo.default_ref,
        requested_ref=repo.requested_ref,
        resolved_commit_sha=repo.resolved_commit_sha,
        current_generation_id=repo.current_generation_id,
        anchor_snapshot_id=repo.anchor_snapshot_id,
        license_id=repo.license_id,
        allow_parametric_training=repo.allow_parametric_training,
        ingestion_status=repo.ingestion_status,
        last_error_code=repo.last_error_code,
        last_error_message_sanitized=repo.last_error_message_sanitized,
        parse_summary=repo.parse_summary_json,
        created_at=repo.created_at,
    )


def _get_snap_generation(
    db: Session, repo_id: uuid.UUID, snapshot_id: uuid.UUID
) -> IndexGeneration | None:
    return db.scalar(
        select(IndexGeneration)
        .where(
            IndexGeneration.repository_id == repo_id,
            IndexGeneration.snapshot_id == snapshot_id,
            IndexGeneration.state.in_(("published", "superseded", "retired")),
        )
        .order_by(IndexGeneration.generation_seq.desc())
        .limit(1)
    )


def _require_repo_or_404(
    db: Session, ctx: AuthContext, repo_id: uuid.UUID, min_role: RepoRole = RepoRole.VIEWER
) -> Repository:
    repo = db.get(Repository, repo_id)
    if repo is None or repo.deleted_at is not None:
        raise NotFoundError("Repository not found.")
    try:
        require_repository_role(db, ctx.user, repo_id, min_role)
    except ForbiddenError as exc:
        raise NotFoundError("Repository not found.") from exc
    return repo


def _correlation_uuid() -> uuid.UUID:
    raw_cid = correlation_id_var.get()
    try:
        return uuid.UUID(raw_cid)
    except ValueError:
        return uuid.uuid4()


@router.post("", response_model=RepositoryRegisterResponse, status_code=202)
def register_repository(
    payload: RepositoryRegisterRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> RepositoryRegisterResponse:
    """Register an allowlisted repository and atomically enqueue an immutable ingest job."""
    idem = _validate_idempotency_key(idempotency_key)
    validated_origin = validate_repository_origin(
        payload.origin_kind,
        payload.origin_url,
        allow_local_fixture=settings.allow_local_fixture_ingest,
        check_dns=settings.ingestion_check_dns and payload.origin_kind == "https_allowlisted",
    )
    validated_ref = validate_commit_or_ref(
        payload.commit_or_ref,
        require_exact_sha=settings.require_exact_commit_sha,
    )

    if idem is not None:
        existing_job = db.scalar(
            select(Job).where(
                Job.owner_id == ctx.user.id,
                Job.job_type == JobType.INGEST.value,
                Job.idempotency_key == idem,
            )
        )
        if existing_job is not None and existing_job.repository_id is not None:
            existing_repo = db.get(Repository, existing_job.repository_id)
            if existing_repo is not None:
                response.status_code = 200
                return RepositoryRegisterResponse(
                    repository=_to_repo_summary(existing_repo),
                    job=_to_job_response(existing_job),
                )

    cid = _correlation_uuid()

    repo = db.scalar(
        select(Repository).where(
            Repository.owner_id == ctx.user.id,
            Repository.normalized_origin_url == validated_origin.normalized_url,
            Repository.deleted_at.is_(None),
        )
    )
    if repo is None:
        repo = Repository(
            owner_id=ctx.user.id,
            name=payload.name.strip(),
            normalized_origin_url=validated_origin.normalized_url,
            origin_kind=validated_origin.origin_kind,
            default_ref=validated_ref.raw if not validated_ref.is_exact_sha else "HEAD",
            requested_ref=validated_ref.raw,
            license_id=payload.license_id or validated_origin.default_license_id,
            allow_parametric_training=payload.allow_parametric_training,
            ingestion_status="pending",
        )
        db.add(repo)
        db.flush()
        db.add(
            RepositoryMembership(
                repository_id=repo.id,
                user_id=ctx.user.id,
                role=RepoRole.OWNER.value,
                granted_by=ctx.user.id,
            )
        )
    else:
        repo.requested_ref = validated_ref.raw
        if repo.resolved_commit_sha != validated_ref.raw:
            repo.ingestion_status = "pending"
        repo.last_error_code = None
        repo.last_error_message_sanitized = None

    job = Job(
        owner_id=ctx.user.id,
        repository_id=repo.id,
        job_type=JobType.INGEST.value,
        status=JobStatus.QUEUED.value,
        idempotency_key=idem,
        request_payload_json={"commit_or_ref": validated_ref.raw},
        progress_pct=0,
        progress_message="Queued for ingestion.",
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
            action="repository.ingest_enqueued",
            resource_type="repository",
            resource_id=str(repo.id),
            repository_id=repo.id,
            outcome=AuditOutcome.ALLOW.value,
            correlation_id=cid,
            metadata_json={
                "origin_kind": repo.origin_kind,
                "exact_sha": validated_ref.is_exact_sha,
            },
        )
    )
    db.commit()
    db.refresh(repo)
    db.refresh(job)
    return RepositoryRegisterResponse(
        repository=_to_repo_summary(repo),
        job=_to_job_response(job),
    )


@router.post("/{repo_id}/sync", response_model=RepositorySyncResponse, status_code=202)
def sync_repository(
    repo_id: uuid.UUID,
    payload: RepositorySyncRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> RepositorySyncResponse:
    """Enqueue an incremental first-parent sync job; idempotent on exact current SHA or key."""
    repo = _require_repo_or_404(db, ctx, repo_id, min_role=RepoRole.MAINTAINER)
    idem = _validate_idempotency_key(idempotency_key)
    validated_ref = validate_commit_or_ref(
        payload.commit_or_ref,
        require_exact_sha=settings.require_exact_commit_sha,
    )

    if payload.expected_base_sha is not None:
        base_ref = validate_commit_or_ref(payload.expected_base_sha, require_exact_sha=True)
        expected_base_sha: str | None = base_ref.raw
    else:
        expected_base_sha = None

    if repo.current_generation_id is None or repo.resolved_commit_sha is None:
        raise ConflictError(
            "BASE_SNAPSHOT_MISSING",
            "Repository has no ready base snapshot. Ingest an initial commit first.",
        )

    if expected_base_sha is not None and expected_base_sha != repo.resolved_commit_sha:
        raise ConflictError(
            "STALE_BASE_CONFLICT",
            "Repository head no longer matches expected_base_sha.",
        )

    if idem is not None:
        existing_job = db.scalar(
            select(Job).where(
                Job.owner_id == ctx.user.id,
                Job.job_type == JobType.SYNC.value,
                Job.idempotency_key == idem,
            )
        )
        if existing_job is not None:
            response.status_code = 200
            return RepositorySyncResponse(
                repository=_to_repo_summary(repo),
                job=_to_job_response(existing_job),
                idempotent_noop=(existing_job.status == JobStatus.SUCCEEDED.value),
            )

    if validated_ref.is_exact_sha and validated_ref.raw == repo.resolved_commit_sha:
        response.status_code = 200
        return RepositorySyncResponse(
            repository=_to_repo_summary(repo),
            job=None,
            idempotent_noop=True,
        )

    cid = _correlation_uuid()
    job = Job(
        owner_id=ctx.user.id,
        repository_id=repo.id,
        job_type=JobType.SYNC.value,
        status=JobStatus.QUEUED.value,
        idempotency_key=idem,
        request_payload_json={
            "commit_or_ref": validated_ref.raw,
            "expected_base_sha": expected_base_sha or repo.resolved_commit_sha,
        },
        progress_pct=0,
        progress_message="Queued for incremental sync.",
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
            action="repository.sync_enqueued",
            resource_type="repository",
            resource_id=str(repo.id),
            repository_id=repo.id,
            outcome=AuditOutcome.ALLOW.value,
            correlation_id=cid,
            metadata_json={"exact_sha": validated_ref.is_exact_sha},
        )
    )
    db.commit()
    db.refresh(job)
    return RepositorySyncResponse(
        repository=_to_repo_summary(repo),
        job=_to_job_response(job),
        idempotent_noop=False,
    )


@router.get("", response_model=PaginatedResponse[RepositorySummary])
def list_repositories(
    limit: int = Query(default=25, ge=1, le=100),  # noqa: B008
    offset: int = Query(default=0, ge=0),  # noqa: B008
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PaginatedResponse[RepositorySummary]:
    """List repositories authorized for the caller."""
    repo_ids = get_authorized_repository_ids(db, ctx.user)
    if repo_ids is not None and len(repo_ids) == 0:
        return PaginatedResponse(items=[], total=0, limit=limit, offset=offset)

    base = select(Repository).where(Repository.deleted_at.is_(None))
    count_stmt = select(func.count(Repository.id)).where(Repository.deleted_at.is_(None))
    if repo_ids is not None:
        base = base.where(Repository.id.in_(repo_ids))
        count_stmt = count_stmt.where(Repository.id.in_(repo_ids))

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            base.order_by(Repository.created_at.desc()).offset(offset).limit(limit)
        ).all()
    )
    return PaginatedResponse(
        items=[_to_repo_summary(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{repo_id}", response_model=RepositoryDetailResponse)
def get_repository(
    repo_id: uuid.UUID,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> RepositoryDetailResponse:
    """Return authorized repository status, pinned SHA, generation, and exclusions."""
    repo = _require_repo_or_404(db, ctx, repo_id)
    summary = _to_repo_summary(repo)
    snap: Snapshot | None = None
    gen: IndexGeneration | None = None
    if repo.current_generation_id:
        gen = db.get(IndexGeneration, repo.current_generation_id)
    if repo.resolved_commit_sha:
        snap = db.scalar(
            select(Snapshot).where(
                Snapshot.repository_id == repo.id,
                Snapshot.commit_sha == repo.resolved_commit_sha,
                Snapshot.state == "ready",
            )
        )
    excluded_rows: list[SnapshotFileOutcome] = []
    if snap is not None:
        frows = list(
            db.scalars(
                select(SnapshotFile)
                .where(
                    SnapshotFile.snapshot_id == snap.id,
                    SnapshotFile.status != "parsed",
                )
                .order_by(SnapshotFile.file_path.asc())
                .limit(100)
            ).all()
        )
        excluded_rows = [
            SnapshotFileOutcome(
                file_path=f.file_path,
                status=f.status,
                reason_code=f.reason_code,
                symbol_count=f.symbol_count,
                byte_size=f.byte_size,
                encoding=f.encoding,
            )
            for f in frows
        ]
    return RepositoryDetailResponse(
        **summary.model_dump(),
        latest_snapshot_state=snap.state if snap else None,
        latest_snapshot_tree_sha=snap.tree_sha if snap else None,
        current_generation_seq=gen.generation_seq if gen else None,
        current_manifest_sha256=gen.manifest_sha256 if gen else None,
        parser_name=snap.parser_name if snap else None,
        parser_version=snap.parser_version if snap else None,
        excluded_or_error_files=excluded_rows,
    )


@router.get("/{repo_id}/snapshots", response_model=PaginatedResponse[SnapshotSummary])
def list_snapshots(
    repo_id: uuid.UUID,
    limit: int = Query(default=25, ge=1, le=100),  # noqa: B008
    offset: int = Query(default=0, ge=0),  # noqa: B008
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PaginatedResponse[SnapshotSummary]:
    """List paginated ready immutable snapshots for an authorized repository."""
    repo = _require_repo_or_404(db, ctx, repo_id)
    count_stmt = select(func.count(Snapshot.id)).where(
        Snapshot.repository_id == repo.id,
        Snapshot.state == "ready",
    )
    total = int(db.scalar(count_stmt) or 0)
    snaps = list(
        db.scalars(
            select(Snapshot)
            .where(Snapshot.repository_id == repo.id, Snapshot.state == "ready")
            .order_by(
                Snapshot.first_parent_index.desc().nulls_last(),
                Snapshot.published_at.desc().nulls_last(),
                Snapshot.created_at.desc(),
            )
            .offset(offset)
            .limit(limit)
        ).all()
    )
    items: list[SnapshotSummary] = []
    for snap in snaps:
        gen = _get_snap_generation(db, repo.id, snap.id)
        items.append(
            SnapshotSummary(
                id=snap.id,
                repository_id=snap.repository_id,
                commit_sha=snap.commit_sha,
                tree_sha=snap.tree_sha,
                requested_ref=snap.requested_ref,
                parent_shas=list(snap.parent_shas or []),
                first_parent_sha=snap.first_parent_sha,
                first_parent_index=snap.first_parent_index,
                is_on_first_parent_chain=snap.is_on_first_parent_chain,
                state=snap.state,
                is_current=(
                    gen is not None and repo.current_generation_id == gen.id
                )
                or (snap.commit_sha == repo.resolved_commit_sha),
                generation_id=gen.id if gen else None,
                generation_seq=gen.generation_seq if gen else None,
                generation_state=gen.state if gen else None,
                manifest_sha256=gen.manifest_sha256 if gen else None,
                active_symbol_count=gen.active_symbol_count if gen else 0,
                delta_symbol_count=gen.delta_symbol_count if gen else 0,
                reused_file_count=gen.reused_file_count if gen else 0,
                reparsed_file_count=gen.reparsed_file_count if gen else 0,
                intermediate_commits_skipped=gen.intermediate_commits_skipped if gen else 0,
                parse_summary=snap.parse_summary_json or {},
                author_date=snap.author_date,
                commit_date=snap.commit_date,
                published_at=snap.published_at,
                created_at=snap.created_at,
            )
        )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/{repo_id}/snapshots/{commit_sha}/structure",
    response_model=PaginatedResponse[SymbolStructureItem],
)
def get_snapshot_structure(
    repo_id: uuid.UUID,
    commit_sha: str,
    file_path: str | None = None,
    parent_symbol_version_id: str | None = None,
    roots_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),  # noqa: B008
    offset: int = Query(default=0, ge=0),  # noqa: B008
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PaginatedResponse[SymbolStructureItem]:
    """Snapshot-scoped paginated structural hierarchy (supports lazy parent expansion)."""
    repo = _require_repo_or_404(db, ctx, repo_id)
    validated_sha = validate_commit_or_ref(commit_sha, require_exact_sha=True)
    snap = db.scalar(
        select(Snapshot).where(
            Snapshot.repository_id == repo.id,
            Snapshot.commit_sha == validated_sha.raw,
            Snapshot.state == "ready",
        )
    )
    if snap is None:
        raise NotFoundError("Snapshot not found or not ready.")

    base = select(SymbolVersion).where(
        SymbolVersion.repository_id == repo.id,
        SymbolVersion.snapshot_id == snap.id,
        SymbolVersion.is_active.is_(True),
    )
    count_stmt = select(func.count(SymbolVersion.id)).where(
        SymbolVersion.repository_id == repo.id,
        SymbolVersion.snapshot_id == snap.id,
        SymbolVersion.is_active.is_(True),
    )
    if file_path is not None:
        base = base.where(SymbolVersion.file_path == file_path)
        count_stmt = count_stmt.where(SymbolVersion.file_path == file_path)
    if parent_symbol_version_id is not None:
        base = base.where(SymbolVersion.parent_symbol_version_id == parent_symbol_version_id)
        count_stmt = count_stmt.where(
            SymbolVersion.parent_symbol_version_id == parent_symbol_version_id
        )
    elif roots_only:
        base = base.where(SymbolVersion.parent_symbol_version_id.is_(None))
        count_stmt = count_stmt.where(SymbolVersion.parent_symbol_version_id.is_(None))

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            base.order_by(SymbolVersion.file_path.asc(), SymbolVersion.start_byte.asc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    row_ids = [r.id for r in rows]
    parents_with_children: set[str] = set()
    if row_ids:
        child_rows = db.scalars(
            select(SymbolVersion.parent_symbol_version_id)
            .where(
                SymbolVersion.snapshot_id == snap.id,
                SymbolVersion.is_active.is_(True),
                SymbolVersion.parent_symbol_version_id.in_(row_ids),
            )
            .distinct()
        ).all()
        parents_with_children = {pid for pid in child_rows if pid is not None}

    items = [
        SymbolStructureItem(
            id=s.id,
            lineage_id=s.lineage_id,
            parent_symbol_version_id=s.parent_symbol_version_id,
            qualified_address=s.qualified_address,
            symbol_name=s.symbol_name,
            symbol_kind=s.symbol_kind,
            decorator_role=s.decorator_role,
            is_async=s.is_async,
            file_path=s.file_path,
            start_line=s.start_line,
            end_line=s.end_line,
            start_byte=s.start_byte,
            end_byte=s.end_byte,
            declaration_includes_decorators=s.declaration_includes_decorators,
            blob_sha256=s.blob_sha256,
            body_hash=s.body_hash,
            normalized_ast_hash=s.normalized_ast_hash,
            normalized_ast_nodes=s.normalized_ast_nodes,
            signature_text=s.signature_text,
            parse_status=s.parse_status,
            has_children=(s.id in parents_with_children),
        )
        for s in rows
    ]
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/{repo_id}/snapshots/{commit_sha}/symbols/{symbol_version_id}",
    response_model=SymbolEvidenceResponse,
)
def get_symbol_evidence(
    repo_id: uuid.UUID,
    commit_sha: str,
    symbol_version_id: str,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> SymbolEvidenceResponse:
    """Return authorized, SHA-256-verified inert source evidence bound to exact commit."""
    repo = _require_repo_or_404(db, ctx, repo_id)
    validated_sha = validate_commit_or_ref(commit_sha, require_exact_sha=True)
    snap = db.scalar(
        select(Snapshot).where(
            Snapshot.repository_id == repo.id,
            Snapshot.commit_sha == validated_sha.raw,
            Snapshot.state == "ready",
        )
    )
    if snap is None:
        raise NotFoundError("Snapshot not found or not ready.")

    sv = db.scalar(
        select(SymbolVersion).where(
            SymbolVersion.id == symbol_version_id,
            SymbolVersion.repository_id == repo.id,
            SymbolVersion.snapshot_id == snap.id,
            SymbolVersion.is_active.is_(True),
        )
    )
    if sv is None:
        raise NotFoundError("Symbol not found in snapshot.")

    gen = _get_snap_generation(db, repo.id, snap.id)
    store = ArtifactStore(settings.artifacts_dir)
    raw_slice = store.read_verified_slice(
        sv.blob_sha256,
        sv.start_byte,
        sv.end_byte,
        sv.body_hash,
        max_bytes=DEFAULT_LIMITS.max_evidence_bytes,
    )
    if len(raw_slice) > DEFAULT_LIMITS.max_evidence_bytes:
        raise ConflictError("EVIDENCE_TOO_LARGE", "Evidence slice exceeds 64 KiB cap.")
    source_text = raw_slice.decode("utf-8", errors="replace")

    return SymbolEvidenceResponse(
        repository_id=repo.id,
        commit_sha=snap.commit_sha,
        generation_id=gen.id if gen else None,
        generation_seq=gen.generation_seq if gen else None,
        symbol_version_id=sv.id,
        lineage_id=sv.lineage_id,
        qualified_address=sv.qualified_address,
        symbol_kind=sv.symbol_kind,
        decorator_role=sv.decorator_role,
        file_path=sv.file_path,
        start_line=sv.start_line,
        end_line=sv.end_line,
        start_byte=sv.start_byte,
        end_byte=sv.end_byte,
        declaration_includes_decorators=sv.declaration_includes_decorators,
        blob_sha256=sv.blob_sha256,
        body_hash=sv.body_hash,
        normalized_ast_hash=sv.normalized_ast_hash,
        normalized_ast_nodes=sv.normalized_ast_nodes,
        source_text=source_text,
        hash_verified=True,
    )


def _snapshot_symbols_for_diff(
    db: Session, snap_id: uuid.UUID
) -> tuple[list[SymbolSnapshotRecord], dict[str, str]]:
    files = list(
        db.scalars(select(SnapshotFile).where(SnapshotFile.snapshot_id == snap_id)).all()
    )
    statuses = {f.file_path: f.status for f in files}
    syms = list(
        db.scalars(
            select(SymbolVersion)
            .where(SymbolVersion.snapshot_id == snap_id, SymbolVersion.is_active.is_(True))
            .order_by(SymbolVersion.qualified_address.asc())
        ).all()
    )
    records = [
        SymbolSnapshotRecord(
            symbol_version_id=s.id,
            lineage_id=s.lineage_id,
            qualified_address=s.qualified_address,
            symbol_name=s.symbol_name,
            symbol_kind=s.symbol_kind,
            file_path=s.file_path,
            decorator_role=s.decorator_role,
            start_line=s.start_line,
            end_line=s.end_line,
            start_byte=s.start_byte,
            end_byte=s.end_byte,
            blob_sha256=s.blob_sha256,
            body_hash=s.body_hash,
            normalized_ast_hash=s.normalized_ast_hash,
            normalized_ast_nodes=int(s.normalized_ast_nodes or 0),
            normalized_tokens=tuple(s.normalized_tokens_json or ()),
            docstring_stripped_hash=s.docstring_stripped_hash,
            parse_status=s.parse_status,
        )
        for s in syms
    ]
    return records, statuses


@router.get("/{repo_id}/diff", response_model=SnapshotDiffResponse)
def get_snapshot_diff(
    repo_id: uuid.UUID,
    from_sha: str = Query(..., alias="from", min_length=40, max_length=40),  # noqa: B008
    to_sha: str = Query(..., alias="to", min_length=40, max_length=40),  # noqa: B008
    change_kind: str | None = Query(default=None, max_length=32),  # noqa: B008
    include_unchanged: bool = Query(default=False),  # noqa: B008
    limit: int = Query(default=100, ge=1, le=200),  # noqa: B008
    offset: int = Query(default=0, ge=0),  # noqa: B008
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> SnapshotDiffResponse:
    """Compute or retrieve explainable structural diff between two ready immutable snapshots."""
    repo = _require_repo_or_404(db, ctx, repo_id)
    base_ref = validate_commit_or_ref(from_sha, require_exact_sha=True)
    target_ref = validate_commit_or_ref(to_sha, require_exact_sha=True)

    base_snap = db.scalar(
        select(Snapshot).where(
            Snapshot.repository_id == repo.id,
            Snapshot.commit_sha == base_ref.raw,
            Snapshot.state == "ready",
        )
    )
    target_snap = db.scalar(
        select(Snapshot).where(
            Snapshot.repository_id == repo.id,
            Snapshot.commit_sha == target_ref.raw,
            Snapshot.state == "ready",
        )
    )
    if base_snap is None or target_snap is None:
        raise NotFoundError("One or both requested snapshots were not found or are not ready.")

    base_gen = _get_snap_generation(db, repo.id, base_snap.id)
    target_gen = _get_snap_generation(db, repo.id, target_snap.id)

    if base_snap.id == target_snap.id:
        return SnapshotDiffResponse(
            repository_id=repo.id,
            base_commit_sha=base_snap.commit_sha,
            target_commit_sha=target_snap.commit_sha,
            base_generation_seq=base_gen.generation_seq if base_gen else None,
            target_generation_seq=target_gen.generation_seq if target_gen else None,
            diff_source="same_snapshot_noop",
            counts_by_kind={},
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    # Reject reverse first-parent comparison explicitly
    if (
        base_snap.is_on_first_parent_chain
        and target_snap.is_on_first_parent_chain
        and base_snap.first_parent_index is not None
        and target_snap.first_parent_index is not None
        and base_snap.first_parent_index > target_snap.first_parent_index
    ):
        raise ConflictError(
            "REVERSE_DIFF_UNSUPPORTED",
            "Reverse snapshot diff (newer 'from' to older 'to') is not permitted.",
        )

    # Prefer persisted change rows when a direct sync transition exists
    persisted_count = int(
        db.scalar(
            select(func.count(StructuralChange.id)).where(
                StructuralChange.repository_id == repo.id,
                StructuralChange.base_snapshot_id == base_snap.id,
                StructuralChange.target_snapshot_id == target_snap.id,
            )
        )
        or 0
    )

    if persisted_count > 0:
        count_rows = db.execute(
            select(StructuralChange.change_kind, func.count(StructuralChange.id))
            .where(
                StructuralChange.repository_id == repo.id,
                StructuralChange.base_snapshot_id == base_snap.id,
                StructuralChange.target_snapshot_id == target_snap.id,
            )
            .group_by(StructuralChange.change_kind)
        ).all()
        counts_by_kind = {str(k): int(v) for k, v in count_rows}

        q = select(StructuralChange).where(
            StructuralChange.repository_id == repo.id,
            StructuralChange.base_snapshot_id == base_snap.id,
            StructuralChange.target_snapshot_id == target_snap.id,
        )
        cq = select(func.count(StructuralChange.id)).where(
            StructuralChange.repository_id == repo.id,
            StructuralChange.base_snapshot_id == base_snap.id,
            StructuralChange.target_snapshot_id == target_snap.id,
        )
        if change_kind is not None:
            q = q.where(StructuralChange.change_kind == change_kind)
            cq = cq.where(StructuralChange.change_kind == change_kind)
        elif not include_unchanged:
            q = q.where(StructuralChange.change_kind != "unchanged")
            cq = cq.where(StructuralChange.change_kind != "unchanged")

        total = int(db.scalar(cq) or 0)
        rows = list(
            db.scalars(
                q.order_by(
                    StructuralChange.change_kind.asc(),
                    StructuralChange.old_address.asc().nulls_first(),
                    StructuralChange.new_address.asc().nulls_first(),
                )
                .offset(offset)
                .limit(limit)
            ).all()
        )
        items = [
            StructuralChangeItem(
                change_kind=r.change_kind,
                old_symbol_version_id=r.old_symbol_version_id,
                new_symbol_version_id=r.new_symbol_version_id,
                old_address=r.old_address,
                new_address=r.new_address,
                old_file_path=r.old_file_path,
                new_file_path=r.new_file_path,
                lineage_id=(r.evidence_json or {}).get("lineage_id"),
                match_rule=r.match_rule,
                match_score=r.match_score,
                is_ambiguous=r.is_ambiguous,
                evidence=r.evidence_json or {},
            )
            for r in rows
        ]
        diff_source: Literal["persisted_generation", "computed_net", "same_snapshot_noop"] = (
            "persisted_generation"
        )
        return SnapshotDiffResponse(
            repository_id=repo.id,
            base_commit_sha=base_snap.commit_sha,
            target_commit_sha=target_snap.commit_sha,
            base_generation_seq=base_gen.generation_seq if base_gen else None,
            target_generation_seq=target_gen.generation_seq if target_gen else None,
            diff_source=diff_source,
            counts_by_kind=counts_by_kind,
            total=total,
            limit=limit,
            offset=offset,
            items=items,
        )

    # Otherwise compute deterministic net diff without double-counting intermediate edits
    old_syms, old_statuses = _snapshot_symbols_for_diff(db, base_snap.id)
    new_syms, new_statuses = _snapshot_symbols_for_diff(db, target_snap.id)
    same_chain = (
        base_snap.is_on_first_parent_chain and target_snap.is_on_first_parent_chain
    )
    resolution = resolve_lineage_and_diff(
        old_syms,
        new_syms,
        repository_id=repo.id,
        target_commit_sha=target_snap.commit_sha,
        old_file_statuses=old_statuses,
        new_file_statuses=new_statuses,
        trust_existing_lineage=same_chain,
    )
    filtered = [
        c
        for c in resolution.changes
        if (
            c.change_kind == change_kind
            if change_kind is not None
            else (include_unchanged or c.change_kind != "unchanged")
        )
    ]
    total = len(filtered)
    page = filtered[offset : offset + limit]
    items = [
        StructuralChangeItem(
            change_kind=c.change_kind,
            old_symbol_version_id=c.old_symbol.symbol_version_id if c.old_symbol else None,
            new_symbol_version_id=c.new_symbol.symbol_version_id if c.new_symbol else None,
            old_address=c.old_symbol.qualified_address if c.old_symbol else None,
            new_address=c.new_symbol.qualified_address if c.new_symbol else None,
            old_file_path=c.old_symbol.file_path if c.old_symbol else None,
            new_file_path=c.new_symbol.file_path if c.new_symbol else None,
            lineage_id=c.evidence.get("lineage_id"),
            match_rule=c.match_rule,
            match_score=c.match_score,
            is_ambiguous=c.is_ambiguous,
            evidence=c.evidence,
        )
        for c in page
    ]
    return SnapshotDiffResponse(
        repository_id=repo.id,
        base_commit_sha=base_snap.commit_sha,
        target_commit_sha=target_snap.commit_sha,
        base_generation_seq=base_gen.generation_seq if base_gen else None,
        target_generation_seq=target_gen.generation_seq if target_gen else None,
        diff_source="computed_net",
        counts_by_kind=resolution.counts_by_kind,
        total=total,
        limit=limit,
        offset=offset,
        items=items,
    )


@router.get(
    "/{repo_id}/snapshots/{commit_sha}/dynamic-memory",
    response_model=DynamicMemoryStatusResponse,
)
def get_snapshot_dynamic_memory_status(
    repo_id: uuid.UUID,
    commit_sha: str,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> DynamicMemoryStatusResponse:
    """Return authorized dynamic memory status & provenance counts for a pinned snapshot."""
    repo = _require_repo_or_404(db, ctx, repo_id, min_role=RepoRole.VIEWER)
    validated_sha = validate_commit_or_ref(commit_sha, require_exact_sha=True)
    snap = db.scalar(
        select(Snapshot).where(
            Snapshot.repository_id == repo.id,
            Snapshot.commit_sha == validated_sha.raw,
            Snapshot.state == "ready",
        )
    )
    if snap is None:
        raise NotFoundError("Snapshot not found.")
    gen = _get_snap_generation(db, repo.id, snap.id)
    if gen is None:
        raise ConflictError("GENERATION_NOT_READY", "Snapshot has no published generation.")

    rev_filters = [
        DynamicMemoryRevision.repository_id == repo.id,
        DynamicMemoryRevision.snapshot_id == snap.id,
        DynamicMemoryRevision.index_generation_id == gen.id,
        DynamicMemoryRevision.state.in_(("published", "superseded")),
    ]
    if repo.anchor_snapshot_id is not None:
        anc_snap = db.get(Snapshot, repo.anchor_snapshot_id)
        if anc_snap is not None:
            rev_filters.append(DynamicMemoryRevision.anchor_key == f"snap:{anc_snap.commit_sha}")
    rev = db.scalar(
        select(DynamicMemoryRevision)
        .where(*rev_filters)
        .order_by(DynamicMemoryRevision.revision_seq.desc())
        .limit(1)
    )
    if rev is None:
        return DynamicMemoryStatusResponse(
            repository_id=repo.id,
            commit_sha=snap.commit_sha,
            index_generation_id=gen.id,
            generation_seq=gen.generation_seq,
            status="not_ready",
        )

    reason_rows = db.execute(
        select(DynamicMemoryEntry.membership_reason, func.count())
        .where(DynamicMemoryEntry.revision_id == rev.id)
        .group_by(DynamicMemoryEntry.membership_reason)
    ).all()
    counts_by_reason = {str(r[0]): int(r[1]) for r in reason_rows}
    return DynamicMemoryStatusResponse(
        repository_id=repo.id,
        commit_sha=snap.commit_sha,
        index_generation_id=gen.id,
        generation_seq=gen.generation_seq,
        status="ready",
        revision_id=rev.id,
        revision_seq=rev.revision_seq,
        anchor_key=rev.anchor_key,
        anchor_kind=rev.anchor_kind,
        anchor_commit_sha=rev.anchor_commit_sha,
        algorithm_version=rev.algorithm_version,
        eligible_count=rev.eligible_count,
        member_count=rev.member_count,
        tombstone_count=rev.tombstone_count,
        reused_entry_count=rev.reused_entry_count,
        computed_entry_count=rev.computed_entry_count,
        reverted_count=rev.reverted_count,
        bytes_written=rev.bytes_written,
        bytes_reused=rev.bytes_reused,
        build_wall_ms=rev.build_wall_ms,
        logical_checksum_sha256=rev.logical_checksum_sha256,
        counts_by_reason=counts_by_reason,
    )


@router.delete("/{repo_id}")
def delete_repository(
    repo_id: uuid.UUID,
    confirm_name: str = Query(..., min_length=1, max_length=120),  # noqa: B008
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, object]:
    """Authorized soft-delete of a repository with active-job cancellation and audit log.

    NOTE: Retrieval/index deletion does NOT erase memorized information from previously
    trained model weights (not machine unlearning).
    """
    from datetime import UTC, datetime

    repo = _require_repo_or_404(db, ctx, repo_id, min_role=RepoRole.OWNER)
    if confirm_name.strip() != repo.name:
        raise ConflictError(
            "DELETE_CONFIRMATION_MISMATCH",
            "confirm_name must exactly match the repository name to authorize deletion.",
        )

    now = datetime.now(UTC)
    repo.deleted_at = now
    repo.ingestion_status = "deleting"

    # Cancel any queued/running jobs belonging strictly to this repository
    active_jobs = list(
        db.scalars(
            select(Job).where(
                Job.repository_id == repo.id,
                Job.status.in_(("queued", "running")),
            )
        ).all()
    )
    cancelled_job_ids: list[str] = []
    for aj in active_jobs:
        aj.cancel_requested = True
        if aj.status == JobStatus.QUEUED.value:
            aj.status = JobStatus.CANCELLED.value
            aj.progress_message = "Cancelled due to repository deletion."
            aj.finished_at = now
        cancelled_job_ids.append(str(aj.id))

    db.add(
        AuditEvent(
            actor_user_id=ctx.user.id,
            action="repository.deleted",
            resource_type="repository",
            resource_id=str(repo.id),
            repository_id=repo.id,
            outcome=AuditOutcome.ALLOW.value,
            correlation_id=_correlation_uuid(),
            metadata_json={
                "repository_name": repo.name,
                "cancelled_jobs": cancelled_job_ids,
                "artifact_disposition": "soft_deleted_blobs_retained_for_audit_and_hist_evals",
                "unlearning_claim": False,
            },
        )
    )
    db.commit()
    return {
        "repository_id": str(repo.id),
        "name": repo.name,
        "status": "deleted",
        "cancelled_job_count": len(cancelled_job_ids),
        "artifact_disposition": "soft_deleted_blobs_retained_for_audit_and_hist_evals",
        "retention_note": (
            "Repository removed from active catalog and retrieval scope. Historical "
            "content-addressed blobs remain for audit integrity until purge; deletion from "
            "retrieval does NOT erase memorized information from trained model weights."
        ),
    }
