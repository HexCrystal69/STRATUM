"""B3 — Deterministic Weighted Reciprocal Rank Fusion (RRF) over B1 (BM25) + B2 (Dense)."""

from collections.abc import Sequence

from stratum_core.retrieval.interfaces import RawCandidate


def rrf_fuse_candidates(
    bm25_candidates: Sequence[RawCandidate],
    dense_candidates: Sequence[RawCandidate],
    *,
    rrf_k0: int = 60,
    w_bm25: float = 1.0,
    w_dense: float = 1.0,
    top_k: int = 10,
) -> list[RawCandidate]:
    """Fuse two ranked candidate lists via RRF without mixing raw incompatible score scales."""
    if top_k <= 0:
        return []
    scores: dict[str, float] = {}
    seen_bm25: set[str] = set()
    rank_bm25 = 0
    for cand in bm25_candidates:
        key = cand.symbol_version_id_or_address
        if key in seen_bm25:
            continue
        seen_bm25.add(key)
        rank_bm25 += 1
        scores[key] = scores.get(key, 0.0) + (w_bm25 / (rrf_k0 + rank_bm25))

    seen_dense: set[str] = set()
    rank_dense = 0
    for cand in dense_candidates:
        key = cand.symbol_version_id_or_address
        if key in seen_dense:
            continue
        seen_dense.add(key)
        rank_dense += 1
        scores[key] = scores.get(key, 0.0) + (w_dense / (rrf_k0 + rank_dense))

    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [
        RawCandidate(
            symbol_version_id_or_address=key,
            score=score,
            score_type="rrf_rank_fusion",
            route="hybrid_rrf",
        )
        for key, score in ordered[:top_k]
    ]
