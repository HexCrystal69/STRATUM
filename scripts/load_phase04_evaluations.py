"""Idempotently load genuine Phase 04 baseline summaries into PostgreSQL evaluation_runs/metrics."""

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

RESULTS_DIR = REPO_ROOT / "experiments" / "results" / "phase04_baselines_v1"


def main() -> int:
    db_url = os.environ.get("STRATUM_DATABASE_URL", "").strip()
    if not db_url:
        print("ERROR: STRATUM_DATABASE_URL not set.", file=sys.stderr)
        return 1
    if not RESULTS_DIR.is_dir():
        print(f"ERROR: Results directory missing: {RESULTS_DIR}", file=sys.stderr)
        return 1

    engine = create_engine(db_url, future=True)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    loaded = 0
    skipped = 0

    with factory() as db:
        for sum_file in sorted(RESULTS_DIR.glob("*.summary.json")):
            data = json.loads(sum_file.read_text(encoding="utf-8"))
            existing = db.scalar(
                select(EvaluationRun).where(
                    EvaluationRun.protocol_id == data["protocol_id"],
                    EvaluationRun.mode == data["mode"],
                    EvaluationRun.split == data["split"],
                    EvaluationRun.seed == int(data["seed"]),
                    EvaluationRun.dataset_manifest_sha256 == data["dataset_manifest_sha256"],
                )
            )
            if existing is not None:
                skipped += 1
                continue

            now = datetime.now(UTC)
            run = EvaluationRun(
                id=uuid.uuid4(),
                repository_id=None,  # multi-repo public benchmark evaluation
                protocol_id=data["protocol_id"],
                protocol_sha256=data["protocol_sha256"],
                dataset_manifest_sha256=data["dataset_manifest_sha256"],
                mode=data["mode"],
                model_id=data.get("model_id"),
                model_revision=data.get("model_revision"),
                split=data["split"],
                seed=int(data["seed"]),
                status=data["status"],
                hardware_json=data.get("hardware", {}),
                config_json={
                    **data.get("config", {}),
                    "index_wall_seconds": data.get("index_wall_seconds", 0.0),
                    "train_wall_seconds": data.get("train_wall_seconds", 0.0),
                },
                raw_artifact_path=data.get("per_query_jsonl"),
                raw_artifact_sha256=data.get("per_query_sha256"),
                limitations_note=data.get("limitations_note"),
                created_at=now,
                finished_at=now,
            )
            db.add(run)
            db.flush()

            slices: list[tuple[str, dict[str, object]]] = [("overall", data.get("overall", {}))]
            for cat, vals in sorted(data.get("by_category", {}).items()):
                slices.append((f"category:{cat}", vals))
            for lc, vals in sorted(data.get("by_lexical_class", {}).items()):
                slices.append((f"lexical:{lc}", vals))

            for slice_key, metrics_dict in slices:
                sample_n = int(metrics_dict.get("query_count") or 0)
                for m_name, m_val in metrics_dict.items():
                    if m_name in ("query_count", "answerable_count", "no_answer_count"):
                        continue
                    if m_val is not None and not isinstance(m_val, (int, float)):
                        continue
                    db.add(
                        EvaluationMetric(
                            id=uuid.uuid4(),
                            evaluation_run_id=run.id,
                            metric_name=m_name,
                            slice_key=slice_key[:128],
                            metric_value=float(m_val) if m_val is not None else None,
                            sample_count=sample_n,
                        )
                    )
            loaded += 1
        db.commit()

    engine.dispose()
    print(f"LOADED_EVALUATIONS: loaded={loaded} skipped_existing={skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
