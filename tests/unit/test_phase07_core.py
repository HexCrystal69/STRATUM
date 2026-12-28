"""Unit & adversarial tests for Phase 07 router, replay, consolidation, compatibility & gates."""

from __future__ import annotations

import pytest

from stratum_core.memory.consolidation import (
    ConsolidationObservedState,
    ConsolidationPolicy,
    evaluate_consolidation_trigger,
)
from stratum_core.memory.replay import (
    ReplayBudget,
    ReplayGuardError,
    ReplayItem,
    sample_stratified_replay,
)
from stratum_core.retrieval.interfaces import ValidatedCandidate
from stratum_core.retrieval.router import (
    RouterPolicy,
    extract_query_signals,
    route_adaptive_p1,
    select_router_policy_on_val,
)
from stratum_core.training.checkpoints import (
    CheckpointCompatibilitySpec,
    verify_checkpoint_compatibility,
)
from stratum_core.training.promotion import (
    PromotionCandidateMetrics,
    PromotionGateCriteria,
    evaluate_promotion_gates,
    is_valid_transition,
)


def _vc(rank: int, sv: str, addr: str, score: float, route: str) -> ValidatedCandidate:
    return ValidatedCandidate(
        rank=rank,
        symbol_version_id=sv,
        lineage_id=f"ln_{sv}",
        qualified_address=addr,
        symbol_name=addr.split("::")[-1],
        symbol_kind="method",
        file_path="pkg/a.py",
        start_line=1,
        end_line=5,
        content_hash="a" * 64,
        blob_sha256="b" * 64,
        route=route,
        score=score,
        score_type="test",
    )


def test_adaptive_router_all_actions_and_no_silent_degradation() -> None:
    pol = RouterPolicy(dyn_strong_score=5.0, dyn_strong_margin=1.5, param_abstain_lnorm=-1.5)
    d_strong = [_vc(1, "sv_rot", "pkg/t.py::rotate_token", 7.2, "dynamic_memory")]
    p_weak = [_vc(1, "sv_tok", "pkg/t.py::TokenService", -0.9, "trained_stair")]

    # Unavailable when both offline
    s_none = extract_query_signals(
        "q", dyn_available=False, dyn_member_count=0, dyn_results=[],
        param_available=False, param_results=[],
    )
    assert route_adaptive_p1(s_none, policy=pol, dyn_results=[], param_results=[]).action == "unavailable"

    # Parametric offline -> unavailable unless allow_degraded_dynamic=True!
    s_deg = extract_query_signals(
        "rotate token", dyn_available=True, dyn_member_count=9, dyn_results=d_strong,
        param_available=False, param_results=[],
    )
    assert route_adaptive_p1(s_deg, policy=pol, dyn_results=d_strong, param_results=[]).action == "unavailable"
    deg_res = route_adaptive_p1(
        s_deg, policy=pol, dyn_results=d_strong, param_results=[], allow_degraded_dynamic=True
    )
    assert deg_res.action == "degraded_dynamic_only"
    assert deg_res.degraded is True
    assert deg_res.candidates[0].symbol_version_id_or_address == "sv_rot"

    # Strong dynamic beats conflicting parametric rank-1 (fixes C2 tie without hardcoding!)
    s_dual = extract_query_signals(
        "rotate authentication token", dyn_available=True, dyn_member_count=9, dyn_results=d_strong,
        param_available=True, param_results=p_weak,
    )
    res_dual = route_adaptive_p1(s_dual, policy=pol, dyn_results=d_strong, param_results=p_weak)
    assert res_dual.action == "dual_rrf_weighted"
    assert res_dual.degraded is False
    assert res_dual.candidates[0].symbol_version_id_or_address == "sv_rot"

    # Empty dynamic + confident parametric -> parametric_only
    s_par = extract_query_signals(
        "validate token", dyn_available=True, dyn_member_count=0, dyn_results=[],
        param_available=True, param_results=p_weak,
    )
    assert route_adaptive_p1(s_par, policy=pol, dyn_results=[], param_results=p_weak).action == "parametric_only"

    # Empty dynamic + weak parametric -> abstain
    p_low = [_vc(1, "sv_x", "pkg/x.py::x", -2.5, "trained_stair")]
    s_abs = extract_query_signals(
        "quantum fluid solver", dyn_available=True, dyn_member_count=0, dyn_results=[],
        param_available=True, param_results=p_low,
    )
    assert route_adaptive_p1(s_abs, policy=pol, dyn_results=[], param_results=p_low).action == "abstain"

    # Validation selection chooses best utility deterministically
    best_pol, stats = select_router_policy_on_val(
        [
            {"signals": s_par, "dyn_results": [], "param_results": p_weak, "answerable": True, "relevant_ids": ["sv_tok"]},
            {"signals": s_abs, "dyn_results": [], "param_results": p_low, "answerable": False, "relevant_ids": []},
        ],
        [RouterPolicy(param_abstain_lnorm=-3.0), RouterPolicy(param_abstain_lnorm=-1.5)],
    )
    assert best_pol.param_abstain_lnorm == -1.5
    assert stats["val_no_answer_recall"] == 1.0


def _ri(iid: str, repo: str, split: str = "train", tokens: int = 50, **kw: object) -> ReplayItem:
    return ReplayItem(
        item_id=iid, repository_slug=repo, commit_sha="a" * 40, split=split,
        task_kind="indexing", symbol_kind="function", lineage_id=f"ln_{iid}",
        qualified_address=f"p/{iid}.py::f", prompt="p", target_address=f"p/{iid}.py::f",
        estimated_tokens=tokens, **kw,  # type: ignore[arg-type]
    )


def test_replay_sampler_stratification_budgets_and_adversarial_guards() -> None:
    pool = [
        _ri("a1", "encode/httpx", tokens=40),
        _ri("a2", "encode/httpx", tokens=40),
        _ri("b1", "pallets/click", tokens=40),
        _ri("c1", "pytest-dev/pluggy", tokens=40),
        _ri("rev", "encode/httpx", is_revoked=True),
        _ri("del", "encode/httpx", is_active=False),
        _ri("noc", "encode/httpx", allow_parametric_training=False),
    ]
    sel, audit = sample_stratified_replay(
        pool,
        budget=ReplayBudget(max_examples=3, max_tokens=150, seed=42),
        allowed_repos=frozenset({"encode/httpx", "pallets/click", "pytest-dev/pluggy"}),
    )
    assert len(sel) == 3
    assert audit["selected_tokens"] <= 150
    assert {s.repository_slug for s in sel} == {"encode/httpx", "pallets/click", "pytest-dev/pluggy"}
    assert audit["excluded_reasons"]["revoked"] == 1
    assert audit["excluded_reasons"]["inactive_deleted"] == 1
    assert audit["excluded_reasons"]["consent_disallowed"] == 1

    # Adversarial rejects
    with pytest.raises(ReplayGuardError, match="Forbidden split"):
        sample_stratified_replay([_ri("bad", "encode/httpx", split="test")], budget=ReplayBudget(), allowed_repos=frozenset({"encode/httpx"}))
    with pytest.raises(ReplayGuardError, match="Forbidden unseen repo"):
        sample_stratified_replay([_ri("bad2", "pallets/itsdangerous")], budget=ReplayBudget(), allowed_repos=frozenset({"encode/httpx", "pallets/itsdangerous"}))


def test_consolidation_trigger_compatibility_and_promotion_gates() -> None:
    pol = ConsolidationPolicy(min_dynamic_members=5, min_change_ratio=0.01)
    assert evaluate_consolidation_trigger(ConsolidationObservedState(10, 500, 0, False, True), pol).decision == "trigger"
    assert evaluate_consolidation_trigger(ConsolidationObservedState(2, 500, 0, False, True), pol).decision == "defer"
    assert evaluate_consolidation_trigger(ConsolidationObservedState(10, 500, 0, True, True), pol).decision == "defer"
    assert evaluate_consolidation_trigger(ConsolidationObservedState(10, 500, 0, False, False), pol).decision == "defer"

    base = CheckpointCompatibilitySpec("m", "r1", "t" * 64, "stratum_addr_v1", "w" * 64, False)
    assert verify_checkpoint_compatibility(base, base).compatible is True
    bad_tok = CheckpointCompatibilitySpec("m", "r1", "x" * 64, "stratum_addr_v1", "w" * 64, False)
    assert "tokenizer_sha256_mismatch" in verify_checkpoint_compatibility(bad_tok, base).mismatches
    fix_ck = CheckpointCompatibilitySpec("m", "r1", "t" * 64, "stratum_addr_v1", "w" * 64, True)
    assert "fixture_checkpoint_disallowed_for_research_scope" in verify_checkpoint_compatibility(fix_ck, base).mismatches

    g_pass = evaluate_promotion_gates(
        PromotionCandidateMetrics(True, True, 0, 0.50, 0.49, 0.40, 0.42, 40, 20),
        PromotionGateCriteria(),
    )
    assert g_pass.passed is True

    g_fail = evaluate_promotion_gates(
        PromotionCandidateMetrics(True, True, 0, 0.50, 0.40, 0.40, 0.42, 40, 20),
        PromotionGateCriteria(),
    )
    assert g_fail.passed is False
    assert any("val_retention_loss_exceeded" in r for r in g_fail.failed_reasons)

    assert is_valid_transition("verified", "active") is True
    assert is_valid_transition("retired", "active") is False
