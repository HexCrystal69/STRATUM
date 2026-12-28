"""Independently verifiable retrieval evaluation metrics and statistical helpers."""

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass, field


def _dedupe_ranked(ranked_ids: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for rid in ranked_ids:
        if rid not in seen:
            seen.add(rid)
            out.append(rid)
    return out


def recall_at_k(ranked_ids: Sequence[str], relevant_ids: set[str], k: int) -> float | None:
    """Fraction of relevant IDs found in top-k unique ranked IDs. None if no relevant IDs."""
    if not relevant_ids or k <= 0:
        return None
    top = set(_dedupe_ranked(ranked_ids)[:k])
    return len(top & relevant_ids) / len(relevant_ids)


def hit_at_k(ranked_ids: Sequence[str], relevant_ids: set[str], k: int) -> float | None:
    """1.0 if at least one relevant ID appears in top-k unique ranked IDs, else 0.0."""
    if not relevant_ids or k <= 0:
        return None
    top = set(_dedupe_ranked(ranked_ids)[:k])
    return 1.0 if (top & relevant_ids) else 0.0


def mrr_at_k(ranked_ids: Sequence[str], relevant_ids: set[str], k: int = 10) -> float | None:
    """Reciprocal rank of the first relevant ID within top-k unique ranked IDs."""
    if not relevant_ids or k <= 0:
        return None
    for rank_idx, rid in enumerate(_dedupe_ranked(ranked_ids)[:k], start=1):
        if rid in relevant_ids:
            return 1.0 / rank_idx
    return 0.0


def ndcg_at_k(ranked_ids: Sequence[str], relevant_ids: set[str], k: int = 10) -> float | None:
    """Binary-relevance normalized DCG@k over unique ranked IDs."""
    if not relevant_ids or k <= 0:
        return None
    top = _dedupe_ranked(ranked_ids)[:k]
    dcg = 0.0
    for idx, rid in enumerate(top, start=1):
        if rid in relevant_ids:
            dcg += 1.0 / math.log2(idx + 1)
    ideal_hits = min(len(relevant_ids), k)
    idcg = sum(1.0 / math.log2(idx + 1) for idx in range(1, ideal_hits + 1))
    return (dcg / idcg) if idcg > 0.0 else 0.0


@dataclass(frozen=True)
class QueryOutcome:
    query_id: str
    repository_slug: str
    split: str
    category: str
    origin: str
    answerable: bool
    relevant_ids: frozenset[str]
    stale_ids: frozenset[str] = field(default_factory=frozenset)
    raw_generated_ids: tuple[str, ...] = ()
    raw_invalid_count: int = 0
    published_ids: tuple[str, ...] = ()
    published_version_violations: int = 0
    abstained: bool = False
    latency_ms: float = 0.0


def abstention_metrics(outcomes: Sequence[QueryOutcome]) -> dict[str, float | int | None]:
    """Compute coverage, no-answer precision/recall, and selective error at coverage."""
    total = len(outcomes)
    if total == 0:
        return {
            "total": 0,
            "coverage": None,
            "no_answer_precision": None,
            "no_answer_recall": None,
            "error_at_coverage": None,
        }
    answered = [o for o in outcomes if not o.abstained]
    abstained_list = [o for o in outcomes if o.abstained]
    coverage = len(answered) / total

    no_ans_total = sum(1 for o in outcomes if not o.answerable)
    no_ans_abstained = sum(1 for o in abstained_list if not o.answerable)
    na_precision = (no_ans_abstained / len(abstained_list)) if abstained_list else None
    na_recall = (no_ans_abstained / no_ans_total) if no_ans_total > 0 else None

    if answered:
        errors = 0
        for o in answered:
            if not o.answerable:
                errors += 1
            else:
                h1 = hit_at_k(o.published_ids, set(o.relevant_ids), 1)
                if h1 != 1.0:
                    errors += 1
        err_at_cov: float | None = errors / len(answered)
    else:
        err_at_cov = None

    return {
        "total": total,
        "coverage": round(coverage, 6),
        "no_answer_precision": round(na_precision, 6) if na_precision is not None else None,
        "no_answer_recall": round(na_recall, 6) if na_recall is not None else None,
        "error_at_coverage": round(err_at_cov, 6) if err_at_cov is not None else None,
    }


def _percentile(values: Sequence[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    pos = (len(ordered) - 1) * (pct / 100.0)
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return round(ordered[low], 4)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (pos - low), 4)


def aggregate_outcomes(outcomes: Sequence[QueryOutcome]) -> dict[str, float | int | None]:
    """Compute macro ranking, version-consistency, abstention, and latency metrics.

    Strictly separates answerable ranking metrics from true no-answer queries.
    """
    answerable = [o for o in outcomes if o.answerable and len(o.relevant_ids) > 0]
    r1: list[float] = []
    r5: list[float] = []
    r10: list[float] = []
    h1: list[float] = []
    h5: list[float] = []
    h10: list[float] = []
    mrr10: list[float] = []
    ndcg10: list[float] = []
    stale_hits = 0

    for o in answerable:
        rel = set(o.relevant_ids)
        v1 = recall_at_k(o.published_ids, rel, 1)
        v5 = recall_at_k(o.published_ids, rel, 5)
        v10 = recall_at_k(o.published_ids, rel, 10)
        hv1 = hit_at_k(o.published_ids, rel, 1)
        hv5 = hit_at_k(o.published_ids, rel, 5)
        hv10 = hit_at_k(o.published_ids, rel, 10)
        mv = mrr_at_k(o.published_ids, rel, 10)
        nv = ndcg_at_k(o.published_ids, rel, 10)
        if v1 is not None:
            r1.append(v1)
        if v5 is not None:
            r5.append(v5)
        if v10 is not None:
            r10.append(v10)
        if hv1 is not None:
            h1.append(hv1)
        if hv5 is not None:
            h5.append(hv5)
        if hv10 is not None:
            h10.append(hv10)
        if mv is not None:
            mrr10.append(mv)
        if nv is not None:
            ndcg10.append(nv)
        if o.stale_ids and any(pid in o.stale_ids for pid in _dedupe_ranked(o.published_ids)[:10]):
            stale_hits += 1

    raw_gen_total = sum(len(o.raw_generated_ids) for o in outcomes)
    raw_invalid_total = sum(o.raw_invalid_count for o in outcomes)
    pub_violations = sum(o.published_version_violations for o in outcomes)
    latencies = [o.latency_ms for o in outcomes]
    abst = abstention_metrics(outcomes)

    def _mean(xs: list[float]) -> float | None:
        return round(sum(xs) / len(xs), 6) if xs else None

    return {
        "query_count": len(outcomes),
        "answerable_count": len(answerable),
        "no_answer_count": sum(1 for o in outcomes if not o.answerable),
        "recall_at_1": _mean(r1),
        "recall_at_5": _mean(r5),
        "recall_at_10": _mean(r10),
        "hit_at_1": _mean(h1),
        "hit_at_5": _mean(h5),
        "hit_at_10": _mean(h10),
        "mrr_at_10": _mean(mrr10),
        "ndcg_at_10": _mean(ndcg10),
        "raw_invalid_identifier_rate": (
            round(raw_invalid_total / raw_gen_total, 6) if raw_gen_total > 0 else None
        ),
        "published_version_violations": pub_violations,
        "stale_retrieval_rate": (
            round(stale_hits / len(answerable), 6) if answerable else None
        ),
        "coverage": abst["coverage"],
        "no_answer_precision": abst["no_answer_precision"],
        "no_answer_recall": abst["no_answer_recall"],
        "error_at_coverage": abst["error_at_coverage"],
        "latency_p50_ms": _percentile(latencies, 50.0),
        "latency_p95_ms": _percentile(latencies, 95.0),
    }


def paired_bootstrap_ci(
    values_a: Sequence[float],
    values_b: Sequence[float],
    *,
    seed: int = 2026,
    iterations: int = 10_000,
    confidence: float = 0.95,
) -> tuple[float, float, float]:
    """Return (mean_diff, ci_low, ci_high) for paired delta (A - B)."""
    n = len(values_a)
    if n != len(values_b) or n == 0:
        raise ValueError("Paired bootstrap requires equal non-empty sequences.")
    diffs = [a - b for a, b in zip(values_a, values_b, strict=True)]
    mean_diff = sum(diffs) / n
    rng = random.Random(seed)  # noqa: S311
    samples: list[float] = []
    for _ in range(iterations):
        s = sum(diffs[rng.randrange(n)] for _ in range(n)) / n
        samples.append(s)
    samples.sort()
    alpha = (1.0 - confidence) / 2.0
    lo_idx = max(0, int(alpha * iterations))
    hi_idx = min(iterations - 1, int((1.0 - alpha) * iterations))
    return round(mean_diff, 6), round(samples[lo_idx], 6), round(samples[hi_idx], 6)


def holm_bonferroni(p_values: Sequence[float], alpha: float = 0.05) -> list[bool]:
    """Return rejection booleans under Holm-Bonferroni step-down correction."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    rejected = [False] * m
    for rank_idx, (orig_idx, p) in enumerate(indexed):
        threshold = alpha / (m - rank_idx)
        if p <= threshold:
            rejected[orig_idx] = True
        else:
            break
    return rejected
