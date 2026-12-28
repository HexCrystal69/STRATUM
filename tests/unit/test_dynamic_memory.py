"""Unit & property tests for Phase 06 dynamic memory, cumulative deltas & fixed RRF fusion."""

from __future__ import annotations

import uuid

from stratum_core.memory.dynamic import (
    ActiveSymbolInput,
    AnchorSymbolState,
    compute_dynamic_membership,
    compute_entry_features,
    compute_logical_checksum,
    rrf_fuse_stair_and_dynamic,
    search_dynamic_entries,
    verify_rebuild_equivalence,
)
from stratum_core.retrieval.interfaces import ValidatedCandidate


def _sym(sv: str, lin: str, addr: str, body: str = "h1", sig: str = "def f():") -> ActiveSymbolInput:
    return ActiveSymbolInput(
        symbol_version_id=sv,
        lineage_id=lin,
        qualified_address=addr,
        symbol_name=addr.split("::")[-1],
        symbol_kind="function",
        file_path=addr.split("::")[0],
        body_hash=body,
        blob_sha256="a" * 64,
        signature_text=sig,
        snippet="helper docstring",
    )


def test_cumulative_anchor_delta_add_modify_rename_delete_revert() -> None:
    anchor = [
        AnchorSymbolState("ln_same", "pkg/a.py::same", "b1", "def same():"),
        AnchorSymbolState("ln_mod", "pkg/a.py::mod", "b2", "def mod():"),
        AnchorSymbolState("ln_ren", "pkg/a.py::old_name", "b3", "def old_name():"),
        AnchorSymbolState("ln_del", "pkg/a.py::gone", "b4", "def gone():"),
        AnchorSymbolState("ln_rev", "pkg/a.py::rev", "b5", "def rev():"),
    ]
    active = [
        _sym("sv_same", "ln_same", "pkg/a.py::same", "b1", "def same():"),
        _sym("sv_mod", "ln_mod", "pkg/a.py::mod", "b2_NEW", "def mod():"),
        _sym("sv_ren", "ln_ren", "pkg/b.py::new_name", "b3", "def old_name():"),
        _sym("sv_add", "ln_add", "pkg/c.py::brand_new", "b6", "def brand_new():"),
        # Exact revert to anchor state -> must exit delta membership!
        _sym("sv_rev", "ln_rev", "pkg/a.py::rev", "b5", "def rev():"),
    ]
    plan = compute_dynamic_membership(active, anchor)
    assert plan.anchor_kind == "anchor_delta"
    by_lin = {m.symbol.lineage_id: m.membership_reason for m in plan.members}
    assert by_lin == {
        "ln_mod": "modified_since_anchor",
        "ln_ren": "moved_or_renamed_since_anchor",
        "ln_add": "added_since_anchor",
    }
    assert plan.reverted_count == 2  # same + rev
    tombs = {(t.old_lineage_id, t.old_address, t.tombstone_kind) for t in plan.tombstones}
    assert ("ln_del", "pkg/a.py::gone", "deleted_since_anchor") in tombs
    assert ("ln_ren", "pkg/a.py::old_name", "superseded_by_rename") in tombs


def test_cold_start_and_empty_namespace_and_canonical_checksum() -> None:
    s1 = _sym("sv_1", "ln_1", "pkg/x.py::alpha", "b1")
    s2 = _sym("sv_2", "ln_2", "pkg/y.py::beta", "b2")
    cs = compute_dynamic_membership([s2, s1], None)
    assert cs.anchor_kind == "cold_start"
    assert [m.membership_reason for m in cs.members] == [
        "cold_start_eligible",
        "cold_start_eligible",
    ]
    # Empty namespace returns clean empty result
    empty = compute_dynamic_membership([], None)
    assert empty.members == []
    raw, trace = search_dynamic_entries([], "anything")
    assert raw == []
    assert trace["empty_reason"] == "empty_dynamic_namespace"

    # Order-independent canonical logical checksum equivalence
    f1 = compute_entry_features(s1)
    f2 = compute_entry_features(s2)
    a = [(s1.qualified_address, s1.symbol_version_id, s1.lineage_id, "added_since_anchor", f1.payload_sha256),
         (s2.qualified_address, s2.symbol_version_id, s2.lineage_id, "added_since_anchor", f2.payload_sha256)]
    b = list(reversed(a))
    eq, h1, h2 = verify_rebuild_equivalence(a, b)
    assert eq is True
    assert h1 == h2 == compute_logical_checksum(a)


def test_fixed_rrf_fusion_golden_scores_and_dedup() -> None:
    def _vc(rank: int, sv: str, addr: str, score: float, route: str) -> ValidatedCandidate:
        return ValidatedCandidate(
            rank=rank,
            symbol_version_id=sv,
            lineage_id=f"ln_{sv}",
            qualified_address=addr,
            symbol_name=addr.split("::")[-1],
            symbol_kind="function",
            file_path="p.py",
            start_line=1,
            end_line=2,
            content_hash="h" * 64,
            blob_sha256="b" * 64,
            route=route,
            score=score,
            score_type="test",
        )

    p = [_vc(1, "sv_both", "p.py::both", -0.5, "stair"), _vc(2, "sv_p", "p.py::only_p", -1.1, "stair")]
    d = [_vc(1, "sv_d", "p.py::only_d", 8.2, "dynamic"), _vc(2, "sv_both", "p.py::both", 5.1, "dynamic")]
    fused, trace = rrf_fuse_stair_and_dynamic(p, d, rrf_k0=60, top_k=5)
    assert [c.symbol_version_id_or_address for c in fused] == ["sv_both", "sv_d", "sv_p"]
    # Golden RRF score for sv_both: 1/61 + 1/62
    expected_both = round((1.0 / 61.0) + (1.0 / 62.0), 6)
    assert fused[0].score == expected_both
    assert fused[0].route == "both_rrf"
    assert fused[1].route == "dynamic_only_rrf"
    assert fused[2].route == "parametric_only_rrf"
    assert trace["fusion"] == "rrf_fixed"
    assert trace["fused_hits"] == 3
    _ = uuid.uuid4()
