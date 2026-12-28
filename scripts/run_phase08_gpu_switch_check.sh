#!/usr/bin/env bash
# STRATUM Phase 08 — Live GPU Dynamic LoRA Adapter Switch Proof (primary API + loopback GPU sidecar)
# Proves switching checkpoint_key from b6_stair_v3_seed42 (5c85d21a...) to
# p07_p1_selective_seed42 (d0518f0d...) genuinely loads & verifies the requested adapter!
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi

export STRATUM_API_PORT=8001
export STRATUM_WEB_PORT="${STRATUM_WEB_PORT:-3000}"
API_PORT="$STRATUM_API_PORT"
TOKEN="$(openssl rand -hex 24)"
OVERRIDE="$REPO_ROOT/.compose.p08_gpu_check.override.yaml"
SIDECAR_LOG="$REPO_ROOT/artifacts/.p08_gpu_sidecar.log"
SIDECAR_PID=""

cleanup() {
  local rc="${1:-0}"
  if [[ "$rc" != "0" && -f "$SIDECAR_LOG" ]]; then
    echo "[p08-gpu-switch] --- Sidecar log on exit (rc=${rc}) ---"
    tail -n 30 "$SIDECAR_LOG" || true
  fi
  if [[ -n "$SIDECAR_PID" ]]; then
    kill "$SIDECAR_PID" >/dev/null 2>&1 || true
    wait "$SIDECAR_PID" >/dev/null 2>&1 || true
  fi
  rm -f "$OVERRIDE" "$SIDECAR_LOG"
  docker compose up -d --no-deps api >/dev/null 2>&1 || true
}
trap 'cleanup $?' EXIT

echo "[p08-gpu-switch] Starting GPU ML sidecar on 127.0.0.1:8090..."
STRATUM_ML_SIDECAR_TOKEN="$TOKEN" .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py --host 127.0.0.1 --port 8090 > "$SIDECAR_LOG" 2>&1 &
SIDECAR_PID=$!

READY=0
for i in $(seq 1 60); do
  if curl -sf -H "Authorization: Bearer ${TOKEN}" "http://127.0.0.1:8090/health" | grep -q '"trained_stair": {"available": true'; then
    READY=1
    break
  fi
  if ! kill -0 "$SIDECAR_PID" >/dev/null 2>&1; then
    echo "ERROR: GPU sidecar exited:"
    cat "$SIDECAR_LOG"
    exit 1
  fi
  sleep 2
done
[[ "$READY" -eq 1 ]] || { echo "ERROR: GPU sidecar timeout"; cat "$SIDECAR_LOG"; exit 1; }

cat > "$OVERRIDE" <<EOF
services:
  api:
    environment:
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:8090
      STRATUM_ML_SIDECAR_TOKEN: ${TOKEN}
EOF

docker compose -f compose.yaml -f "$OVERRIDE" up -d --no-deps api
for i in $(seq 1 40); do
  curl -sf "http://127.0.0.1:${API_PORT}/health/ready" >/dev/null 2>&1 && break
  sleep 1
done

PYTHONPATH='E:\STRATUM\packages\sdk' STRATUM_USERNAME="${STRATUM_BOOTSTRAP_ADMIN_USERNAME:-admin}" \
  STRATUM_PASSWORD="${STRATUM_BOOTSTRAP_ADMIN_PASSWORD:-}" \
  .venv/Scripts/python.exe - "$API_PORT" <<'PY'
import os, sys
from stratum_sdk import StratumClient
port = sys.argv[1]
with StratumClient(f"http://127.0.0.1:{port}", timeout_seconds=60.0) as c:
    c.login(os.environ["STRATUM_USERNAME"], os.environ["STRATUM_PASSWORD"])
    repos = c.list_repositories()["items"]
    pluggy = next(r for r in repos if r.get("resolved_commit_sha"))
    rid, sha = pluggy["id"], pluggy["resolved_commit_sha"]

    q_b6 = c.query(
        repository_id=rid, commit_sha=sha, query="register a plugin hook",
        mode="trained_stair", checkpoint_key="b6_stair_v3_seed42", top_k=5,
    )
    assert q_b6["trace"]["checkpoint_key"] == "b6_stair_v3_seed42"
    assert q_b6["trace"]["adapter_sha256"].startswith("5c85d21a6b0e")
    print(f"GPU_B6_OK sha={q_b6['trace']['adapter_sha256'][:12]} lat={q_b6['latency_ms']}ms top1={q_b6['results'][0]['qualified_address'] if q_b6['results'] else None}")

    q_p1 = c.query(
        repository_id=rid, commit_sha=sha, query="register a plugin hook",
        mode="stratum", checkpoint_key="p07_p1_selective_seed42", top_k=5,
    )
    assert q_p1["trace"]["checkpoint_key"] == "p07_p1_selective_seed42"
    assert q_p1["trace"]["adapter_sha256"].startswith("d0518f0d3e85")
    assert q_p1["trace"]["degraded"] is False
    print(f"GPU_P1_SWITCH_OK sha={q_p1['trace']['adapter_sha256'][:12]} action={q_p1['trace']['route_action']} lat={q_p1['latency_ms']}ms top1={q_p1['results'][0]['qualified_address'] if q_p1['results'] else None}")
    c.logout()
PY
echo "[p08-gpu-switch] PASSED!"
