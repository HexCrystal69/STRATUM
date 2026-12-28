"""Conservative deterministic symbol lineage matching and structural change classification.

Design rules (per ADR-0002 & ADR-0008):
- False continuity is worse than a split lineage.
- Ordered passes:
  1. Exact qualified_address + exact body_hash + same kind -> unchanged
  2. Exact qualified_address + same kind (excluding colliding #role-n sibling groups
     with multiple unmatched siblings sharing the same base address) -> modified
  3. Unique 1-to-1 normalized_ast_hash match (>= min_ast_nodes, or non-empty module
     exact body_hash) -> moved / renamed / moved_and_renamed / reordered duplicate moved
  4. Conservative fuzzy Jaccard (>= tau_match, margin >= tau_margin in BOTH directions,
     >= min_ast_nodes) -> renamed_or_moved_fuzzy; ties/near-ties/trivial swaps emit
     explicit ambiguous_match records with NEW lineage_ids
  5. Unmatched old symbols: indeterminate if target file coverage is incomplete
     (partial/error/excluded_*), otherwise deleted
  6. Unmatched new symbols: added with fresh lineage_id
- Raw match_score values are uncalibrated structural overlap ratios, never probabilities.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from stratum_core.structure.identifiers import make_initial_lineage_id

_INSUFFICIENT_COVERAGE_STATUSES = frozenset(
    {
        "partial",
        "error",
        "excluded_oversized",
        "excluded_encoding",
        "excluded_binary",
        "excluded_lfs",
    }
)


@dataclass(frozen=True)
class SymbolSnapshotRecord:
    symbol_version_id: str
    lineage_id: str
    qualified_address: str
    symbol_name: str
    symbol_kind: str
    file_path: str
    decorator_role: str
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    blob_sha256: str
    body_hash: str
    normalized_ast_hash: str | None = None
    normalized_ast_nodes: int = 0
    normalized_tokens: tuple[str, ...] = ()
    docstring_stripped_hash: str | None = None
    parse_status: str = "ok"


@dataclass(frozen=True)
class ChangeRecord:
    change_kind: str
    old_symbol: SymbolSnapshotRecord | None
    new_symbol: SymbolSnapshotRecord | None
    match_rule: str
    match_score: float | None
    is_ambiguous: bool
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LineageResolutionResult:
    changes: list[ChangeRecord]
    assigned_lineages: dict[str, str]  # new_symbol_version_id -> lineage_id
    lineage_origins: dict[str, tuple[str, str]]  # new_lineage_id -> (origin_rule, lineage_status)
    counts_by_kind: dict[str, int]


def _base_address(qualified_address: str) -> str:
    return qualified_address.split("#", 1)[0]


def _is_disambiguated(qualified_address: str) -> bool:
    return "#" in qualified_address


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a and not b:
        return 0.0
    union = len(a | b)
    if union == 0:
        return 0.0
    return len(a & b) / union


def _classify_relocation(old_s: SymbolSnapshotRecord, new_s: SymbolSnapshotRecord) -> str:
    if old_s.symbol_kind == "module":
        return "moved"
    file_changed = old_s.file_path != new_s.file_path
    name_changed = old_s.symbol_name != new_s.symbol_name
    if file_changed and name_changed:
        return "moved_and_renamed"
    if file_changed:
        return "moved"
    if name_changed:
        return "renamed"
    # Same file & same name (e.g., disambiguated #def-1 reordered to #def-2)
    return "moved"


def resolve_lineage_and_diff(
    old_symbols: Sequence[SymbolSnapshotRecord],
    new_symbols: Sequence[SymbolSnapshotRecord],
    *,
    repository_id: uuid.UUID,
    target_commit_sha: str,
    old_file_statuses: Mapping[str, str] | None = None,
    new_file_statuses: Mapping[str, str] | None = None,
    min_ast_nodes: int = 5,
    tau_match: float = 0.85,
    tau_margin: float = 0.15,
    trust_existing_lineage: bool = False,
) -> LineageResolutionResult:
    """Deterministically match old -> new symbols and classify changes conservatively.

    Order-independent: sorts inputs canonically before running passes so shuffled input
    produces byte-identical decisions, lineages, and change records.
    """
    old_sorted = sorted(old_symbols, key=lambda s: s.qualified_address)
    new_sorted = sorted(new_symbols, key=lambda s: s.qualified_address)
    old_by_addr = {s.qualified_address: s for s in old_sorted}
    new_by_addr = {s.qualified_address: s for s in new_sorted}
    new_statuses = dict(new_file_statuses or {})
    _ = old_file_statuses  # reserved for cross-status audits

    unmatched_old: set[str] = {s.qualified_address for s in old_sorted}
    unmatched_new: set[str] = {s.qualified_address for s in new_sorted}
    changes: list[ChangeRecord] = []
    assigned_lineages: dict[str, str] = {}
    lineage_origins: dict[str, tuple[str, str]] = {}

    def _link(
        old_s: SymbolSnapshotRecord,
        new_s: SymbolSnapshotRecord,
        kind: str,
        rule: str,
        score: float | None,
        extra_ev: dict[str, Any] | None = None,
    ) -> None:
        assigned_lineages[new_s.symbol_version_id] = old_s.lineage_id
        ev: dict[str, Any] = {
            "lineage_id": old_s.lineage_id,
            "lineage_preserved": True,
            "old_lines": [old_s.start_line, old_s.end_line],
            "new_lines": [new_s.start_line, new_s.end_line],
        }
        flags: list[str] = []
        if old_s.start_line != new_s.start_line or old_s.end_line != new_s.end_line:
            flags.append("line_shifted")
        if old_s.body_hash != new_s.body_hash:
            flags.append("body_changed")
        if flags:
            ev["flags"] = flags
        if extra_ev:
            ev.update(extra_ev)
        changes.append(
            ChangeRecord(
                change_kind=kind,
                old_symbol=old_s,
                new_symbol=new_s,
                match_rule=rule,
                match_score=score,
                is_ambiguous=False,
                evidence=ev,
            )
        )
        unmatched_old.discard(old_s.qualified_address)
        unmatched_new.discard(new_s.qualified_address)

    # Pass 0 (optional, for net diff on same first-parent chain): proven shared lineage_id
    if trust_existing_lineage:
        old_by_ln: dict[str, list[SymbolSnapshotRecord]] = {}
        new_by_ln: dict[str, list[SymbolSnapshotRecord]] = {}
        for s in old_sorted:
            old_by_ln.setdefault(s.lineage_id, []).append(s)
        for s in new_sorted:
            new_by_ln.setdefault(s.lineage_id, []).append(s)
        for ln_id in sorted(set(old_by_ln) & set(new_by_ln)):
            os_list = old_by_ln[ln_id]
            ns_list = new_by_ln[ln_id]
            if len(os_list) != 1 or len(ns_list) != 1:
                continue
            old_s, new_s = os_list[0], ns_list[0]
            if old_s.qualified_address == new_s.qualified_address:
                if old_s.body_hash == new_s.body_hash:
                    _link(old_s, new_s, "unchanged", "shared_lineage_exact", 1.0)
                else:
                    _link(old_s, new_s, "modified", "shared_lineage_modified", 1.0)
            else:
                kind = _classify_relocation(old_s, new_s)
                _link(old_s, new_s, kind, "shared_lineage_relocated", 1.0)

    # Pass 1: Exact qualified_address + exact body_hash + same symbol_kind
    for addr in sorted(unmatched_old & unmatched_new):
        old_s = old_by_addr[addr]
        new_s = new_by_addr[addr]
        if old_s.symbol_kind == new_s.symbol_kind and old_s.body_hash == new_s.body_hash:
            _link(old_s, new_s, "unchanged", "exact_addr_body", 1.0)

    # Pass 2: Exact qualified_address + same symbol_kind (modified)
    # Guard: skip colliding #role-n siblings when >1 unmatched sibling shares base_address
    old_base_counts: dict[tuple[str, str], int] = {}
    for addr in unmatched_old:
        s = old_by_addr[addr]
        key = (_base_address(addr), s.symbol_kind)
        old_base_counts[key] = old_base_counts.get(key, 0) + 1
    new_base_counts: dict[tuple[str, str], int] = {}
    for addr in unmatched_new:
        s = new_by_addr[addr]
        key = (_base_address(addr), s.symbol_kind)
        new_base_counts[key] = new_base_counts.get(key, 0) + 1

    for addr in sorted(unmatched_old & unmatched_new):
        old_s = old_by_addr[addr]
        new_s = new_by_addr[addr]
        if old_s.symbol_kind != new_s.symbol_kind:
            continue
        base_key = (_base_address(addr), old_s.symbol_kind)
        if _is_disambiguated(addr) and (
            old_base_counts.get(base_key, 0) > 1 or new_base_counts.get(base_key, 0) > 1
        ):
            # Defer to content matching so reordered duplicates do not swap lineages
            continue
        _link(old_s, new_s, "modified", "exact_addr_kind", 1.0)

    # Pass 3: Strictly unique 1-to-1 normalized_ast_hash match (or non-empty module exact bytes)
    def _norm_key(s: SymbolSnapshotRecord) -> tuple[str, str] | None:
        if s.symbol_kind == "module":
            # Modules match across move only on identical non-empty raw bytes
            if s.end_byte > s.start_byte:
                return ("module", s.body_hash)
            return None
        if s.normalized_ast_hash and s.normalized_ast_nodes >= min_ast_nodes:
            return (s.symbol_kind, s.normalized_ast_hash)
        return None

    old_by_norm: dict[tuple[str, str], list[SymbolSnapshotRecord]] = {}
    new_by_norm: dict[tuple[str, str], list[SymbolSnapshotRecord]] = {}
    for addr in sorted(unmatched_old):
        s = old_by_addr[addr]
        nk = _norm_key(s)
        if nk is not None:
            old_by_norm.setdefault(nk, []).append(s)
    for addr in sorted(unmatched_new):
        s = new_by_addr[addr]
        nk = _norm_key(s)
        if nk is not None:
            new_by_norm.setdefault(nk, []).append(s)

    ambiguous_old_addrs: set[str] = set()
    ambiguous_new_addrs: set[str] = set()

    for nk in sorted(set(old_by_norm) & set(new_by_norm)):
        os_list = old_by_norm[nk]
        ns_list = new_by_norm[nk]
        if len(os_list) == 1 and len(ns_list) == 1:
            old_s, new_s = os_list[0], ns_list[0]
            kind = _classify_relocation(old_s, new_s)
            extra: dict[str, Any] = {"ast_nodes": new_s.normalized_ast_nodes}
            if (
                old_s.file_path == new_s.file_path
                and old_s.symbol_name == new_s.symbol_name
                and old_s.qualified_address != new_s.qualified_address
            ):
                extra["reordered_duplicate"] = True
            _link(old_s, new_s, kind, "unique_norm_ast", 1.0, extra_ev=extra)
        else:
            # Multi-to-multi identical non-trivial bodies -> explicit ambiguous_match
            old_addrs = [s.qualified_address for s in os_list]
            new_addrs = [s.qualified_address for s in ns_list]
            for s in os_list:
                ambiguous_old_addrs.add(s.qualified_address)
            for s in ns_list:
                ambiguous_new_addrs.add(s.qualified_address)
            for old_s in os_list:
                unmatched_old.discard(old_s.qualified_address)
                changes.append(
                    ChangeRecord(
                        change_kind="ambiguous_match",
                        old_symbol=old_s,
                        new_symbol=None,
                        match_rule="ambiguous_multi_norm_ast",
                        match_score=1.0,
                        is_ambiguous=True,
                        evidence={
                            "lineage_preserved": False,
                            "candidate_old_addresses": old_addrs,
                            "candidate_new_addresses": new_addrs,
                            "reason": "non_unique_normalized_ast",
                        },
                    )
                )
            for new_s in ns_list:
                unmatched_new.discard(new_s.qualified_address)
                ln_id = make_initial_lineage_id(
                    repository_id, target_commit_sha, new_s.qualified_address, salt="ambig"
                )
                assigned_lineages[new_s.symbol_version_id] = ln_id
                lineage_origins[ln_id] = ("ambiguous_match_split", "ambiguous_split")
                changes.append(
                    ChangeRecord(
                        change_kind="ambiguous_match",
                        old_symbol=None,
                        new_symbol=new_s,
                        match_rule="ambiguous_multi_norm_ast",
                        match_score=1.0,
                        is_ambiguous=True,
                        evidence={
                            "lineage_id": ln_id,
                            "lineage_preserved": False,
                            "candidate_old_addresses": old_addrs,
                            "candidate_new_addresses": new_addrs,
                            "reason": "non_unique_normalized_ast",
                        },
                    )
                )

    # Pass 4: Conservative fuzzy Jaccard (same kind, >= min_ast_nodes) + trivial ambiguity detection
    old_triv: dict[tuple[str, str, str], list[SymbolSnapshotRecord]] = {}
    new_triv: dict[tuple[str, str, str], list[SymbolSnapshotRecord]] = {}
    for addr in sorted(unmatched_old):
        s = old_by_addr[addr]
        if (
            s.symbol_kind != "module"
            and s.normalized_ast_hash
            and s.normalized_ast_nodes < min_ast_nodes
        ):
            old_triv.setdefault((s.file_path, s.symbol_kind, s.normalized_ast_hash), []).append(s)
    for addr in sorted(unmatched_new):
        s = new_by_addr[addr]
        if (
            s.symbol_kind != "module"
            and s.normalized_ast_hash
            and s.normalized_ast_nodes < min_ast_nodes
        ):
            new_triv.setdefault((s.file_path, s.symbol_kind, s.normalized_ast_hash), []).append(s)

    # Flag trivial identical-shape swaps/renames in the same file explicitly as ambiguous_match
    for tkey in sorted(set(old_triv) & set(new_triv)):
        os_list = old_triv[tkey]
        ns_list = new_triv[tkey]
        old_addrs = [s.qualified_address for s in os_list]
        new_addrs = [s.qualified_address for s in ns_list]
        for old_s in os_list:
            unmatched_old.discard(old_s.qualified_address)
            changes.append(
                ChangeRecord(
                    change_kind="ambiguous_match",
                    old_symbol=old_s,
                    new_symbol=None,
                    match_rule="ambiguous_trivial_body",
                    match_score=None,
                    is_ambiguous=True,
                    evidence={
                        "lineage_preserved": False,
                        "candidate_old_addresses": old_addrs,
                        "candidate_new_addresses": new_addrs,
                        "reason": "trivial_ast_below_threshold",
                        "min_ast_nodes": min_ast_nodes,
                    },
                )
            )
        for new_s in ns_list:
            unmatched_new.discard(new_s.qualified_address)
            ln_id = make_initial_lineage_id(
                repository_id, target_commit_sha, new_s.qualified_address, salt="ambig"
            )
            assigned_lineages[new_s.symbol_version_id] = ln_id
            lineage_origins[ln_id] = ("ambiguous_match_split", "ambiguous_split")
            changes.append(
                ChangeRecord(
                    change_kind="ambiguous_match",
                    old_symbol=None,
                    new_symbol=new_s,
                    match_rule="ambiguous_trivial_body",
                    match_score=None,
                    is_ambiguous=True,
                    evidence={
                        "lineage_id": ln_id,
                        "lineage_preserved": False,
                        "candidate_old_addresses": old_addrs,
                        "candidate_new_addresses": new_addrs,
                        "reason": "trivial_ast_below_threshold",
                        "min_ast_nodes": min_ast_nodes,
                    },
                )
            )

    # Fuzzy matching on remaining non-trivial symbols
    fuzzy_old = [
        old_by_addr[a]
        for a in sorted(unmatched_old)
        if old_by_addr[a].symbol_kind != "module"
        and old_by_addr[a].normalized_ast_nodes >= min_ast_nodes
        and len(old_by_addr[a].normalized_tokens) > 0
    ]
    fuzzy_new = [
        new_by_addr[a]
        for a in sorted(unmatched_new)
        if new_by_addr[a].symbol_kind != "module"
        and new_by_addr[a].normalized_ast_nodes >= min_ast_nodes
        and len(new_by_addr[a].normalized_tokens) > 0
    ]

    old_toks = {s.qualified_address: frozenset(s.normalized_tokens) for s in fuzzy_old}
    new_toks = {s.qualified_address: frozenset(s.normalized_tokens) for s in fuzzy_new}

    scores_from_old: dict[str, list[tuple[float, str]]] = {}
    scores_from_new: dict[str, list[tuple[float, str]]] = {}
    for osym in fuzzy_old:
        for nsym in fuzzy_new:
            if osym.symbol_kind != nsym.symbol_kind:
                continue
            sc = _jaccard(old_toks[osym.qualified_address], new_toks[nsym.qualified_address])
            if sc >= tau_match:
                scores_from_old.setdefault(osym.qualified_address, []).append(
                    (sc, nsym.qualified_address)
                )
                scores_from_new.setdefault(nsym.qualified_address, []).append(
                    (sc, osym.qualified_address)
                )

    for k in scores_from_old:
        scores_from_old[k].sort(key=lambda item: (-item[0], item[1]))
    for k in scores_from_new:
        scores_from_new[k].sort(key=lambda item: (-item[0], item[1]))

    fuzzy_ambig_old: set[str] = set()
    fuzzy_ambig_new: set[str] = set()
    for o_addr in sorted(scores_from_old):
        o_cands = scores_from_old[o_addr]
        best_score, n_addr = o_cands[0]
        n_cands = scores_from_new.get(n_addr, [])
        if not n_cands or n_cands[0][1] != o_addr:
            fuzzy_ambig_old.add(o_addr)
            continue
        o_margin = best_score - (o_cands[1][0] if len(o_cands) > 1 else 0.0)
        n_margin = best_score - (n_cands[1][0] if len(n_cands) > 1 else 0.0)
        if o_margin >= tau_margin and n_margin >= tau_margin:
            _link(
                old_by_addr[o_addr],
                new_by_addr[n_addr],
                "renamed_or_moved_fuzzy",
                "fuzzy_margin",
                round(best_score, 4),
                extra_ev={
                    "jaccard_score_uncalibrated": round(best_score, 4),
                    "old_margin": round(o_margin, 4),
                    "new_margin": round(n_margin, 4),
                    "tau_match": tau_match,
                    "tau_margin": tau_margin,
                },
            )
        else:
            fuzzy_ambig_old.add(o_addr)
            fuzzy_ambig_new.add(n_addr)

    for o_addr in sorted(fuzzy_ambig_old & unmatched_old):
        old_s = old_by_addr[o_addr]
        unmatched_old.discard(o_addr)
        cands = scores_from_old.get(o_addr, [])
        changes.append(
            ChangeRecord(
                change_kind="ambiguous_match",
                old_symbol=old_s,
                new_symbol=None,
                match_rule="ambiguous_fuzzy_margin",
                match_score=round(cands[0][0], 4) if cands else None,
                is_ambiguous=True,
                evidence={
                    "lineage_preserved": False,
                    "candidate_new_addresses": [a for _, a in cands],
                    "reason": "insufficient_margin",
                },
            )
        )
    for n_addr in sorted(fuzzy_ambig_new & unmatched_new):
        new_s = new_by_addr[n_addr]
        unmatched_new.discard(n_addr)
        cands = scores_from_new.get(n_addr, [])
        ln_id = make_initial_lineage_id(
            repository_id, target_commit_sha, new_s.qualified_address, salt="ambig"
        )
        assigned_lineages[new_s.symbol_version_id] = ln_id
        lineage_origins[ln_id] = ("ambiguous_match_split", "ambiguous_split")
        changes.append(
            ChangeRecord(
                change_kind="ambiguous_match",
                old_symbol=None,
                new_symbol=new_s,
                match_rule="ambiguous_fuzzy_margin",
                match_score=round(cands[0][0], 4) if cands else None,
                is_ambiguous=True,
                evidence={
                    "lineage_id": ln_id,
                    "lineage_preserved": False,
                    "candidate_old_addresses": [a for _, a in cands],
                    "reason": "insufficient_margin",
                },
            )
        )

    # Pass 5: Remaining old -> indeterminate (if target file coverage incomplete) or deleted
    for addr in sorted(unmatched_old):
        old_s = old_by_addr[addr]
        tgt_file_status = new_statuses.get(old_s.file_path)
        if tgt_file_status in _INSUFFICIENT_COVERAGE_STATUSES:
            changes.append(
                ChangeRecord(
                    change_kind="indeterminate",
                    old_symbol=old_s,
                    new_symbol=None,
                    match_rule="coverage_insufficient",
                    match_score=None,
                    is_ambiguous=True,
                    evidence={
                        "lineage_id": old_s.lineage_id,
                        "lineage_preserved": False,
                        "source_coverage_reason": tgt_file_status,
                    },
                )
            )
        else:
            changes.append(
                ChangeRecord(
                    change_kind="deleted",
                    old_symbol=old_s,
                    new_symbol=None,
                    match_rule="unmatched_old",
                    match_score=1.0,
                    is_ambiguous=False,
                    evidence={
                        "lineage_id": old_s.lineage_id,
                        "lineage_preserved": False,
                        "target_file_status": tgt_file_status or "absent_from_tree",
                    },
                )
            )

    # Pass 6: Remaining new -> added with brand-new lineage_id
    for addr in sorted(unmatched_new):
        new_s = new_by_addr[addr]
        ln_id = make_initial_lineage_id(repository_id, target_commit_sha, new_s.qualified_address)
        assigned_lineages[new_s.symbol_version_id] = ln_id
        lineage_origins[ln_id] = ("unmatched_new", "active")
        changes.append(
            ChangeRecord(
                change_kind="added",
                old_symbol=None,
                new_symbol=new_s,
                match_rule="unmatched_new",
                match_score=1.0,
                is_ambiguous=False,
                evidence={
                    "lineage_id": ln_id,
                    "lineage_preserved": False,
                    "parse_status": new_s.parse_status,
                },
            )
        )

    changes.sort(
        key=lambda c: (
            c.change_kind,
            c.old_symbol.qualified_address if c.old_symbol else "",
            c.new_symbol.qualified_address if c.new_symbol else "",
        )
    )

    counts: dict[str, int] = {}
    for c in changes:
        counts[c.change_kind] = counts.get(c.change_kind, 0) + 1

    return LineageResolutionResult(
        changes=changes,
        assigned_lineages=assigned_lineages,
        lineage_origins=lineage_origins,
        counts_by_kind=counts,
    )
