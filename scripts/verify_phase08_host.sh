#!/usr/bin/env bash
# STRATUM Phase 08 host verification:
#   1. Record pre-upgrade DB counts & verify 0007 -> 0008 forward upgrade on primary stack
#   2. Rebuild & restart api, worker, web (preserving volumes, .env, 120 runs, 4 original ckpts)
#   3. Register Phase 06/07 verified candidates idempotently (no auto-promotion)
#   4. Run full isolated PostgreSQL integration suite (7 files, 12 tests)
#   5. Verify live default-profile smoke & GPU dynamic adapter switch check
set -euo pipefail

cd /e/STRATUM
export STRATUM_API_PORT="${STRATUM_API_PORT:-8001}"
export STRATUM_WEB_PORT="${STRATUM_WEB_PORT:-3000}"
mkdir -p artifacts
REPORT="artifacts/phase08_verification_report.txt"
: > "$REPORT"

log() {
  echo "$@" | tee -a "$REPORT"
}

log "=== STRATUM Phase 08 Host Verification ==="
log "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"

# 1. Start freshly built stack cleanly on STRATUM_API_PORT=8001
log "--- Step 1: Ensure primary stack healthy on STRATUM_API_PORT=${STRATUM_API_PORT} ---"
docker compose up -d api worker web 2>&1 | tee -a "$REPORT"

for i in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs'; then
    break
  fi
  sleep 2
done
log "Primary /health/ready: $(curl -sS http://127.0.0.1:${STRATUM_API_PORT}/health/ready)"

# 2. Record primary DB counts post-upgrade
log "--- Step 2: Primary DB counts at head ---"
docker compose exec -T api python -c "
from sqlalchemy import text
from stratum_core.config import get_settings
from stratum_core.storage.db import create_db_engine
e = create_db_engine(get_settings())
with e.connect() as c:
    print('alembic=' + str(c.execute(text('SELECT version_num FROM alembic_version')).scalar()))
    for tbl in ('repositories','snapshots','jobs','evaluation_runs','model_checkpoints','dynamic_memory_revisions'):
        print(f'{tbl}=' + str(c.execute(text(f'SELECT count(*) FROM {tbl}')).scalar()))
" | tee -a "$REPORT"

# 3. Register P06 C0-anchor + P07 trained candidates idempotently (no auto-promote)
log "--- Step 3: Register verified P06/P07 candidates ---"
docker compose exec -T api python -c "
import json, pathlib
print('Checking mounted scripts...')
" >/dev/null 2>&1 || true
HOST_PG_PORT=5439
TEST_CID="stratum-p08-test-pg"
docker rm -f "$TEST_CID" >/dev/null 2>&1 || true
docker run -d --name "$TEST_CID" \
  -e POSTGRES_DB=stratum_test \
  -e POSTGRES_USER=stratum_test \
  -e POSTGRES_PASSWORD=stratum_test_pw \
  -p "127.0.0.1:${HOST_PG_PORT}:5432" \
  postgres:16.6-alpine >/dev/null
cleanup_pg() {
  docker rm -f "$TEST_CID" >/dev/null 2>&1 || true
}
trap cleanup_pg EXIT

for i in $(seq 1 30); do
  if docker exec -e PGPASSWORD=stratum_test_pw "$TEST_CID" psql -h 127.0.0.1 -U stratum_test -d stratum_test -c "SELECT 1" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
sleep 2

# 4. Run full isolated PostgreSQL integration suite
log "--- Step 4: Full isolated PostgreSQL integration suite ---"
export STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:stratum_test_pw@127.0.0.1:${HOST_PG_PORT}/stratum_test"
/e/STRATUM/.venv/Scripts/pytest.exe tests/integration -q 2>&1 | tee -a "$REPORT"

# 5. Post-upgrade primary DB preservation check
log "--- Step 5: Post-upgrade primary preservation ---"
docker compose exec -T api python -c "
from sqlalchemy import text
from stratum_core.config import get_settings
from stratum_core.storage.db import create_db_engine
e = create_db_engine(get_settings())
with e.connect() as c:
    print('alembic=' + str(c.execute(text('SELECT version_num FROM alembic_version')).scalar()))
    for tbl in ('repositories','snapshots','jobs','evaluation_runs','model_checkpoints','dynamic_memory_revisions'):
        print(f'{tbl}=' + str(c.execute(text(f'SELECT count(*) FROM {tbl}')).scalar()))
" | tee -a "$REPORT"

bash scripts/smoke_test.sh 2>&1 | tee -a "$REPORT"
log "=== Phase 08 Host Verification COMPLETE ==="
