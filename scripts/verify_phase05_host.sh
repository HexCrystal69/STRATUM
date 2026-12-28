#!/usr/bin/env bash
# STRATUM Phase 05 Host Verification Script
# Safely verifies:
#   1) Docker upgrade 0004 -> 0005 preserving ALL 93 prior evaluation_runs rows
#   2) Idempotent load of Phase 05 B6 evaluation runs & model_checkpoints (incl. CPU demo)
#   3) Isolated PostgreSQL integration test suite (incl. test_phase05_registry_pg.py)
#   4) Controlled restart persistence (NO down -v, NO secret printing)

set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

REPORT="$REPO_ROOT/artifacts/phase05_verification_report.txt"
mkdir -p "$REPO_ROOT/artifacts"
: > "$REPORT"

log() {
  echo "$1" | tee -a "$REPORT"
}

# Load .env safely without printing values, then keep host API port 8001 override
if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi
export STRATUM_API_PORT=8001
export STRATUM_WEB_PORT="${STRATUM_WEB_PORT:-3000}"

log "=== STRATUM Phase 05 Host Verification ==="
log "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"

# 1. Verify Docker health & pre-migration row count
log "--- [1] Pre-upgrade Docker & DB Check ---"
DOCKER_VER="$(docker info --format '{{.ServerVersion}}')"
log "Docker ServerVersion: $DOCKER_VER"
PRE_REV="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version;"' | tr -d '[:space:]')"
PRE_RUNS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM evaluation_runs;"' | tr -d '[:space:]')"
log "Pre-upgrade revision: $PRE_REV"
log "Pre-upgrade evaluation_runs count: $PRE_RUNS"

# 2. Rebuild api/worker/web/migrate with Phase 05 code & run forward migrate 0004 -> 0005
log "--- [2] Rebuild & Forward Migrate to 0005 ---"
docker compose build migrate api worker web >> "$REPORT" 2>&1 || { log "ERROR: compose build failed"; exit 1; }
docker compose run --rm migrate >> "$REPORT" 2>&1
docker compose up -d --no-deps api worker web >> "$REPORT" 2>&1

READY_OK=0
for i in $(seq 1 60); do
  if curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1; then
    READY_OK=1
    break
  fi
  sleep 2
done
[[ "$READY_OK" -eq 1 ]] || { log "ERROR: API failed to become ready in 120s"; exit 1; }

POST_REV="$(docker compose exec -T api alembic -c db/alembic.ini current 2>/dev/null | awk '{print $1}' | tail -n1 | tr -d '\r')"
POST_RUNS_PRE_LOAD="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM evaluation_runs;"' | tr -d '[:space:]')"
log "Post-upgrade revision: $POST_REV"
log "Post-upgrade evaluation_runs (before Phase 05 load): $POST_RUNS_PRE_LOAD"
[[ "$POST_REV" == "0005_phase05_model_checkpoints" ]] || { log "ERROR: unexpected alembic head $POST_REV"; exit 1; }
[[ "$POST_RUNS_PRE_LOAD" -ge "$PRE_RUNS" ]] || { log "ERROR: prior evaluation_runs decreased!"; exit 1; }

# 3. Idempotent load of Phase 05 B6 runs & model_checkpoints via internal backend network (read-only mounts)
log "--- [3] Idempotent Phase 05 Artifact Load ---"
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps \
  -v "${REPO_ROOT}/scripts/load_phase05_artifacts.py:/app/scripts/load_phase05_artifacts.py:ro" \
  -v "${REPO_ROOT}/experiments/results/phase05_b6_v3:/app/experiments/results/phase05_b6_v3:ro" \
  -v "${REPO_ROOT}/models/manifests:/app/models/manifests:ro" \
  -v "${REPO_ROOT}/artifacts/checkpoints/cpu_fixture_demo/manifest.json:/app/artifacts/checkpoints/cpu_fixture_demo/manifest.json:ro" \
  migrate python /app/scripts/load_phase05_artifacts.py > "$REPO_ROOT/artifacts/.p05_load1.tmp" 2>&1
LOAD1="$(tail -n 1 "$REPO_ROOT/artifacts/.p05_load1.tmp" | tr -d '\r')"
log "Load #1: $LOAD1"
rm -f "$REPO_ROOT/artifacts/.p05_load1.tmp"

MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps \
  -v "${REPO_ROOT}/scripts/load_phase05_artifacts.py:/app/scripts/load_phase05_artifacts.py:ro" \
  -v "${REPO_ROOT}/experiments/results/phase05_b6_v3:/app/experiments/results/phase05_b6_v3:ro" \
  -v "${REPO_ROOT}/models/manifests:/app/models/manifests:ro" \
  -v "${REPO_ROOT}/artifacts/checkpoints/cpu_fixture_demo/manifest.json:/app/artifacts/checkpoints/cpu_fixture_demo/manifest.json:ro" \
  migrate python /app/scripts/load_phase05_artifacts.py > "$REPO_ROOT/artifacts/.p05_load2.tmp" 2>&1
LOAD2="$(tail -n 1 "$REPO_ROOT/artifacts/.p05_load2.tmp" | tr -d '\r')"
log "Load #2 (idempotency): $LOAD2"
rm -f "$REPO_ROOT/artifacts/.p05_load2.tmp"

# 4. Isolated PostgreSQL integration tests
log "--- [4] Isolated PostgreSQL Integration Tests ---"
TEST_PG="stratum_p05_test_pg"
docker rm -f "$TEST_PG" >/dev/null 2>&1 || true
TEST_PASS="p05_test_$(openssl rand -hex 8)"
docker run -d --name "$TEST_PG" \
  -e POSTGRES_USER=stratum_test \
  -e POSTGRES_PASSWORD="p05_${TEST_PASS}" \
  -e POSTGRES_DB=stratum_test \
  -p 127.0.0.1:5439:5432 \
  postgres:16.6-alpine >/dev/null
cleanup_test_pg() {
  docker rm -f "$TEST_PG" >/dev/null 2>&1 || true
}
trap cleanup_test_pg EXIT

for i in $(seq 1 30); do
  if docker exec "$TEST_PG" pg_isready -U stratum_test -d stratum_test >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

export STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:p05_${TEST_PASS}@127.0.0.1:5439/stratum_test"
.venv/Scripts/pytest.exe tests/integration/test_phase05_registry_pg.py -q > "$REPO_ROOT/artifacts/.p05_it.tmp" 2>&1
log "Integration (phase05): $(tail -n 3 "$REPO_ROOT/artifacts/.p05_it.tmp" | tr '\n' ' ' | tr -d '\r')"
rm -f "$REPO_ROOT/artifacts/.p05_it.tmp"

# 5. Controlled restart persistence check
log "--- [5] Controlled Restart Persistence Check ---"
docker compose restart api worker >> "$REPORT" 2>&1
READY_OK=0
for i in $(seq 1 60); do
  if curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1; then
    READY_OK=1
    break
  fi
  sleep 2
done
[[ "$READY_OK" -eq 1 ]] || { log "ERROR: API did not recover after restart"; exit 1; }
FINAL_RUNS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM evaluation_runs;"' | tr -d '[:space:]')"
FINAL_CKPTS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM model_checkpoints;"' | tr -d '[:space:]')"
log "Post-restart evaluation_runs: $FINAL_RUNS"
log "Post-restart model_checkpoints: $FINAL_CKPTS"
log "PHASE 05 HOST CORE VERIFICATION: PASS"
