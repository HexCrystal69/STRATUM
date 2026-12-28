#!/usr/bin/env bash
# STRATUM Phase 01 — Complete Host-Side Runtime Verification Script
# Automates all 7 Phase 01 runtime verification steps with fail-fast checks,
# bounded timeouts, volume preservation, temp-resource cleanup, and a
# sanitized verification report (never prints or writes secrets/credentials).
#
# Usage (from Git Bash in E:\STRATUM):
#   bash scripts/verify_phase01_host.sh

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

REPORT_DIR="${REPO_ROOT}/artifacts"
REPORT_FILE="${REPORT_DIR}/phase01_verification_report.txt"
mkdir -p "${REPORT_DIR}"

BASE_URL="${STRATUM_VERIFY_BASE_URL:-http://localhost:3000}"
TEST_PG_NAME="stratum_test_pg"
TEST_PG_PORT="${STRATUM_TEST_PG_PORT:-55432}"
EXPECTED_HEAD="0002_phase02_ingestion"

STARTED_TEST_PG=0
COOKIE_JAR=""
CURRENT_STEP="preflight"
PASS_STATUS="FAIL"

# Resolve project-local Python 3.11 first (avoids Windows MS Store python3 alias)
if [[ -x "${REPO_ROOT}/.venv/Scripts/python.exe" ]]; then
  PY_BIN="${REPO_ROOT}/.venv/Scripts/python.exe"
  PYTEST_BIN="${REPO_ROOT}/.venv/Scripts/pytest.exe"
elif [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
  PY_BIN="${REPO_ROOT}/.venv/bin/python"
  PYTEST_BIN="${REPO_ROOT}/.venv/bin/pytest"
else
  echo "ERROR: Project-local Python 3.11 venv not found at .venv." >&2
  exit 1
fi

# Sanitize any accidental credential patterns before writing report
redact_stream() {
  "${PY_BIN}" -c '
import re, sys
text = sys.stdin.read()
text = re.sub(r"(postgresql(?:\+psycopg)?://[^:\s]+:)[^@\s]+(@)", r"\1[REDACTED]\2", text)
text = re.sub(r"((?:PASSWORD|SECRET|TOKEN|CSRF)[A-Z0-9_]*=)\S+", r"\1[REDACTED]", text, flags=re.IGNORECASE)
sys.stdout.write(text)
'
}

log_report() {
  printf '%s\n' "$*" | redact_stream >> "${REPORT_FILE}"
}

append_file_redacted() {
  redact_stream < "$1" >> "${REPORT_FILE}"
}

TMP_OUT="$(mktemp)"
cleanup() {
  local exit_code=$?
  set +e
  if [[ -n "${COOKIE_JAR}" && -f "${COOKIE_JAR}" ]]; then
    rm -f "${COOKIE_JAR}"
  fi
  if [[ "${STARTED_TEST_PG}" -eq 1 ]]; then
    MSYS_NO_PATHCONV=1 docker rm -f "${TEST_PG_NAME}" >/dev/null 2>&1 || true
  fi
  rm -f "${TMP_OUT}"
  unset ADMIN_USER ADMIN_PASS CSRF TEST_PG_PASS STRATUM_E2E_USERNAME STRATUM_E2E_PASSWORD || true

  if [[ "${exit_code}" -ne 0 || "${PASS_STATUS}" != "PASS" ]]; then
    log_report ""
    log_report "=== OVERALL RESULT: FAIL (step=${CURRENT_STEP}, exit=${exit_code}) ==="
    echo "" >&2
    echo "PHASE_01_HOST_VERIFY_FAIL at step: ${CURRENT_STEP} (exit=${exit_code})" >&2
    echo "Sanitized report written to: ${REPORT_FILE}" >&2
  else
    log_report ""
    log_report "=== OVERALL RESULT: PASS ==="
    echo ""
    echo "PHASE_01_HOST_VERIFY_PASS"
    echo "Sanitized report written to: ${REPORT_FILE}"
  fi
}
trap cleanup EXIT

wait_for_ready() {
  local label="$1"
  local max_wait_s="${2:-120}"
  local elapsed=0
  while (( elapsed < max_wait_s )); do
    if curl -fsS "${BASE_URL}/health/ready" > "${TMP_OUT}" 2>/dev/null; then
      if "${PY_BIN}" -c 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ready" and d["model_availability"]["available"] is False' < "${TMP_OUT}" 2>/dev/null; then
        echo "  OK: ${label} ready after ${elapsed}s"
        return 0
      fi
    fi
    sleep 2
    elapsed=$((elapsed + 2))
  done
  echo "ERROR: ${label} did not report ready within ${max_wait_s}s" >&2
  log_report "ERROR: ${label} timed out after ${max_wait_s}s"
  docker compose logs --no-color --tail=40 api worker postgres migrate > "${TMP_OUT}" 2>&1 || true
  append_file_redacted "${TMP_OUT}"
  return 1
}

read_env_value() {
  local key="$1"
  grep "^${key}=" "${REPO_ROOT}/.env" | head -n 1 | cut -d= -f2- | tr -d '\r'
}

: > "${REPORT_FILE}"
log_report "STRATUM Phase 01 Host Verification Report"
log_report "Timestamp (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
log_report "Repo Root: ${REPO_ROOT}"
log_report "Python: $("${PY_BIN}" --version 2>&1)"
log_report ""

# ---------------------------------------------------------------------------
# Step 1: Docker connectivity & Compose configuration validation
# ---------------------------------------------------------------------------
CURRENT_STEP="step1_docker_check"
echo "[Step 1/7] Checking Docker Desktop daemon and Compose version..."
COMPOSE_VER="$(docker compose version)"
SERVER_VER="$(docker info --format '{{.ServerVersion}}')"
log_report "=== Step 1: Docker Connectivity ==="
log_report "Compose: ${COMPOSE_VER}"
log_report "ServerVersion: ${SERVER_VER}"
echo "  ${COMPOSE_VER} | Server ${SERVER_VER}"

# ---------------------------------------------------------------------------
# Step 2: Secure environment initialization & quiet config validation
# ---------------------------------------------------------------------------
CURRENT_STEP="step2_bootstrap_and_config"
echo "[Step 2/7] Initializing .env (if absent) and validating Compose config..."
log_report ""
log_report "=== Step 2: Bootstrap & Compose Config ==="
if [[ -f "${REPO_ROOT}/.env" ]]; then
  echo "  .env already exists — preserving existing local secrets."
  log_report ".env status: existing file preserved"
else
  bash "${REPO_ROOT}/scripts/bootstrap.sh" > "${TMP_OUT}" 2>&1
  append_file_redacted "${TMP_OUT}"
fi
docker compose config --quiet
log_report "docker compose config --quiet: exit 0"
echo "  Compose config valid."

# ---------------------------------------------------------------------------
# Step 3: Build & start four-service Compose stack (+ one-shot migrate)
# ---------------------------------------------------------------------------
CURRENT_STEP="step3_compose_up"
echo "[Step 3/7] Building and starting postgres, migrate, api, worker, web..."
log_report ""
log_report "=== Step 3: Compose Deployment ==="
docker compose up --build -d
wait_for_ready "Initial stack boot" 120
docker compose ps --all > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"

# Confirm one-shot migrate container exited 0
MIGRATE_EXIT="$(docker compose ps --all --format json migrate | "${PY_BIN}" -c '
import json, sys
raw = sys.stdin.read().strip()
items = [json.loads(line) for line in raw.splitlines() if line.strip()] if raw and not raw.startswith("[") else (json.loads(raw) if raw else [])
assert len(items) >= 1, "migrate container not found"
state = items[0].get("State", "")
ec = items[0].get("ExitCode", -1)
print(f"{state}:{ec}")
assert state == "exited" and int(ec) == 0, f"migrate did not exit 0: {state}:{ec}"
')"
log_report "migrate container: ${MIGRATE_EXIT}"

# Verify Alembic current revision matches expected head
ALEMBIC_CUR="$(MSYS_NO_PATHCONV=1 docker compose exec -T api alembic -c db/alembic.ini current 2>&1)"
ALEMBIC_HEAD="$(MSYS_NO_PATHCONV=1 docker compose exec -T api alembic -c db/alembic.ini heads 2>&1)"
log_report "alembic current: ${ALEMBIC_CUR}"
log_report "alembic heads: ${ALEMBIC_HEAD}"
echo "${ALEMBIC_CUR}" | grep -q "${EXPECTED_HEAD}"
echo "  Alembic verified at head: ${EXPECTED_HEAD}"

# Capture sanitized /health/ready snapshot
curl -fsS "${BASE_URL}/health/ready" > "${TMP_OUT}"
log_report "health/ready: $(cat "${TMP_OUT}")"

# ---------------------------------------------------------------------------
# Step 4: Live API & worker smoke tests
# ---------------------------------------------------------------------------
CURRENT_STEP="step4_smoke_tests"
echo "[Step 4/7] Running live Phase 01 smoke script..."
log_report ""
log_report "=== Step 4: Live API & Worker Smoke ==="
bash "${REPO_ROOT}/scripts/smoke_phase01.sh" "${BASE_URL}" "${REPO_ROOT}/.env" > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"

# ---------------------------------------------------------------------------
# Step 5: All PostgreSQL integration tests (isolated ephemeral DB)
# ---------------------------------------------------------------------------
CURRENT_STEP="step5_pg_integration_tests"
echo "[Step 5/7] Running ALL pytest tests against isolated ephemeral PostgreSQL..."
log_report ""
log_report "=== Step 5: Full Pytest + Isolated PostgreSQL Integration ==="
TEST_PG_PASS="$("${PY_BIN}" -c 'import secrets; print(secrets.token_hex(16))')"
# Clean up only a previous ephemeral test container with this exact name
MSYS_NO_PATHCONV=1 docker rm -f "${TEST_PG_NAME}" >/dev/null 2>&1 || true
MSYS_NO_PATHCONV=1 docker run --rm -d --name "${TEST_PG_NAME}" \
  -e POSTGRES_DB=stratum_test \
  -e POSTGRES_USER=stratum_test \
  -e "POSTGRES_PASSWORD=${TEST_PG_PASS}" \
  -p "127.0.0.1:${TEST_PG_PORT}:5432" \
  --tmpfs /var/lib/postgresql/data \
  postgres:16.6-alpine >/dev/null
STARTED_TEST_PG=1

PG_READY=0
for _ in $(seq 1 45); do
  if MSYS_NO_PATHCONV=1 docker exec "${TEST_PG_NAME}" pg_isready -U stratum_test -d stratum_test >/dev/null 2>&1; then
    PG_READY=1
    break
  fi
  sleep 1
done
if [[ "${PG_READY}" -ne 1 ]]; then
  echo "ERROR: Ephemeral test PostgreSQL did not become ready within 45s." >&2
  exit 1
fi

STRATUM_DATABASE_URL="postgresql+psycopg://stratum_test:${TEST_PG_PASS}@127.0.0.1:${TEST_PG_PORT}/stratum_test" \
STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:${TEST_PG_PASS}@127.0.0.1:${TEST_PG_PORT}/stratum_test" \
  "${PYTEST_BIN}" --cov=stratum_core --cov=stratum_api --cov=stratum_worker > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
tail -n 20 "${TMP_OUT}"
# Ensure zero skips/failures/errors in final pytest summary line
PYTEST_SUMMARY="$(grep -E '^=+ .* in [0-9.]+s =+$' "${TMP_OUT}" | tail -n 1 || true)"
if [[ -z "${PYTEST_SUMMARY}" ]]; then
  echo "ERROR: Could not locate pytest summary line." >&2
  exit 1
fi
if echo "${PYTEST_SUMMARY}" | grep -qE '[1-9][0-9]* (skipped|failed|error|deselected)'; then
  echo "ERROR: Pytest summary indicates incomplete run: ${PYTEST_SUMMARY}" >&2
  exit 1
fi

MSYS_NO_PATHCONV=1 docker rm -f "${TEST_PG_NAME}" >/dev/null 2>&1 || true
STARTED_TEST_PG=0
unset TEST_PG_PASS

# ---------------------------------------------------------------------------
# Step 6: Desktop & mobile Playwright E2E tests against live stack
# ---------------------------------------------------------------------------
CURRENT_STEP="step6_playwright_e2e"
echo "[Step 6/7] Running Playwright E2E (desktop-chrome + mobile-chrome)..."
log_report ""
log_report "=== Step 6: Playwright Browser E2E ==="
STRATUM_E2E_USERNAME="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_USERNAME)"
STRATUM_E2E_PASSWORD="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_PASSWORD)"
if [[ -z "${STRATUM_E2E_USERNAME}" || -z "${STRATUM_E2E_PASSWORD}" ]]; then
  echo "ERROR: Bootstrap admin credentials missing in .env." >&2
  exit 1
fi

export STRATUM_E2E_USERNAME STRATUM_E2E_PASSWORD
export STRATUM_E2E_BASE_URL="${BASE_URL}"
if command -v cygpath >/dev/null 2>&1; then
  export NODE_PATH="$(cygpath -w "${REPO_ROOT}/apps/web/node_modules")"
else
  export NODE_PATH="${REPO_ROOT}/apps/web/node_modules"
fi
set +e
(cd "${REPO_ROOT}/apps/web" && npm run test:e2e) > "${TMP_OUT}" 2>&1
E2E_EXIT=$?
set -e
unset STRATUM_E2E_USERNAME STRATUM_E2E_PASSWORD NODE_PATH
append_file_redacted "${TMP_OUT}"
tail -n 30 "${TMP_OUT}"
if [[ "${E2E_EXIT}" -ne 0 ]]; then
  if grep -q "Executable doesn't exist" "${TMP_OUT}"; then
    echo "HINT: Playwright Chromium revision missing. Run once: (cd apps/web && npx playwright install chromium)" >&2
  fi
  exit "${E2E_EXIT}"
fi
if grep -qE '[1-9][0-9]* skipped' "${TMP_OUT}"; then
  echo "ERROR: Playwright reported skipped E2E test(s)." >&2
  exit 1
fi

# ---------------------------------------------------------------------------
# Step 7: Controlled restart & exact same-job persistence verification
# ---------------------------------------------------------------------------
CURRENT_STEP="step7_restart_and_persistence"
echo "[Step 7/7] Running controlled restart and exact same-job persistence check..."
log_report ""
log_report "=== Step 7: Restart & Same-Job Persistence ==="
ADMIN_USER="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_USERNAME)"
ADMIN_PASS="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_PASSWORD)"
COOKIE_JAR="$(mktemp)"

LOGIN_JSON="$(curl -fsS -c "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d "$("${PY_BIN}" -c 'import json,sys; print(json.dumps({"username":sys.argv[1],"password":sys.argv[2]}))' "${ADMIN_USER}" "${ADMIN_PASS}")")"
CSRF="$(printf '%s' "${LOGIN_JSON}" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')"

PRE_JOB_JSON="$(curl -fsS -b "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/jobs/diagnostics" \
  -H 'Content-Type: application/json' \
  -H "X-STRATUM-CSRF: ${CSRF}" \
  -d '{"note":"phase01-pre-restart-persistence","simulated_steps":1}')"
PRE_JOB_ID="$(printf '%s' "${PRE_JOB_JSON}" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["id"])')"

PRE_STATUS=""
for _ in $(seq 1 30); do
  POLL="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/jobs/${PRE_JOB_ID}")"
  PRE_STATUS="$(printf '%s' "${POLL}" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["status"])')"
  if [[ "${PRE_STATUS}" != "queued" && "${PRE_STATUS}" != "running" ]]; then
    break
  fi
  sleep 1
done
if [[ "${PRE_STATUS}" != "succeeded" ]]; then
  echo "ERROR: Pre-restart job ${PRE_JOB_ID} finished with status ${PRE_STATUS}" >&2
  exit 1
fi
echo "  Pre-restart job ${PRE_JOB_ID}: ${PRE_STATUS}"
log_report "PRE_RESTART_JOB_ID=${PRE_JOB_ID} STATUS=${PRE_STATUS}"

# Restart api, worker, and postgres WITHOUT removing volumes
docker compose restart api worker postgres
wait_for_ready "Post-restart stack recovery" 120
docker compose ps --all > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"

# Verify exact SAME job ID AND session persisted across restart
POST_POLL="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/jobs/${PRE_JOB_ID}")"
POST_STATUS="$(printf '%s' "${POST_POLL}" | "${PY_BIN}" -c '
import json, sys
d = json.load(sys.stdin)
expected_id = sys.argv[1]
expected_rev = sys.argv[2]
assert d["id"] == expected_id, "Job ID mismatch after restart"
assert d["status"] == "succeeded", "Unexpected status: " + str(d.get("status"))
assert d["result"]["db_ping_ok"] is True, "db_ping_ok is not True"
assert d["result"]["alembic_revision"] == expected_rev, "Unexpected alembic revision"
print(d["status"])
' "${PRE_JOB_ID}" "${EXPECTED_HEAD}")"
echo "  Post-restart SAME job ${PRE_JOB_ID}: ${POST_STATUS} (session & DB persisted)"
log_report "POST_RESTART_SAME_JOB_ID=${PRE_JOB_ID} STATUS=${POST_STATUS}"

# Logout & confirm session invalidated
curl -fsS -b "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/auth/logout" -H "X-STRATUM-CSRF: ${CSRF}" >/dev/null
POST_LOGOUT_CODE="$(curl -s -b "${COOKIE_JAR}" -o /dev/null -w '%{http_code}' "${BASE_URL}/api/v1/auth/me")"
[[ "${POST_LOGOUT_CODE}" == "401" ]]
rm -f "${COOKIE_JAR}"
COOKIE_JAR=""
unset ADMIN_USER ADMIN_PASS CSRF

# Run a fresh smoke job AFTER recovery
bash "${REPO_ROOT}/scripts/smoke_phase01.sh" "${BASE_URL}" "${REPO_ROOT}/.env" > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
tail -n 5 "${TMP_OUT}"

PASS_STATUS="PASS"
