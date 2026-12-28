"""Deterministic dataset hashing, wrapper-stripped leakage checks, and family isolation."""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

_TOKEN_RE = re.compile(r"[a-z0-9_]+")

_WRAPPER_RE = re.compile(
    "|".join(
        [
            r"^locate the implementation described as:\s*",
            r"^which symbol fulfills this contract:\s*",
            r"^identify the code unit satisfying:\s*",
            r"^find the definition responsible for:\s*",
            r"^target (?:class|function|method) purpose:\s*",
            r"^contract for (?:class|function|method):\s*",
            r"^find python (?:class|function|method) implementing:\s*",
            r"^retrieve (?:class|function|method) whose role is:\s*",
            r"^module .+ (?:class|function|method) for\s*",
            r"^look up .+ (?:class|function|method) handling\s*",
            r"^which (?:class|function|method) in .+ provides\s*",
            r"^locate (?:class|function|method) under .+ covering\s*",
            r"^find the (?:class|function|method) responsible for:\s*",
            r"^which python (?:class|function|method) handles\s*",
        ]
    ),
    flags=re.IGNORECASE,
)


def canonical_sha256(obj: Any) -> str:
    """Deterministic SHA-256 over canonically serialized JSON content."""
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    return hashlib.sha256(raw).hexdigest()


def normalize_query_tokens(text: str) -> frozenset[str]:
    return frozenset(_TOKEN_RE.findall(text.lower()))


def strip_query_wrapper(text: str) -> str:
    """Strip generic introductory wrappers & trailing signature brackets."""
    t = text.strip()
    t = _WRAPPER_RE.sub("", t)
    t = re.sub(r"\s*\[(?:params|bases)=[^\]]*\]\s*$", "", t)
    return re.sub(r"\s+", " ", t).strip().rstrip("?.")


def normalize_substantive_text(text: str) -> str:
    """Normalize wrapper-stripped request text while keeping meaningful identifiers."""
    s = strip_query_wrapper(text).lower()
    s = re.sub(r"[^a-z0-9\s_]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def token_jaccard(text_a: str, text_b: str) -> float:
    ta = normalize_query_tokens(text_a)
    tb = normalize_query_tokens(text_b)
    if not ta and not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def check_query_family_isolation(queries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return violation messages if any query_family_id spans more than one split."""
    family_splits: dict[str, set[str]] = {}
    for q in queries:
        fid = str(q.get("query_family_id", ""))
        sp = str(q.get("split", ""))
        if not fid or not sp:
            continue
        family_splits.setdefault(fid, set()).add(sp)
    violations: list[str] = []
    for fid in sorted(family_splits):
        splits = sorted(family_splits[fid])
        if len(splits) > 1:
            violations.append(f"query_family_id '{fid}' leaks across splits: {splits}")
    return violations


def find_near_duplicate_pairs(
    queries: Sequence[Mapping[str, Any]],
    *,
    jaccard_threshold: float = 0.80,
) -> list[dict[str, Any]]:
    """Detect exact and near-duplicate query text pairs across DIFFERENT splits."""
    cross_split_hits: list[dict[str, Any]] = []
    items = list(queries)
    toks = [normalize_query_tokens(str(q.get("query_text", ""))) for q in items]
    for i in range(len(items)):
        sp_i = str(items[i].get("split", ""))
        for j in range(i + 1, len(items)):
            sp_j = str(items[j].get("split", ""))
            if sp_i == sp_j:
                continue
            ta, tb = toks[i], toks[j]
            if not ta or not tb:
                continue
            score = len(ta & tb) / len(ta | tb)
            if score >= jaccard_threshold:
                cross_split_hits.append(
                    {
                        "query_a": str(items[i].get("query_id", "")),
                        "split_a": sp_i,
                        "query_b": str(items[j].get("query_id", "")),
                        "split_b": sp_j,
                        "token_jaccard": round(score, 4),
                    }
                )
    return cross_split_hits


def find_substantive_cross_split_duplicates(
    queries: Sequence[Mapping[str, Any]],
    *,
    jaccard_threshold: float = 0.70,
    lineage_by_sv: Mapping[str, tuple[str, str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Detect cross-split duplicates AFTER stripping wrappers & checking lineage/body hash.

    Catches duplicates missed by raw Jaccard >= 0.80 (e.g. generic introductory wrapper
    differences on identical docstrings or unchanged symbols across commits).
    """
    hits: list[dict[str, Any]] = []
    items = list(queries)
    sub_norms = [normalize_substantive_text(str(q.get("query_text", ""))) for q in items]
    sub_toks = [frozenset(s.split()) for s in sub_norms]

    for i in range(len(items)):
        sp_i = str(items[i].get("split", ""))
        svs_i = list(items[i].get("relevant_symbol_version_ids") or [])
        for j in range(i + 1, len(items)):
            sp_j = str(items[j].get("split", ""))
            if sp_i == sp_j:
                continue
            reason: str | None = None
            sim = 0.0
            if sub_norms[i] and sub_norms[i] == sub_norms[j]:
                reason = "exact_substantive_match"
                sim = 1.0
            elif sub_toks[i] and sub_toks[j]:
                sim = len(sub_toks[i] & sub_toks[j]) / len(sub_toks[i] | sub_toks[j])
                if sim >= jaccard_threshold:
                    reason = "near_substantive_match"
            if reason is None and lineage_by_sv and svs_i:
                svs_j = list(items[j].get("relevant_symbol_version_ids") or [])
                if svs_j:
                    li = lineage_by_sv.get(str(svs_i[0]))
                    lj = lineage_by_sv.get(str(svs_j[0]))
                    if li and lj and li[0] == lj[0] and li[1] == lj[1] and li[2] == lj[2]:
                        reason = "same_repo_lineage_body_hash"
                        sim = round(sim, 4)
            if reason is not None:
                hits.append(
                    {
                        "query_a": str(items[i].get("query_id", "")),
                        "split_a": sp_i,
                        "query_b": str(items[j].get("query_id", "")),
                        "split_b": sp_j,
                        "reason": reason,
                        "substantive_jaccard": round(sim, 4),
                    }
                )
    return hits
