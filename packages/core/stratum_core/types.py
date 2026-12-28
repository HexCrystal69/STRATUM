"""Shared domain enums and constants for STRATUM foundation entities."""

from enum import StrEnum


class GlobalRole(StrEnum):
    USER = "user"
    ADMIN = "admin"


class RepoRole(StrEnum):
    VIEWER = "viewer"
    MAINTAINER = "maintainer"
    OWNER = "owner"


class IngestionStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    ERROR = "error"
    DELETING = "deleting"


class JobType(StrEnum):
    PLATFORM_DIAGNOSTIC = "platform_diagnostic"
    INGEST = "ingest"
    SYNC = "sync"
    TRAINING_RUN = "training_run"
    CONSOLIDATION = "consolidation"
    EVALUATION = "evaluation"


class SnapshotState(StrEnum):
    STAGING = "staging"
    READY = "ready"
    FAILED = "failed"


class GenerationState(StrEnum):
    STAGING = "staging"
    VALIDATING = "validating"
    PUBLISHED = "published"
    FAILED = "failed"
    RETIRED = "retired"
    SUPERSEDED = "superseded"


class ChangeKind(StrEnum):
    UNCHANGED = "unchanged"
    ADDED = "added"
    MODIFIED = "modified"
    MOVED = "moved"
    RENAMED = "renamed"
    MOVED_AND_RENAMED = "moved_and_renamed"
    RENAMED_OR_MOVED_FUZZY = "renamed_or_moved_fuzzy"
    DELETED = "deleted"
    AMBIGUOUS_MATCH = "ambiguous_match"
    INDETERMINATE = "indeterminate"


class SymbolKind(StrEnum):
    MODULE = "module"
    CLASS = "class"
    METHOD = "method"
    FUNCTION = "function"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
)


class AuditOutcome(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    ERROR = "error"


class RetrievalMode(StrEnum):
    BM25 = "bm25"
    DENSE = "dense"
    HYBRID = "hybrid"
    DSI = "dsi"
    ZERO_SHOT_STRUCTURAL = "zero_shot_structural"
    TRAINED_STAIR = "trained_stair"
    STRATUM = "stratum"


PHASE04_IMPLEMENTED_MODES: frozenset[RetrievalMode] = frozenset(
    {
        RetrievalMode.BM25,
        RetrievalMode.DENSE,
        RetrievalMode.HYBRID,
        RetrievalMode.DSI,
        RetrievalMode.ZERO_SHOT_STRUCTURAL,
    }
)
