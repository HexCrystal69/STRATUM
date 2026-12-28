#!/usr/bin/env bash
# STRATUM Phase 08 reproducible smoke test (default lightweight profile + readiness).
set -euo pipefail

API_URL="${STRATUM_SMOKE_API_URL:-http://127.0.0.1:8001}"
WEB_URL="${STRATUM_SMOKE_WEB_URL:-http://127.0.0.1:3000}"

echo "=== STRATUM Smoke Check ==="
curl -sf --max-time 10 "${API_URL}/health/live" | grep -q '"ok"'
echo "API /health/live: OK"

READY_JSON="$(curl -sf --max-time 10 "${API_URL}/health/ready")"
echo "API /health/ready: ${READY_JSON}"
echo "${READY_JSON}" | grep -q '"status":"ready"'
echo "${READY_JSON}" | grep -q '0008_phase08_evaluation_jobs'

WEB_CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "${WEB_URL}/")"
test "${WEB_CODE}" = "200"
echo "WEB /: HTTP ${WEB_CODE}"

echo "PASS: STRATUM smoke check succeeded."
