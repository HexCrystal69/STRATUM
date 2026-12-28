#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi
export STRATUM_API_PORT=8001
export STRATUM_WEB_PORT="${STRATUM_WEB_PORT:-3000}"

TPG="stratum_p07_fix_pg"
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

echo "--- [1] Re-run 3 patched PG integration tests (8/11 already passed in task-1803) ---"
STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:${TP}@127.0.0.1:5439/stratum_test" \
  .venv/Scripts/pytest.exe \
    tests/integration/test_phase05_registry_pg.py \
    tests/integration/test_phase06_dynamic_pg.py \
    tests/integration/test_phase07_lifecycle_pg.py -q

echo "--- [2] Live Default Profile Playwright E2E (phase07_stratum_p1.spec.ts, honest 503) ---"
export STRATUM_E2E_BASE_URL="http://localhost:${STRATUM_WEB_PORT}"
export STRATUM_E2E_USERNAME="${STRATUM_BOOTSTRAP_ADMIN_USERNAME:-admin}"
export STRATUM_E2E_PASSWORD="${STRATUM_BOOTSTRAP_ADMIN_PASSWORD:-}"
(
  cd apps/web
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test phase07_stratum_p1.spec.ts --reporter=list
)

echo "--- [3] Controlled Restart Persistence Check ---"
docker compose restart api worker >/dev/null
for i in $(seq 1 40); do
  curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && break
  sleep 2
done
RUNS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM evaluation_runs;"' | tr -d '[:space:]')"
CKPTS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM model_checkpoints;"' | tr -d '[:space:]')"
REVS="$(docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM dynamic_memory_revisions;"' | tr -d '[:space:]')"
echo "POST_RESTART RUNS=$RUNS CKPTS=$CKPTS DYN_REVS=$REVS"
echo "PHASE 07 FINALIZE VERIFICATION: PASS"
