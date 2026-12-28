#!/usr/bin/env bash
# STRATUM Phase 02 — Complete Host-Side Verification Script
# Preserves existing .env, postgres volume (stratum_pgdata), and unrelated host port 8000.
# Runs:
#   1. Docker & Compose check + deterministic fixture generation
#   2. Forward-only Compose upgrade (0001 -> 0002) + migrate exit 0 + alembic head check
#   3. Phase 01 smoke regression (scripts/smoke_phase01.sh)
#   4. Full pytest suite (unit + property + security + contract + PG 0001->0002 + fixture C0/C4)
#      against isolated ephemeral --tmpfs PostgreSQL 16 (zero touch to stratum_pgdata)
#   5. Live licensed public sample repo (pytest-dev/pluggy, MIT) ingestion via API + worker
#      + independent evidence hash check
#   6. Live Playwright E2E (phase01 regression + phase02 ingestion UI, desktop + mobile)
#   7. Sanitized report written to artifacts/phase02_verification_report.txt

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

REPORT_DIR="${REPO_ROOT}/artifacts"
REPORT_FILE="${REPORT_DIR}/phase02_verification_report.txt"
mkdir -p "${REPORT_DIR}"

BASE_URL="${STRATUM_VERIFY_BASE_URL:-http://localhost:3000}"
TEST_PG_NAME="stratum_test_pg_p2"
TEST_PG_PORT="${STRATUM_TEST_PG_PORT:-55433}"
EXPECTED_HEAD="0002_phase02_ingestion"
SAMPLE_REPO_URL="https://github.com/pytest-dev/pluggy"
SAMPLE_COMMIT_SHA="0484f3b0ac17c056a1ddcb0edf1cde924146b63f"

STARTED_TEST_PG=0
COOKIE_JAR=""
CURRENT_STEP="preflight"
PASS_STATUS="FAIL"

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

read_env_value() {
  local key="$1"
  grep "^${key}=" "${REPO_ROOT}/.env" | head -n 1 | cut -d= -f2- | tr -d '\r'
}

TMP_OUT="$(mktemp)"
cleanup() {
  local exit_code=$?
  set +e
  if [[ -n "${COOKIE_JAR}" && -f "${COOKIE_JAR}" ]]; then rm -f "${COOKIE_JAR}"; fi
  if [[ "${STARTED_TEST_PG}" -eq 1 ]]; then
    MSYS_NO_PATHCONV=1 docker rm -f "${TEST_PG_NAME}" >/dev/null 2>&1 || true
  fi
  rm -f "${TMP_OUT}"
  unset ADMIN_USER ADMIN_PASS CSRF TEST_PG_PASS STRATUM_E2E_USERNAME STRATUM_E2E_PASSWORD NODE_PATH || true
  if [[ "${exit_code}" -ne 0 || "${PASS_STATUS}" != "PASS" ]]; then
    log_report ""
    log_report "=== OVERALL RESULT: FAIL (step=${CURRENT_STEP}, exit=${exit_code}) ==="
    echo "PHASE_02_HOST_VERIFY_FAIL at step: ${CURRENT_STEP} (exit=${exit_code})" >&2
    echo "Sanitized report: ${REPORT_FILE}" >&2
  else
    log_report ""
    log_report "=== OVERALL RESULT: PASS ==="
    echo "PHASE_02_HOST_VERIFY_PASS"
    echo "Sanitized report: ${REPORT_FILE}"
  fi
}
trap cleanup EXIT

wait_for_ready() {
  local max_wait_s="${1:-120}"
  local elapsed=0
  while (( elapsed < max_wait_s )); do
    if curl -fsS "${BASE_URL}/health/ready" > "${TMP_OUT}" 2>/dev/null; then
      if "${PY_BIN}" -c 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ready" and d["migrations"]["detail"].endswith(sys.argv[1])' "${EXPECTED_HEAD}" < "${TMP_OUT}" 2>/dev/null; then
        echo "  OK: Stack ready at head ${EXPECTED_HEAD} after ${elapsed}s"
        return 0
      fi
    fi
    sleep 2
    elapsed=$((elapsed + 2))
  done
  echo "ERROR: Stack did not become ready at ${EXPECTED_HEAD} within ${max_wait_s}s" >&2
  docker compose logs --no-color --tail=40 migrate api worker postgres > "${TMP_OUT}" 2>&1 || true
  append_file_redacted "${TMP_OUT}"
  return 1
}

: > "${REPORT_FILE}"
log_report "STRATUM Phase 02 Host Verification Report"
log_report "Timestamp (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
log_report "Python: $("${PY_BIN}" --version 2>&1)"
log_report ""

# Step 1: Deterministic fixture generation
CURRENT_STEP="step1_fixture_and_docker"
echo "[Step 1/6] Generating deterministic fixture and checking Docker..."
"${PY_BIN}" "${REPO_ROOT}/scripts/generate_fixture.py" > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"
docker compose config --quiet
log_report "docker compose config --quiet: exit 0"

# Step 2: Rebuild & forward-upgrade running stack (preserves stratum_pgdata!)
CURRENT_STEP="step2_compose_upgrade"
echo "[Step 2/6] Rebuilding api/worker/web and running forward migration 0001 -> 0002..."
docker compose up --build -d
wait_for_ready 120
docker compose ps --all > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"

ALEMBIC_CUR="$(MSYS_NO_PATHCONV=1 docker compose exec -T api alembic -c db/alembic.ini current 2>&1)"
log_report "alembic current: ${ALEMBIC_CUR}"
echo "${ALEMBIC_CUR}" | grep -q "${EXPECTED_HEAD}"

GIT_IN_WORKER="$(MSYS_NO_PATHCONV=1 docker compose exec -T worker git --version 2>&1)"
log_report "worker git: ${GIT_IN_WORKER}"
echo "  ${GIT_IN_WORKER}"

curl -fsS "${BASE_URL}/health/ready" > "${TMP_OUT}"
log_report "health/ready: $(cat "${TMP_OUT}")"

# Step 3: Phase 01 regression smoke
CURRENT_STEP="step3_phase01_smoke_regression"
echo "[Step 3/6] Running Phase 01 smoke regression..."
log_report ""
log_report "=== Step 3: Phase 01 Smoke Regression ==="
bash "${REPO_ROOT}/scripts/smoke_phase01.sh" "${BASE_URL}" "${REPO_ROOT}/.env" > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"

# Step 4: Full pytest suite (unit + property + security + contract + PG 0001->0002 + fixture C0/C4)
CURRENT_STEP="step4_full_pytest_pg"
echo "[Step 4/6] Running ALL pytest suites against isolated ephemeral PostgreSQL..."
log_report ""
log_report "=== Step 4: Full Pytest + Isolated PostgreSQL (0001->0002 + Fixture C0/C4) ==="
TEST_PG_PASS="$("${PY_BIN}" -c 'import secrets; print(secrets.token_hex(16))')"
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
[[ "${PG_READY}" -eq 1 ]]

set +e
STRATUM_DATABASE_URL="postgresql+psycopg://stratum_test:${TEST_PG_PASS}@127.0.0.1:${TEST_PG_PORT}/stratum_test" \
STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:${TEST_PG_PASS}@127.0.0.1:${TEST_PG_PORT}/stratum_test" \
  "${PYTEST_BIN}" --cov=stratum_core --cov=stratum_api --cov=stratum_worker > "${TMP_OUT}" 2>&1
PYTEST_EXIT=$?
set -e
append_file_redacted "${TMP_OUT}"
tail -n 35 "${TMP_OUT}"
if [[ "${PYTEST_EXIT}" -ne 0 ]]; then
  exit "${PYTEST_EXIT}"
fi
PYTEST_SUMMARY="$(grep -E '^=+ .* in [0-9.]+s =+$' "${TMP_OUT}" | tail -n 1 || true)"
[[ -n "${PYTEST_SUMMARY}" ]]
if echo "${PYTEST_SUMMARY}" | grep -qE '[1-9][0-9]* (skipped|failed|error|deselected)'; then
  echo "ERROR: Pytest incomplete: ${PYTEST_SUMMARY}" >&2
  exit 1
fi
MSYS_NO_PATHCONV=1 docker rm -f "${TEST_PG_NAME}" >/dev/null 2>&1 || true
STARTED_TEST_PG=0
unset TEST_PG_PASS

# Step 5: Licensed public sample repository ingestion (pytest-dev/pluggy, MIT)
CURRENT_STEP="step5_public_sample_ingest"
echo "[Step 5/6] Ingesting licensed public sample (pytest-dev/pluggy, MIT) via live API+worker..."
log_report ""
log_report "=== Step 5: Public Sample Repo Ingestion (pytest-dev/pluggy) ==="
ADMIN_USER="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_USERNAME)"
ADMIN_PASS="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_PASSWORD)"
COOKIE_JAR="$(mktemp)"

LOGIN_JSON="$(curl -fsS -c "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d "$("${PY_BIN}" -c 'import json,sys; print(json.dumps({"username":sys.argv[1],"password":sys.argv[2]}))' "${ADMIN_USER}" "${ADMIN_PASS}")")"
CSRF="$(printf '%s' "${LOGIN_JSON}" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')"

REG_JSON="$(curl -fsS -b "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/repositories" \
  -H 'Content-Type: application/json' \
  -H "X-STRATUM-CSRF: ${CSRF}" \
  -d "{\"name\":\"pluggy-sample\",\"origin_kind\":\"https_allowlisted\",\"origin_url\":\"${SAMPLE_REPO_URL}\",\"commit_or_ref\":\"${SAMPLE_COMMIT_SHA}\"}")"
REPO_ID="$(printf '%s' "${REG_JSON}" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["repository"]["id"])')"
JOB_ID="$(printf '%s' "${REG_JSON}" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["job"]["id"])')"

STATUS=""
for _ in $(seq 1 90); do
  POLL="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/jobs/${JOB_ID}")"
  STATUS="$(printf '%s' "${POLL}" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["status"])')"
  if [[ "${STATUS}" != "queued" && "${STATUS}" != "running" ]]; then
    break
  fi
  sleep 2
done
echo "  pluggy ingest repo_id=${REPO_ID} job_id=${JOB_ID} status=${STATUS}"
[[ "${STATUS}" == "succeeded" ]]

DETAIL="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/repositories/${REPO_ID}")"
printf '%s' "${DETAIL}" | "${PY_BIN}" -c '
import json, sys
d = json.load(sys.stdin)
assert d["resolved_commit_sha"] == sys.argv[1], d["resolved_commit_sha"]
s = d["parse_summary"]
assert s["parsed_files"] > 0 and s["symbol_count"] > 0, s
print("SAMPLE_SUMMARY:", json.dumps({"repo_id": d["id"], "commit_sha": d["resolved_commit_sha"], "license": d["license_id"], "parse_summary": s}))
' "${SAMPLE_COMMIT_SHA}" | tee -a "${REPORT_FILE}"

STRUCT="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/repositories/${REPO_ID}/snapshots/${SAMPLE_COMMIT_SHA}/structure?limit=50")"
SAMPLE_SYM_ID="$(printf '%s' "${STRUCT}" | "${PY_BIN}" -c '
import json, sys
items = json.load(sys.stdin)["items"]
target = next((x for x in items if x["symbol_kind"] in ("class", "function", "method")), items[0])
print(target["id"])
')"
EVIDENCE="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/repositories/${REPO_ID}/snapshots/${SAMPLE_COMMIT_SHA}/symbols/${SAMPLE_SYM_ID}")"
printf '%s' "${EVIDENCE}" | "${PY_BIN}" -c '
import json, sys
e = json.load(sys.stdin)
assert e["hash_verified"] is True
assert len(e["source_text"]) > 0
print("SAMPLE_EVIDENCE_OK:", e["qualified_address"], "lines=" + str(e["start_line"]) + "-" + str(e["end_line"]), "hash_verified=", e["hash_verified"])
' | tee -a "${REPORT_FILE}"

curl -fsS -b "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/auth/logout" -H "X-STRATUM-CSRF: ${CSRF}" >/dev/null
rm -f "${COOKIE_JAR}"
COOKIE_JAR=""
unset ADMIN_USER ADMIN_PASS CSRF

# Step 6: Live Playwright E2E (phase01 + phase02, desktop + mobile)
CURRENT_STEP="step6_playwright_e2e"
echo "[Step 6/6] Running Playwright E2E (phase01 + phase02, desktop + mobile)..."
log_report ""
log_report "=== Step 6: Playwright E2E (Phase 01 Regression + Phase 02 Ingestion) ==="
STRATUM_E2E_USERNAME="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_USERNAME)"
STRATUM_E2E_PASSWORD="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_PASSWORD)"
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
  exit "${E2E_EXIT}"
fi
if grep -qE '[1-9][0-9]* skipped' "${TMP_OUT}"; then
  echo "ERROR: Playwright reported skipped tests." >&2
  exit 1
fi

PASS_STATUS="PASS"
