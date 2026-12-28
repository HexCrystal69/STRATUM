"""Idempotently load Phase 05 B6 evaluation runs & model_checkpoints into PostgreSQL.

Preserves ALL 93 prior evaluation_runs (15 v1 + 39 v2 + 39 v3) completely untouched!
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from sqlalchemy import func, select  # noqa: E402

from stratum_core.config import get_settings  # noqa: E402
from stratum_core.storage.db import create_db_engine, create_session_factory  # noqa: E402
from stratum_core.storage.models import (  # noqa: E402
    EvaluationMetric,
    EvaluationRun,
    ModelCheckpoint,
)

B6_RESULTS_DIR = REPO_ROOT / "experiments" / "results" / "phase05_b6_v3"
B6_MANIFEST = REPO_ROOT / "models" / "manifests" / "b6_stair_v3.json"
CPU_DEMO_MANIFEST = REPO_ROOT / "artifacts" / "checkpoints" / "cpu_fixture_demo" / "manifest.json"


def _upsert_checkpoint(db: Any, payload: dict[str, Any]) -> bool:
    existing = db.scalar(
        select(ModelCheckpoint).where(
            ModelCheckpoint.checkpoint_key == payload["checkpoint_key"]
        )
    )
    if existing is not None:
        return False
    db.add(ModelCheckpoint(**payload))
    return True


def _load_eval_summary(db: Any, summary_path: Path) -> bool:
    s = json.loads(summary_path.read_text(encoding="utf-8"))
    pq_sha = s["per_query_sha256"]
    existing = db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.mode == s["mode"],
            EvaluationRun.split == s["split"],
            EvaluationRun.seed == int(s["seed"]),
            EvaluationRun.raw_artifact_sha256 == pq_sha,
        )
    )
    if existing is not None:
        return False
    run_id = uuid.uuid4()
    now = datetime.now(UTC)
    db.add(
        EvaluationRun(
            id=run_id,
            repository_id=None,
            protocol_id=s["protocol_id"],
            protocol_sha256=s["protocol_sha256"],
            dataset_manifest_sha256=s["dataset_manifest_sha256"],
            index_generation_id=None,
            mode=s["mode"],
            model_id=s.get("model_id"),
            model_revision=s.get("model_revision"),
            split=s["split"],
            seed=int(s["seed"]),
            status=s["status"],
            hardware_json=s.get("hardware", {}),
            config_json={
                **s.get("config", {}),
                "variant": s.get("variant"),
                "stem": s.get("stem"),
                "calibration": s.get("calibration"),
                "raw_error_breakdown": s.get("raw_error_breakdown"),
            },
            raw_artifact_path=s.get("per_query_jsonl"),
            raw_artifact_sha256=pq_sha,
            limitations_note=s.get("limitations_note"),
            created_by=None,
            created_at=now,
            finished_at=now,
        )
    )
    db.flush()

    def _add_slice(slice_key: str, block: dict[str, Any]) -> None:
        n_val = int(block.get("n", block.get("query_count", 0)) or 0)
        for mname, mval in block.items():
            if mname in ("n", "query_count", "answerable_n", "no_answer_n"):
                continue
            if isinstance(mval, (int, float)) and not isinstance(mval, bool):
                db.add(
                    EvaluationMetric(
                        evaluation_run_id=run_id,
                        metric_name=mname,
                        slice_key=slice_key,
                        metric_value=float(mval),
                        sample_count=n_val,
                    )
                )

    _add_slice("overall", s.get("overall", {}))
    for sl, blk in s.get("by_slice_type", {}).items():
        _add_slice(f"slice:{sl}", blk)
    for lc, blk in s.get("by_lexical_class", {}).items():
        _add_slice(f"lex:{lc}", blk)
    for ct, blk in s.get("by_category", {}).items():
        _add_slice(f"cat:{ct}", blk)
    return True


def main() -> int:
    settings = get_settings()
    engine = create_db_engine(settings)
    factory = create_session_factory(engine)
    loaded_ckpts = 0
    loaded_runs = 0
    with factory() as db:
        before_runs = db.scalar(select(func.count()).select_from(EvaluationRun)) or 0

        if CPU_DEMO_MANIFEST.is_file():
            dm = json.loads(CPU_DEMO_MANIFEST.read_text(encoding="utf-8"))
            if _upsert_checkpoint(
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
                    "artifact_rel_path": "artifacts/checkpoints/cpu_fixture_demo",
                    "is_cpu_fixture_only": True,
                    "metadata_json": {
                        "param_count": dm["param_count"],
                        "untrained_r1": dm["untrained_probe_eval"]["recall_at_1"],
                        "trained_r1": dm["trained_probe_eval"]["recall_at_1"],
                        "final_loss": dm["final_loss"],
                    },
                },
            ):
                loaded_ckpts += 1

        if B6_MANIFEST.is_file():
            bm = json.loads(B6_MANIFEST.read_text(encoding="utf-8"))
            for seed_str, sd in sorted(bm.get("seeds", {}).items()):
                status = "active" if seed_str == "42" else "verified"
                if _upsert_checkpoint(
                    db,
                    {
                        "checkpoint_key": f"b6_stair_v3_seed{seed_str}",
                        "mode": "trained_stair",
                        "role": "research_candidate",
                        "architecture": bm["architecture"],
                        "base_model_id": bm["base_model_id"],
                        "base_model_revision": bm["base_model_revision"],
                        "license_id": bm["license_id"],
                        "adapter_or_weights_sha256": sd["adapter_safetensors_sha256"],
                        "tokenizer_sha256": bm["tokenizer_sha256"],
                        "target_format_version": bm["target_format_version"],
                        "dataset_id": bm["dataset_id"],
                        "dataset_manifest_sha256": bm["dataset_manifest_sha256"],
                        "protocol_sha256": bm["addendum_sha256"],
                        "seed": int(seed_str),
                        "status": status,
                        "artifact_rel_path": sd["checkpoint_dir"],
                        "is_cpu_fixture_only": False,
                        "metadata_json": {
                            "loss_curve": sd["loss_curve"],
                            "train_wall_seconds": sd["train_wall_seconds"],
                            "peak_gpu_vram_mb": sd["peak_gpu_vram_mb"],
                            "train_anchor_diagnostic": sd["train_anchor_diagnostic"],
                            "calibration": sd["calibration"],
                        },
                    },
                ):
                    loaded_ckpts += 1

        if B6_RESULTS_DIR.is_dir():
            for sp in sorted(B6_RESULTS_DIR.glob("*.summary.json")):
                if _load_eval_summary(db, sp):
                    loaded_runs += 1

        db.commit()
        after_runs = db.scalar(select(func.count()).select_from(EvaluationRun)) or 0
        total_ckpts = db.scalar(select(func.count()).select_from(ModelCheckpoint)) or 0

    engine.dispose()
    print(
        f"LOADED_CKPTS={loaded_ckpts} TOTAL_CKPTS={total_ckpts} "
        f"LOADED_RUNS={loaded_runs} BEFORE_RUNS={before_runs} AFTER_RUNS={after_runs}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
