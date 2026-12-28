"""Phase 02–03 repository, snapshot, lineage, evidence, sync, and diff DTOs."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from stratum_api.schemas.jobs import JobResponse


class RepositoryRegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    origin_kind: Literal["https_allowlisted", "local_fixture"] = "https_allowlisted"
    origin_url: str = Field(min_length=1, max_length=512)
    commit_or_ref: str = Field(min_length=1, max_length=255)
    license_id: str | None = Field(default=None, max_length=64)
    allow_parametric_training: bool = False


class RepositorySyncRequest(BaseModel):
    commit_or_ref: str = Field(min_length=1, max_length=255)
    expected_base_sha: str | None = Field(default=None, min_length=40, max_length=40)


class RepositorySummary(BaseModel):
    id: uuid.UUID
    name: str
    origin_kind: str
    normalized_origin_url: str
    default_ref: str
    requested_ref: str | None = None
    resolved_commit_sha: str | None = None
    current_generation_id: uuid.UUID | None = None
    anchor_snapshot_id: uuid.UUID | None = None
    license_id: str | None = None
    allow_parametric_training: bool
    ingestion_status: str
    last_error_code: str | None = None
    last_error_message_sanitized: str | None = None
    parse_summary: dict[str, Any] | None = None
    created_at: datetime


class RepositoryRegisterResponse(BaseModel):
    repository: RepositorySummary
    job: JobResponse


class RepositorySyncResponse(BaseModel):
    repository: RepositorySummary
    job: JobResponse | None = None
    idempotent_noop: bool = False


class SnapshotFileOutcome(BaseModel):
    file_path: str
    status: str
    reason_code: str | None = None
    symbol_count: int
    byte_size: int
    encoding: str | None = None


class RepositoryDetailResponse(RepositorySummary):
    latest_snapshot_state: str | None = None
    latest_snapshot_tree_sha: str | None = None
    current_generation_seq: int | None = None
    current_manifest_sha256: str | None = None
    parser_name: str | None = None
    parser_version: str | None = None
    excluded_or_error_files: list[SnapshotFileOutcome] = []


class SnapshotSummary(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    commit_sha: str
    tree_sha: str
    requested_ref: str | None = None
    parent_shas: list[str]
    first_parent_sha: str | None = None
    first_parent_index: int | None = None
    is_on_first_parent_chain: bool
    state: str
    is_current: bool
    generation_id: uuid.UUID | None = None
    generation_seq: int | None = None
    generation_state: str | None = None
    manifest_sha256: str | None = None
    active_symbol_count: int
    delta_symbol_count: int
    reused_file_count: int
    reparsed_file_count: int
    intermediate_commits_skipped: int
    parse_summary: dict[str, Any]
    author_date: datetime | None = None
    commit_date: datetime | None = None
    published_at: datetime | None = None
    created_at: datetime


class SymbolStructureItem(BaseModel):
    id: str
    lineage_id: str
    parent_symbol_version_id: str | None = None
    qualified_address: str
    symbol_name: str
    symbol_kind: str
    decorator_role: str
    is_async: bool
    file_path: str
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    declaration_includes_decorators: bool
    blob_sha256: str
    body_hash: str
    normalized_ast_hash: str | None = None
    normalized_ast_nodes: int | None = None
    signature_text: str
    parse_status: str
    has_children: bool = False


class SymbolEvidenceResponse(BaseModel):
    repository_id: uuid.UUID
    commit_sha: str
    generation_id: uuid.UUID | None = None
    generation_seq: int | None = None
    symbol_version_id: str
    lineage_id: str
    qualified_address: str
    symbol_kind: str
    decorator_role: str
    file_path: str
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    declaration_includes_decorators: bool
    blob_sha256: str
    body_hash: str
    normalized_ast_hash: str | None = None
    normalized_ast_nodes: int | None = None
    source_text: str
    hash_verified: bool


class StructuralChangeItem(BaseModel):
    change_kind: str
    old_symbol_version_id: str | None = None
    new_symbol_version_id: str | None = None
    old_address: str | None = None
    new_address: str | None = None
    old_file_path: str | None = None
    new_file_path: str | None = None
    lineage_id: str | None = None
    match_rule: str
    match_score: float | None = None
    is_ambiguous: bool
    evidence: dict[str, Any]


class SnapshotDiffResponse(BaseModel):
    repository_id: uuid.UUID
    base_commit_sha: str
    target_commit_sha: str
    base_generation_seq: int | None = None
    target_generation_seq: int | None = None
    diff_source: Literal["persisted_generation", "computed_net", "same_snapshot_noop"]
    counts_by_kind: dict[str, int]
    total: int
    limit: int
    offset: int
    items: list[StructuralChangeItem]


class DynamicMemoryStatusResponse(BaseModel):
    repository_id: uuid.UUID
    commit_sha: str
    index_generation_id: uuid.UUID
    generation_seq: int | None = None
    status: Literal["ready", "not_ready", "not_configured"]
    revision_id: uuid.UUID | None = None
    revision_seq: int | None = None
    anchor_key: str | None = None
    anchor_kind: str | None = None
    anchor_commit_sha: str | None = None
    algorithm_version: str | None = None
    eligible_count: int = 0
    member_count: int = 0
    tombstone_count: int = 0
    reused_entry_count: int = 0
    computed_entry_count: int = 0
    reverted_count: int = 0
    bytes_written: int = 0
    bytes_reused: int = 0
    build_wall_ms: float | None = None
    logical_checksum_sha256: str | None = None
    counts_by_reason: dict[str, int] = Field(default_factory=dict)

