"""Phase 01–03 PostgreSQL ORM models (forward-only migrations)."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    global_role: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        CheckConstraint("global_role IN ('user', 'admin')", name="ck_users_global_role"),
    )


class UserSession(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    user_agent_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_sessions_user_revoked", "user_id", "revoked_at"),
        Index("ix_sessions_expires_at", "expires_at"),
    )


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_origin_url: Mapped[str] = mapped_column(Text, nullable=False)
    origin_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    default_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="main")
    requested_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolved_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    license_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    allow_parametric_training: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    ingestion_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message_sanitized: Mapped[str | None] = mapped_column(String(500), nullable=True)
    parse_summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    current_generation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "index_generations.id",
            name="fk_repositories_current_generation",
            ondelete="SET NULL",
            use_alter=True,
        ),
        nullable=True,
    )
    anchor_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "snapshots.id",
            name="fk_repositories_anchor_snapshot",
            ondelete="SET NULL",
            use_alter=True,
        ),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "origin_kind IN ('https_allowlisted', 'local_fixture')",
            name="ck_repositories_origin_kind",
        ),
        CheckConstraint(
            "ingestion_status IN ('pending', 'ready', 'error', 'deleting')",
            name="ck_repositories_ingestion_status",
        ),
        Index("ix_repositories_owner_id", "owner_id"),
    )


class RepositoryMembership(Base):
    __tablename__ = "repository_memberships"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    granted_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "role IN ('viewer', 'maintainer', 'owner')",
            name="ck_repo_memberships_role",
        ),
        Index("ix_repo_memberships_user_repo", "user_id", "repository_id"),
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True
    )
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message_sanitized: Mapped[str | None] = mapped_column(String(500), nullable=True)
    correlation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "job_type IN ('platform_diagnostic', 'ingest', 'sync', 'training_run', "
            "'consolidation', 'evaluation')",
            name="ck_jobs_job_type",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_jobs_status",
        ),
        CheckConstraint("progress_pct >= 0 AND progress_pct <= 100", name="ck_jobs_progress"),
        CheckConstraint("attempt >= 0 AND max_attempts >= 1", name="ck_jobs_attempts"),
        UniqueConstraint(
            "owner_id",
            "job_type",
            "idempotency_key",
            name="uq_jobs_owner_type_idempotency",
        ),
        Index("ix_jobs_status_created", "status", "created_at"),
        Index("ix_jobs_owner_created", "owner_id", "created_at"),
        Index("ix_jobs_lease_expires", "lease_expires_at"),
    )


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="alive")
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    current_job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        CheckConstraint("status IN ('alive', 'draining', 'stopped')", name="ck_worker_status"),
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True
    )
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    correlation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint("outcome IN ('allow', 'deny', 'error')", name="ck_audit_outcome"),
        Index("ix_audit_actor_created", "actor_user_id", "created_at"),
        Index("ix_audit_action_created", "action", "created_at"),
    )


class Snapshot(Base):
    __tablename__ = "snapshots"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    tree_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    requested_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    parent_shas: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    first_parent_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    first_parent_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_on_first_parent_chain: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    base_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="SET NULL"), nullable=True
    )
    author_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    commit_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    parser_name: Mapped[str] = mapped_column(String(64), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(64), nullable=False)
    parser_config_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    parse_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="staging")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint("state IN ('staging', 'ready', 'failed')", name="ck_snapshots_state"),
        UniqueConstraint("repository_id", "commit_sha", name="uq_snapshots_repo_commit"),
        Index("ix_snapshots_repo_state", "repository_id", "state"),
        Index("ix_snapshots_repo_fp_index", "repository_id", "first_parent_index"),
    )


class SnapshotFile(Base):
    __tablename__ = "snapshot_files"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    git_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    git_blob_oid: Mapped[str | None] = mapped_column(String(40), nullable=True)
    raw_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    encoding: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    symbol_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        CheckConstraint(
            "status IN ("
            "'parsed','partial','error','excluded_binary','excluded_unsupported',"
            "'excluded_symlink','excluded_gitlink','excluded_oversized',"
            "'excluded_lfs','excluded_path','excluded_encoding'"
            ")",
            name="ck_snapshot_files_status",
        ),
        UniqueConstraint("snapshot_id", "file_path", name="uq_snapshot_files_snap_path"),
        Index("ix_snapshot_files_snap_status", "snapshot_id", "status"),
    )


class SymbolLineage(Base):
    """Repository-scoped stable lineage anchor maintained conservatively across commits."""

    __tablename__ = "symbol_lineages"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    first_seen_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    initial_address: Mapped[str] = mapped_column(Text, nullable=False)
    initial_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    origin_rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lineage_status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "initial_kind IN ('module', 'class', 'method', 'function')",
            name="ck_symbol_lineages_kind",
        ),
        CheckConstraint(
            "lineage_status IN ('active', 'ambiguous_split')",
            name="ck_symbol_lineages_status",
        ),
        Index("ix_symbol_lineages_repo", "repository_id"),
    )


class SymbolVersion(Base):
    __tablename__ = "symbol_versions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    lineage_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("symbol_lineages.id", ondelete="CASCADE"), nullable=False
    )
    parent_symbol_version_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("symbol_versions.id", ondelete="CASCADE"), nullable=True
    )
    qualified_address: Mapped[str] = mapped_column(Text, nullable=False)
    symbol_name: Mapped[str] = mapped_column(Text, nullable=False)
    symbol_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    decorator_role: Mapped[str] = mapped_column(String(32), nullable=False, default="def")
    is_async: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    start_byte: Mapped[int] = mapped_column(Integer, nullable=False)
    end_byte: Mapped[int] = mapped_column(Integer, nullable=False)
    declaration_includes_decorators: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    blob_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    body_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_ast_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    normalized_ast_nodes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    normalized_tokens_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    docstring_stripped_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signature_text: Mapped[str] = mapped_column(Text, nullable=False)
    parse_status: Mapped[str] = mapped_column(String(16), nullable=False, default="ok")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        CheckConstraint(
            "symbol_kind IN ('module', 'class', 'method', 'function')",
            name="ck_symbol_versions_kind",
        ),
        CheckConstraint("parse_status IN ('ok', 'partial')", name="ck_symbol_versions_parse"),
        CheckConstraint("start_line >= 1 AND end_line >= start_line", name="ck_sym_lines"),
        CheckConstraint("start_byte >= 0 AND end_byte >= start_byte", name="ck_sym_bytes"),
        UniqueConstraint(
            "snapshot_id", "qualified_address", name="uq_symbol_versions_snap_addr"
        ),
        Index("ix_symbol_versions_repo_snap_active", "repository_id", "snapshot_id", "is_active"),
        Index("ix_symbol_versions_parent", "snapshot_id", "parent_symbol_version_id"),
        Index("ix_symbol_versions_lineage_snap", "lineage_id", "snapshot_id"),
        Index("ix_symbol_versions_norm_ast", "snapshot_id", "normalized_ast_hash"),
    )


class StructuralEdge(Base):
    __tablename__ = "structural_edges"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    source_symbol_version_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("symbol_versions.id", ondelete="CASCADE"), nullable=False
    )
    target_symbol_version_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("symbol_versions.id", ondelete="CASCADE"), nullable=True
    )
    target_external_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    edge_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        CheckConstraint(
            "edge_kind IN ('contains', 'imports', 'inherits')",
            name="ck_structural_edges_kind",
        ),
        Index("ix_structural_edges_snap_src", "snapshot_id", "source_symbol_version_id"),
    )


class IndexGeneration(Base):
    """Immutable version-bound index generation and deterministic active-symbol manifest."""

    __tablename__ = "index_generations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    parent_generation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("index_generations.id", ondelete="SET NULL"), nullable=True
    )
    generation_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="staging")
    active_symbol_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    delta_symbol_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reused_file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reparsed_file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reused_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reparsed_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest_artifact_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trie_artifact_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tokenizer_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    intermediate_commits_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sync_job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "state IN ('staging', 'validating', 'published', 'failed', 'retired', 'superseded')",
            name="ck_index_generations_state",
        ),
        CheckConstraint("generation_seq >= 1", name="ck_index_generations_seq"),
        CheckConstraint(
            "active_symbol_count >= 0 AND delta_symbol_count >= 0",
            name="ck_index_generations_counts",
        ),
        UniqueConstraint("repository_id", "generation_seq", name="uq_index_generations_repo_seq"),
        Index("ix_index_generations_repo_snap_state", "repository_id", "snapshot_id", "state"),
    )


class StructuralChange(Base):
    """Explainable structural change record persisted per transition generation."""

    __tablename__ = "changes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    generation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("index_generations.id", ondelete="CASCADE"), nullable=True
    )
    base_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=True
    )
    target_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    change_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    old_symbol_version_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("symbol_versions.id", ondelete="CASCADE"), nullable=True
    )
    new_symbol_version_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("symbol_versions.id", ondelete="CASCADE"), nullable=True
    )
    old_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    old_file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    match_rule: Mapped[str] = mapped_column(String(64), nullable=False)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_ambiguous: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "change_kind IN ("
            "'unchanged','added','modified','moved','renamed',"
            "'moved_and_renamed','renamed_or_moved_fuzzy','deleted',"
            "'ambiguous_match','indeterminate'"
            ")",
            name="ck_changes_kind",
        ),
        CheckConstraint(
            "match_score IS NULL OR (match_score >= 0.0 AND match_score <= 1.0)",
            name="ck_changes_score_range",
        ),
        Index(
            "ix_changes_repo_base_target_kind",
            "repository_id",
            "base_snapshot_id",
            "target_snapshot_id",
            "change_kind",
        ),
        Index("ix_changes_generation", "generation_id"),
    )


class EvaluationRun(Base):
    """Persisted reproducible evaluation run manifest & status (no fabricated metrics)."""

    __tablename__ = "evaluation_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True
    )
    protocol_id: Mapped[str] = mapped_column(String(64), nullable=False)
    protocol_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    index_generation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("index_generations.id", ondelete="SET NULL"), nullable=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    model_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    split: Mapped[str] = mapped_column(String(32), nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="succeeded")
    hardware_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    raw_artifact_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_artifact_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    limitations_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "mode IN ('bm25','dense','hybrid','dsi','zero_shot_structural',"
            "'trained_stair','stratum')",
            name="ck_evaluation_runs_mode",
        ),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed','blocked')",
            name="ck_evaluation_runs_status",
        ),
        Index("ix_eval_runs_protocol_split_mode", "protocol_id", "split", "mode", "created_at"),
    )


class EvaluationMetric(Base):
    """Per-slice scalar metric attached to a persisted EvaluationRun."""

    __tablename__ = "metrics"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    evaluation_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("evaluation_runs.id", ondelete="CASCADE"), nullable=False
    )
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    slice_key: Mapped[str] = mapped_column(String(128), nullable=False)
    metric_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    ci_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    ci_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint(
            "evaluation_run_id",
            "metric_name",
            "slice_key",
            name="uq_metrics_run_name_slice",
        ),
        Index("ix_metrics_run_name", "evaluation_run_id", "metric_name"),
    )


class ModelCheckpoint(Base):
    """Registered immutable trained model/adapter checkpoint with compatibility metadata."""

    __tablename__ = "model_checkpoints"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    checkpoint_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    architecture: Mapped[str] = mapped_column(String(128), nullable=False)
    base_model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    base_model_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    license_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adapter_or_weights_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    tokenizer_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    target_format_version: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_id: Mapped[str] = mapped_column(String(128), nullable=False)
    dataset_manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    protocol_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="candidate")
    artifact_rel_path: Mapped[str] = mapped_column(Text, nullable=False)
    is_cpu_fixture_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "mode IN ('dsi','trained_stair','stratum','cpu_fixture_demo')",
            name="ck_model_checkpoints_mode",
        ),
        CheckConstraint(
            "role IN ('baseline','research_candidate','cpu_demo')",
            name="ck_model_checkpoints_role",
        ),
        CheckConstraint(
            "status IN ('candidate','verified','active','retired','failed')",
            name="ck_model_checkpoints_status",
        ),
        Index("ix_model_checkpoints_mode_status", "mode", "status"),
    )


class DynamicMemoryRevision(Base):
    """Immutable version-bound dynamic memory revision tied to one snapshot & generation."""

    __tablename__ = "dynamic_memory_revisions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    index_generation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("index_generations.id", ondelete="CASCADE"), nullable=False
    )
    parent_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("dynamic_memory_revisions.id", ondelete="SET NULL"), nullable=True
    )
    revision_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    anchor_key: Mapped[str] = mapped_column(String(128), nullable=False)
    anchor_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    anchor_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="SET NULL"), nullable=True
    )
    anchor_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    algorithm_version: Mapped[str] = mapped_column(String(48), nullable=False)
    config_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="staging")
    eligible_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tombstone_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reused_entry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    computed_entry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reverted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bytes_written: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    bytes_reused: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    build_wall_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    logical_checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "anchor_kind IN ('anchor_delta', 'cold_start')",
            name="ck_dyn_mem_rev_anchor_kind",
        ),
        CheckConstraint(
            "state IN ('staging', 'published', 'failed', 'superseded')",
            name="ck_dyn_mem_rev_state",
        ),
        CheckConstraint("revision_seq >= 1", name="ck_dyn_mem_rev_seq"),
        UniqueConstraint(
            "repository_id", "revision_seq", name="uq_dyn_mem_rev_repo_seq"
        ),
        UniqueConstraint(
            "repository_id",
            "index_generation_id",
            "anchor_key",
            "config_sha256",
            name="uq_dyn_mem_rev_repo_gen_anchor_cfg",
        ),
        Index(
            "ix_dyn_mem_rev_repo_snap_state",
            "repository_id",
            "snapshot_id",
            "state",
        ),
    )


class DynamicMemoryEntry(Base):
    """Active retrievable dynamic symbol posting entry scoped to one immutable revision."""

    __tablename__ = "dynamic_memory_entries"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("dynamic_memory_revisions.id", ondelete="CASCADE"), nullable=False
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    index_generation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("index_generations.id", ondelete="CASCADE"), nullable=False
    )
    symbol_version_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("symbol_versions.id", ondelete="CASCADE"), nullable=False
    )
    lineage_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("symbol_lineages.id", ondelete="CASCADE"), nullable=False
    )
    qualified_address: Mapped[str] = mapped_column(Text, nullable=False)
    symbol_name: Mapped[str] = mapped_column(Text, nullable=False)
    symbol_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    body_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    blob_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    membership_reason: Mapped[str] = mapped_column(String(40), nullable=False)
    change_provenance_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    doc_len: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    term_freqs_json: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    entry_payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reused_from_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("dynamic_memory_revisions.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "membership_reason IN ("
            "'added_since_anchor','modified_since_anchor',"
            "'moved_or_renamed_since_anchor','cold_start_eligible'"
            ")",
            name="ck_dyn_mem_entry_reason",
        ),
        UniqueConstraint("revision_id", "symbol_version_id", name="uq_dyn_mem_entry_rev_sv"),
        UniqueConstraint("revision_id", "qualified_address", name="uq_dyn_mem_entry_rev_addr"),
        Index("ix_dyn_mem_entry_rev_lineage", "revision_id", "lineage_id"),
    )


class DynamicMemoryTombstone(Base):
    """Non-retrievable audit tombstone for anchor symbols deleted or address-superseded."""

    __tablename__ = "dynamic_memory_tombstones"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("dynamic_memory_revisions.id", ondelete="CASCADE"), nullable=False
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    old_lineage_id: Mapped[str] = mapped_column(String(40), nullable=False)
    old_address: Mapped[str] = mapped_column(Text, nullable=False)
    tombstone_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    last_seen_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "tombstone_kind IN ('deleted_since_anchor', 'superseded_by_rename')",
            name="ck_dyn_mem_tombstone_kind",
        ),
        UniqueConstraint(
            "revision_id", "old_lineage_id", "old_address", name="uq_dyn_mem_tomb_rev_lin_addr"
        ),
        Index("ix_dyn_mem_tomb_rev", "revision_id"),
    )


class ActiveModelTuple(Base):
    """Per-scope atomic CAS serving pointer binding checkpoint, anchor, dynamic & router."""

    __tablename__ = "active_model_tuples"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    namespace_key: Mapped[str] = mapped_column(String(128), nullable=False, default="default")
    checkpoint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("model_checkpoints.id", ondelete="RESTRICT"), nullable=False
    )
    anchor_key: Mapped[str] = mapped_column(String(128), nullable=False)
    anchor_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    dynamic_config_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    router_policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    calibrator_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    previous_tuple_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("active_model_tuples.id", ondelete="SET NULL"), nullable=True
    )
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    promoted_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str] = mapped_column(String(255), nullable=False, default="initial_promotion")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint("epoch >= 1", name="ck_active_model_tuple_epoch"),
        UniqueConstraint(
            "repository_id", "namespace_key", "epoch", name="uq_active_tuple_repo_ns_epoch"
        ),
        Index(
            "ix_active_tuple_repo_ns_current",
            "repository_id",
            "namespace_key",
            "is_current",
        ),
    )


class ModelLifecycleAudit(Base):
    """Append-only lifecycle audit log for validation, promote, rollback, defer & cancel."""

    __tablename__ = "model_lifecycle_audits"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True
    )
    checkpoint_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("model_checkpoints.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    from_checkpoint_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    to_checkpoint_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint("outcome IN ('allow', 'deny', 'error')", name="ck_ml_audit_outcome"),
        Index("ix_ml_audit_repo_created", "repository_id", "created_at"),
    )


class GpuResourceLease(Base):
    """Persistent cross-process single-GPU exclusive lease fencing training vs serving."""

    __tablename__ = "gpu_resource_leases"

    resource_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    holder_id: Mapped[str] = mapped_column(String(128), nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "purpose IN ('training_run', 'consolidation', 'inference_exclusive')",
            name="ck_gpu_lease_purpose",
        ),
    )



