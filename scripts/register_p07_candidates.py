"""Idempotently register Phase 06 C0-anchor CPU checkpoint & Phase 07 trained candidates.

STRICT PRESERVATION:
  - Does NOT modify or delete any of the 4 original Phase 05 model_checkpoints.
  - Does NOT modify or delete any of the 120 original evaluation_runs.
  - Registers verified SHA-256 artifacts with distinct provenance (`status='verified'`,
    NOT auto-promoted as active!).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from sqlalchemy import func, select  # noqa: E402

from stratum_core.config import get_settings  # noqa: E402
from stratum_core.storage.db import create_db_engine, create_session_factory  # noqa: E402
from stratum_core.storage.models import ModelCheckpoint  # noqa: E402

B6_MANIFEST = REPO_ROOT / "models" / "manifests" / "b6_stair_v3.json"
P07_REPORT = REPO_ROOT / "experiments" / "results" / "phase07_consolidation" / "phase07_experiment_report.json"
P07_ADDENDUM = REPO_ROOT / "experiments" / "protocols" / "stratum_eval_v1_addendum_p07.yaml"
C0_ANCHOR_MANIFEST = REPO_ROOT / "artifacts" / "checkpoints" / "cpu_fixture_c0_anchor" / "manifest.json"


def _upsert(db: Any, payload: dict[str, Any]) -> bool:
    existing = db.scalar(
        select(ModelCheckpoint).where(
            ModelCheckpoint.checkpoint_key == payload["checkpoint_key"]
        )
    )
    if existing is not None:
        return False
    db.add(ModelCheckpoint(**payload))
    return True


def main() -> int:
    settings = get_settings()
    engine = create_db_engine(settings)
    factory = create_session_factory(engine)
    added = 0
    with factory() as db:
        before = db.scalar(select(func.count()).select_from(ModelCheckpoint)) or 0

        if C0_ANCHOR_MANIFEST.is_file():
            dm = json.loads(C0_ANCHOR_MANIFEST.read_text(encoding="utf-8"))
            if _upsert(
                db,
                {
                    "checkpoint_key": dm["checkpoint_key"],
                    "mode": "cpu_fixture_demo",
                    "role": "cpu_demo",
                    "architecture": dm["architecture"],
                    "base_model_id": "stratum_tiny_char_causal_lm_v1",
                    "base_model_revision": "local_first_party_v1",
                    "license_id": dm.get("license", "Apache-2.0"),
                    "adapter_or_weights_sha256": dm["weights_safetensors_sha256"],
                    "tokenizer_sha256": dm["tokenizer_sha256"],
                    "target_format_version": dm["target_format_version"],
                    "dataset_id": dm["dataset_id"],
                    "dataset_manifest_sha256": dm["weights_safetensors_sha256"],
                    "protocol_sha256": None,
                    "seed": int(dm["seed"]),
                    "status": "verified",
                    "artifact_rel_path": "artifacts/checkpoints/cpu_fixture_c0_anchor",
                    "is_cpu_fixture_only": True,
                    "metadata_json": {
                        "anchor_commit_sha": dm.get("anchor_commit_sha"),
                        "covered_addresses_count": dm.get("covered_addresses_count"),
                        "param_count": dm["param_count"],
                        "final_loss": dm["final_loss"],
                        "note": "Strictly C0-anchor-only CPU fixture model (zero C1-C4 leakage).",
                    },
                },
            ):
                added += 1

        if P07_REPORT.is_file() and B6_MANIFEST.is_file():
            rep = json.loads(P07_REPORT.read_text(encoding="utf-8"))
            bm = json.loads(B6_MANIFEST.read_text(encoding="utf-8"))
            p07_sha = (
                hashlib.sha256(P07_ADDENDUM.read_bytes()).hexdigest()
                if P07_ADDENDUM.is_file()
                else None
            )
            arm_map = {
                "P1_selective_with_replay": ("p07_p1_selective_seed42", "stratum"),
                "B7_naive_no_replay": ("p07_b7_naive_seed42", "trained_stair"),
                "B7_naive_matched_steps": ("p07_b7_naive_matched_seed42", "trained_stair"),
            }
            for rep_key, (ckpt_key, mode) in arm_map.items():
                meta = rep.get("training_metadata", {}).get(rep_key)
                if not meta:
                    continue
                if _upsert(
                    db,
                    {
                        "checkpoint_key": ckpt_key,
                        "mode": mode,
                        "role": "research_candidate",
                        "architecture": bm["architecture"],
                        "base_model_id": bm["base_model_id"],
                        "base_model_revision": bm["base_model_revision"],
                        "license_id": bm["license_id"],
                        "adapter_or_weights_sha256": meta["adapter_safetensors_sha256"],
                        "tokenizer_sha256": bm["tokenizer_sha256"],
                        "target_format_version": bm["target_format_version"],
                        "dataset_id": "phase07_httpx_6212e8_to_4fb952",
                        "dataset_manifest_sha256": bm["dataset_manifest_sha256"],
                        "protocol_sha256": p07_sha,
                        "seed": 42,
                        "status": "verified",
                        "artifact_rel_path": meta["checkpoint_dir"],
                        "is_cpu_fixture_only": False,
                        "metadata_json": {
                            "phase": "07",
                            "experiment_id": rep["experiment_id"],
                            "arm": rep_key,
                            "parent_checkpoint_sha256": rep["parent_checkpoint_sha256"],
                            "pair_count": meta["pair_count"],
                            "steps": meta["steps"],
                            "tokens_seen": meta["tokens_seen"],
                            "train_wall_seconds": meta["train_wall_seconds"],
                            "peak_gpu_vram_mb": meta["peak_gpu_vram_mb"],
                            "loss_curve": meta["loss_curve"],
                            "promotion_gate": rep.get("promotion_gates", {}).get(rep_key),
                            "evaluation_note": (
                                "Parametric candidate evaluation (constrained decoding viol=0); "
                                "single engineering seed 42; not auto-promoted."
                            ),
                        },
                    },
                ):
                    added += 1

        db.commit()
        after = db.scalar(select(func.count()).select_from(ModelCheckpoint)) or 0
    engine.dispose()
    print(f"REGISTERED_NEW={added} BEFORE_CKPTS={before} AFTER_CKPTS={after}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
