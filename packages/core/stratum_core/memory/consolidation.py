"""Selective consolidation trigger policy & budget evaluator (Phase 07, ADR-0012).

Evaluates strictly observed runtime state & validation metrics (ZERO held-out test inputs).
Produces explicit `trigger` or `defer` decisions with auditable reasons.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

CONSOLIDATION_POLICY_VERSION = "consolidation_policy_v1"


@dataclass(frozen=True)
class ConsolidationPolicy:
    min_dynamic_members: int = 5
    min_change_ratio: float = 0.01
    max_update_steps: int = 200
    max_vram_mb: int = 12000
    require_gpu_lease_free: bool = True
    policy_version: str = CONSOLIDATION_POLICY_VERSION

    def sha256(self) -> str:
        raw = json.dumps(asdict(self), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class ConsolidationObservedState:
    dynamic_member_count: int
    eligible_symbol_count: int
    tombstone_count: int
    gpu_lease_busy: bool
    has_consented_repo: bool
    estimated_vram_mb: int = 6000


@dataclass(frozen=True)
class ConsolidationDecision:
    decision: str  # "trigger" | "defer"
    reasons: list[str]
    change_ratio: float
    policy_sha256: str
    observed: dict[str, Any]


def evaluate_consolidation_trigger(
    state: ConsolidationObservedState,
    policy: ConsolidationPolicy = ConsolidationPolicy(),
) -> ConsolidationDecision:
    """Return explicit `trigger` or `defer` decision from observed state alone."""
    change_ratio = (
        state.dynamic_member_count / state.eligible_symbol_count
        if state.eligible_symbol_count > 0
        else 0.0
    )
    reasons: list[str] = []

    if not state.has_consented_repo:
        reasons.append("repository_disallows_parametric_training")
    if policy.require_gpu_lease_free and state.gpu_lease_busy:
        reasons.append("gpu_lease_busy")
    if state.estimated_vram_mb > policy.max_vram_mb:
        reasons.append("estimated_vram_exceeds_budget")
    if state.dynamic_member_count < policy.min_dynamic_members:
        reasons.append(
            f"below_min_dynamic_members ({state.dynamic_member_count}<{policy.min_dynamic_members})"
        )
    if change_ratio < policy.min_change_ratio:
        reasons.append(
            f"below_min_change_ratio ({change_ratio:.4f}<{policy.min_change_ratio:.4f})"
        )

    if reasons:
        return ConsolidationDecision(
            decision="defer",
            reasons=reasons,
            change_ratio=round(change_ratio, 6),
            policy_sha256=policy.sha256(),
            observed=asdict(state),
        )

    return ConsolidationDecision(
        decision="trigger",
        reasons=[
            "dynamic_accumulation_threshold_met",
            "change_ratio_threshold_met",
            "resources_available",
        ],
        change_ratio=round(change_ratio, 6),
        policy_sha256=policy.sha256(),
        observed=asdict(state),
    )
