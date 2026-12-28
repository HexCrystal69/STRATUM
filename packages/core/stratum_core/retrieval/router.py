"""Validation-calibrated adaptive router for STRATUM P1 (`stratum`).

Security & scientific invariants (ADR-0012):
  - Strictly query-observable + bounded runtime signals ONLY (zero gold labels, qrels,
    held-out categories, future source, or oracle target-membership checks).
  - Never directly compares uncalibrated BM25 scores against generative log-probs.
  - Combines dual paths via weighted Reciprocal Rank Fusion (`rrf_k0=60`).
  - Explicitly distinguishes `degraded_dynamic_only` (sidecar offline) and `unavailable`
    from legitimate `abstain`. Zero silent fallback or query-specific rules.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from stratum_core.retrieval.interfaces import RawCandidate, ValidatedCandidate

ROUTER_POLICY_VERSION = "router_policy_v1"
_IDENT_RE = re.compile(r"(::|[a-z][A-Z]|_[a-zA-Z0-9]|\.[a-zA-Z_])")


@dataclass(frozen=True)
class RouterPolicy:
    dyn_strong_score: float = 5.0
    dyn_strong_margin: float = 1.5
    param_abstain_lnorm: float = -1.5
    w_dynamic_dual: float = 1.5
    w_parametric_dual: float = 1.0
    rrf_k0: int = 60
    policy_version: str = ROUTER_POLICY_VERSION

    def sha256(self) -> str:
        raw = json.dumps(asdict(self), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class RouterSignals:
    query_token_count: int
    has_identifier_token: bool
    dyn_available: bool
    dyn_member_count: int
    dyn_hit_count: int
    dyn_top1_score: float
    dyn_margin: float
    param_available: bool
    param_hit_count: int
    param_top1_lnorm: float
    param_margin: float


@dataclass(frozen=True)
class AdaptiveRouteResult:
    # dynamic_only|parametric_only|dual_rrf_weighted|abstain|degraded_dynamic_only|unavailable
    action: str
    reason: str
    degraded: bool
    policy_sha256: str
    candidates: list[RawCandidate]
    branch_provenance: dict[str, dict[str, Any]]
    paths_executed: list[str]


def extract_query_signals(
    query: str,
    *,
    dyn_available: bool,
    dyn_member_count: int,
    dyn_results: Sequence[ValidatedCandidate],
    param_available: bool,
    param_results: Sequence[ValidatedCandidate],
) -> RouterSignals:
    """Compute strictly observable runtime signals from query text & branch outputs."""
    tokens = [t for t in re.split(r"\s+", query.strip()) if t]
    has_ident = bool(_IDENT_RE.search(query))

    d_top1 = float(dyn_results[0].score) if dyn_results else 0.0
    d_top2 = float(dyn_results[1].score) if len(dyn_results) > 1 else 0.0
    d_margin = (d_top1 - d_top2) if dyn_results else 0.0

    p_top1 = float(param_results[0].score) if param_results else -999.0
    p_top2 = float(param_results[1].score) if len(param_results) > 1 else -999.0
    p_margin = (p_top1 - p_top2) if len(param_results) > 1 else (1.0 if param_results else 0.0)

    return RouterSignals(
        query_token_count=len(tokens),
        has_identifier_token=has_ident,
        dyn_available=dyn_available,
        dyn_member_count=dyn_member_count,
        dyn_hit_count=len(dyn_results),
        dyn_top1_score=round(d_top1, 6),
        dyn_margin=round(d_margin, 6),
        param_available=param_available,
        param_hit_count=len(param_results),
        param_top1_lnorm=round(p_top1, 6),
        param_margin=round(p_margin, 6),
    )


def _weighted_rrf(
    parametric: Sequence[ValidatedCandidate],
    dynamic: Sequence[ValidatedCandidate],
    *,
    rrf_k0: int,
    w_param: float,
    w_dyn: float,
    top_k: int,
) -> tuple[list[RawCandidate], dict[str, dict[str, Any]]]:
    scores: dict[str, float] = {}
    addrs: dict[str, str] = {}
    prov: dict[str, dict[str, Any]] = {}

    for v in parametric:
        scores[v.symbol_version_id] = scores.get(v.symbol_version_id, 0.0) + w_param / (
            rrf_k0 + v.rank
        )
        addrs[v.symbol_version_id] = v.qualified_address
        prov.setdefault(v.symbol_version_id, {})["parametric_rank"] = v.rank
        prov[v.symbol_version_id]["parametric_score"] = v.score

    for v in dynamic:
        scores[v.symbol_version_id] = scores.get(v.symbol_version_id, 0.0) + w_dyn / (
            rrf_k0 + v.rank
        )
        addrs[v.symbol_version_id] = v.qualified_address
        prov.setdefault(v.symbol_version_id, {})["dynamic_rank"] = v.rank
        prov[v.symbol_version_id]["dynamic_score"] = v.score

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], addrs[kv[0]]))[:top_k]
    out: list[RawCandidate] = []
    for sv_id, sc in ranked:
        b = prov[sv_id]
        has_p = "parametric_rank" in b
        has_d = "dynamic_rank" in b
        route = (
            "p1_dual_rrf"
            if (has_p and has_d)
            else ("p1_parametric_rrf" if has_p else "p1_dynamic_rrf")
        )
        out.append(
            RawCandidate(
                symbol_version_id_or_address=sv_id,
                score=round(sc, 6),
                score_type="rrf_k0_60_adaptive_weighted",
                route=route,
            )
        )
    return out, {sv_id: prov[sv_id] for sv_id, _sc in ranked}


def route_adaptive_p1(
    signals: RouterSignals,
    *,
    policy: RouterPolicy,
    dyn_results: Sequence[ValidatedCandidate],
    param_results: Sequence[ValidatedCandidate],
    top_k: int = 10,
    allow_degraded_dynamic: bool = False,
) -> AdaptiveRouteResult:
    """Apply deterministic validation-calibrated adaptive routing policy (`P1`)."""
    p_sha = policy.sha256()

    # Case 1: Both branches unavailable
    if not signals.dyn_available and not signals.param_available:
        return AdaptiveRouteResult(
            action="unavailable",
            reason="both_branches_unavailable",
            degraded=True,
            policy_sha256=p_sha,
            candidates=[],
            branch_provenance={},
            paths_executed=[],
        )

    # Case 2: Parametric sidecar unavailable — never silently pretend full P1 ran!
    if not signals.param_available:
        if not allow_degraded_dynamic:
            return AdaptiveRouteResult(
                action="unavailable",
                reason="parametric_sidecar_unavailable",
                degraded=True,
                policy_sha256=p_sha,
                candidates=[],
                branch_provenance={},
                paths_executed=["dynamic_memory"],
            )
        cands = [
            RawCandidate(
                symbol_version_id_or_address=v.symbol_version_id,
                score=v.score,
                score_type=v.score_type,
                route="p1_degraded_dynamic_only",
            )
            for v in dyn_results[:top_k]
        ]
        prov = {
            v.symbol_version_id: {"dynamic_rank": v.rank, "dynamic_score": v.score}
            for v in dyn_results[:top_k]
        }
        return AdaptiveRouteResult(
            action="degraded_dynamic_only",
            reason="parametric_sidecar_unavailable_degraded_to_dynamic",
            degraded=True,
            policy_sha256=p_sha,
            candidates=cands,
            branch_provenance=prov,
            paths_executed=["dynamic_memory"],
        )

    # Case 3: Strong, high-margin dynamic memory match (fresh/changed code signal!)
    if (
        signals.dyn_hit_count > 0
        and signals.dyn_top1_score >= policy.dyn_strong_score
        and (signals.dyn_hit_count == 1 or signals.dyn_margin >= policy.dyn_strong_margin)
    ):
        cands, prov = _weighted_rrf(
            param_results,
            dyn_results,
            rrf_k0=policy.rrf_k0,
            w_param=policy.w_parametric_dual * 0.5,
            w_dyn=policy.w_dynamic_dual * 1.5,
            top_k=top_k,
        )
        return AdaptiveRouteResult(
            action="dynamic_only" if signals.param_hit_count == 0 else "dual_rrf_weighted",
            reason="strong_dynamic_match_and_margin",
            degraded=False,
            policy_sha256=p_sha,
            candidates=cands,
            branch_provenance=prov,
            paths_executed=["dynamic_memory", "parametric_stair"]
            if signals.param_hit_count > 0
            else ["dynamic_memory"],
        )

    # Case 4: Dynamic has zero hits -> rely on calibrated parametric branch or abstain
    if signals.dyn_hit_count == 0:
        if signals.param_hit_count == 0 or signals.param_top1_lnorm < policy.param_abstain_lnorm:
            return AdaptiveRouteResult(
                action="abstain",
                reason="no_dynamic_hit_and_low_parametric_confidence",
                degraded=False,
                policy_sha256=p_sha,
                candidates=[],
                branch_provenance={},
                paths_executed=["dynamic_memory", "parametric_stair"],
            )
        cands = [
            RawCandidate(
                symbol_version_id_or_address=v.symbol_version_id,
                score=v.score,
                score_type=v.score_type,
                route="p1_parametric_only",
            )
            for v in param_results[:top_k]
        ]
        prov = {
            v.symbol_version_id: {"parametric_rank": v.rank, "parametric_score": v.score}
            for v in param_results[:top_k]
        }
        return AdaptiveRouteResult(
            action="parametric_only",
            reason="empty_dynamic_hits_confident_parametric",
            degraded=False,
            policy_sha256=p_sha,
            candidates=cands,
            branch_provenance=prov,
            paths_executed=["dynamic_memory", "parametric_stair"],
        )

    # Case 5: Ambiguous dual hits -> abstain if parametric weak & dynamic weak, else weighted RRF
    if (
        signals.param_top1_lnorm < policy.param_abstain_lnorm
        and signals.dyn_top1_score < policy.dyn_strong_score
    ):
        return AdaptiveRouteResult(
            action="abstain",
            reason="both_branches_below_calibrated_threshold",
            degraded=False,
            policy_sha256=p_sha,
            candidates=[],
            branch_provenance={},
            paths_executed=["dynamic_memory", "parametric_stair"],
        )

    cands, prov = _weighted_rrf(
        param_results,
        dyn_results,
        rrf_k0=policy.rrf_k0,
        w_param=policy.w_parametric_dual,
        w_dyn=policy.w_dynamic_dual,
        top_k=top_k,
    )
    return AdaptiveRouteResult(
        action="dual_rrf_weighted",
        reason="balanced_dual_signal_weighted_rrf",
        degraded=False,
        policy_sha256=p_sha,
        candidates=cands,
        branch_provenance=prov,
        paths_executed=["dynamic_memory", "parametric_stair"],
    )


def select_router_policy_on_val(
    val_records: Sequence[dict[str, Any]],
    candidate_policies: Sequence[RouterPolicy],
) -> tuple[RouterPolicy, dict[str, Any]]:
    """Select policy STRICTLY on validation split using pre-registered utility objective.

    Objective (ADR-0012): MRR@10 + 0.25 * no_answer_recall (tie-break by policy_sha256).
    Each record contains: `signals`, `dyn_results`, `param_results`, `answerable`, `relevant_ids`.
    """
    if not candidate_policies:
        raise ValueError("candidate_policies must be non-empty.")

    best_key: tuple[float, float, float, str] | None = None
    best_policy = candidate_policies[0]
    best_stats: dict[str, Any] = {}

    for pol in candidate_policies:
        mrr_sum = 0.0
        ans_n = 0
        neg_n = 0
        neg_correct = 0
        action_counts: dict[str, int] = {}
        for r in val_records:
            res = route_adaptive_p1(
                r["signals"],
                policy=pol,
                dyn_results=r["dyn_results"],
                param_results=r["param_results"],
                top_k=10,
            )
            action_counts[res.action] = action_counts.get(res.action, 0) + 1
            pred_ids = [c.symbol_version_id_or_address for c in res.candidates]
            if r["answerable"]:
                ans_n += 1
                rel = set(r["relevant_ids"])
                rr = 0.0
                for idx, pid in enumerate(pred_ids[:10], start=1):
                    if pid in rel:
                        rr = 1.0 / idx
                        break
                mrr_sum += rr
            else:
                neg_n += 1
                if not pred_ids:
                    neg_correct += 1

        mrr = (mrr_sum / ans_n) if ans_n else 0.0
        neg_rec = (neg_correct / neg_n) if neg_n else 0.0
        utility = mrr + 0.25 * neg_rec
        key = (round(utility, 8), round(mrr, 8), round(neg_rec, 8), pol.sha256())
        if best_key is None or key > best_key:
            best_key = key
            best_policy = pol
            best_stats = {
                "utility": round(utility, 6),
                "val_mrr_at_10": round(mrr, 6),
                "val_no_answer_recall": round(neg_rec, 6),
                "val_answerable_n": ans_n,
                "val_no_answer_n": neg_n,
                "action_counts": action_counts,
                "policy_sha256": pol.sha256(),
                "policy": asdict(pol),
            }
    return best_policy, best_stats
