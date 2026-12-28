#!/usr/bin/env bash
# STRATUM Phase 03 — Complete Host-Side Verification Script
# Preserves primary .env, stratum_pgdata, stratum_artifacts, pluggy data, and unrelated port 8000.
# Runs:
#   1. Compose config check + deterministic fixture generation
#   2. Forward-only Compose upgrade (0002 -> 0003) on primary stack (localhost:3000, API 8001)
#      + alembic head check + verify Git 2.39+ http.curloptResolve pinning live against pluggy
#   3. Verify preserved Phase 02 pluggy snapshot & generation_seq=1 backfill
#   4. Phase 01 smoke regression
#   5. Full pytest suite (unit + property + security + contract + PG 0001->0002->0003 +
#      C0->C4 sync/lineage/diff + fault-injection + ancestry rejection) on isolated --tmpfs PG
#   6. Live Playwright E2E:
#      - Primary stack (pluggy snapshot explorer, lazy tree, evidence, phase01 & phase02 regress)
#      - Isolated temporary fixture Compose project (C0->C4 sync, diff, ambiguity, C0 revisit,
#        restart persistence!) on ports 8002/3001 — cleaned up automatically afterward
#   7. Sanitized report written to artifacts/phase03_verification_report.txt

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

REPORT_DIR="${REPO_ROOT}/artifacts"
REPORT_FILE="${REPORT_DIR}/phase03_verification_report.txt"
mkdir -p "${REPORT_DIR}"

BASE_URL="${STRATUM_VERIFY_BASE_URL:-http://localhost:3000}"
TEST_PG_NAME="stratum_test_pg_p3"
TEST_PG_PORT="${STRATUM_TEST_PG_PORT:-55434}"
EXPECTED_HEAD="0003_phase03_versioned_indexing"
SAMPLE_REPO_URL="https://github.com/pytest-dev/pluggy"
SAMPLE_COMMIT_SHA="0484f3b0ac17c056a1ddcb0edf1cde924146b63f"

E2E_PROJECT="stratum_p3_e2e"
E2E_WEB_PORT="${STRATUM_P3_E2E_WEB_PORT:-3001}"
E2E_API_PORT="${STRATUM_P3_E2E_API_PORT:-8002}"
E2E_ENV_FILE=""

STARTED_TEST_PG=0
STARTED_E2E_STACK=0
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
  if [[ "${STARTED_E2E_STACK}" -eq 1 && -n "${E2E_ENV_FILE}" && -f "${E2E_ENV_FILE}" ]]; then
    MSYS_NO_PATHCONV=1 docker compose -p "${E2E_PROJECT}" --env-file "${E2E_ENV_WIN:-${E2E_ENV_FILE}}" down -v --remove-orphans >/dev/null 2>&1 || true
  fi
  if [[ -n "${E2E_ENV_FILE}" && -f "${E2E_ENV_FILE}" ]]; then rm -f "${E2E_ENV_FILE}"; fi
  rm -f "${TMP_OUT}"
  unset ADMIN_USER ADMIN_PASS CSRF TEST_PG_PASS E2E_PG_PASS E2E_ADMIN_PASS \
    STRATUM_E2E_USERNAME STRATUM_E2E_PASSWORD \
    STRATUM_E2E_C0_SHA STRATUM_E2E_C1_SHA STRATUM_E2E_C2_SHA STRATUM_E2E_C3_SHA STRATUM_E2E_C4_SHA \
    NODE_PATH || true
  if [[ "${exit_code}" -ne 0 || "${PASS_STATUS}" != "PASS" ]]; then
    log_report ""
    log_report "=== OVERALL RESULT: FAIL (step=${CURRENT_STEP}, exit=${exit_code}) ==="
    echo "PHASE_03_HOST_VERIFY_FAIL at step: ${CURRENT_STEP} (exit=${exit_code})" >&2
    echo "Sanitized report: ${REPORT_FILE}" >&2
  else
    log_report ""
    log_report "=== OVERALL RESULT: PASS ==="
    echo "PHASE_03_HOST_VERIFY_PASS"
    echo "Sanitized report: ${REPORT_FILE}"
  fi
}
trap cleanup EXIT

wait_for_ready() {
  local url="$1"
  local max_wait_s="${2:-120}"
  local elapsed=0
  while (( elapsed < max_wait_s )); do
    if curl -fsS "${url}/health/ready" > "${TMP_OUT}" 2>/dev/null; then
      if "${PY_BIN}" -c 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ready" and d["migrations"]["detail"].endswith(sys.argv[1])' "${EXPECTED_HEAD}" < "${TMP_OUT}" 2>/dev/null; then
        echo "  OK: ${url} ready at head ${EXPECTED_HEAD} after ${elapsed}s"
        return 0
      fi
    fi
    sleep 2
    elapsed=$((elapsed + 2))
  done
  echo "ERROR: ${url} did not become ready at ${EXPECTED_HEAD} within ${max_wait_s}s" >&2
  return 1
}

: > "${REPORT_FILE}"
log_report "STRATUM Phase 03 Host Verification Report"
log_report "Timestamp (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
log_report "Python: $("${PY_BIN}" --version 2>&1)"
log_report ""

# Step 1: Deterministic fixture & Compose config
CURRENT_STEP="step1_fixture_and_config"
echo "[Step 1/7] Generating deterministic fixture and validating Compose config..."
"${PY_BIN}" "${REPO_ROOT}/scripts/generate_fixture.py" > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"
docker compose config --quiet
log_report "docker compose config --quiet: exit 0"

# Step 2: Upgrade primary stack forward (0002 -> 0003) preserving stratum_pgdata & artifacts
CURRENT_STEP="step2_compose_upgrade"
echo "[Step 2/7] Rebuilding & forward-migrating primary stack (0002 -> 0003)..."
docker compose up --build -d
wait_for_ready "${BASE_URL}" 120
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

# Step 3: Verify Phase 02 pluggy preservation + live curloptResolve pinned HTTPS fetch in worker
CURRENT_STEP="step3_pluggy_and_ssrf_pin_verify"
echo "[Step 3/7] Verifying backfilled pluggy snapshot & live curloptResolve HTTPS pinning..."
log_report ""
log_report "=== Step 3: Pluggy Backfill & Live Pinned HTTPS Fetch ==="
ADMIN_USER="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_USERNAME)"
ADMIN_PASS="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_PASSWORD)"
COOKIE_JAR="$(mktemp)"

LOGIN_JSON="$(curl -fsS -c "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d "$("${PY_BIN}" -c 'import json,sys; print(json.dumps({"username":sys.argv[1],"password":sys.argv[2]}))' "${ADMIN_USER}" "${ADMIN_PASS}")")"
CSRF="$(printf '%s' "${LOGIN_JSON}" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')"

REPOS_JSON="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/repositories?limit=25&offset=0")"
PLUGGY_REPO_ID="$(printf '%s' "${REPOS_JSON}" | "${PY_BIN}" -c '
import json, sys
items = json.load(sys.stdin)["items"]
p = next((r for r in items if "pluggy" in r["normalized_origin_url"]), None)
assert p is not None, "Expected preserved pluggy repository"
assert p["resolved_commit_sha"] == sys.argv[1], p["resolved_commit_sha"]
print(p["id"])
' "${SAMPLE_COMMIT_SHA}")"

SNAPS_JSON="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/repositories/${PLUGGY_REPO_ID}/snapshots")"
printf '%s' "${SNAPS_JSON}" | "${PY_BIN}" -c '
import json, sys
d = json.load(sys.stdin)
assert d["total"] >= 1
s = next(x for x in d["items"] if x["commit_sha"] == sys.argv[1])
assert s["generation_seq"] == 1 and s["state"] == "ready"
assert s["active_symbol_count"] == 1041, s
assert len(s["manifest_sha256"]) == 64
print("PLUGGY_BACKFILL_OK:", json.dumps({"repo_id": s["repository_id"], "commit_sha": s["commit_sha"], "generation_seq": s["generation_seq"], "active_symbol_count": s["active_symbol_count"], "manifest_sha256": s["manifest_sha256"]}))
' "${SAMPLE_COMMIT_SHA}" | tee -a "${REPORT_FILE}"

# Verify actual Git 2.39+ http.curloptResolve pinning works inside worker container against github.com
MSYS_NO_PATHCONV=1 docker compose exec -T worker python -c '
import tempfile
from pathlib import Path
from stratum_core.ingestion.policy import validate_repository_origin, validate_commit_or_ref
from stratum_core.ingestion.git_reader import acquire_bare_repo
origin = validate_repository_origin("https_allowlisted", "https://github.com/pytest-dev/pluggy", check_dns=True)
ref = validate_commit_or_ref("0484f3b0ac17c056a1ddcb0edf1cde924146b63f", require_exact_sha=True)
with tempfile.TemporaryDirectory() as td:
    sha = acquire_bare_repo(Path(td) / "bare.git", origin, ref, pin_dns=True)
    assert sha == ref.raw
    print("PINNED_HTTPS_FETCH_OK: host=" + str(origin.hostname) + " pinned_ip_count=" + str(len(origin.pinned_ips)) + " sha=" + sha)
' | tee -a "${REPORT_FILE}"

curl -fsS -b "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/auth/logout" -H "X-STRATUM-CSRF: ${CSRF}" >/dev/null
rm -f "${COOKIE_JAR}"
COOKIE_JAR=""

# Step 4: Phase 01 smoke regression
CURRENT_STEP="step4_phase01_smoke"
echo "[Step 4/7] Running Phase 01 smoke regression..."
log_report ""
log_report "=== Step 4: Phase 01 Smoke Regression ==="
bash "${REPO_ROOT}/scripts/smoke_phase01.sh" "${BASE_URL}" "${REPO_ROOT}/.env" > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"

# Step 5: Full pytest suite against isolated ephemeral PG 16
CURRENT_STEP="step5_full_pytest_pg"
echo "[Step 5/7] Running ALL pytest suites against isolated ephemeral PostgreSQL..."
log_report ""
log_report "=== Step 5: Full Pytest + Isolated PostgreSQL ==="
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

# Step 6: Live Playwright E2E against primary stack (pluggy + regressions)
CURRENT_STEP="step6_primary_playwright_e2e"
echo "[Step 6/7] Running primary stack Playwright E2E (phase01 + phase02 + phase03 pluggy)..."
log_report ""
log_report "=== Step 6: Primary Stack Playwright E2E ==="
export STRATUM_E2E_USERNAME="${ADMIN_USER}"
export STRATUM_E2E_PASSWORD="${ADMIN_PASS}"
export STRATUM_E2E_BASE_URL="${BASE_URL}"
if command -v cygpath >/dev/null 2>&1; then
  export NODE_PATH="$(cygpath -w "${REPO_ROOT}/apps/web/node_modules")"
else
  export NODE_PATH="${REPO_ROOT}/apps/web/node_modules"
fi
set +e
(cd "${REPO_ROOT}/apps/web" && npm run test:e2e -- --grep-invert "full C0->C4 fixture sync") > "${TMP_OUT}" 2>&1
E2E1_EXIT=$?
set -e
append_file_redacted "${TMP_OUT}"
tail -n 25 "${TMP_OUT}"
if [[ "${E2E1_EXIT}" -ne 0 ]]; then
  exit "${E2E1_EXIT}"
fi

# Step 7: Isolated fixture Compose project for live C0->C4 sync, diff, ambiguity & restart persistence
CURRENT_STEP="step7_isolated_fixture_e2e_and_restart"
echo "[Step 7/7] Booting isolated fixture Compose stack (${E2E_PROJECT}) for C0->C4 browser E2E + restart proof..."
log_report ""
log_report "=== Step 7: Isolated Fixture Stack E2E (C0->C4) & Restart Persistence ==="
E2E_PG_PASS="$("${PY_BIN}" -c 'import secrets; print(secrets.token_hex(16))')"
E2E_ADMIN_PASS="$("${PY_BIN}" -c 'import secrets; print(secrets.token_hex(16))')"
E2E_ENV_FILE="$(mktemp)"
if command -v cygpath >/dev/null 2>&1; then
  E2E_ENV_WIN="$(cygpath -w "${E2E_ENV_FILE}")"
else
  E2E_ENV_WIN="${E2E_ENV_FILE}"
fi
cat > "${E2E_ENV_FILE}" <<EOF
POSTGRES_DB=stratum_e2e
POSTGRES_USER=stratum_e2e
POSTGRES_PASSWORD=${E2E_PG_PASS}
STRATUM_DATABASE_URL=postgresql+psycopg://stratum_e2e:${E2E_PG_PASS}@postgres:5432/stratum_e2e
STRATUM_ENV=local
STRATUM_COOKIE_SECURE=false
STRATUM_BOOTSTRAP_ADMIN_USERNAME=e2e_admin
STRATUM_BOOTSTRAP_ADMIN_PASSWORD=${E2E_ADMIN_PASS}
STRATUM_ALLOW_LOCAL_FIXTURE_INGEST=true
STRATUM_REQUIRE_EXACT_COMMIT_SHA=true
STRATUM_INGESTION_CHECK_DNS=false
STRATUM_API_PORT=${E2E_API_PORT}
STRATUM_WEB_PORT=${E2E_WEB_PORT}
EOF

MSYS_NO_PATHCONV=1 STRATUM_API_PORT="${E2E_API_PORT}" STRATUM_WEB_PORT="${E2E_WEB_PORT}" docker compose -p "${E2E_PROJECT}" --env-file "${E2E_ENV_WIN}" down -v --remove-orphans >/dev/null 2>&1 || true
STARTED_E2E_STACK=1
MSYS_NO_PATHCONV=1 STRATUM_API_PORT="${E2E_API_PORT}" STRATUM_WEB_PORT="${E2E_WEB_PORT}" docker compose -p "${E2E_PROJECT}" --env-file "${E2E_ENV_WIN}" up --build -d
E2E_URL="http://localhost:${E2E_WEB_PORT}"
wait_for_ready "${E2E_URL}" 120

export STRATUM_E2E_C0_SHA="$("${PY_BIN}" -c 'import json; m=json.load(open("data/manifests/fixture_generated_v1.json")); print(next(c["commit_sha"] for c in m["commits"] if c["logical_id"]=="C0"))')"
export STRATUM_E2E_C1_SHA="$("${PY_BIN}" -c 'import json; m=json.load(open("data/manifests/fixture_generated_v1.json")); print(next(c["commit_sha"] for c in m["commits"] if c["logical_id"]=="C1"))')"
export STRATUM_E2E_C2_SHA="$("${PY_BIN}" -c 'import json; m=json.load(open("data/manifests/fixture_generated_v1.json")); print(next(c["commit_sha"] for c in m["commits"] if c["logical_id"]=="C2"))')"
export STRATUM_E2E_C3_SHA="$("${PY_BIN}" -c 'import json; m=json.load(open("data/manifests/fixture_generated_v1.json")); print(next(c["commit_sha"] for c in m["commits"] if c["logical_id"]=="C3"))')"
export STRATUM_E2E_C4_SHA="$("${PY_BIN}" -c 'import json; m=json.load(open("data/manifests/fixture_generated_v1.json")); print(next(c["commit_sha"] for c in m["commits"] if c["logical_id"]=="C4"))')"

export STRATUM_E2E_USERNAME="e2e_admin"
export STRATUM_E2E_PASSWORD="${E2E_ADMIN_PASS}"
export STRATUM_E2E_BASE_URL="${E2E_URL}"

set +e
(cd "${REPO_ROOT}/apps/web" && npm run test:e2e -- --project=desktop-chrome --grep "full C0->C4 fixture sync") > "${TMP_OUT}" 2>&1
E2E2A_EXIT=$?
set -e
append_file_redacted "${TMP_OUT}"
tail -n 20 "${TMP_OUT}"
if [[ "${E2E2A_EXIT}" -ne 0 ]]; then
  exit "${E2E2A_EXIT}"
fi

# Clean only the isolated E2E project's fixture repo before mobile-chrome runs full C0->C4 fresh
MSYS_NO_PATHCONV=1 docker compose -p "${E2E_PROJECT}" --env-file "${E2E_ENV_WIN}" exec -T postgres \
  psql -U stratum_e2e -d stratum_e2e -c "TRUNCATE TABLE changes, index_generations, structural_edges, symbol_versions, symbol_lineages, snapshot_files, snapshots, repositories CASCADE;" >/dev/null

set +e
(cd "${REPO_ROOT}/apps/web" && npm run test:e2e -- --project=mobile-chrome --grep "full C0->C4 fixture sync") > "${TMP_OUT}" 2>&1
E2E2B_EXIT=$?
set -e
append_file_redacted "${TMP_OUT}"
tail -n 20 "${TMP_OUT}"
if [[ "${E2E2B_EXIT}" -ne 0 ]]; then
  exit "${E2E2B_EXIT}"
fi
if grep -qE '[1-9][0-9]* skipped' "${TMP_OUT}"; then
  echo "ERROR: Fixture E2E reported skipped tests." >&2
  exit 1
fi

# Controlled restart persistence check on isolated stack
echo "  Restarting api, worker, postgres in ${E2E_PROJECT} to verify persistence..."
COOKIE_JAR="$(mktemp)"
LJSON="$(curl -fsS -c "${COOKIE_JAR}" -X POST "${E2E_URL}/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d "$("${PY_BIN}" -c 'import json,sys; print(json.dumps({"username":sys.argv[1],"password":sys.argv[2]}))' "e2e_admin" "${E2E_ADMIN_PASS}")")"
PRE_REPO_ID="$(curl -fsS -b "${COOKIE_JAR}" "${E2E_URL}/api/v1/repositories?limit=10" | "${PY_BIN}" -c 'import json,sys; print(json.load(sys.stdin)["items"][0]["id"])')"
PRE_GEN="$(curl -fsS -b "${COOKIE_JAR}" "${E2E_URL}/api/v1/repositories/${PRE_REPO_ID}/snapshots" | "${PY_BIN}" -c 'import json,sys; d=json.load(sys.stdin); c=next(x for x in d["items"] if x["is_current"]); print(c["commit_sha"] + ":" + str(c["generation_seq"]) + ":" + c["manifest_sha256"])')"
rm -f "${COOKIE_JAR}"; COOKIE_JAR=""

MSYS_NO_PATHCONV=1 STRATUM_API_PORT="${E2E_API_PORT}" STRATUM_WEB_PORT="${E2E_WEB_PORT}" docker compose -p "${E2E_PROJECT}" --env-file "${E2E_ENV_WIN}" restart api worker postgres >/dev/null
wait_for_ready "${E2E_URL}" 120

COOKIE_JAR="$(mktemp)"
curl -fsS -c "${COOKIE_JAR}" -X POST "${E2E_URL}/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d "$("${PY_BIN}" -c 'import json,sys; print(json.dumps({"username":sys.argv[1],"password":sys.argv[2]}))' "e2e_admin" "${E2E_ADMIN_PASS}")" >/dev/null
POST_GEN="$(curl -fsS -b "${COOKIE_JAR}" "${E2E_URL}/api/v1/repositories/${PRE_REPO_ID}/snapshots" | "${PY_BIN}" -c 'import json,sys; d=json.load(sys.stdin); c=next(x for x in d["items"] if x["is_current"]); print(c["commit_sha"] + ":" + str(c["generation_seq"]) + ":" + c["manifest_sha256"])')"
rm -f "${COOKIE_JAR}"; COOKIE_JAR=""

[[ "${PRE_GEN}" == "${POST_GEN}" ]]
echo "RESTART_PERSISTENCE_OK: repo=${PRE_REPO_ID} state=${POST_GEN}" | tee -a "${REPORT_FILE}"

MSYS_NO_PATHCONV=1 STRATUM_API_PORT="${E2E_API_PORT}" STRATUM_WEB_PORT="${E2E_WEB_PORT}" docker compose -p "${E2E_PROJECT}" --env-file "${E2E_ENV_WIN}" down -v --remove-orphans >/dev/null 2>&1 || true
STARTED_E2E_STACK=0

PASS_STATUS="PASS"
