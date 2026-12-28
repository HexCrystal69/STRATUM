#!/usr/bin/env bash
# STRATUM Phase 04 — Host-Side Verification Script
# Preserves primary .env, stratum_pgdata, stratum_artifacts, pluggy data, and unrelated port 8000.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

REPORT_DIR="${REPO_ROOT}/artifacts"
REPORT_FILE="${REPORT_DIR}/phase04_verification_report.txt"
mkdir -p "${REPORT_DIR}"

BASE_URL="${STRATUM_VERIFY_BASE_URL:-http://localhost:3000}"
TEST_PG_NAME="stratum_test_pg_p4"
TEST_PG_PORT="${STRATUM_TEST_PG_PORT:-55435}"
EXPECTED_HEAD="0004_phase04_evaluations"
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
    echo "PHASE_04_HOST_VERIFY_FAIL at step: ${CURRENT_STEP} (exit=${exit_code})" >&2
    echo "Sanitized report: ${REPORT_FILE}" >&2
  else
    log_report ""
    log_report "=== OVERALL RESULT: PASS ==="
    echo "PHASE_04_HOST_VERIFY_PASS"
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
log_report "STRATUM Phase 04 Host Verification Report"
log_report "Timestamp (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
log_report "Python: $("${PY_BIN}" --version 2>&1)"
log_report ""

# Step 1: Compose config & upgrade primary stack (0003 -> 0004)
CURRENT_STEP="step1_compose_upgrade"
echo "[Step 1/5] Validating Compose config & upgrading primary stack (0003 -> 0004)..."
docker compose config --quiet
log_report "docker compose config --quiet: exit 0"
docker compose up --build -d
wait_for_ready "${BASE_URL}" 120
docker compose ps --all > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"

ALEMBIC_CUR="$(MSYS_NO_PATHCONV=1 docker compose exec -T api alembic -c db/alembic.ini current 2>&1)"
log_report "alembic current: ${ALEMBIC_CUR}"
echo "${ALEMBIC_CUR}" | grep -q "${EXPECTED_HEAD}"

# Step 2: Verify non-expiring curloptResolve (NO leading '+') live in worker + preserved pluggy
CURRENT_STEP="step2_dns_pin_and_pluggy"
echo "[Step 2/5] Verifying non-expiring curloptResolve (no leading '+') live in git 2.39.5 worker..."
log_report ""
log_report "=== Step 2: Non-Expiring DNS Pin & Pluggy Preservation ==="
MSYS_NO_PATHCONV=1 docker compose exec -T worker python -c '
import tempfile
from pathlib import Path
from stratum_core.ingestion.policy import validate_repository_origin, validate_commit_or_ref, format_curlopt_resolve
from stratum_core.ingestion.git_reader import acquire_bare_repo
origin = validate_repository_origin("https_allowlisted", "https://github.com/pytest-dev/pluggy", check_dns=True)
pin = format_curlopt_resolve(origin.hostname, 443, origin.pinned_ips)
assert not pin.startswith("+"), f"Unexpected leading plus in pin: {pin}"
ref = validate_commit_or_ref("0484f3b0ac17c056a1ddcb0edf1cde924146b63f", require_exact_sha=True)
with tempfile.TemporaryDirectory() as td:
    sha = acquire_bare_repo(Path(td) / "bare.git", origin, ref, pin_dns=True)
    assert sha == ref.raw
    print("NON_EXPIRING_PIN_HTTPS_FETCH_OK: host=" + str(origin.hostname) + " has_plus=False sha=" + sha)
' | tee -a "${REPORT_FILE}"

# Load real persisted Phase 04 baseline summaries into primary DB if present
if [[ -d "${REPO_ROOT}/experiments/results/phase04_baselines_v1" ]]; then
  echo "  Loading real Phase 04 evaluation summaries into primary PostgreSQL..."
  MSYS_NO_PATHCONV=1 docker compose exec -T api sh -c 'python -' < "${REPO_ROOT}/scripts/load_phase04_evaluations.py" > "${TMP_OUT}" 2>&1 || true
  # Fallback: run via mounted stdin? Copy JSON files only if needed; check host port 5432 is internal so run loader via docker cp/tar or pipe
  if ! grep -q "LOADED_EVALUATIONS" "${TMP_OUT}"; then
    # Run cleanly using ephemeral python inside api container reading piped summaries tar
    "${PY_BIN}" -c '
import glob, json, sys
print(json.dumps([json.load(open(p, encoding="utf-8")) for p in sorted(glob.glob("experiments/results/phase04_baselines_v1/*.summary.json"))]))
' | MSYS_NO_PATHCONV=1 docker compose exec -T api python -c '
import json, os, sys, uuid
from datetime import UTC, datetime
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from stratum_core.storage.models import EvaluationMetric, EvaluationRun
rows = json.load(sys.stdin)
eng = create_engine(os.environ["STRATUM_DATABASE_URL"], future=True)
S = sessionmaker(bind=eng, autoflush=False, autocommit=False)
loaded = 0
with S() as db:
    for data in rows:
        ex = db.scalar(select(EvaluationRun).where(
            EvaluationRun.protocol_id == data["protocol_id"],
            EvaluationRun.mode == data["mode"],
            EvaluationRun.split == data["split"],
            EvaluationRun.seed == int(data["seed"]),
            EvaluationRun.dataset_manifest_sha256 == data["dataset_manifest_sha256"],
        ))
        if ex is not None:
            continue
        now = datetime.now(UTC)
        run = EvaluationRun(
            id=uuid.uuid4(), repository_id=None,
            protocol_id=data["protocol_id"], protocol_sha256=data["protocol_sha256"],
            dataset_manifest_sha256=data["dataset_manifest_sha256"],
            mode=data["mode"], model_id=data.get("model_id"),
            model_revision=data.get("model_revision"), split=data["split"],
            seed=int(data["seed"]), status=data["status"],
            hardware_json=data.get("hardware", {}),
            config_json={**data.get("config", {}), "index_wall_seconds": data.get("index_wall_seconds", 0.0), "train_wall_seconds": data.get("train_wall_seconds", 0.0)},
            raw_artifact_path=data.get("per_query_jsonl"), raw_artifact_sha256=data.get("per_query_sha256"),
            limitations_note=data.get("limitations_note"), created_at=now, finished_at=now,
        )
        db.add(run); db.flush()
        slices = [("overall", data.get("overall", {}))]
        for cat, vals in sorted(data.get("by_category", {}).items()): slices.append((f"category:{cat}", vals))
        for lc, vals in sorted(data.get("by_lexical_class", {}).items()): slices.append((f"lexical:{lc}", vals))
        for sk, md in slices:
            n = int(md.get("query_count") or 0)
            for mn, mv in md.items():
                if mn in ("query_count", "answerable_count", "no_answer_count"): continue
                if mv is not None and not isinstance(mv, (int, float)): continue
                db.add(EvaluationMetric(id=uuid.uuid4(), evaluation_run_id=run.id, metric_name=mn, slice_key=sk[:128], metric_value=float(mv) if mv is not None else None, sample_count=n))
        loaded += 1
    db.commit()
print(f"LOADED_EVALUATIONS: loaded={loaded} total_input={len(rows)}")
' | tee -a "${REPORT_FILE}"
  fi
fi

# Step 3: Phase 01 smoke regression
CURRENT_STEP="step3_phase01_smoke"
echo "[Step 3/5] Running Phase 01 smoke regression..."
log_report ""
log_report "=== Step 3: Phase 01 Smoke Regression ==="
bash "${REPO_ROOT}/scripts/smoke_phase01.sh" "${BASE_URL}" "${REPO_ROOT}/.env" > "${TMP_OUT}" 2>&1
append_file_redacted "${TMP_OUT}"
cat "${TMP_OUT}"

# Step 4: Full pytest suite against isolated ephemeral PG 16
CURRENT_STEP="step4_full_pytest_pg"
echo "[Step 4/5] Running ALL pytest suites against isolated ephemeral PostgreSQL..."
log_report ""
log_report "=== Step 4: Full Pytest + Isolated PostgreSQL ==="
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

# Step 5: Live Playwright E2E (phase01 + phase02 + phase03 pluggy + phase04 Retrieval Workspace)
CURRENT_STEP="step5_playwright_e2e"
echo "[Step 5/5] Running Playwright E2E (phase01 + phase02 + phase03 pluggy + phase04 retrieval)..."
log_report ""
log_report "=== Step 5: Primary Stack Playwright E2E ==="
ADMIN_USER="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_USERNAME)"
ADMIN_PASS="$(read_env_value STRATUM_BOOTSTRAP_ADMIN_PASSWORD)"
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
E2E_EXIT=$?
set -e
append_file_redacted "${TMP_OUT}"
tail -n 25 "${TMP_OUT}"
if [[ "${E2E_EXIT}" -ne 0 ]]; then
  exit "${E2E_EXIT}"
fi

PASS_STATUS="PASS"

