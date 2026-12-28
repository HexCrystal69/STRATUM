"""Deterministic symbol version, lineage, and generation manifest identifiers."""

import hashlib
import json
import uuid
from collections.abc import Sequence
from typing import Any


def make_symbol_version_id(
    repository_id: uuid.UUID,
    commit_sha: str,
    qualified_address: str,
) -> str:
    """Deterministic snapshot-scoped immutable symbol version ID."""
    payload = f"{repository_id}|{commit_sha}|{qualified_address}".encode()
    return "sv_" + hashlib.sha256(payload).hexdigest()[:32]


def make_initial_lineage_id(
    repository_id: uuid.UUID,
    commit_sha: str,
    qualified_address: str,
    salt: str = "",
) -> str:
    """Deterministic lineage ID assigned monotonically at first observation or split."""
    suffix = f"|{salt}" if salt else ""
    payload = f"lineage|{repository_id}|{commit_sha}|{qualified_address}{suffix}".encode()
    return "ln_" + hashlib.sha256(payload).hexdigest()[:32]


def build_generation_manifest(
    symbols: Sequence[dict[str, Any]],
) -> tuple[dict[str, Any], str]:
    """Build canonical generation manifest + deterministic SHA-256 (Phase 05 trie input).

    Matches the exact hashing algorithm used in migration 0003 backfill.
    """
    ordered = sorted(
        [
            {
                "qualified_address": str(s["qualified_address"]),
                "symbol_version_id": str(s["symbol_version_id"]),
                "lineage_id": str(s["lineage_id"]),
                "symbol_kind": str(s["symbol_kind"]),
                "file_path": str(s["file_path"]),
                "body_hash": str(s["body_hash"]),
            }
            for s in symbols
        ],
        key=lambda item: item["qualified_address"],
    )
    payload: dict[str, Any] = {
        "schema_version": "stratum_generation_manifest_v1",
        "active_symbol_count": len(ordered),
        "symbols": ordered,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    return payload, digest
