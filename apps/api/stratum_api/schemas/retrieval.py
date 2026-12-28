"""Typed Phase 04 retrieval & evaluation DTOs (OpenAPI source of truth)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

RetrievalModeLiteral = Literal[
    "bm25",
    "dense",
    "hybrid",
    "dsi",
    "zero_shot_structural",
    "trained_stair",
    "dynamic_memory",
    "stair_dynamic_prototype",
    "stratum",
]


class RetrievalModeStatus(BaseModel):
    mode: RetrievalModeLiteral
    baseline_id: str
    available: bool
    status: str
    detail: str


class RetrievalModesResponse(BaseModel):
    modes: list[RetrievalModeStatus]


class RetrievalQueryRequest(BaseModel):
    repository_id: uuid.UUID
    commit_sha: str = Field(min_length=40, max_length=40)
    query: str = Field(min_length=1, max_length=2048)
    mode: RetrievalModeLiteral = "bm25"
    top_k: int = Field(default=10, ge=1, le=50)
    allow_degraded: bool = False
    checkpoint_key: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("query")
    @classmethod
    def strip_and_reject_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Query must not contain NUL bytes.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Query must not be empty or whitespace only.")
        return cleaned


class RetrievalResultItem(BaseModel):
    rank: int
    symbol_version_id: str
    lineage_id: str
    qualified_address: str
    symbol_name: str
    symbol_kind: str
    file_path: str
    start_line: int
    end_line: int
    content_hash: str
    blob_sha256: str
    route: str
    score: float
    score_type: str
    validation_status: Literal["verified"] = "verified"


class RetrievalQueryResponse(BaseModel):
    repository_id: uuid.UUID
    resolved_commit_sha: str
    index_generation_id: uuid.UUID
    generation_seq: int | None = None
    mode: RetrievalModeLiteral
    model_id: str | None = None
    model_revision: str | None = None
    latency_ms: float
    abstained: bool
    abstention_reason: str | None = None
    rejected_count: int
    rejection_reasons: dict[str, int]
    raw_candidate_count: int
    raw_invalid_count: int
    results: list[RetrievalResultItem]
    trace: dict[str, Any]


class EvaluationMetricItem(BaseModel):
    metric_name: str
    slice_key: str
    metric_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    sample_count: int


class EvaluationRunSummary(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    protocol_id: str
    protocol_sha256: str
    dataset_manifest_sha256: str
    mode: str
    model_id: str | None = None
    model_revision: str | None = None
    split: str
    seed: int
    status: str
    raw_artifact_sha256: str | None = None
    limitations_note: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class EvaluationRunDetail(EvaluationRunSummary):
    hardware_json: dict[str, Any]
    config_json: dict[str, Any]
    metrics: list[EvaluationMetricItem]


class EvaluationCreateRequest(BaseModel):
    repository_id: uuid.UUID
    commit_sha: str = Field(min_length=40, max_length=40)
    protocol_id: Literal["fixture_smoke_v1"] = "fixture_smoke_v1"
    mode: RetrievalModeLiteral = "bm25"
    checkpoint_key: str | None = Field(default=None, min_length=1, max_length=128)
    seed: int = Field(default=42, ge=0, le=100000)
    top_k: int = Field(default=10, ge=1, le=20)
    allow_degraded: bool = False


class EvaluationEnqueueResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    protocol_id: str
    repository_id: uuid.UUID
    commit_sha: str
    mode: str
    seed: int
    checkpoint_key: str | None = None
