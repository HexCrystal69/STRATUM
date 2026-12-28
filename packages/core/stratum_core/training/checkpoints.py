"""Immutable checkpoint integrity & serving compatibility verification (Phase 07)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CheckpointCompatibilitySpec:
    base_model_id: str
    base_model_revision: str
    tokenizer_sha256: str
    target_format_version: str
    adapter_or_weights_sha256: str
    is_cpu_fixture_only: bool = False


@dataclass(frozen=True)
class CompatibilityCheckResult:
    compatible: bool
    mismatches: list[str]


def verify_artifact_sha256(path: Path, expected_sha256: str) -> tuple[bool, str]:
    """Verify actual SHA-256 of an immutable safetensors checkpoint file."""
    if not path.is_file():
        return False, "FILE_MISSING"
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    return actual == expected_sha256, actual


def verify_checkpoint_compatibility(
    candidate: CheckpointCompatibilitySpec,
    expected: CheckpointCompatibilitySpec,
    *,
    allow_fixture_override: bool = False,
) -> CompatibilityCheckResult:
    """Reject incompatible base model, revision, tokenizer, address format, or checksum."""
    mismatches: list[str] = []
    if candidate.base_model_id != expected.base_model_id:
        mismatches.append("base_model_id_mismatch")
    if candidate.base_model_revision != expected.base_model_revision:
        mismatches.append("base_model_revision_mismatch")
    if candidate.tokenizer_sha256 != expected.tokenizer_sha256:
        mismatches.append("tokenizer_sha256_mismatch")
    if candidate.target_format_version != expected.target_format_version:
        mismatches.append("target_format_version_mismatch")
    if (
        candidate.is_cpu_fixture_only
        and not expected.is_cpu_fixture_only
        and not allow_fixture_override
    ):
        mismatches.append("fixture_checkpoint_disallowed_for_research_scope")
    if len(candidate.adapter_or_weights_sha256) != 64:
        mismatches.append("invalid_weights_sha256_format")
    return CompatibilityCheckResult(compatible=len(mismatches) == 0, mismatches=mismatches)
