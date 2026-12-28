"""STRATUM Phase 04 evaluation metrics, split integrity, and leakage controls."""

from stratum_core.evaluation.metrics import (
    QueryOutcome,
    abstention_metrics,
    aggregate_outcomes,
    hit_at_k,
    holm_bonferroni,
    mrr_at_k,
    ndcg_at_k,
    paired_bootstrap_ci,
    recall_at_k,
)
from stratum_core.evaluation.splits import (
    canonical_sha256,
    check_query_family_isolation,
    find_near_duplicate_pairs,
    token_jaccard,
)

__all__ = [
    "QueryOutcome",
    "abstention_metrics",
    "aggregate_outcomes",
    "canonical_sha256",
    "check_query_family_isolation",
    "find_near_duplicate_pairs",
    "hit_at_k",
    "holm_bonferroni",
    "mrr_at_k",
    "ndcg_at_k",
    "paired_bootstrap_ci",
    "recall_at_k",
    "token_jaccard",
]
