"""Golden unit tests for evaluation metrics, statistics, and leakage/split controls."""

import math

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


def test_ranking_metrics_golden_values_and_duplicates() -> None:
    rel = {"a", "b"}
    # Duplicate "a" must not count twice
    ranked = ["x", "a", "a", "b", "y"]
    assert recall_at_k(ranked, rel, 1) == 0.0
    assert recall_at_k(ranked, rel, 2) == 0.5
    assert recall_at_k(ranked, rel, 3) == 1.0  # unique top-3 = [x, a, b]
    assert hit_at_k(ranked, rel, 1) == 0.0
    assert hit_at_k(ranked, rel, 2) == 1.0
    assert mrr_at_k(ranked, rel, 10) == 0.5

    # Exact nDCG@3: hits at rank 2 and rank 3
    expected_dcg = (1.0 / math.log2(3)) + (1.0 / math.log2(4))
    expected_idcg = (1.0 / math.log2(2)) + (1.0 / math.log2(3))
    assert math.isclose(
        ndcg_at_k(ranked, rel, 3) or 0.0, expected_dcg / expected_idcg, rel_tol=1e-9
    )

    # No-answer returns None (never arbitrarily coerced to 0.0)
    assert recall_at_k(["x"], set(), 5) is None
    assert hit_at_k(["x"], set(), 5) is None
    assert mrr_at_k(["x"], set(), 5) is None
    assert ndcg_at_k(["x"], set(), 5) is None


def test_aggregate_and_abstention_separate_answerable_from_no_answer() -> None:
    outcomes = [
        QueryOutcome(
            query_id="q1",
            repository_slug="r",
            split="test",
            category="unchanged",
            origin="synthetic_code_verified",
            answerable=True,
            relevant_ids=frozenset({"sv1"}),
            stale_ids=frozenset({"sv_old"}),
            raw_generated_ids=("sv1", "bad_id"),
            raw_invalid_count=1,
            published_ids=("sv1",),
            published_version_violations=0,
            abstained=False,
            latency_ms=10.0,
        ),
        QueryOutcome(
            query_id="q2",
            repository_slug="r",
            split="test",
            category="modified",
            origin="synthetic_code_verified",
            answerable=True,
            relevant_ids=frozenset({"sv2"}),
            stale_ids=frozenset({"sv_old"}),
            raw_generated_ids=("sv_old",),
            raw_invalid_count=0,
            published_ids=("sv_old",),
            published_version_violations=0,
            abstained=False,
            latency_ms=30.0,
        ),
        QueryOutcome(
            query_id="q3",
            repository_slug="r",
            split="test",
            category="no_answer",
            origin="synthetic_code_verified",
            answerable=False,
            relevant_ids=frozenset(),
            published_ids=(),
            abstained=True,
            latency_ms=20.0,
        ),
    ]
    agg = aggregate_outcomes(outcomes)
    assert agg["answerable_count"] == 2
    assert agg["no_answer_count"] == 1
    assert agg["recall_at_1"] == 0.5
    assert agg["stale_retrieval_rate"] == 0.5
    assert agg["raw_invalid_identifier_rate"] == round(1 / 3, 6)
    assert agg["published_version_violations"] == 0
    assert agg["latency_p50_ms"] == 20.0

    abst = abstention_metrics(outcomes)
    assert abst["coverage"] == round(2 / 3, 6)
    assert abst["no_answer_precision"] == 1.0
    assert abst["no_answer_recall"] == 1.0
    assert abst["error_at_coverage"] == 0.5


def test_paired_bootstrap_ci_and_holm_bonferroni() -> None:
    a = [1.0, 1.0, 0.8, 0.9, 1.0, 0.95]
    b = [0.5, 0.4, 0.3, 0.5, 0.4, 0.45]
    mean_d, lo, hi = paired_bootstrap_ci(a, b, seed=2026, iterations=2000)
    assert mean_d > 0.4
    assert lo > 0.0 and hi > lo

    assert holm_bonferroni([0.01, 0.02, 0.04], alpha=0.05) == [True, True, True]
    assert holm_bonferroni([0.01, 0.04, 0.20], alpha=0.05) == [True, False, False]


def test_split_family_isolation_and_near_duplicate_detection() -> None:
    clean = [
        {
            "query_id": "1",
            "query_family_id": "f1",
            "split": "train",
            "query_text": "validate auth token signature",
        },
        {
            "query_id": "2",
            "query_family_id": "f2",
            "split": "test",
            "query_text": "parse http header encoding",
        },
    ]
    assert check_query_family_isolation(clean) == []
    assert find_near_duplicate_pairs(clean, jaccard_threshold=0.80) == []

    leaky = [
        {
            "query_id": "1",
            "query_family_id": "f1",
            "split": "train",
            "query_text": "find function that validates user token",
        },
        {
            "query_id": "2",
            "query_family_id": "f1",
            "split": "test",
            "query_text": "find function that validates user token",
        },
    ]
    assert len(check_query_family_isolation(leaky)) == 1
    dups = find_near_duplicate_pairs(leaky, jaccard_threshold=0.80)
    assert len(dups) == 1 and dups[0]["token_jaccard"] == 1.0
    assert token_jaccard("a b c", "a b c") == 1.0
    assert canonical_sha256({"b": 1, "a": 2}) == canonical_sha256({"a": 2, "b": 1})



def test_wrapper_stripped_duplicate_detection_catches_v2_rows_2_5_and_12_14() -> None:
    from stratum_core.evaluation.splits import (
        find_substantive_cross_split_duplicates,
        strip_query_wrapper,
    )

    # Exact v2 Row 2 vs Row 5 (pluggy _safe, raw Jaccard ~0.765 missed by >=0.80)
    r2_r5 = [
        {
            "query_id": "q2_00e30e322a3529e4",
            "split": "val",
            "query_text": (
                "Contract for function: ``render(obj)`` for tracing, "
                "with a failure rendered as ``name``, not raised"
            ),
            "relevant_symbol_version_ids": ["sv_a"],
        },
        {
            "query_id": "q2_74d5ab9e809f7695",
            "split": "test",
            "query_text": (
                "Find Python function implementing: ``render(obj)`` for tracing, "
                "with a failure rendered as ``name``, not raised"
            ),
            "relevant_symbol_version_ids": ["sv_b"],
        },
    ]
    assert strip_query_wrapper(r2_r5[0]["query_text"]) == strip_query_wrapper(
        r2_r5[1]["query_text"]
    )
    hits_25 = find_substantive_cross_split_duplicates(r2_r5)
    assert len(hits_25) == 1 and hits_25[0]["reason"] == "exact_substantive_match"

    # Exact v2 Row 12 vs Row 14 (httpx _same_origin, raw Jaccard ~0.650 missed by >=0.80)
    r12_r14 = [
        {
            "query_id": "q2_7f4c30e08b629c60",
            "split": "val",
            "query_text": (
                "Which symbol fulfills this contract: Return 'True' if the given URLs "
                "share the this unit this unit [params=(url, other) -> bool]"
            ),
            "relevant_symbol_version_ids": ["sv_c"],
        },
        {
            "query_id": "q2_2882ab3d39f45d5f",
            "split": "test",
            "query_text": (
                "Identify the code unit satisfying: Return 'True' if the given URLs "
                "share the this unit this unit [params=(url, other) -> bool]"
            ),
            "relevant_symbol_version_ids": ["sv_d"],
        },
    ]
    hits_1214 = find_substantive_cross_split_duplicates(
        r12_r14,
        lineage_by_sv={
            "sv_c": ("encode/httpx", "lin_same_origin", "aac753c9500e9d22"),
            "sv_d": ("encode/httpx", "lin_same_origin", "aac753c9500e9d22"),
        },
    )
    assert len(hits_1214) == 1 and hits_1214[0]["reason"] == "exact_substantive_match"
