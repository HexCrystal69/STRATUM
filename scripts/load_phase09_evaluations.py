#!/usr/bin/env python3
"""Idempotently load Phase 09 final v2 evaluation runs into PostgreSQL.

Preserves ALL 120 prior evaluation_runs (v1/v2/v3/B6) and 8 model_checkpoints untouched.
Uses distinct protocol_id="stratum_eval_v1_p09_final_v2" and exact dataset_manifest_sha256
(4a12fed531fb5ffdb29763b84cd2ba5a3de05d832b3708bd7e1d8a091f1675b0).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_core.storage.models import EvaluationMetric, EvaluationRun  # noqa: E402

RES_DIR = REPO_ROOT / "experiments" / "results" / "phase09_final_v2"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase09_dataset_manifest_v2.json"
PROTOCOL_PATH = REPO_ROOT / "experiments" / "protocols" / "stratum_eval_v1.yaml"
PROTOCOL_ID = "stratum_eval_v1_p09_final_v2"


def _lf_sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _canonical_mode(run_key: str) -> str:
    if run_key.startswith("B1_"):
        return "bm25"
    if run_key.startswith("B2_"):
        return "dense"
    if run_key.startswith("B3_"):
        return "hybrid"
    if run_key.startswith("B4_"):
        return "dsi"
    if run_key.startswith("B5_"):
        return "zero_shot_structural"
    if run_key.startswith(("P1_", "A3_", "A4_")):
        return "stratum"
    return "trained_stair"


def main() -> int:
    db_url = os.environ.get("STRATUM_DATABASE_URL", "").strip()
    if not db_url:
        print("ERROR: STRATUM_DATABASE_URL not set.", file=sys.stderr)
        return 1
    if not RES_DIR.is_dir():
        print(f"ERROR: Results directory missing: {RES_DIR}", file=sys.stderr)
        return 1

    manifest = json.loads(MANIFEST_PATH.read_text("utf-8"))
    proto_sha = _lf_sha256(PROTOCOL_PATH)
    ds_sha = manifest["manifest_sha256"]

    engine = create_engine(db_url, future=True)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    loaded = 0
    skipped = 0

    with factory() as db:
        for sum_file in sorted(RES_DIR.glob("*.summary.json")):
            data = json.loads(sum_file.read_text("utf-8"))
            run_key = str(data.get("run_key") or data.get("method") or sum_file.stem.replace(".summary", ""))
            mode_enum = _canonical_mode(run_key)
            split = str(data["split"])
            seed = int(data.get("seed", 42))
            art_path = str(sum_file.with_name(sum_file.name.replace(".summary.json", ".jsonl")).relative_to(REPO_ROOT)).replace("\\", "/")

            existing = db.scalar(
                select(EvaluationRun).where(
                    EvaluationRun.protocol_id == PROTOCOL_ID,
                    EvaluationRun.raw_artifact_path == art_path,
                    EvaluationRun.dataset_manifest_sha256 == ds_sha,
                )
            )
            if existing is not None:
                skipped += 1
                continue

            now = datetime.now(UTC)
            metrics_primary = data.get("metrics_val_calibrated") or data.get("metrics_uncalibrated") or {}
            metrics_uncal = data.get("metrics_uncalibrated") or {}

            run = EvaluationRun(
                id=uuid.uuid4(),
                repository_id=None,
                protocol_id=PROTOCOL_ID,
                protocol_sha256=proto_sha,
                dataset_manifest_sha256=ds_sha,
                mode=mode_enum,
                model_id=data.get("model_id", "Qwen/Qwen2.5-Coder-1.5B-Instruct" if not run_key.startswith(("B1", "B2", "B3")) else ("BAAI/bge-small-en-v1.5" if run_key.startswith(("B2", "B3")) else None)),
                model_revision=data.get("model_revision"),
                split=split,
                seed=seed,
                status="succeeded",
                hardware_json={"device": data.get("device", "cuda"), "peak_gpu_vram_mb": data.get("peak_gpu_vram_mb")},
                config_json={
                    "run_key": run_key,
                    "method": data.get("method", run_key),
                    "deterministic": bool(data.get("deterministic", False)),
                    "calibration": data.get("calibration"),
                    "router_calibration": data.get("router_calibration"),
                    "train_wall_seconds": data.get("train_wall_seconds"),
                    "adapter_sha256": data.get("adapter_sha256") or data.get("adapter_safetensors_sha256"),
                },
                raw_artifact_path=art_path,
                raw_artifact_sha256=data.get("jsonl_sha256"),
                limitations_note=(
                    "Phase 09 frozen human-reviewed v2 benchmark (27/27 sample rows accepted by Prayas Kar 2026-12-27 IST; "
                    "Row 4 excluded; 81 held-out families / 80 independent cross-repo semantic clusters; "
                    "AI-authored paraphrases; public repos may overlap base LM pretraining)."
                ),
                created_at=now,
                finished_at=now,
            )
            db.add(run)
            db.flush()

            for slice_key, mdict in (("overall", metrics_primary), ("uncalibrated", metrics_uncal)):
                sample_n = int(mdict.get("query_count") or 0)
                for m_name, m_val in mdict.items():
                    if m_name in ("query_count", "answerable_count", "no_answer_count"):
                        continue
                    if m_val is not None and not isinstance(m_val, (int, float)):
                        continue
                    db.add(
                        EvaluationMetric(
                            id=uuid.uuid4(),
                            evaluation_run_id=run.id,
                            metric_name=m_name,
                            slice_key=slice_key,
                            metric_value=float(m_val) if m_val is not None else None,
                            sample_count=sample_n,
                        )
                    )
            loaded += 1
        db.commit()

    engine.dispose()
    print(f"LOADED_PHASE09_EVALUATIONS: loaded={loaded} skipped_existing={skipped} protocol_id={PROTOCOL_ID}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
