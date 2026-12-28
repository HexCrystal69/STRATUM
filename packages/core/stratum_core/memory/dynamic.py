"""Version-scoped persistent incremental dynamic memory & fixed RRF routing prototype.

Invariants (ADR-0011):
  - Cumulative delta membership is always computed relative to an immutable anchor
    snapshot (or explicit `cold_start` full eligible membership for unanchored repos).
  - Unchanged previously dynamic symbols STAY in cumulative memory across subsequent
    commits until the anchor advances (Phase 07).
  - Exact reverts (lineage, qualified_address, body_hash, signature_text match anchor)
    cleanly exit delta membership.
  - Deleted and address-superseded anchor symbols become non-retrievable tombstones.
  - Every published revision commits a canonical `logical_checksum_sha256` proving
    exact logical equivalence between incremental updates and full rebuilds.
  - No hidden fallback to full baseline corpus or between modes.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stratum_core.errors import ConflictError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.retrieval.baselines.bm25 import tokenize_code_text
from stratum_core.retrieval.interfaces import RawCandidate, ValidatedCandidate
from stratum_core.storage.models import (
    DynamicMemoryEntry,
    DynamicMemoryRevision,
    DynamicMemoryTombstone,
    IndexGeneration,
    Snapshot,
    SymbolVersion,
)

DYNAMIC_ALGO_VERSION = "dynamic_bm25_v1"
DYNAMIC_SCORE_TYPE = "dynamic_bm25_okapi_uncalibrated"

DYNAMIC_CONFIG: dict[str, Any] = {
    "algorithm_version": DYNAMIC_ALGO_VERSION,
    "tokenizer": "code_snake_camel_v1",
    "k1": 1.5,
    "b": 0.75,
    "field_weights": {"symbol_name": 3, "qualified_address_and_path": 2, "signature_snippet": 1},
    "max_dynamic_entries_per_revision": 20000,
    "max_dynamic_terms_per_entry": 512,
    "max_query_tokens": 64,
    "max_snippet_bytes": 1024,
}


def compute_dynamic_config_sha256(cfg: Mapping[str, Any] = DYNAMIC_CONFIG) -> str:
    raw = json.dumps(dict(cfg), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class AnchorSymbolState:
    lineage_id: str
    qualified_address: str
    body_hash: str
    signature_text: str


@dataclass(frozen=True)
class ActiveSymbolInput:
    symbol_version_id: str
    lineage_id: str
    qualified_address: str
    symbol_name: str
    symbol_kind: str
    file_path: str
    body_hash: str
    blob_sha256: str
    signature_text: str
    snippet: str = ""


@dataclass(frozen=True)
class DynamicMemberSpec:
    symbol: ActiveSymbolInput
    membership_reason: str
    change_provenance: dict[str, Any]


@dataclass(frozen=True)
class DynamicTombstoneSpec:
    old_lineage_id: str
    old_address: str
    tombstone_kind: str  # deleted_since_anchor | superseded_by_rename


@dataclass(frozen=True)
class DynamicMembershipPlan:
    anchor_kind: str  # anchor_delta | cold_start
    eligible_count: int
    members: list[DynamicMemberSpec]
    tombstones: list[DynamicTombstoneSpec]
    reverted_count: int
    counts_by_reason: dict[str, int]


@dataclass(frozen=True)
class EntryFeatures:
    doc_len: int
    term_freqs: dict[str, int]
    payload_sha256: str
    byte_size: int


def compute_entry_features(
    sym: ActiveSymbolInput,
    *,
    max_terms: int = int(DYNAMIC_CONFIG["max_dynamic_terms_per_entry"]),
) -> EntryFeatures:
    """Compute bounded deterministic weighted term frequencies for one dynamic symbol."""
    weighted = (
        f"{sym.symbol_name} {sym.symbol_name} {sym.symbol_name} "
        f"{sym.qualified_address} {sym.file_path} "
        f"{sym.signature_text} {sym.snippet}"
    )
    toks = tokenize_code_text(weighted)
    counts = Counter(toks)
    # Deterministic cap: highest freq first, then alphabetical token
    kept = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max_terms]
    tf_map = {k: int(v) for k, v in sorted(kept, key=lambda kv: kv[0])}
    doc_len = sum(tf_map.values())
    raw_json = json.dumps(
        {
            "addr": sym.qualified_address,
            "name": sym.symbol_name,
            "body": sym.body_hash,
            "tf": tf_map,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return EntryFeatures(
        doc_len=doc_len,
        term_freqs=tf_map,
        payload_sha256=hashlib.sha256(raw_json).hexdigest(),
        byte_size=len(raw_json),
    )


def compute_dynamic_membership(
    active_symbols: Sequence[ActiveSymbolInput],
    anchor_symbols: Sequence[AnchorSymbolState] | None,
) -> DynamicMembershipPlan:
    """Compute deterministic cumulative dynamic membership relative to an immutable anchor."""
    ordered = sorted(active_symbols, key=lambda s: s.qualified_address)
    if anchor_symbols is None:
        members = [
            DynamicMemberSpec(
                symbol=s,
                membership_reason="cold_start_eligible",
                change_provenance={"anchor_mode": "cold_start"},
            )
            for s in ordered
        ]
        return DynamicMembershipPlan(
            anchor_kind="cold_start",
            eligible_count=len(ordered),
            members=members,
            tombstones=[],
            reverted_count=0,
            counts_by_reason={"cold_start_eligible": len(members)} if members else {},
        )

    anchor_by_lin: dict[str, AnchorSymbolState] = {a.lineage_id: a for a in anchor_symbols}
    active_lins: set[str] = {s.lineage_id for s in ordered}
    members_out: list[DynamicMemberSpec] = []
    tombstones_out: list[DynamicTombstoneSpec] = []
    counts: dict[str, int] = {}
    reverted = 0

    for s in ordered:
        anc = anchor_by_lin.get(s.lineage_id)
        if anc is None:
            reason = "added_since_anchor"
            prov: dict[str, Any] = {"address_changed": False, "body_changed": False}
            members_out.append(DynamicMemberSpec(s, reason, prov))
            counts[reason] = counts.get(reason, 0) + 1
            continue

        addr_changed = s.qualified_address != anc.qualified_address
        body_changed = s.body_hash != anc.body_hash
        sig_changed = s.signature_text != anc.signature_text
        if not addr_changed and not body_changed and not sig_changed:
            # Exact revert / unchanged relative to anchor
            reverted += 1
            continue

        if addr_changed:
            reason = "moved_or_renamed_since_anchor"
            prov = {
                "anchor_address": anc.qualified_address,
                "address_changed": True,
                "body_changed": body_changed,
                "sig_changed": sig_changed,
            }
            tombstones_out.append(
                DynamicTombstoneSpec(
                    old_lineage_id=anc.lineage_id,
                    old_address=anc.qualified_address,
                    tombstone_kind="superseded_by_rename",
                )
            )
        else:
            reason = "modified_since_anchor"
            prov = {
                "anchor_address": anc.qualified_address,
                "address_changed": False,
                "body_changed": body_changed,
                "sig_changed": sig_changed,
            }
        members_out.append(DynamicMemberSpec(s, reason, prov))
        counts[reason] = counts.get(reason, 0) + 1

    for anc in sorted(anchor_symbols, key=lambda a: (a.qualified_address, a.lineage_id)):
        if anc.lineage_id not in active_lins:
            tombstones_out.append(
                DynamicTombstoneSpec(
                    old_lineage_id=anc.lineage_id,
                    old_address=anc.qualified_address,
                    tombstone_kind="deleted_since_anchor",
                )
            )

    tombstones_out.sort(key=lambda t: (t.old_address, t.old_lineage_id))
    return DynamicMembershipPlan(
        anchor_kind="anchor_delta",
        eligible_count=len(ordered),
        members=members_out,
        tombstones=tombstones_out,
        reverted_count=reverted,
        counts_by_reason=counts,
    )


def compute_logical_checksum(
    entries: Sequence[tuple[str, str, str, str, str]],
) -> str:
    """Canonical sorted SHA-256 over (addr, sv_id, lineage_id, reason, payload_sha256)."""
    canonical = sorted(entries, key=lambda item: (item[0], item[1], item[2], item[3], item[4]))
    raw = json.dumps(canonical, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _load_snippet(
    artifacts: ArtifactStore | None,
    blob_sha256: str,
    start_byte: int,
    end_byte: int,
) -> str:
    if artifacts is None:
        return ""
    try:
        cap = min(end_byte, start_byte + int(DYNAMIC_CONFIG["max_snippet_bytes"]))
        blob = artifacts._blob_path(blob_sha256).read_bytes()
        if cap <= len(blob):
            return blob[start_byte:cap].decode("utf-8", errors="replace")
    except Exception:
        return ""
    return ""


def build_dynamic_revision_in_db(
    db: Session,
    *,
    repository_id: uuid.UUID,
    snapshot: Snapshot,
    generation: IndexGeneration,
    anchor_snapshot: Snapshot | None,
    artifacts: ArtifactStore | None = None,
    force_full_rebuild: bool = False,
    anchor_key_override: str | None = None,
    max_entries: int = int(DYNAMIC_CONFIG["max_dynamic_entries_per_revision"]),
    commit_now: bool = False,
) -> DynamicMemoryRevision:
    """Stage & publish an immutable dynamic memory revision inside the caller's transaction.

    Reuses content-addressed posting features from the immediately prior published revision
    for identical `(body_hash, qualified_address, symbol_name)` unless `force_full_rebuild=True`.
    """
    t0 = time.perf_counter()
    cfg_sha = compute_dynamic_config_sha256()
    if anchor_key_override:
        anchor_key = anchor_key_override
    elif anchor_snapshot is not None:
        anchor_key = f"snap:{anchor_snapshot.commit_sha}"
    else:
        anchor_key = f"cold_start:{snapshot.commit_sha}"

    # Idempotency: return existing published revision for identical (repo, gen, anchor, cfg)
    existing = db.scalar(
        select(DynamicMemoryRevision).where(
            DynamicMemoryRevision.repository_id == repository_id,
            DynamicMemoryRevision.index_generation_id == generation.id,
            DynamicMemoryRevision.anchor_key == anchor_key,
            DynamicMemoryRevision.config_sha256 == cfg_sha,
            DynamicMemoryRevision.state == "published",
        )
    )
    if existing is not None and not force_full_rebuild:
        return existing

    # Load active symbols for target snapshot
    sym_rows = list(
        db.scalars(
            select(SymbolVersion)
            .where(
                SymbolVersion.repository_id == repository_id,
                SymbolVersion.snapshot_id == snapshot.id,
                SymbolVersion.is_active.is_(True),
            )
            .order_by(SymbolVersion.qualified_address.asc())
        ).all()
    )

    # Load anchor symbols (None => explicit cold_start)
    anchor_states: list[AnchorSymbolState] | None = None
    if anchor_snapshot is not None:
        anc_rows = list(
            db.scalars(
                select(SymbolVersion)
                .where(
                    SymbolVersion.repository_id == repository_id,
                    SymbolVersion.snapshot_id == anchor_snapshot.id,
                    SymbolVersion.is_active.is_(True),
                )
                .order_by(SymbolVersion.qualified_address.asc())
            ).all()
        )
        anchor_states = [
            AnchorSymbolState(
                lineage_id=r.lineage_id,
                qualified_address=r.qualified_address,
                body_hash=r.body_hash,
                signature_text=r.signature_text,
            )
            for r in anc_rows
        ]

    # Lookup parent published revision for incremental feature reuse
    parent_rev: DynamicMemoryRevision | None = None
    reuse_map: dict[tuple[str, str, str], DynamicMemoryEntry] = {}
    if not force_full_rebuild:
        parent_rev = db.scalar(
            select(DynamicMemoryRevision)
            .where(
                DynamicMemoryRevision.repository_id == repository_id,
                DynamicMemoryRevision.anchor_key == anchor_key,
                DynamicMemoryRevision.config_sha256 == cfg_sha,
                DynamicMemoryRevision.state == "published",
            )
            .order_by(DynamicMemoryRevision.revision_seq.desc())
            .limit(1)
        )
        if parent_rev is not None:
            for pe in db.scalars(
                select(DynamicMemoryEntry).where(DynamicMemoryEntry.revision_id == parent_rev.id)
            ).all():
                reuse_map[(pe.body_hash, pe.qualified_address, pe.symbol_name)] = pe

    # Build ActiveSymbolInput WITHOUT reading blobs for reusable entries!
    active_inputs: list[ActiveSymbolInput] = []
    for r in sym_rows:
        can_reuse = (r.body_hash, r.qualified_address, r.symbol_name) in reuse_map
        snippet = (
            ""
            if can_reuse
            else _load_snippet(artifacts, r.blob_sha256, r.start_byte, r.end_byte)
        )
        active_inputs.append(
            ActiveSymbolInput(
                symbol_version_id=r.id,
                lineage_id=r.lineage_id,
                qualified_address=r.qualified_address,
                symbol_name=r.symbol_name,
                symbol_kind=r.symbol_kind,
                file_path=r.file_path,
                body_hash=r.body_hash,
                blob_sha256=r.blob_sha256,
                signature_text=r.signature_text,
                snippet=snippet,
            )
        )

    plan = compute_dynamic_membership(active_inputs, anchor_states)
    if len(plan.members) > max_entries:
        raise ConflictError(
            "DYNAMIC_MEMORY_LIMIT_EXCEEDED",
            f"Dynamic memory member count ({len(plan.members)}) exceeds bound ({max_entries}).",
        )

    next_seq = (
        int(
            db.scalar(
                select(func.coalesce(func.max(DynamicMemoryRevision.revision_seq), 0)).where(
                    DynamicMemoryRevision.repository_id == repository_id
                )
            )
            or 0
        )
        + 1
    )

    reused_count = 0
    computed_count = 0
    bytes_reused = 0
    bytes_written = 0
    checksum_items: list[tuple[str, str, str, str, str]] = []
    staged_entries: list[tuple[DynamicMemberSpec, int, dict[str, int], str, uuid.UUID | None]] = []

    for m in plan.members:
        rkey = (m.symbol.body_hash, m.symbol.qualified_address, m.symbol.symbol_name)
        hit = reuse_map.get(rkey) if not force_full_rebuild else None
        if hit is not None:
            raw_len = len(
                json.dumps(
                    {
                        "addr": hit.qualified_address,
                        "name": hit.symbol_name,
                        "body": hit.body_hash,
                        "tf": hit.term_freqs_json,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            )
            reused_count += 1
            bytes_reused += raw_len
            staged_entries.append(
                (
                    m,
                    hit.doc_len,
                    dict(hit.term_freqs_json),
                    hit.entry_payload_sha256,
                    hit.revision_id,
                )
            )
            checksum_items.append(
                (
                    m.symbol.qualified_address,
                    m.symbol.symbol_version_id,
                    m.symbol.lineage_id,
                    m.membership_reason,
                    hit.entry_payload_sha256,
                )
            )
        else:
            feats = compute_entry_features(m.symbol)
            computed_count += 1
            bytes_written += feats.byte_size
            staged_entries.append((m, feats.doc_len, feats.term_freqs, feats.payload_sha256, None))
            checksum_items.append(
                (
                    m.symbol.qualified_address,
                    m.symbol.symbol_version_id,
                    m.symbol.lineage_id,
                    m.membership_reason,
                    feats.payload_sha256,
                )
            )

    checksum = compute_logical_checksum(checksum_items)
    now = datetime.now(UTC)
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    rev = DynamicMemoryRevision(
        repository_id=repository_id,
        snapshot_id=snapshot.id,
        index_generation_id=generation.id,
        parent_revision_id=parent_rev.id if parent_rev is not None else None,
        revision_seq=next_seq,
        anchor_key=anchor_key,
        anchor_kind=plan.anchor_kind,
        anchor_snapshot_id=anchor_snapshot.id if anchor_snapshot is not None else None,
        anchor_commit_sha=anchor_snapshot.commit_sha if anchor_snapshot is not None else None,
        algorithm_version=DYNAMIC_ALGO_VERSION,
        config_sha256=cfg_sha,
        state="staging",
        eligible_count=plan.eligible_count,
        member_count=len(plan.members),
        tombstone_count=len(plan.tombstones),
        reused_entry_count=reused_count,
        computed_entry_count=computed_count,
        reverted_count=plan.reverted_count,
        bytes_written=bytes_written,
        bytes_reused=bytes_reused,
        build_wall_ms=wall_ms,
        logical_checksum_sha256=checksum,
        created_at=now,
    )
    db.add(rev)
    db.flush()

    for m, doc_len, tf_map, payload_sha, reused_from in staged_entries:
        db.add(
            DynamicMemoryEntry(
                revision_id=rev.id,
                repository_id=repository_id,
                snapshot_id=snapshot.id,
                index_generation_id=generation.id,
                symbol_version_id=m.symbol.symbol_version_id,
                lineage_id=m.symbol.lineage_id,
                qualified_address=m.symbol.qualified_address,
                symbol_name=m.symbol.symbol_name,
                symbol_kind=m.symbol.symbol_kind,
                file_path=m.symbol.file_path,
                body_hash=m.symbol.body_hash,
                blob_sha256=m.symbol.blob_sha256,
                membership_reason=m.membership_reason,
                change_provenance_json=m.change_provenance,
                doc_len=doc_len,
                term_freqs_json=tf_map,
                entry_payload_sha256=payload_sha,
                reused_from_revision_id=reused_from,
            )
        )

    for tb in plan.tombstones:
        db.add(
            DynamicMemoryTombstone(
                revision_id=rev.id,
                repository_id=repository_id,
                old_lineage_id=tb.old_lineage_id,
                old_address=tb.old_address,
                tombstone_kind=tb.tombstone_kind,
                last_seen_commit_sha=snapshot.commit_sha,
                created_at=now,
            )
        )

    if parent_rev is not None and not force_full_rebuild:
        parent_rev.state = "superseded"
        parent_rev.retired_at = now

    rev.state = "published"
    rev.published_at = now
    db.flush()
    if commit_now:
        db.commit()
    return rev


def search_dynamic_entries(
    entries: Sequence[Any],
    query: str,
    *,
    top_k: int = 10,
    k1: float = float(DYNAMIC_CONFIG["k1"]),
    b: float = float(DYNAMIC_CONFIG["b"]),
    max_query_tokens: int = int(DYNAMIC_CONFIG["max_query_tokens"]),
) -> tuple[list[RawCandidate], dict[str, Any]]:
    """Deterministic Okapi BM25 over a bounded dynamic memory entry sequence."""
    t0 = time.perf_counter()
    raw_q = tokenize_code_text(query)
    truncated = len(raw_q) > max_query_tokens
    q_tokens = raw_q[:max_query_tokens]

    doc_count = len(entries)
    if not q_tokens or doc_count == 0 or top_k <= 0:
        return [], {
            "algorithm_version": DYNAMIC_ALGO_VERSION,
            "query_token_count": len(q_tokens),
            "query_truncated": truncated,
            "doc_count": doc_count,
            "inspected_candidates": 0,
            "doc_freqs_scope": "dynamic_namespace_only",
            "empty_reason": "empty_query_tokens" if not q_tokens else "empty_dynamic_namespace",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }

    df: Counter[str] = Counter()
    total_dl = 0
    for e in entries:
        total_dl += int(e.doc_len)
        for t in e.term_freqs_json:
            df[t] += 1
    avgdl = total_dl / doc_count if doc_count > 0 else 0.0
    idf = {t: math.log(1.0 + (doc_count - freq + 0.5) / (freq + 0.5)) for t, freq in df.items()}

    scored: list[tuple[float, str, str, str]] = []
    provenance_by_sv: dict[str, dict[str, Any]] = {}
    for e in entries:
        dl = int(e.doc_len)
        if dl <= 0:
            continue
        denom_base = k1 * (1.0 - b + b * (dl / max(avgdl, 1e-9)))
        tf_map = e.term_freqs_json
        score = 0.0
        for qt in q_tokens:
            freq = int(tf_map.get(qt, 0))
            if freq <= 0:
                continue
            score += idf.get(qt, 0.0) * ((freq * (k1 + 1.0)) / (freq + denom_base))
        if score > 0.0:
            scored.append((score, e.qualified_address, e.symbol_version_id, e.membership_reason))
            provenance_by_sv[e.symbol_version_id] = {
                "membership_reason": e.membership_reason,
                "change_provenance": e.change_provenance_json,
                "reused_from_revision_id": (
                    str(e.reused_from_revision_id) if e.reused_from_revision_id else None
                ),
            }

    scored.sort(key=lambda item: (-item[0], item[1]))
    top = scored[:top_k]
    raw_cands = [
        RawCandidate(
            symbol_version_id_or_address=sv_id,
            score=round(score, 6),
            score_type=DYNAMIC_SCORE_TYPE,
            route="dynamic_memory",
        )
        for score, _addr, sv_id, _reason in top
    ]
    trace = {
        "algorithm_version": DYNAMIC_ALGO_VERSION,
        "tokenizer": DYNAMIC_CONFIG["tokenizer"],
        "k1": k1,
        "b": b,
        "query_token_count": len(q_tokens),
        "query_truncated": truncated,
        "doc_count": doc_count,
        "inspected_candidates": len(scored),
        "doc_freqs_scope": "dynamic_namespace_only",
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "hit_provenance": {sv_id: provenance_by_sv[sv_id] for _sc, _ad, sv_id, _r in top},
    }
    return raw_cands, trace


def search_dynamic_memory(
    db: Session,
    *,
    revision: DynamicMemoryRevision,
    query: str,
    top_k: int = 10,
) -> tuple[list[RawCandidate], dict[str, Any]]:
    """Query one pinned published DynamicMemoryRevision strictly from PostgreSQL."""
    entries = list(
        db.scalars(
            select(DynamicMemoryEntry)
            .where(
                DynamicMemoryEntry.revision_id == revision.id,
                DynamicMemoryEntry.repository_id == revision.repository_id,
                DynamicMemoryEntry.snapshot_id == revision.snapshot_id,
                DynamicMemoryEntry.index_generation_id == revision.index_generation_id,
            )
            .order_by(DynamicMemoryEntry.qualified_address.asc())
        ).all()
    )
    raw, trace = search_dynamic_entries(entries, query, top_k=top_k)
    trace.update(
        {
            "revision_id": str(revision.id),
            "revision_seq": revision.revision_seq,
            "anchor_key": revision.anchor_key,
            "anchor_kind": revision.anchor_kind,
            "anchor_commit_sha": revision.anchor_commit_sha,
            "member_count": revision.member_count,
            "tombstone_count": revision.tombstone_count,
            "logical_checksum_sha256": revision.logical_checksum_sha256,
        }
    )
    return raw, trace


def rrf_fuse_stair_and_dynamic(
    parametric_validated: Sequence[ValidatedCandidate],
    dynamic_validated: Sequence[ValidatedCandidate],
    *,
    rrf_k0: int = 60,
    w_parametric: float = 1.0,
    w_dynamic: float = 1.0,
    top_k: int = 10,
) -> tuple[list[RawCandidate], dict[str, Any]]:
    """Fixed Reciprocal Rank Fusion over validated parametric + dynamic branches.

    Never compares raw generative log-probabilities directly against BM25 scores.
    Preserves exact per-branch rank & provenance for every returned symbol_version_id.
    """
    scores: dict[str, float] = {}
    addrs: dict[str, str] = {}
    branches: dict[str, dict[str, Any]] = {}

    for v in parametric_validated:
        contrib = w_parametric / (rrf_k0 + v.rank)
        scores[v.symbol_version_id] = scores.get(v.symbol_version_id, 0.0) + contrib
        addrs[v.symbol_version_id] = v.qualified_address
        branches.setdefault(v.symbol_version_id, {})["parametric_rank"] = v.rank
        branches[v.symbol_version_id]["parametric_score"] = v.score

    for v in dynamic_validated:
        contrib = w_dynamic / (rrf_k0 + v.rank)
        scores[v.symbol_version_id] = scores.get(v.symbol_version_id, 0.0) + contrib
        addrs[v.symbol_version_id] = v.qualified_address
        branches.setdefault(v.symbol_version_id, {})["dynamic_rank"] = v.rank
        branches[v.symbol_version_id]["dynamic_score"] = v.score

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], addrs[kv[0]]))[:top_k]
    fused: list[RawCandidate] = []
    branch_map: dict[str, dict[str, Any]] = {}
    for sv_id, sc in ranked:
        binfo = branches[sv_id]
        has_p = "parametric_rank" in binfo
        has_d = "dynamic_rank" in binfo
        route = (
            "both_rrf"
            if (has_p and has_d)
            else ("parametric_only_rrf" if has_p else "dynamic_only_rrf")
        )
        fused.append(
            RawCandidate(
                symbol_version_id_or_address=sv_id,
                score=round(sc, 6),
                score_type="rrf_k0_60_fixed",
                route=route,
            )
        )
        branch_map[sv_id] = binfo

    return fused, {
        "fusion": "rrf_fixed",
        "rrf_k0": rrf_k0,
        "w_parametric": w_parametric,
        "w_dynamic": w_dynamic,
        "parametric_hits": len(parametric_validated),
        "dynamic_hits": len(dynamic_validated),
        "fused_hits": len(fused),
        "branch_provenance": branch_map,
    }


def verify_rebuild_equivalence(
    incremental_entries: Sequence[tuple[str, str, str, str, str]],
    rebuilt_entries: Sequence[tuple[str, str, str, str, str]],
) -> tuple[bool, str, str]:
    """Verify canonical logical checksum equality between incremental & full rebuild."""
    c_inc = compute_logical_checksum(incremental_entries)
    c_reb = compute_logical_checksum(rebuilt_entries)
    return c_inc == c_reb, c_inc, c_reb
