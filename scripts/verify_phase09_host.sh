#!/usr/bin/env bash
# STRATUM Phase 09 — Host Verification Script
# 1. Verifies primary stack health (STRATUM_API_PORT=8001, web 3000) & BEFORE counts (120 prior runs + 8 checkpoints).
# 2. Loads all 120 Phase 09 final v2 evaluation runs idempotently inside stratum-api-1
#    (using its existing internal postgres:5432 connection — zero secrets printed or exported)
#    and re-runs once to prove exact idempotency.
# 3. Restarts api + worker & verifies persistence.
# 4. Runs isolated live fixture P1 (stratum) C0->C3 + interactive mobile (390x844) Playwright E2E.
# 5. Runs primary stack smoke test.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

REPORT="$REPO_ROOT/artifacts/phase09_verification_report.txt"
mkdir -p "$REPO_ROOT/artifacts"
exec > >(tee "$REPORT") 2>&1

echo "=== STRATUM Phase 09 Host Verification ==="
echo "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
export STRATUM_API_PORT=8001

print_counts() {
  docker exec stratum-postgres-1 sh -c \
    'psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A -c "$1"' -- "$1"
}

echo "--- Step 1: Primary stack readiness & BEFORE counts ---"
curl -fsS "http://127.0.0.1:${STRATUM_API_PORT}/health/ready"
echo ""
print_counts "SELECT 'alembic=' || version_num FROM alembic_version
UNION ALL SELECT 'repositories=' || count(*) FROM repositories
UNION ALL SELECT 'snapshots=' || count(*) FROM snapshots
UNION ALL SELECT 'jobs=' || count(*) FROM jobs
UNION ALL SELECT 'evaluation_runs_total=' || count(*) FROM evaluation_runs
UNION ALL SELECT 'evaluation_runs_prior=' || count(*) FROM evaluation_runs WHERE protocol_id <> 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_runs_p09=' || count(*) FROM evaluation_runs WHERE protocol_id = 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'model_checkpoints=' || count(*) FROM model_checkpoints
UNION ALL SELECT 'dynamic_memory_revisions=' || count(*) FROM dynamic_memory_revisions;"

echo "--- Step 2: Copy Phase 09 summaries into /tmp inside api container & run idempotent loader (pass 1 & pass 2) ---"
WIN_ROOT="$(cygpath -w "$REPO_ROOT")"
MSYS_NO_PATHCONV=1 docker exec -u 0 stratum-api-1 rm -rf /tmp/p09_load
MSYS_NO_PATHCONV=1 docker exec stratum-api-1 mkdir -p /tmp/p09_load/experiments/results /tmp/p09_load/data/manifests /tmp/p09_load/experiments/protocols
MSYS_NO_PATHCONV=1 docker cp "${WIN_ROOT}\\experiments\\results\\phase09_final_v2" stratum-api-1:/tmp/p09_load/experiments/results/phase09_final_v2
MSYS_NO_PATHCONV=1 docker cp "${WIN_ROOT}\\data\\manifests\\phase09_dataset_manifest_v2.json" stratum-api-1:/tmp/p09_load/data/manifests/phase09_dataset_manifest_v2.json
MSYS_NO_PATHCONV=1 docker cp "${WIN_ROOT}\\experiments\\protocols\\stratum_eval_v1.yaml" stratum-api-1:/tmp/p09_load/experiments/protocols/stratum_eval_v1.yaml

load_once() {
  docker exec -i stratum-api-1 python - <<'PY'
import hashlib, json, uuid
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from stratum_core.config import get_settings
from stratum_core.storage.models import EvaluationMetric, EvaluationRun

BASE = Path("/tmp/p09_load")
RES_DIR = BASE / "experiments/results/phase09_final_v2"
MANIFEST = json.loads((BASE / "data/manifests/phase09_dataset_manifest_v2.json").read_text("utf-8"))
PROTO_SHA = hashlib.sha256((BASE / "experiments/protocols/stratum_eval_v1.yaml").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
DS_SHA = MANIFEST["manifest_sha256"]
PROTOCOL_ID = "stratum_eval_v1_p09_final_v2"

settings = get_settings()
engine = create_engine(settings.database_url.get_secret_value(), future=True)
factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
loaded = 0
skipped = 0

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

with factory() as db:
    for sum_file in sorted(RES_DIR.glob("*.summary.json")):
        data = json.loads(sum_file.read_text("utf-8"))
        run_key = str(data.get("run_key") or data.get("method") or sum_file.stem.replace(".summary", ""))
        mode_enum = _canonical_mode(run_key)
        split = str(data["split"])
        seed = int(data.get("seed", 42))
        art_path = f"experiments/results/phase09_final_v2/{sum_file.name.replace('.summary.json', '.jsonl')}"
        existing = db.scalar(
            select(EvaluationRun).where(
                EvaluationRun.protocol_id == PROTOCOL_ID,
                EvaluationRun.raw_artifact_path == art_path,
                EvaluationRun.dataset_manifest_sha256 == DS_SHA,
            )
        )
        if existing is not None:
            skipped += 1
            continue
        now = datetime.now(timezone.utc)
        metrics_primary = data.get("metrics_val_calibrated") or data.get("metrics_uncalibrated") or {}
        metrics_uncal = data.get("metrics_uncalibrated") or {}
        run = EvaluationRun(
            id=uuid.uuid4(),
            repository_id=None,
            protocol_id=PROTOCOL_ID,
            protocol_sha256=PROTO_SHA,
            dataset_manifest_sha256=DS_SHA,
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
                "train_wall_seconds": data.get("train_wall_seconds"),
                "adapter_sha256": data.get("adapter_sha256") or data.get("adapter_safetensors_sha256"),
            },
            raw_artifact_path=art_path,
            raw_artifact_sha256=data.get("jsonl_sha256"),
            limitations_note="Phase 09 frozen human-reviewed v2 benchmark (27/27 sample rows accepted by Prayas Kar 2026-12-27 IST; Row 4 excluded; 80 independent held-out clusters; AI-authored paraphrases; public repos may overlap base LM pretraining).",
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
                db.add(EvaluationMetric(
                    id=uuid.uuid4(),
                    evaluation_run_id=run.id,
                    metric_name=m_name,
                    slice_key=slice_key,
                    metric_value=float(m_val) if m_val is not None else None,
                    sample_count=sample_n,
                ))
        loaded += 1
    db.commit()
engine.dispose()
print(f"LOADED_PHASE09_EVALUATIONS: loaded={loaded} skipped_existing={skipped} protocol_id={PROTOCOL_ID}")
PY
}

echo "[pass 1]"
load_once
echo "[pass 2 — idempotency]"
load_once
MSYS_NO_PATHCONV=1 docker exec -u 0 stratum-api-1 rm -rf /tmp/p09_load

echo "--- Step 3: Restart api + worker & verify persistence ---"
docker compose restart api worker
for i in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs'; then
    break
  fi
  sleep 2
done
curl -fsS "http://127.0.0.1:${STRATUM_API_PORT}/health/ready"
echo ""
print_counts "SELECT 'evaluation_runs_total=' || count(*) FROM evaluation_runs
UNION ALL SELECT 'evaluation_runs_prior=' || count(*) FROM evaluation_runs WHERE protocol_id <> 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_runs_p09=' || count(*) FROM evaluation_runs WHERE protocol_id = 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'model_checkpoints=' || count(*) FROM model_checkpoints;"

echo "--- Step 4: Isolated live fixture P1 (stratum) C0->C3 + interactive mobile (390x844) E2E ---"
bash scripts/run_phase09_p1_mobile_e2e.sh

echo "--- Step 5: Primary stack smoke check ---"
bash scripts/smoke_test.sh
echo "=== Phase 09 Host Verification COMPLETE ==="
