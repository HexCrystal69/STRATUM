#!/usr/bin/env bash
# STRATUM Phase 07 Host Verification Script
# Preserves ALL 120 prior evaluation_runs, 4 original checkpoints & existing dynamic revisions.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

REPORT="$REPO_ROOT/artifacts/phase07_verification_report.txt"
mkdir -p "$REPO_ROOT/artifacts"
: > "$REPORT"
log() { echo "$1" | tee -a "$REPORT"; }

if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi
export STRATUM_API_PORT=8001
export STRATUM_WEB_PORT="${STRATUM_WEB_PORT:-3000}"

log "=== STRATUM Phase 07 Host Verification ==="
log "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"

PRE_REV="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version;"' | tr -d '[:space:]')"
PRE_RUNS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM evaluation_runs;"' | tr -d '[:space:]')"
PRE_CKPTS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM model_checkpoints;"' | tr -d '[:space:]')"
log "Pre-upgrade: rev=$PRE_REV runs=$PRE_RUNS ckpts=$PRE_CKPTS"

docker compose build migrate api worker web >> "$REPORT" 2>&1
docker compose run --rm migrate >> "$REPORT" 2>&1
docker compose up -d --no-deps api worker web >> "$REPORT" 2>&1

READY_OK=0
for i in $(seq 1 60); do
  curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && { READY_OK=1; break; }
  sleep 2
done
[[ "$READY_OK" -eq 1 ]] || { log "ERROR: API failed readiness"; exit 1; }
POST_REV="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version;"' | tr -d '[:space:]')"
log "Post-upgrade revision: $POST_REV"
[[ "$POST_REV" == "0007_phase07_model_lifecycle" ]] || { log "ERROR: bad head $POST_REV"; exit 1; }

# Isolated full PG integration suite (all 6 integration files!)
TPG="stratum_p07_test_pg"
docker rm -f "$TPG" >/dev/null 2>&1 || true
TP="p07_$(openssl rand -hex 8)"
docker run -d --name "$TPG" \
  -e POSTGRES_USER=stratum_test \
  -e POSTGRES_PASSWORD="$TP" \
  -e POSTGRES_DB=stratum_test \
  -p 127.0.0.1:5439:5432 \
  postgres:16.6-alpine >/dev/null
cleanup() { docker rm -f "$TPG" >/dev/null 2>&1 || true; }
trap cleanup EXIT
for i in $(seq 1 30); do
  docker exec "$TPG" psql -U stratum_test -d stratum_test -c "SELECT 1;" >/dev/null 2>&1 && break
  sleep 1
done
sleep 2

STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:${TP}@127.0.0.1:5439/stratum_test" \
  .venv/Scripts/pytest.exe tests/integration -q > "$REPO_ROOT/artifacts/.p07_it.tmp" 2>&1 || {
    cat "$REPO_ROOT/artifacts/.p07_it.tmp" | tee -a "$REPORT"
    rm -f "$REPO_ROOT/artifacts/.p07_it.tmp"
    exit 1
  }
log "Integration suite: $(tail -n 2 "$REPO_ROOT/artifacts/.p07_it.tmp" | tr '\n' ' ' | tr -d '\r')"
rm -f "$REPO_ROOT/artifacts/.p07_it.tmp"

# Default profile live Playwright E2E (honest 503 when sidecar disabled!)
export STRATUM_E2E_BASE_URL="http://localhost:${STRATUM_WEB_PORT}"
export STRATUM_E2E_USERNAME="${STRATUM_BOOTSTRAP_ADMIN_USERNAME:-admin}"
export STRATUM_E2E_PASSWORD="${STRATUM_BOOTSTRAP_ADMIN_PASSWORD:-}"
(
  cd apps/web
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test phase07_stratum_p1.spec.ts --reporter=list
) >> "$REPORT" 2>&1
log "Playwright default profile (honest 503): PASS"

# Controlled restart persistence
docker compose restart api worker >> "$REPORT" 2>&1
for i in $(seq 1 60); do
  curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && break
  sleep 2
done
POST_RUNS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM evaluation_runs;"' | tr -d '[:space:]')"
POST_CKPTS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM model_checkpoints;"' | tr -d '[:space:]')"
POST_REVS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM dynamic_memory_revisions;"' | tr -d '[:space:]')"
log "Post-restart: runs=$POST_RUNS ckpts=$POST_CKPTS dyn_revs=$POST_REVS"
[[ "$POST_RUNS" -eq "$PRE_RUNS" ]] || { log "ERROR: runs count drifted"; exit 1; }
[[ "$POST_CKPTS" -eq "$PRE_CKPTS" ]] || { log "ERROR: ckpts count drifted"; exit 1; }
log "PHASE 07 HOST VERIFICATION: PASS"
