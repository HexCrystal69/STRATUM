"""Method-agnostic retrieval contracts binding every query to one immutable snapshot."""

import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class CandidateDocument:
    """Common snapshot-scoped symbol candidate representation shared across B1–B5."""

    repository_id: uuid.UUID
    commit_sha: str
    index_generation_id: uuid.UUID
    symbol_version_id: str
    lineage_id: str
    qualified_address: str
    symbol_name: str
    symbol_kind: str
    file_path: str
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    blob_sha256: str
    body_hash: str
    signature_text: str
    docstring_or_snippet: str = ""
    parent_address: str | None = None
    is_active: bool = True

    def lexical_text(self) -> str:
        """Concatenate authorized non-sensitive structural fields for lexical indexing."""
        return " ".join(
            p
            for p in (
                self.symbol_name,
                self.qualified_address,
                self.signature_text,
                self.file_path,
                self.symbol_kind,
                self.docstring_or_snippet,
            )
            if p
        )

    def embedding_text(self) -> str:
        """Structured text representation passed to B2 dense encoder."""
        parts = [
            f"{self.symbol_kind} {self.symbol_name}",
            f"path: {self.file_path}",
            f"address: {self.qualified_address}",
            f"signature: {self.signature_text}",
        ]
        if self.docstring_or_snippet:
            parts.append(self.docstring_or_snippet[:800])
        return "\n".join(parts)


@dataclass(frozen=True)
class RetrievalQueryContext:
    repository_id: uuid.UUID
    commit_sha: str
    index_generation_id: uuid.UUID
    query: str
    mode: str
    top_k: int = 10
    abstain_threshold: float | None = None


@dataclass(frozen=True)
class RawCandidate:
    """Unvalidated candidate produced directly by a retriever leg."""

    symbol_version_id_or_address: str
    score: float
    score_type: str
    route: str
    is_opaque_id: bool = False


@dataclass(frozen=True)
class ValidatedCandidate:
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
    validation_status: str = "verified"


@dataclass(frozen=True)
class RetrievalResponse:
    repository_id: uuid.UUID
    resolved_commit_sha: str
    index_generation_id: uuid.UUID
    mode: str
    model_id: str | None
    model_revision: str | None
    latency_ms: float
    abstained: bool
    abstention_reason: str | None
    rejected_count: int
    rejection_reasons: dict[str, int]
    raw_candidate_count: int
    raw_invalid_count: int
    results: list[ValidatedCandidate]
    trace: dict[str, Any] = field(default_factory=dict)


class BaseRetriever(Protocol):
    mode: str

    def retrieve_raw(
        self,
        ctx: RetrievalQueryContext,
    ) -> tuple[list[RawCandidate], dict[str, Any]]: ...
