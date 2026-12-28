#!/usr/bin/env bash
# STRATUM Phase 10A — Step 4 (RTX 5070 Ti GPU Regression) + Step 5 (Live E2E + Primary Integrity)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi

REPORT="$REPO_ROOT/artifacts/phase10a_gpu_and_e2e_report.txt"
exec > >(tee "$REPORT") 2>&1

export STRATUM_API_PORT=8001
export MSYS_NO_PATHCONV=1

GPU_OV=".compose.p10a_gpu.override.yaml"
GPU_LOG="artifacts/.p10a_gpu_sidecar.log"
GPU_PID=""

cleanup() {
  local rc=$?
  local had_ov=0
  [[ -f "$GPU_OV" ]] && had_ov=1
  if [[ "$rc" != "0" && -f "$GPU_LOG" ]]; then
    echo "--- GPU sidecar log on exit (rc=${rc}) ---"
    tail -n 30 "$GPU_LOG" || true
  fi
  if [[ -n "$GPU_PID" ]]; then kill "$GPU_PID" >/dev/null 2>&1 || true; wait "$GPU_PID" >/dev/null 2>&1 || true; fi
  rm -f "$GPU_OV" "$GPU_LOG"
  if [[ "$had_ov" -eq 1 ]]; then
    docker compose up -d --no-deps api >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

echo "=== 1. Real GPU Regression on RTX 5070 Ti ==="
GPU_TOK="$(openssl rand -hex 24)"
STRATUM_ML_SIDECAR_TOKEN="$GPU_TOK" .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py \
  --host 127.0.0.1 --port 8093 > "$GPU_LOG" 2>&1 &
GPU_PID=$!

READY=0
for i in $(seq 1 60); do
  HEALTH_JSON="$(curl -sS -H "Authorization: Bearer ${GPU_TOK}" "http://127.0.0.1:8093/health" 2>/dev/null || true)"
  if [[ "$HEALTH_JSON" == *'"trained_stair": {"available": true'* ]]; then
    READY=1
    break
  fi
  if ! kill -0 "$GPU_PID" >/dev/null 2>&1; then
    echo "ERROR: GPU sidecar exited:"
    cat "$GPU_LOG"
    exit 1
  fi
  sleep 2
done
[[ "$READY" -eq 1 ]] || { echo "ERROR: GPU sidecar timeout"; tail -n 30 "$GPU_LOG"; exit 1; }

BAD_TOK_CODE="$(.venv/Scripts/python.exe -c "import httpx; print(httpx.get('http://127.0.0.1:8093/health', headers={'Authorization':'Bearer wrong_token_123456'}, timeout=5).status_code)")"
echo "GPU_SIDECAR_INVALID_TOKEN_STATUS=${BAD_TOK_CODE}"
[[ "$BAD_TOK_CODE" == "401" ]] || { echo "Expected 401!"; exit 1; }

cat > "$GPU_OV" <<EOF
services:
  api:
    environment:
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:8093
      STRATUM_ML_SIDECAR_TOKEN: ${GPU_TOK}
EOF
docker compose -f compose.yaml -f "$GPU_OV" up -d --no-deps api
for i in $(seq 1 40); do curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && break; sleep 1; done

PYTHONPATH="$(cygpath -w "$REPO_ROOT/packages/sdk")" STRATUM_USERNAME="${STRATUM_BOOTSTRAP_ADMIN_USERNAME:-admin}" \
  STRATUM_PASSWORD="${STRATUM_BOOTSTRAP_ADMIN_PASSWORD:-}" \
  .venv/Scripts/python.exe - "$STRATUM_API_PORT" <<'PY'
import concurrent.futures, json, os, subprocess, sys, time
from stratum_sdk import StratumClient
port = sys.argv[1]
with StratumClient(f"http://127.0.0.1:{port}", timeout_seconds=90.0) as c:
    c.login(os.environ["STRATUM_USERNAME"], os.environ["STRATUM_PASSWORD"])
    repos = c.list_repositories()["items"]
    pluggy = next(r for r in repos if r.get("resolved_commit_sha"))
    rid, sha = pluggy["id"], pluggy["resolved_commit_sha"]

    # Cold B6
    t0 = time.perf_counter()
    q_b6 = c.query(repository_id=rid, commit_sha=sha, query="register a plugin hook", mode="trained_stair", checkpoint_key="b6_stair_v3_seed42", top_k=5)
    b6_cold_ms = round((time.perf_counter() - t0) * 1000, 1)
    assert q_b6["trace"]["adapter_sha256"].startswith("5c85d21a6b0e")
    assert q_b6["resolved_commit_sha"] == sha

    # Warm B6
    t0w = time.perf_counter()
    q_b6w = c.query(repository_id=rid, commit_sha=sha, query="register a plugin hook", mode="trained_stair", checkpoint_key="b6_stair_v3_seed42", top_k=5)
    b6_warm_ms = round((time.perf_counter() - t0w) * 1000, 1)
    assert q_b6w["trace"]["adapter_sha256"].startswith("5c85d21a6b0e")

    # Switch to P1 adaptive adapter
    t1 = time.perf_counter()
    q_p1 = c.query(repository_id=rid, commit_sha=sha, query="register a plugin hook", mode="stratum", checkpoint_key="p07_p1_selective_seed42", top_k=5)
    p1_ms = round((time.perf_counter() - t1) * 1000, 1)
    assert q_p1["trace"]["adapter_sha256"].startswith("d0518f0d3e85")
    assert q_p1["trace"]["degraded"] is False

    # Concurrent 2-request serialized check
    def _q(_: int) -> str:
        r = c.query(repository_id=rid, commit_sha=sha, query="plugin manager register", mode="trained_stair", checkpoint_key="b6_stair_v3_seed42", top_k=5)
        assert r["resolved_commit_sha"] == sha
        return r["trace"]["adapter_sha256"][:12]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        shas = list(ex.map(_q, range(2)))

    vram = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader"]).decode().strip()
    out = {
        "b6_cold_ms": b6_cold_ms, "b6_warm_ms": b6_warm_ms,
        "b6_sha": q_b6["trace"]["adapter_sha256"][:12],
        "p1_switch_ms": p1_ms, "p1_sha": q_p1["trace"]["adapter_sha256"][:12],
        "p1_action": q_p1["trace"].get("route_action"),
        "concurrent_shas": shas, "vram_used_total": vram,
    }
    print("GPU_REGRESSION_OK " + json.dumps(out))
    open("artifacts/phase10a_gpu_report.json", "w", encoding="utf-8").write(json.dumps(out, indent=2) + "\n")
    c.logout()
PY

# Stop GPU sidecar & restore default non-ML primary API
kill "$GPU_PID" >/dev/null 2>&1 || true; wait "$GPU_PID" >/dev/null 2>&1 || true; GPU_PID=""
rm -f "$GPU_OV"
docker compose up -d --no-deps api >/dev/null
for i in $(seq 1 30); do curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && break; sleep 1; done

echo "=== 2. Live P1 + interactive mobile Playwright E2E on rebuilt hardened images ==="
env -u MSYS_NO_PATHCONV bash scripts/run_phase09_p1_mobile_e2e.sh

echo "=== 3. Primary DB AFTER integrity check (byte-for-byte vs BEFORE) & smoke ==="
INTEGRITY_SQL="
SELECT 'alembic=' || version_num FROM alembic_version
UNION ALL SELECT 'repositories=' || count(*) FROM repositories
UNION ALL SELECT 'snapshots=' || count(*) FROM snapshots
UNION ALL SELECT 'jobs=' || count(*) FROM jobs
UNION ALL SELECT 'evaluation_runs_total=' || count(*) FROM evaluation_runs
UNION ALL SELECT 'evaluation_runs_prior=' || count(*) FROM evaluation_runs WHERE protocol_id <> 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_runs_p09=' || count(*) FROM evaluation_runs WHERE protocol_id = 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_ids_md5=' || md5(string_agg(id::text, ',' ORDER BY id)) FROM evaluation_runs
UNION ALL SELECT 'model_checkpoints=' || count(*) FROM model_checkpoints
UNION ALL SELECT 'checkpoint_keys_md5=' || md5(string_agg(checkpoint_key || ':' || adapter_or_weights_sha256, ',' ORDER BY checkpoint_key)) FROM model_checkpoints
UNION ALL SELECT 'dynamic_memory_revisions=' || count(*) FROM dynamic_memory_revisions;
"
docker exec stratum-postgres-1 sh -c \
  'psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A -c "$1"' -- "$INTEGRITY_SQL" \
  | tee artifacts/phase10a_primary_after.txt
diff -u artifacts/phase10a_primary_before.txt artifacts/phase10a_primary_after.txt
echo "PRIMARY_INTEGRITY_IDENTICAL=true"
bash scripts/smoke_test.sh
echo "=== Phase 10A GPU + E2E + Integrity COMPLETE ==="
