"""Explicit resource, quota, and parser safety budgets for repository ingestion."""

from dataclasses import dataclass


@dataclass(frozen=True)
class IngestionLimits:
    """Bounded operational limits enforced during acquisition and parsing."""

    max_repo_bytes: int = 100 * 1024 * 1024  # 100 MiB total fetched/read bytes
    max_file_bytes: int = 1 * 1024 * 1024  # 1 MiB per source file
    max_tree_entries: int = 10_000
    max_python_files: int = 2_500
    max_symbols_per_snapshot: int = 50_000
    max_ast_depth: int = 128
    max_ast_nodes: int = 200_000
    git_timeout_seconds: int = 120
    file_parse_timeout_seconds: float = 5.0
    max_evidence_bytes: int = 64 * 1024  # 64 KiB cap on API evidence responses
    max_signature_chars: int = 512
    max_path_chars: int = 512
    allow_partial_snapshot: bool = True


DEFAULT_LIMITS = IngestionLimits()

# Exact canonical public HTTPS origins approved from Phase 00 candidate_repositories.yaml
ALLOWLISTED_PUBLIC_ORIGINS: dict[str, str] = {
    "https://github.com/pallets/click": "BSD-3-Clause",
    "https://github.com/encode/httpx": "BSD-3-Clause",
    "https://github.com/pytest-dev/pluggy": "MIT",
    "https://github.com/pallets/itsdangerous": "BSD-3-Clause",
    "https://github.com/python-attrs/attrs": "MIT",
}

TRUSTED_FIXTURE_ID = "stratum-fixture-py"
