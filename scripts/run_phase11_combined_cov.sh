#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

CONTAINER="stratum-p11-cov-pg"
PG_PORT="55439"
PG_DB="stratum_p11_cov_test"
PG_USER="stratum_cov"
PG_PASS="$(openssl rand -hex 20)"

cleanup() {
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
}
trap cleanup EXIT

cleanup
echo "Starting disposable PostgreSQL 16-hardened container ($CONTAINER) on 127.0.0.1:$PG_PORT..."
docker run -d \
  --name "$CONTAINER" \
  -e "POSTGRES_DB=$PG_DB" \
  -e "POSTGRES_USER=$PG_USER" \
  -e "POSTGRES_PASSWORD=$PG_PASS" \
  -p "127.0.0.1:${PG_PORT}:5432" \
  stratum-postgres:16-hardened >/dev/null

for i in $(seq 1 60); do
  if docker exec "$CONTAINER" pg_isready -U "$PG_USER" -d "$PG_DB" >/dev/null 2>&1; then
    sleep 1
    break
  fi
  sleep 2
done
docker exec "$CONTAINER" pg_isready -U "$PG_USER" -d "$PG_DB"

export STRATUM_TEST_DATABASE_URL="postgresql+psycopg://${PG_USER}:${PG_PASS}@127.0.0.1:${PG_PORT}/${PG_DB}"
export STRATUM_RUN_HOSTILE_GIT_TEST=1
export STRATUM_ALLOW_LOCAL_FIXTURE_INGEST=true

mkdir -p "$REPO_ROOT/artifacts/phase11_coverage"

echo "Running combined pytest suite (unit + contract + security + 8 PG integration files) with line+branch coverage..."
"$REPO_ROOT/.venv/Scripts/pytest.exe" \
  tests/unit tests/contract tests/security tests/integration \
  --cov=stratum_core --cov=stratum_api --cov=stratum_worker \
  --cov-branch \
  --cov-report=term-missing \
  --cov-report="json:artifacts/phase11_coverage/python_coverage.json" \
  -q

echo "COMBINED_PYTEST_EXIT=0"
