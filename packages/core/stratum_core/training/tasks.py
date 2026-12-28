"""Leak-proof Task 1 (indexing) and Task 2 (query) builder for B6 (STAIR-style)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from stratum_core.retrieval.interfaces import CandidateDocument
from stratum_core.training.serialization import (
    canonicalize_address,
    compute_module_hints,
    format_indexing_prompt,
    format_query_prompt,
    validate_address_namespace,
)

FORBIDDEN_SPLITS = frozenset({"val", "test", "test_unseen_repo"})


class LeakageGuardError(ValueError):
    """Raised when forbidden held-out, post-cutoff, or unconsented data enters B6 training."""


@dataclass(frozen=True)
class TrainingExample:
    task_kind: str  # "indexing" | "query"
    repository_id: str
    repository_slug: str
    commit_sha: str
    split: str
    symbol_version_id: str
    qualified_address: str
    prompt: str
    target_address: str


def build_b6_training_examples(
    manifest: Mapping[str, Any],
    by_snap: Mapping[tuple[str, str], Sequence[CandidateDocument]],
    queries: Sequence[Mapping[str, Any]],
    *,
    query_upsample: int = 3,
    max_snippet_chars: int = 200,
    expected_manifest_sha256: str | None = None,
) -> tuple[list[TrainingExample], dict[str, Any]]:
    """Construct deterministic leak-proof B6 training pairs strictly from pre-cutoff train data.

    Matches B4 dsi_lineage_indexed budget:
      - Task 1: ALL active symbols from pre-cutoff train commits (seen_repo snapshots[0]).
      - Task 2: ALL clean answerable `train` queries (upsampled `query_upsample` times).
    """
    actual_msha = str(manifest.get("manifest_sha256", ""))
    if expected_manifest_sha256 is not None and actual_msha != expected_manifest_sha256:
        raise LeakageGuardError(
            f"Manifest SHA mismatch: expected {expected_manifest_sha256}, got {actual_msha}."
        )

    repos = manifest.get("repositories", [])
    seen_repo_ids: set[str] = set()
    repo_slug_by_id: dict[str, str] = {}
    train_commit_keys: list[tuple[str, str]] = []
    heldout_commit_keys: set[tuple[str, str]] = set()

    for rm in repos:
        rid = str(rm["repository_id"])
        slug = str(rm.get("repository_slug") or rm.get("slug") or rid)
        role = str(rm.get("role", ""))
        repo_slug_by_id[rid] = slug

        if rm.get("allow_parametric_training") is False and role == "seen_repo":
            raise LeakageGuardError(
                f"Repository {slug} explicitly disallows parametric training."
            )

        snaps = rm.get("snapshots", [])
        if role == "seen_repo":
            if rm.get("allow_parametric_training") is False:
                raise LeakageGuardError(f"Unconsented repo {slug}.")
            seen_repo_ids.add(rid)
            if snaps:
                train_commit_keys.append((rid, str(snaps[0]["commit_sha"])))
                for post_s in snaps[1:]:
                    heldout_commit_keys.add((rid, str(post_s["commit_sha"])))
        else:
            for s in snaps:
                heldout_commit_keys.add((rid, str(s["commit_sha"])))

    train_commit_set = set(train_commit_keys)
    heldout_query_texts: set[str] = set()
    heldout_query_ids: set[str] = set()
    for q in queries:
        if str(q.get("split", "")) in FORBIDDEN_SPLITS:
            heldout_query_ids.add(str(q.get("query_id", "")))
            heldout_query_texts.add(str(q.get("query_text", "")).strip().lower())

    # Precompute label-free module hints per snapshot
    hints_by_snap: dict[tuple[str, str], list[str]] = {}
    examples_indexing: list[TrainingExample] = []
    for key in sorted(train_commit_keys):
        if key in heldout_commit_keys:
            raise LeakageGuardError(f"Commit {key} marked both train and held-out.")
        docs = list(by_snap.get(key, ()))
        if not docs:
            raise LeakageGuardError(f"Missing corpus symbols for train commit {key}.")
        _by_addr, collisions = validate_address_namespace(docs)
        if collisions:
            raise LeakageGuardError(
                f"Address collision in train snapshot {key}: {collisions[:5]}"
            )
        hints_by_snap[key] = compute_module_hints(docs)
        rid, csha = key
        slug = repo_slug_by_id[rid]
        for doc in sorted(docs, key=lambda d: d.qualified_address):
            addr = canonicalize_address(doc.qualified_address)
            examples_indexing.append(
                TrainingExample(
                    task_kind="indexing",
                    repository_id=rid,
                    repository_slug=slug,
                    commit_sha=csha,
                    split="pre_cutoff_seen_repo_train_commit",
                    symbol_version_id=doc.symbol_version_id,
                    qualified_address=addr,
                    prompt=format_indexing_prompt(doc, max_snippet_chars=max_snippet_chars),
                    target_address=addr,
                )
            )

    # Task 2: answerable train queries ONLY
    examples_query_base: list[TrainingExample] = []
    for q in queries:
        sp = str(q.get("split", ""))
        if sp != "train":
            continue
        if not q.get("answerable", False):
            continue
        qid = str(q.get("query_id", ""))
        qtext = str(q.get("query_text", "")).strip()
        rid = str(q.get("repository_id", ""))
        csha = str(q.get("commit_sha", ""))
        if rid not in seen_repo_ids:
            raise LeakageGuardError(f"Train query {qid} targets non-seen repo {rid}.")
        if (rid, csha) not in train_commit_set:
            raise LeakageGuardError(
                f"Train query {qid} targets non-pre-cutoff commit {(rid, csha)}."
            )
        if qtext.lower() in heldout_query_texts:
            raise LeakageGuardError(
                f"Train query {qid} text collides with held-out split query."
            )
        sv_ids = list(q.get("relevant_symbol_version_ids", ()))
        if not sv_ids:
            raise LeakageGuardError(f"Answerable train query {qid} has empty gold IDs.")
        gold_sv = str(sv_ids[0])
        snap_docs = by_snap.get((rid, csha), ())
        gold_doc = next((d for d in snap_docs if d.symbol_version_id == gold_sv), None)
        if gold_doc is None:
            raise LeakageGuardError(
                f"Gold symbol {gold_sv} for train query {qid} missing in snapshot {(rid, csha)}."
            )
        addr = canonicalize_address(gold_doc.qualified_address)
        slug = str(q.get("repository_slug") or repo_slug_by_id[rid])
        examples_query_base.append(
            TrainingExample(
                task_kind="query",
                repository_id=rid,
                repository_slug=slug,
                commit_sha=csha,
                split="train",
                symbol_version_id=gold_sv,
                qualified_address=addr,
                prompt=format_query_prompt(slug, qtext, hints_by_snap[(rid, csha)]),
                target_address=addr,
            )
        )

    examples_query_upsampled: list[TrainingExample] = []
    for _ in range(max(1, query_upsample)):
        examples_query_upsampled.extend(examples_query_base)

    all_examples = examples_indexing + examples_query_upsampled
    audit = {
        "manifest_sha256": actual_msha,
        "train_commit_count": len(train_commit_keys),
        "heldout_commit_count": len(heldout_commit_keys),
        "indexing_example_count": len(examples_indexing),
        "unique_query_example_count": len(examples_query_base),
        "query_upsample": query_upsample,
        "query_example_count_upsampled": len(examples_query_upsampled),
        "total_training_pairs": len(all_examples),
        "forbidden_splits_excluded": sorted(FORBIDDEN_SPLITS),
        "heldout_query_count_checked": len(heldout_query_ids),
    }
    return all_examples, audit
