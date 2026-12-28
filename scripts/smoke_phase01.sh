#!/usr/bin/env bash
# Strict Phase 01 runtime verification (exits nonzero on any failure).
set -euo pipefail

BASE_URL="${1:-http://localhost:3000}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${2:-${REPO_ROOT}/.env}"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "Missing .env at ${ENV_FILE}. Run scripts/bootstrap.sh first." >&2
  exit 1
fi

ADMIN_USER="$(grep '^STRATUM_BOOTSTRAP_ADMIN_USERNAME=' "${ENV_FILE}" | cut -d= -f2-)"
ADMIN_PASS="$(grep '^STRATUM_BOOTSTRAP_ADMIN_PASSWORD=' "${ENV_FILE}" | cut -d= -f2-)"
if [[ -z "${ADMIN_USER}" || -z "${ADMIN_PASS}" ]]; then
  echo "Bootstrap admin credentials missing in ${ENV_FILE}." >&2
  exit 1
fi

resolve_python() {
  if command -v python3 >/dev/null 2>&1 && python3 -c "import sys" >/dev/null 2>&1; then
    echo "python3"
  elif [[ -x "${REPO_ROOT}/.venv/Scripts/python.exe" ]]; then
    echo "${REPO_ROOT}/.venv/Scripts/python.exe"
  elif command -v python >/dev/null 2>&1 && python -c "import sys" >/dev/null 2>&1; then
    echo "python"
  else
    echo "ERROR: Python 3 interpreter not found." >&2
    exit 1
  fi
}
PY_BIN="$(resolve_python)"

COOKIE_JAR="$(mktemp)"
trap 'rm -f "${COOKIE_JAR}"' EXIT

echo "[1/6] /health/live"
curl -fsS "${BASE_URL}/health/live" | grep -q '"status":"ok"'

echo "[2/6] /health/ready"
READY_JSON="$(curl -fsS "${BASE_URL}/health/ready")"
"${PY_BIN}" -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["status"]=="ready", d; assert d["model_availability"]["available"] is False, d; print("  OK:", d["migrations"]["detail"], d["worker"]["detail"], "model=" + d["model_availability"]["status"])' "${READY_JSON}"

echo "[3/6] Unauthenticated /api/v1/auth/me -> 401"
CODE="$(curl -s -o /dev/null -w '%{http_code}' "${BASE_URL}/api/v1/auth/me")"
[[ "${CODE}" == "401" ]]

echo "[4/6] Login"
LOGIN_JSON="$(curl -fsS -c "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d "$("${PY_BIN}" -c 'import json,sys; print(json.dumps({"username":sys.argv[1],"password":sys.argv[2]}))' "${ADMIN_USER}" "${ADMIN_PASS}")")"
CSRF="$("${PY_BIN}" -c 'import json,sys; print(json.loads(sys.argv[1])["csrf_token"])' "${LOGIN_JSON}")"

echo "[5/6] Enqueue diagnostic job & wait for succeeded"
JOB_JSON="$(curl -fsS -b "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/jobs/diagnostics" \
  -H 'Content-Type: application/json' \
  -H "X-STRATUM-CSRF: ${CSRF}" \
  -d '{"note":"phase01-smoke-sh","simulated_steps":1}')"
JOB_ID="$("${PY_BIN}" -c 'import json,sys; print(json.loads(sys.argv[1])["id"])' "${JOB_JSON}")"

FINAL_STATUS=""
for _ in $(seq 1 30); do
  POLL_JSON="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/jobs/${JOB_ID}")"
  FINAL_STATUS="$("${PY_BIN}" -c 'import json,sys; print(json.loads(sys.argv[1])["status"])' "${POLL_JSON}")"
  if [[ "${FINAL_STATUS}" != "queued" && "${FINAL_STATUS}" != "running" ]]; then
    break
  fi
  sleep 1
done
[[ "${FINAL_STATUS}" == "succeeded" ]]
JOBS_JSON="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/jobs?limit=25&offset=0")"
"${PY_BIN}" -c 'import json,sys; d=json.loads(sys.argv[1]); jid=sys.argv[2]; assert any(j["id"]==jid and j["status"]=="succeeded" for j in d["items"]), "Job missing in history"' "${JOBS_JSON}" "${JOB_ID}"
REPOS_JSON="$(curl -fsS -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/repositories?limit=25&offset=0")"
"${PY_BIN}" -c 'import json,sys; d=json.loads(sys.argv[1]); assert "total" in d and isinstance(d["items"], list), d; print("  OK: persisted job", sys.argv[2], "repos_total=", d["total"])' "${REPOS_JSON}" "${JOB_ID}"

echo "[6/6] Logout & confirm revoked session -> 401"
curl -fsS -b "${COOKIE_JAR}" -X POST "${BASE_URL}/api/v1/auth/logout" -H "X-STRATUM-CSRF: ${CSRF}" > /dev/null
CODE="$(curl -s -b "${COOKIE_JAR}" -o /dev/null -w '%{http_code}' "${BASE_URL}/api/v1/auth/me")"
[[ "${CODE}" == "401" ]]

echo "PHASE_01_SMOKE_PASS"
