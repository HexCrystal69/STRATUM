"""Phase 11A — Targeted unit tests for critical security, lifecycle, and auth paths.

Closes first-party line/branch coverage gaps without denominator exclusions or trivial asserts.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from stratum_api.auth.passwords import hash_password, needs_rehash, verify_password
from stratum_core.training.checkpoints import (
    CheckpointCompatibilitySpec,
    verify_artifact_sha256,
    verify_checkpoint_compatibility,
)
from stratum_core.training.promotion import (
    PromotionCandidateMetrics,
    PromotionGateCriteria,
    evaluate_promotion_gates,
    is_valid_transition,
)


class TestPasswordHashing:
    def test_argon2id_roundtrip_and_failure_modes(self) -> None:
        hashed = hash_password("Strong-Test-Passphrase!42")
        assert hashed.startswith("$argon2id$")
        assert verify_password(hashed, "Strong-Test-Passphrase!42") is True
        assert verify_password(hashed, "wrong-passphrase") is False
        assert verify_password("not-a-valid-argon2-hash", "anything") is False
        assert needs_rehash(hashed) is False
        assert needs_rehash("corrupt-hash") is True


class TestCheckpointIntegrityAndCompatibility:
    def test_verify_artifact_sha256_states(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist.safetensors"
        ok, detail = verify_artifact_sha256(missing, "a" * 64)
        assert ok is False
        assert detail == "FILE_MISSING"

        payload = b"deterministic-safetensors-header-test"
        expected = hashlib.sha256(payload).hexdigest()
        f = tmp_path / "adapter.safetensors"
        f.write_bytes(payload)

        ok_match, got_match = verify_artifact_sha256(f, expected)
        assert ok_match is True
        assert got_match == expected

        ok_bad, got_bad = verify_artifact_sha256(f, "0" * 64)
        assert ok_bad is False
        assert got_bad == expected

    def test_compatibility_rejects_all_mismatches(self) -> None:
        base = CheckpointCompatibilitySpec(
            base_model_id="Qwen/Qwen2.5-Coder-1.5B-Instruct",
            base_model_revision="2e1fd397ee46e1388853d2af2c993145b0f1098a",
            tokenizer_sha256="a" * 64,
            target_format_version="stratum_addr_v1",
            adapter_or_weights_sha256="b" * 64,
            is_cpu_fixture_only=False,
        )
        assert verify_checkpoint_compatibility(base, base).compatible is True

        wrong_all = CheckpointCompatibilitySpec(
            base_model_id="other/model",
            base_model_revision="0000000000",
            tokenizer_sha256="c" * 64,
            target_format_version="legacy_v0",
            adapter_or_weights_sha256="short",
            is_cpu_fixture_only=True,
        )
        res = verify_checkpoint_compatibility(wrong_all, base)
        assert res.compatible is False
        assert set(res.mismatches) == {
            "base_model_id_mismatch",
            "base_model_revision_mismatch",
            "tokenizer_sha256_mismatch",
            "target_format_version_mismatch",
            "fixture_checkpoint_disallowed_for_research_scope",
            "invalid_weights_sha256_format",
        }

        fixture_only = CheckpointCompatibilitySpec(
            base_model_id=base.base_model_id,
            base_model_revision=base.base_model_revision,
            tokenizer_sha256=base.tokenizer_sha256,
            target_format_version=base.target_format_version,
            adapter_or_weights_sha256=base.adapter_or_weights_sha256,
            is_cpu_fixture_only=True,
        )
        assert verify_checkpoint_compatibility(fixture_only, base).compatible is False
        assert (
            verify_checkpoint_compatibility(
                fixture_only, base, allow_fixture_override=True
            ).compatible
            is True
        )


class TestPromotionGatesAndTransitions:
    def test_lifecycle_transitions_fail_closed(self) -> None:
        assert is_valid_transition("candidate", "verified") is True
        assert is_valid_transition("verified", "active") is True
        assert is_valid_transition("active", "verified") is True
        assert is_valid_transition("failed", "active") is False
        assert is_valid_transition("retired", "active") is False
        assert is_valid_transition("unknown", "active") is False

    def test_promotion_gates_reject_violations_and_regressions(self) -> None:
        criteria = PromotionGateCriteria()
        assert len(criteria.sha256()) == 64

        good = PromotionCandidateMetrics(
            checksum_verified=True,
            compatibility_match=True,
            published_violations=0,
            parent_val_retention_r1=0.60,
            candidate_val_retention_r1=0.58,
            parent_val_acquisition_r1=0.30,
            candidate_val_acquisition_r1=0.35,
            val_retention_n=10,
            val_acquisition_n=10,
        )
        ok_res = evaluate_promotion_gates(good, criteria)
        assert ok_res.passed is True
        assert ok_res.failed_reasons == []

        bad = PromotionCandidateMetrics(
            checksum_verified=False,
            compatibility_match=False,
            published_violations=2,
            parent_val_retention_r1=0.60,
            candidate_val_retention_r1=0.40,
            parent_val_acquisition_r1=0.30,
            candidate_val_acquisition_r1=0.20,
            val_retention_n=10,
            val_acquisition_n=10,
        )
        bad_res = evaluate_promotion_gates(bad, criteria)
        assert bad_res.passed is False
        assert len(bad_res.failed_reasons) == 5
        joined = " ".join(bad_res.failed_reasons)
        assert "checksum_verification_failed" in joined
        assert "compatibility_mismatch" in joined
        assert "published_violations_nonzero" in joined
        assert "val_retention_loss_exceeded" in joined
        assert "val_acquisition_below_gate" in joined
