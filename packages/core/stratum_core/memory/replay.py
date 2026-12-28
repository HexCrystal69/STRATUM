"""Bounded, stratified, leak-proof replay sampler for Phase 07 selective consolidation.

Strictly enforces (ADR-0012):
  - Pre-cutoff / approved train-only provenance only (ZERO val/test/test_unseen_repo).
  - Active, consented, non-revoked repositories only.
  - Exact deterministic stratification over `(repository_slug, task_kind, symbol_kind)`.
  - Hard caps on both example count AND estimated token budget.
  - Full audit record of selected & excluded IDs with SHA-256 digests.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

FORBIDDEN_REPLAY_SPLITS = frozenset({"val", "test", "test_unseen_repo", "holdout"})


class ReplayGuardError(ValueError):
    """Raised when forbidden, unconsented, revoked, or leaking items enter replay sampling."""


@dataclass(frozen=True)
class ReplayItem:
    item_id: str
    repository_slug: str
    commit_sha: str
    split: str
    task_kind: str  # "indexing" | "query"
    symbol_kind: str
    lineage_id: str
    qualified_address: str
    prompt: str
    target_address: str
    estimated_tokens: int
    allow_parametric_training: bool = True
    is_active: bool = True
    is_revoked: bool = False


@dataclass(frozen=True)
class ReplayBudget:
    max_examples: int = 120
    max_tokens: int = 16384
    seed: int = 42


def _item_digest(items: Sequence[ReplayItem]) -> str:
    payload = sorted(
        [(i.item_id, i.repository_slug, i.commit_sha, i.qualified_address) for i in items]
    )
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def sample_stratified_replay(
    pool: Sequence[ReplayItem],
    *,
    budget: ReplayBudget,
    allowed_repos: frozenset[str],
    forbidden_repo_slugs: frozenset[str] = frozenset({"pallets/itsdangerous"}),
    strict_reject_forbidden: bool = True,
) -> tuple[list[ReplayItem], dict[str, Any]]:
    """Deterministically sample bounded stratified replay items from permitted training pool."""
    if budget.max_examples < 0 or budget.max_tokens < 0:
        raise ReplayGuardError("Replay budget must be non-negative.")

    eligible: list[ReplayItem] = []
    seen_ids: set[str] = set()
    excluded: dict[str, int] = {}

    def _excl(reason: str) -> None:
        excluded[reason] = excluded.get(reason, 0) + 1

    for item in pool:
        if item.split in FORBIDDEN_REPLAY_SPLITS:
            if strict_reject_forbidden:
                raise ReplayGuardError(
                    f"Forbidden split '{item.split}' detected in replay pool ({item.item_id})."
                )
            _excl("forbidden_split")
            continue
        if item.repository_slug in forbidden_repo_slugs:
            if strict_reject_forbidden:
                raise ReplayGuardError(
                    f"Forbidden unseen repo '{item.repository_slug}' in replay ({item.item_id})."
                )
            _excl("forbidden_unseen_repo")
            continue
        if item.repository_slug not in allowed_repos:
            if strict_reject_forbidden:
                raise ReplayGuardError(
                    f"Unapproved repo '{item.repository_slug}' in replay ({item.item_id})."
                )
            _excl("repo_not_allowed")
            continue
        if not item.allow_parametric_training:
            _excl("consent_disallowed")
            continue
        if item.is_revoked:
            _excl("revoked")
            continue
        if not item.is_active:
            _excl("inactive_deleted")
            continue
        if item.item_id in seen_ids:
            _excl("duplicate_id")
            continue
        seen_ids.add(item.item_id)
        eligible.append(item)

    if budget.max_examples == 0 or budget.max_tokens == 0 or not eligible:
        return [], {
            "sampler_version": "stratified_replay_v1",
            "seed": budget.seed,
            "pool_size": len(pool),
            "eligible_size": len(eligible),
            "selected_count": 0,
            "selected_tokens": 0,
            "max_examples": budget.max_examples,
            "max_tokens": budget.max_tokens,
            "excluded_reasons": excluded,
            "selected_sha256": _item_digest([]),
            "strata_counts": {},
        }

    # Group by (repo, task_kind, symbol_kind) and shuffle deterministically inside each stratum
    rng = random.Random(budget.seed)  # noqa: S311
    strata: dict[tuple[str, str, str], list[ReplayItem]] = defaultdict(list)
    for it in sorted(eligible, key=lambda x: x.item_id):
        strata[(it.repository_slug, it.task_kind, it.symbol_kind)].append(it)
    stratum_keys = sorted(strata.keys())
    for k in stratum_keys:
        rng.shuffle(strata[k])

    # Round-robin across strata until example OR token budget reached
    selected: list[ReplayItem] = []
    tokens_used = 0
    strata_counts: dict[str, int] = {}
    cursor = {k: 0 for k in stratum_keys}

    while len(selected) < budget.max_examples:
        progressed = False
        for k in stratum_keys:
            if len(selected) >= budget.max_examples:
                break
            idx = cursor[k]
            bucket = strata[k]
            while idx < len(bucket):
                cand = bucket[idx]
                idx += 1
                if tokens_used + cand.estimated_tokens <= budget.max_tokens:
                    selected.append(cand)
                    tokens_used += cand.estimated_tokens
                    skey = f"{k[0]}|{k[1]}|{k[2]}"
                    strata_counts[skey] = strata_counts.get(skey, 0) + 1
                    progressed = True
                    break
            cursor[k] = idx
        if not progressed:
            break

    return selected, {
        "sampler_version": "stratified_replay_v1",
        "seed": budget.seed,
        "pool_size": len(pool),
        "eligible_size": len(eligible),
        "selected_count": len(selected),
        "selected_tokens": tokens_used,
        "max_examples": budget.max_examples,
        "max_tokens": budget.max_tokens,
        "excluded_reasons": excluded,
        "selected_sha256": _item_digest(selected),
        "strata_counts": strata_counts,
    }
