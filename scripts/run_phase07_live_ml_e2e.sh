#!/usr/bin/env bash
# STRATUM Phase 07 — Live GPU ML-Profile Playwright E2E for P1 (`stratum`) Adaptive Routing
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
OVERRIDE_FILE="$REPO_ROOT/.compose.p07_ml_e2e.override.yaml"
SIDECAR_LOG="$REPO_ROOT/artifacts/.p07_sidecar.log"
SIDECAR_PID=""

cleanup() {
  if [[ -n "$SIDECAR_PID" ]]; then
    kill "$SIDECAR_PID" >/dev/null 2>&1 || true
    wait "$SIDECAR_PID" >/dev/null 2>&1 || true
  fi
  rm -f "$OVERRIDE_FILE" "$SIDECAR_LOG"
  docker compose up -d --no-deps api >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "[p07-ml-e2e] Starting loopback GPU ML sidecar on 127.0.0.1:8090..."
STRATUM_ML_SIDECAR_TOKEN="$TOKEN" .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py --host 127.0.0.1 --port 8090 > "$SIDECAR_LOG" 2>&1 &
SIDECAR_PID=$!

READY=0
for i in $(seq 1 60); do
  if curl -sf -H "Authorization: Bearer ${TOKEN}" "http://127.0.0.1:8090/health" | grep -q '"trained_stair": {"available": true'; then
    READY=1
    break
  fi
  if ! kill -0 "$SIDECAR_PID" >/dev/null 2>&1; then
    echo "ERROR: sidecar exited:"
    cat "$SIDECAR_LOG"
    exit 1
  fi
  sleep 2
done
[[ "$READY" -eq 1 ]] || { echo "ERROR: sidecar timeout"; cat "$SIDECAR_LOG"; exit 1; }

cat > "$OVERRIDE_FILE" <<EOF
services:
  api:
    environment:
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:8090
      STRATUM_ML_SIDECAR_TOKEN: ${TOKEN}
EOF

docker compose -f compose.yaml -f "$OVERRIDE_FILE" up -d --no-deps api >/dev/null 2>&1
for i in $(seq 1 40); do
  curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && break
  sleep 1
done

export STRATUM_E2E_ML_PROFILE=1
export STRATUM_E2E_BASE_URL="http://localhost:${STRATUM_WEB_PORT}"
export STRATUM_E2E_USERNAME="${STRATUM_BOOTSTRAP_ADMIN_USERNAME:-admin}"
export STRATUM_E2E_PASSWORD="${STRATUM_BOOTSTRAP_ADMIN_PASSWORD:-}"

echo "[p07-ml-e2e] Running Playwright phase07_stratum_p1.spec.ts (ML profile, desktop + mobile)..."
(
  cd apps/web
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test phase07_stratum_p1.spec.ts --reporter=list
)
echo "[p07-ml-e2e] PASSED!"
