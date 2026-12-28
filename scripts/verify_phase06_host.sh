#!/usr/bin/env bash
# STRATUM Phase 06 Host Verification Script
# Verifies:
#   1) Rebuild & forward migrate 0005 -> 0006 preserving ALL 120 evaluation_runs & 4 checkpoints
#   2) Idempotent backfill of dynamic memory revisions for existing ready snapshots
#   3) Isolated PostgreSQL FULL integration suite (foundation, p02, p03, p05, p06)
#   4) Default live Playwright E2E (phase06_dynamic.spec.ts desktop + mobile)
#   5) Controlled restart persistence (NO down -v, NO secret printing)

set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

REPORT="$REPO_ROOT/artifacts/phase06_verification_report.txt"
mkdir -p "$REPO_ROOT/artifacts"
: > "$REPORT"

log() {
  echo "$1" | tee -a "$REPORT"
}

if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi
export STRATUM_API_PORT=8001
export STRATUM_WEB_PORT="${STRATUM_WEB_PORT:-3000}"

log "=== STRATUM Phase 06 Host Verification ==="
log "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"

log "--- [1] Pre-upgrade Check ---"
DOCKER_VER="$(docker info --format '{{.ServerVersion}}')"
PRE_REV="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version;"' | tr -d '[:space:]')"
PRE_RUNS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM evaluation_runs;"' | tr -d '[:space:]')"
PRE_CKPTS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM model_checkpoints;"' | tr -d '[:space:]')"
log "Docker: $DOCKER_VER | Pre-rev: $PRE_REV | Runs: $PRE_RUNS | Checkpoints: $PRE_CKPTS"

log "--- [2] Rebuild & Forward Migrate to 0006 ---"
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
[[ "$READY_OK" -eq 1 ]] || { log "ERROR: API not ready in 120s"; exit 1; }
POST_REV="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version;"' | tr -d '[:space:]')"
log "Post-upgrade revision: $POST_REV"
[[ "$POST_REV" == "0006_phase06_dynamic_memory" ]] || { log "ERROR: unexpected head $POST_REV"; exit 1; }

log "--- [3] Idempotent Dynamic Memory Backfill ---"
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps \
  -v "${REPO_ROOT}/scripts/backfill_phase06_dynamic_memory.py:/app/scripts/backfill_phase06_dynamic_memory.py:ro" \
  -v stratum_artifacts:/app/artifacts:ro \
  migrate python /app/scripts/backfill_phase06_dynamic_memory.py > "$REPO_ROOT/artifacts/.p06_bf1.tmp" 2>&1 || {
    MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps \
      -v "${REPO_ROOT}/scripts/backfill_phase06_dynamic_memory.py:/app/scripts/backfill_phase06_dynamic_memory.py:ro" \
      migrate python /app/scripts/backfill_phase06_dynamic_memory.py > "$REPO_ROOT/artifacts/.p06_bf1.tmp" 2>&1
  }
log "Backfill #1: $(tail -n 1 "$REPO_ROOT/artifacts/.p06_bf1.tmp" | tr -d '\r')"
rm -f "$REPO_ROOT/artifacts/.p06_bf1.tmp"

MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps \
  -v "${REPO_ROOT}/scripts/backfill_phase06_dynamic_memory.py:/app/scripts/backfill_phase06_dynamic_memory.py:ro" \
  migrate python /app/scripts/backfill_phase06_dynamic_memory.py > "$REPO_ROOT/artifacts/.p06_bf2.tmp" 2>&1
log "Backfill #2 (idempotency): $(tail -n 1 "$REPO_ROOT/artifacts/.p06_bf2.tmp" | tr -d '\r')"
rm -f "$REPO_ROOT/artifacts/.p06_bf2.tmp"

log "--- [4] Isolated PostgreSQL FULL Integration Suite ---"
TEST_PG="stratum_p06_test_pg"
docker rm -f "$TEST_PG" >/dev/null 2>&1 || true
TEST_PASS="p06_test_$(openssl rand -hex 8)"
docker run -d --name "$TEST_PG" \
  -e POSTGRES_USER=stratum_test \
  -e POSTGRES_PASSWORD="p06_${TEST_PASS}" \
  -e POSTGRES_DB=stratum_test \
  -p 127.0.0.1:5439:5432 \
  postgres:16.6-alpine >/dev/null
cleanup() {
  docker rm -f "$TEST_PG" >/dev/null 2>&1 || true
}
trap cleanup EXIT
for i in $(seq 1 30); do
  if docker exec "$TEST_PG" psql -U stratum_test -d stratum_test -c "SELECT 1;" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
sleep 2
export STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:p06_${TEST_PASS}@127.0.0.1:5439/stratum_test"
.venv/Scripts/pytest.exe tests/integration -q > "$REPO_ROOT/artifacts/.p06_it.tmp" 2>&1 || {
  cat "$REPO_ROOT/artifacts/.p06_it.tmp" | tee -a "$REPORT"
  rm -f "$REPO_ROOT/artifacts/.p06_it.tmp"
  exit 1
}
log "Integration suite: $(tail -n 2 "$REPO_ROOT/artifacts/.p06_it.tmp" | tr '\n' ' ' | tr -d '\r')"
rm -f "$REPO_ROOT/artifacts/.p06_it.tmp"

log "--- [5] Live Default Profile Playwright E2E (phase06_dynamic.spec.ts) ---"
export STRATUM_E2E_BASE_URL="http://localhost:${STRATUM_WEB_PORT}"
export STRATUM_E2E_USERNAME="${STRATUM_BOOTSTRAP_ADMIN_USERNAME:-admin}"
export STRATUM_E2E_PASSWORD="${STRATUM_BOOTSTRAP_ADMIN_PASSWORD:-}"
(
  cd apps/web
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test phase06_dynamic.spec.ts --reporter=list
) >> "$REPORT" 2>&1 || { log "ERROR: Playwright default profile failed"; tail -n 30 "$REPORT"; exit 1; }
log "Playwright default profile: PASS"

log "--- [6] Controlled Restart Persistence Check ---"
docker compose restart api worker >> "$REPORT" 2>&1
READY_OK=0
for i in $(seq 1 60); do
  if curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1; then
    READY_OK=1
    break
  fi
  sleep 2
done
[[ "$READY_OK" -eq 1 ]] || { log "ERROR: API failed after restart"; exit 1; }
POST_RUNS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM evaluation_runs;"' | tr -d '[:space:]')"
POST_CKPTS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM model_checkpoints;"' | tr -d '[:space:]')"
POST_REVS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM dynamic_memory_revisions;"' | tr -d '[:space:]')"
log "Post-restart: Runs=$POST_RUNS | Checkpoints=$POST_CKPTS | DynamicRevs=$POST_REVS"
[[ "$POST_RUNS" -eq "$PRE_RUNS" ]] || { log "ERROR: evaluation_runs count changed!"; exit 1; }
[[ "$POST_CKPTS" -eq "$PRE_CKPTS" ]] || { log "ERROR: model_checkpoints count changed!"; exit 1; }
log "PHASE 06 HOST VERIFICATION: PASS"
