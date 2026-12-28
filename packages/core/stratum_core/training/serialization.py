"""Canonical target address serialization & structure-conditioned prompt formatting.

Format version: stratum_addr_v1
Target: authoritative STRATUM qualified_address (including #def-N / #overload-N suffixes).
All prompt tokens are masked (-100) during training so loss supervises ONLY target + EOS.
"""

from __future__ import annotations

from collections.abc import Sequence

from stratum_core.retrieval.interfaces import CandidateDocument

FORMAT_VERSION = "stratum_addr_v1"
PREFIX_PROMPT_DELIMITER = "\nADDRESS:"
TARGET_PREFIX_SPACE = " "


def canonicalize_address(address: str) -> str:
    """Validate and return a canonical single-line structural address string.

    Rejects empty strings, NUL bytes, and CR/LF control characters so target grammar
    cannot be broken or forged into colliding representations.
    """
    if not isinstance(address, str):
        raise ValueError("Address must be a string.")
    if any(ch in address for ch in ("\x00", "\n", "\r")):
        raise ValueError(f"Address contains prohibited control characters: {address!r}")
    cleaned = address.strip()
    if not cleaned:
        raise ValueError("Address must not be empty.")
    return cleaned


def validate_address_namespace(
    documents: Sequence[CandidateDocument],
) -> tuple[dict[str, CandidateDocument], list[str]]:
    """Verify 1:1 bijection between canonical qualified_address and active symbol_version_id."""
    by_addr: dict[str, CandidateDocument] = {}
    collisions: list[str] = []
    for doc in documents:
        if not doc.is_active:
            continue
        addr = canonicalize_address(doc.qualified_address)
        existing = by_addr.get(addr)
        if existing is not None and existing.symbol_version_id != doc.symbol_version_id:
            collisions.append(addr)
        else:
            by_addr[addr] = doc
    return by_addr, sorted(set(collisions))


def _derive_parent_hierarchy(doc: CandidateDocument) -> str:
    if doc.parent_address:
        return doc.parent_address
    if "::" in doc.qualified_address:
        mod_path, sym_path = doc.qualified_address.split("::", 1)
        if "." in sym_path:
            parent_chain = sym_path.rsplit(".", 1)[0]
            return f"{mod_path}::{parent_chain}"
        return mod_path
    return "<module-root>"


def compute_module_hints(
    documents: Sequence[CandidateDocument],
    *,
    max_hints: int = 12,
) -> list[str]:
    """Compute strictly LABEL-FREE top-level module/directory hints across an entire snapshot."""
    hints: set[str] = set()
    for doc in documents:
        if not doc.is_active:
            continue
        fp = doc.file_path.replace("\\", "/").lstrip("/")
        if "/" in fp:
            parts = fp.split("/")
            if len(parts) >= 2:
                hints.add("/".join(parts[:2]))
            else:
                hints.add(parts[0])
        else:
            hints.add(fp)
    return sorted(hints)[:max_hints]


def format_indexing_prompt(
    doc: CandidateDocument,
    *,
    max_snippet_chars: int = 200,
) -> str:
    """Task 1 prompt: source + structural hierarchy metadata -> canonical address."""
    hierarchy = _derive_parent_hierarchy(doc)
    excerpt = (doc.docstring_or_snippet or doc.signature_text or doc.symbol_name).strip()
    if len(excerpt) > max_snippet_chars:
        excerpt = excerpt[:max_snippet_chars]
    return (
        f"CODE:\n"
        f"FILE: {doc.file_path}\n"
        f"HIERARCHY: {hierarchy}\n"
        f"KIND: {doc.symbol_kind}\n"
        f"{excerpt}{PREFIX_PROMPT_DELIMITER}"
    )


def format_query_prompt(
    repo_slug: str,
    query_text: str,
    module_hints: Sequence[str],
) -> str:
    """Task 2 prompt: label-free repo/module hints + query -> canonical address."""
    hints_str = ", ".join(module_hints) if module_hints else "<none>"
    clean_q = query_text.replace("\x00", "").strip()
    return (
        f"REPO: {repo_slug}\n"
        f"HIERARCHY_HINTS: {hints_str}\n"
        f"QUERY: {clean_q}{PREFIX_PROMPT_DELIMITER}"
    )


def format_target_text(qualified_address: str, eos_token: str) -> str:
    """Format exact target completion string (leading space + canonical address + EOS)."""
    return f"{TARGET_PREFIX_SPACE}{canonicalize_address(qualified_address)}{eos_token}"


def parse_generated_address(raw_text: str) -> str:
    """Extract first non-empty candidate line from raw/unconstrained model output."""
    if not raw_text:
        return ""
    for line in raw_text.splitlines():
        cand = line.strip().strip("`").strip()
        if cand:
            return cand
    return ""


def build_masked_sequence(
    prompt_ids: Sequence[int],
    target_ids: Sequence[int],
    *,
    max_prompt_tokens: int = 256,
) -> tuple[list[int], list[int]]:
    """Left-truncate prompt ONLY (preserving delimiter & full target) and mask prompt labels."""
    if not target_ids:
        raise ValueError("Target token sequence must be non-empty.")
    p_list = list(prompt_ids[-max_prompt_tokens:]) if max_prompt_tokens > 0 else list(prompt_ids)
    t_list = list(target_ids)
    input_ids = p_list + t_list
    labels = ([-100] * len(p_list)) + t_list
    return input_ids, labels
