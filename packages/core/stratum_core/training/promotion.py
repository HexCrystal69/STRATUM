"""Frozen validation-only promotion gates & lifecycle state machine (Phase 07, ADR-0012).

Zero test-set peeking. Zero force-promote bypass. Failed candidates never touch active tuple.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

PROMOTION_GATE_VERSION = "promotion_gate_v1"

ALLOWED_LIFECYCLE_TRANSITIONS: dict[str, frozenset[str]] = {
    "candidate": frozenset({"verified", "failed", "retired"}),
    "verified": frozenset({"active", "failed", "retired"}),
    "active": frozenset({"retired", "verified"}),
    "failed": frozenset({"retired"}),
    "retired": frozenset(),
}


def is_valid_transition(current_status: str, target_status: str) -> bool:
    return target_status in ALLOWED_LIFECYCLE_TRANSITIONS.get(current_status, frozenset())


@dataclass(frozen=True)
class PromotionGateCriteria:
    require_checksum_verified: bool = True
    require_compatibility_match: bool = True
    require_zero_published_violations: bool = True
    max_val_retention_loss_pp: float = 5.0
    min_val_acquisition_r1_delta_pp: float = -2.0
    gate_version: str = PROMOTION_GATE_VERSION

    def sha256(self) -> str:
        raw = json.dumps(asdict(self), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class PromotionCandidateMetrics:
    checksum_verified: bool
    compatibility_match: bool
    published_violations: int
    parent_val_retention_r1: float
    candidate_val_retention_r1: float
    parent_val_acquisition_r1: float
    candidate_val_acquisition_r1: float
    val_retention_n: int
    val_acquisition_n: int


@dataclass(frozen=True)
class PromotionGateResult:
    passed: bool
    gate_version: str
    criteria_sha256: str
    checks: dict[str, dict[str, Any]]
    failed_reasons: list[str]


def evaluate_promotion_gates(
    metrics: PromotionCandidateMetrics,
    criteria: PromotionGateCriteria = PromotionGateCriteria(),
) -> PromotionGateResult:
    """Evaluate frozen validation-only acceptance criteria with full numeric transparency."""
    ret_loss_pp = round(
        (metrics.parent_val_retention_r1 - metrics.candidate_val_retention_r1) * 100.0, 4
    )
    acq_delta_pp = round(
        (metrics.candidate_val_acquisition_r1 - metrics.parent_val_acquisition_r1) * 100.0, 4
    )

    checks: dict[str, dict[str, Any]] = {}
    failed: list[str] = []

    c_sha = (not criteria.require_checksum_verified) or metrics.checksum_verified
    checks["checksum_verified"] = {"passed": c_sha, "value": metrics.checksum_verified}
    if not c_sha:
        failed.append("checksum_verification_failed")

    c_cmp = (not criteria.require_compatibility_match) or metrics.compatibility_match
    checks["compatibility_match"] = {"passed": c_cmp, "value": metrics.compatibility_match}
    if not c_cmp:
        failed.append("compatibility_mismatch")

    c_viol = (not criteria.require_zero_published_violations) or (
        metrics.published_violations == 0
    )
    checks["zero_published_violations"] = {
        "passed": c_viol,
        "value": metrics.published_violations,
        "max_allowed": 0,
    }
    if not c_viol:
        failed.append(f"published_violations_nonzero ({metrics.published_violations})")

    c_ret = ret_loss_pp <= criteria.max_val_retention_loss_pp
    checks["val_retention_loss_pp"] = {
        "passed": c_ret,
        "value_pp": ret_loss_pp,
        "max_allowed_pp": criteria.max_val_retention_loss_pp,
        "parent_r1": metrics.parent_val_retention_r1,
        "candidate_r1": metrics.candidate_val_retention_r1,
        "n": metrics.val_retention_n,
    }
    if not c_ret:
        max_ret = criteria.max_val_retention_loss_pp
        failed.append(f"val_retention_loss_exceeded ({ret_loss_pp:.2f}pp>{max_ret:.2f}pp)")

    c_acq = acq_delta_pp >= criteria.min_val_acquisition_r1_delta_pp
    checks["val_acquisition_r1_delta_pp"] = {
        "passed": c_acq,
        "value_pp": acq_delta_pp,
        "min_allowed_pp": criteria.min_val_acquisition_r1_delta_pp,
        "parent_r1": metrics.parent_val_acquisition_r1,
        "candidate_r1": metrics.candidate_val_acquisition_r1,
        "n": metrics.val_acquisition_n,
    }
    if not c_acq:
        min_acq = criteria.min_val_acquisition_r1_delta_pp
        failed.append(f"val_acquisition_below_gate ({acq_delta_pp:.2f}pp<{min_acq:.2f}pp)")

    return PromotionGateResult(
        passed=len(failed) == 0,
        gate_version=criteria.gate_version,
        criteria_sha256=criteria.sha256(),
        checks=checks,
        failed_reasons=failed,
    )
