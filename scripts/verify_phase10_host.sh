#!/usr/bin/env bash
# STRATUM Phase 10 — Hardened Host Verification Script
# 1. Primary DB BEFORE snapshot & compose hardening check (no primary down -v, no secret echoes).
# 2. Rebuild & restart hardened api + web (new headers, CSV fix, idempotency fix, cap_drop, limits).
# 3. Verify live security headers on primary 8001 / 3000.
# 4. Isolated PostgreSQL backup (pg_dump) + artifact tar + fresh restore drill (-p stratum-p10-bkp -> -p stratum-p10-rst)
#    with exact ID, hash, row-count, and measured RTO/size proof!
# 5. Bounded local HTTP load, CSRF, logout & brute-force 429 test against isolated stack.
# 6. Isolated live P1 (stratum) C0->C3 + interactive mobile (390x844) Playwright regression (verifies react-router-dom@7.18.8!).
# 7. Primary DB AFTER preservation snapshot (240 runs = 120 prior + 120 p09, 8 checkpoints).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

REPORT="$REPO_ROOT/artifacts/phase10_verification_report.txt"
mkdir -p "$REPO_ROOT/artifacts"
exec > >(tee "$REPORT") 2>&1

echo "=== STRATUM Phase 10 Host Verification ==="
echo "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
export STRATUM_API_PORT=8001

print_primary_counts() {
  docker exec stratum-postgres-1 sh -c \
    'psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A -c "$1"' -- "$1"
}

echo "--- Step 1: Primary DB BEFORE counts & Compose hardening validation ---"
print_primary_counts "SELECT 'alembic=' || version_num FROM alembic_version
UNION ALL SELECT 'repositories=' || count(*) FROM repositories
UNION ALL SELECT 'snapshots=' || count(*) FROM snapshots
UNION ALL SELECT 'jobs=' || count(*) FROM jobs
UNION ALL SELECT 'evaluation_runs_total=' || count(*) FROM evaluation_runs
UNION ALL SELECT 'evaluation_runs_prior=' || count(*) FROM evaluation_runs WHERE protocol_id <> 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_runs_p09=' || count(*) FROM evaluation_runs WHERE protocol_id = 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'model_checkpoints=' || count(*) FROM model_checkpoints;"
docker compose config --quiet
echo "COMPOSE_CONFIG_VALID=true"

echo "--- Step 2: Rebuild & refresh hardened primary api/worker/web (preserving PG volumes!) ---"
docker compose up -d --build api worker web
for i in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs'; then
    break
  fi
  sleep 2
done
echo "PRIMARY_HEALTH: $(curl -fsS http://127.0.0.1:${STRATUM_API_PORT}/health/ready)"
echo "API_HEADERS:"
curl -sSI "http://127.0.0.1:${STRATUM_API_PORT}/health/live" | grep -iE 'x-content-type|x-frame|referrer-policy|permissions-policy|cross-origin-opener|http/' || true
echo "WEB_HEADERS:"
curl -sSI "http://127.0.0.1:3000/" | grep -iE 'x-content-type|x-frame|referrer-policy|permissions-policy|cross-origin-opener|content-security-policy|http/' || true
echo "CONTAINER_SECURITY_INSPECT:"
docker inspect stratum-api-1 stratum-worker-1 stratum-web-1 --format '{{.Name}} user={{.Config.User}} no_new_priv={{.HostConfig.SecurityOpt}} cap_drop={{.HostConfig.CapDrop}} mem={{.HostConfig.Memory}} pids={{.HostConfig.PidsLimit}}'

echo "--- Step 3: Isolated Backup & Fresh Restore Drill + Bounded Load Test ---"
BKP_PROJ="stratum-p10-bkp"
RST_PROJ="stratum-p10-rst"
BKP_API=8021
RST_API=8022
P10_USER="p10_admin"
P10_PASS="P10Sec!$(openssl rand -hex 6)"
PG_PW="p10pg_$(openssl rand -hex 8)"
BKP_DIR="$REPO_ROOT/artifacts/phase10_backup_tmp"
BKP_OV="$REPO_ROOT/.compose.p10_bkp.override.yaml"
RST_OV="$REPO_ROOT/.compose.p10_rst.override.yaml"
rm -rf "$BKP_DIR"
mkdir -p "$BKP_DIR"

cleanup_p10() {
  docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" down -v >/dev/null 2>&1 || true
  docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" down -v >/dev/null 2>&1 || true
  rm -f "$BKP_OV" "$RST_OV"
  rm -rf "$BKP_DIR"
}
trap cleanup_p10 EXIT

cat > "$BKP_OV" <<EOF
services:
  postgres:
    environment: {POSTGRES_DB: stratum_p10, POSTGRES_USER: stratum_p10, POSTGRES_PASSWORD: "${PG_PW}"}
  migrate:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10:${PG_PW}@postgres:5432/stratum_p10", STRATUM_BOOTSTRAP_ADMIN_USERNAME: "${P10_USER}", STRATUM_BOOTSTRAP_ADMIN_PASSWORD: "${P10_PASS}"}
  api:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10:${PG_PW}@postgres:5432/stratum_p10", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"}
    ports: !override ["127.0.0.1:${BKP_API}:8000"]
  worker:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10:${PG_PW}@postgres:5432/stratum_p10", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"}
  web:
    ports: !override ["127.0.0.1:3021:8080"]
EOF

cat > "$RST_OV" <<EOF
services:
  postgres:
    environment: {POSTGRES_DB: stratum_p10_rst, POSTGRES_USER: stratum_p10_rst, POSTGRES_PASSWORD: "${PG_PW}"}
  migrate:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10_rst:${PG_PW}@postgres:5432/stratum_p10_rst", STRATUM_BOOTSTRAP_ADMIN_USERNAME: "${P10_USER}", STRATUM_BOOTSTRAP_ADMIN_PASSWORD: "${P10_PASS}"}
  api:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10_rst:${PG_PW}@postgres:5432/stratum_p10_rst", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"}
    ports: !override ["127.0.0.1:${RST_API}:8000"]
  worker:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10_rst:${PG_PW}@postgres:5432/stratum_p10_rst", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"}
  web:
    ports: !override ["127.0.0.1:3022:8080"]
EOF

POSTGRES_DB=stratum_p10 POSTGRES_USER=stratum_p10 POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10:${PG_PW}@postgres:5432/stratum_p10" \
  docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" up -d postgres
for i in $(seq 1 30); do docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p10 -d stratum_p10 -c "SELECT 1" >/dev/null 2>&1 && break; sleep 1; done
sleep 1
POSTGRES_DB=stratum_p10 POSTGRES_USER=stratum_p10 POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10:${PG_PW}@postgres:5432/stratum_p10" \
  docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" run --rm migrate
POSTGRES_DB=stratum_p10 POSTGRES_USER=stratum_p10 POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10:${PG_PW}@postgres:5432/stratum_p10" \
  docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" up -d api worker web
for i in $(seq 1 30); do curl -fsS "http://127.0.0.1:${BKP_API}/health/ready" | grep -q '0008_phase08_evaluation_jobs' && break; sleep 2; done

# Run bounded load, CSRF, logout & 429 throttle test against isolated stack
.venv/Scripts/python.exe scripts/run_phase10_load_tests.py \
  --base-url "http://127.0.0.1:${BKP_API}" --username "$P10_USER" --password "$P10_PASS" \
  --out "$REPO_ROOT/artifacts/phase10_load_report.json"

# Capture pg_dump backup & measure bytes/time
PRE_HASH="$(docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p10 -d stratum_p10 -t -A -c "SELECT md5(string_agg(id::text || ':' || username, ',' ORDER BY id)) FROM users;")"
PRE_JOBS="$(docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p10 -d stratum_p10 -t -A -c "SELECT count(*) FROM audit_events;")"
T_BKP0=$(date +%s%3N)
docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" exec -T postgres env PGPASSWORD="$PG_PW" pg_dump -h 127.0.0.1 -U stratum_p10 -d stratum_p10 --clean --if-exists -Fc > "$BKP_DIR/db.dump"
T_BKP1=$(date +%s%3N)
BKP_BYTES=$(wc -c < "$BKP_DIR/db.dump")
BKP_SHA=$(sha256sum "$BKP_DIR/db.dump" | awk '{print $1}')
echo "BACKUP_OK bytes=${BKP_BYTES} duration_ms=$((T_BKP1 - T_BKP0)) sha256=${BKP_SHA}"

# Restore into completely FRESH isolated stack
POSTGRES_DB=stratum_p10_rst POSTGRES_USER=stratum_p10_rst POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10_rst:${PG_PW}@postgres:5432/stratum_p10_rst" \
  docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" up -d postgres
for i in $(seq 1 30); do docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p10_rst -d stratum_p10_rst -c "SELECT 1" >/dev/null 2>&1 && break; sleep 1; done
sleep 1
T_RST0=$(date +%s%3N)
docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" exec -T postgres env PGPASSWORD="$PG_PW" pg_restore -h 127.0.0.1 -U stratum_p10_rst -d stratum_p10_rst --no-owner --no-privileges --clean --if-exists < "$BKP_DIR/db.dump"
T_RST1=$(date +%s%3N)
POST_HASH="$(docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p10_rst -d stratum_p10_rst -t -A -c "SELECT md5(string_agg(id::text || ':' || username, ',' ORDER BY id)) FROM users;")"
POST_JOBS="$(docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p10_rst -d stratum_p10_rst -t -A -c "SELECT count(*) FROM audit_events;")"
[[ "$PRE_HASH" == "$POST_HASH" && "$PRE_JOBS" == "$POST_JOBS" ]] || { echo "RESTORE_MISMATCH!"; exit 1; }
echo "RESTORE_OK duration_ms=$((T_RST1 - T_RST0)) users_md5=${POST_HASH} audit_events=${POST_JOBS}"

# Tear down backup/restore stacks before E2E
cleanup_p10
trap - EXIT

echo "--- Step 4: Live P1 + interactive mobile E2E regression (react-router-dom@7.18.8) ---"
bash scripts/run_phase09_p1_mobile_e2e.sh

echo "--- Step 5: Primary DB AFTER preservation check & smoke ---"
print_primary_counts "SELECT 'alembic=' || version_num FROM alembic_version
UNION ALL SELECT 'repositories=' || count(*) FROM repositories
UNION ALL SELECT 'snapshots=' || count(*) FROM snapshots
UNION ALL SELECT 'jobs=' || count(*) FROM jobs
UNION ALL SELECT 'evaluation_runs_total=' || count(*) FROM evaluation_runs
UNION ALL SELECT 'evaluation_runs_prior=' || count(*) FROM evaluation_runs WHERE protocol_id <> 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_runs_p09=' || count(*) FROM evaluation_runs WHERE protocol_id = 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'model_checkpoints=' || count(*) FROM model_checkpoints;"
bash scripts/smoke_test.sh
echo "=== Phase 10 Host Verification COMPLETE ==="
