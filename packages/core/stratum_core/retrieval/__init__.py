"""STRATUM Phase 04 retrieval interfaces, shared post-validator, and baselines."""

from stratum_core.retrieval.interfaces import (
    BaseRetriever,
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
    RetrievalResponse,
    ValidatedCandidate,
)
from stratum_core.retrieval.validation import validate_candidates

__all__ = [
    "BaseRetriever",
    "CandidateDocument",
    "RawCandidate",
    "RetrievalQueryContext",
    "RetrievalResponse",
    "ValidatedCandidate",
    "validate_candidates",
]
