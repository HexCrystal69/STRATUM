#!/usr/bin/env bash
# STRATUM Phase 05 — Live Full-Stack GPU ML-Profile Playwright E2E Runner
# Proves: React Browser -> nginx -> Docker FastAPI -> loopback GPU ML Sidecar (127.0.0.1:8090)
#         -> B6 trained_stair (b6_stair_v3_seed42) + SnapshotAddressTrie -> SHA-256 verified evidence.
# Strictly cleans up sidecar and restores default lightweight non-ML api container on exit.
# Never prints .env, passwords, or Bearer tokens.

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

TOKEN="$(openssl rand -hex 24)"
export STRATUM_ML_SIDECAR_TOKEN="$TOKEN"
OVERRIDE_FILE="$REPO_ROOT/.compose.p05_ml_e2e.override.yaml"
SIDECAR_LOG="$REPO_ROOT/artifacts/.p05_sidecar.log"
SIDECAR_PID=""

cleanup() {
  if [[ -n "$SIDECAR_PID" ]]; then
    kill "$SIDECAR_PID" >/dev/null 2>&1 || true
    wait "$SIDECAR_PID" >/dev/null 2>&1 || true
  fi
  rm -f "$OVERRIDE_FILE" "$SIDECAR_LOG"
  # Restore default lightweight non-ML API container cleanly
  docker compose up -d --no-deps api >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "[p05-e2e] Starting loopback GPU ML sidecar on 127.0.0.1:8090..."
.venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py --host 127.0.0.1 --port 8090 > "$SIDECAR_LOG" 2>&1 &
SIDECAR_PID=$!

READY=0
for i in $(seq 1 60); do
  if curl -sf -H "Authorization: Bearer ${TOKEN}" "http://127.0.0.1:8090/health" | grep -q '"trained_stair": {"available": true'; then
    READY=1
    break
  fi
  if ! kill -0 "$SIDECAR_PID" >/dev/null 2>&1; then
    echo "ERROR: ML sidecar exited prematurely:"
    cat "$SIDECAR_LOG"
    exit 1
  fi
  sleep 2
done
if [[ "$READY" -ne 1 ]]; then
  echo "ERROR: ML sidecar did not report trained_stair ready in 120s."
  cat "$SIDECAR_LOG"
  exit 1
fi
echo "[p05-e2e] Sidecar READY with B6 trained_stair (b6_stair_v3_seed42)."

cat > "$OVERRIDE_FILE" <<EOF
services:
  api:
    environment:
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:8090
      STRATUM_ML_SIDECAR_TOKEN: ${TOKEN}
EOF

docker compose -f compose.yaml -f "$OVERRIDE_FILE" up -d --no-deps api >/dev/null 2>&1
API_OK=0
for i in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1; then
    API_OK=1
    break
  fi
  sleep 1
done
[[ "$API_OK" -eq 1 ]] || { echo "ERROR: ML-attached API failed readiness"; exit 1; }
echo "[p05-e2e] API attached to loopback ML sidecar and ready."

export STRATUM_E2E_ML_PROFILE=1
export STRATUM_E2E_BASE_URL="http://localhost:${STRATUM_WEB_PORT}"
export STRATUM_E2E_USERNAME="${STRATUM_BOOTSTRAP_ADMIN_USERNAME:-admin}"
export STRATUM_E2E_PASSWORD="${STRATUM_BOOTSTRAP_ADMIN_PASSWORD:-}"

if [[ -z "$STRATUM_E2E_PASSWORD" ]]; then
  echo "ERROR: STRATUM_BOOTSTRAP_ADMIN_PASSWORD not found in .env."
  exit 1
fi

echo "[p05-e2e] Running Playwright phase05_stair.spec.ts (desktop-chrome + mobile-chrome)..."
(
  cd apps/web
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test phase05_stair.spec.ts --reporter=list
)
echo "[p05-e2e] Playwright B6 live ML-profile E2E PASSED!"
