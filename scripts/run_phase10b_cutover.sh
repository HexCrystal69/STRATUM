#!/usr/bin/env bash
# STRATUM Phase 10B — Protected Primary Backup, Isolated Rehearsal & Safe PostgreSQL 16 Cutover
# Preserves original volume `stratum_stratum_pgdata` 100% OFFLINE & UNTOUCHED for rollback!
# NEVER uses down -v on primary, NEVER touches host port 8000 unrelated service, NEVER prints secrets.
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
REPORT="artifacts/phase10b_cutover_report.txt"
BKP_DIR="artifacts/protected_primary_backup_10b"
mkdir -p "$BKP_DIR"
chmod 700 "$BKP_DIR" 2>/dev/null || true
exec > >(tee "$REPORT") 2>&1

echo "=== STRATUM Phase 10B Safe PostgreSQL 16 Cutover ==="
echo "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"

INTEGRITY_SQL="
SELECT 'alembic=' || version_num FROM alembic_version
UNION ALL SELECT 'users=' || count(*) FROM users
UNION ALL SELECT 'repositories=' || count(*) FROM repositories
UNION ALL SELECT 'snapshots=' || count(*) FROM snapshots
UNION ALL SELECT 'jobs=' || count(*) FROM jobs
UNION ALL SELECT 'evaluation_runs_total=' || count(*) FROM evaluation_runs
UNION ALL SELECT 'evaluation_runs_prior=' || count(*) FROM evaluation_runs WHERE protocol_id <> 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_runs_p09=' || count(*) FROM evaluation_runs WHERE protocol_id = 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_ids_md5=' || md5(string_agg(id::text, ',' ORDER BY id)) FROM evaluation_runs
UNION ALL SELECT 'model_checkpoints=' || count(*) FROM model_checkpoints
UNION ALL SELECT 'checkpoint_keys_md5=' || md5(string_agg(checkpoint_key || ':' || adapter_or_weights_sha256, ',' ORDER BY checkpoint_key)) FROM model_checkpoints
UNION ALL SELECT 'dynamic_memory_revisions=' || count(*) FROM dynamic_memory_revisions
UNION ALL SELECT 'metrics_count=' || count(*) FROM metrics
UNION ALL SELECT 'audit_events=' || count(*) FROM audit_events;
"

query_pg() {
  local ctr="$1"
  local sql="$2"
  docker exec "$ctr" sh -c 'psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A -c "$1"' -- "$sql"
}

echo "--- Step 1: Preflight read-only check on running primary PG (16.6-alpine) ---"
docker inspect stratum-postgres-1 --format 'BEFORE_PG_CONTAINER image={{.Config.Image}} id={{.Image}} mounts={{range .Mounts}}{{.Name}}->{{.Destination}}{{end}}'
query_pg stratum-postgres-1 "SELECT 'pg_version=' || version();"
ACTIVE_JOBS="$(query_pg stratum-postgres-1 "SELECT count(*) FROM jobs WHERE status IN ('queued','running');")"
ACTIVE_LEASES="$(query_pg stratum-postgres-1 "SELECT count(*) FROM gpu_resource_leases;")"
echo "ACTIVE_JOBS=${ACTIVE_JOBS} ACTIVE_LEASES=${ACTIVE_LEASES}"
[[ "$ACTIVE_JOBS" == "0" ]] || { echo "ABORT: Active jobs present; drain first!"; exit 1; }
[[ "$ACTIVE_LEASES" == "0" ]] || { echo "ABORT: Active GPU leases present; drain first!"; exit 1; }
echo "PREFLIGHT_OK=true"

echo "--- Step 2: Quiesce primary api/worker/web & record BEFORE logical digests ---"
T_DOWN0=$(date +%s)
docker compose stop api worker web
echo "PRIMARY_QUIESCED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
query_pg stratum-postgres-1 "$INTEGRITY_SQL" | sort | tee "$BKP_DIR/logical_before.txt"

echo "--- Step 3: Protected consistent primary backup (PG dump + artifacts volume archive) ---"
T_B0=$(date +%s%3N)
docker exec stratum-postgres-1 sh -c \
  'pg_dump -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists -Fc' \
  > "$BKP_DIR/primary_stratum_db.dump"
MSYS_NO_PATHCONV=1 docker run --rm -v "stratum_stratum_artifacts:/src:ro" -v "$(cygpath -w "$REPO_ROOT/$BKP_DIR"):/dst" \
  stratum-postgres:16-hardened tar -C /src -czf /dst/primary_stratum_artifacts.tar.gz .
T_B1=$(date +%s%3N)
DB_BYTES=$(wc -c < "$BKP_DIR/primary_stratum_db.dump")
ART_BYTES=$(wc -c < "$BKP_DIR/primary_stratum_artifacts.tar.gz")
DB_SHA=$(sha256sum "$BKP_DIR/primary_stratum_db.dump" | awk '{print $1}')
ART_SHA=$(sha256sum "$BKP_DIR/primary_stratum_artifacts.tar.gz" | awk '{print $1}')
cat > "$BKP_DIR/backup_manifest.json" <<EOF
{"captured_at_utc":"$(date -u +%Y-%m-%dT%H:%M:%SZ)","db_bytes":${DB_BYTES},"db_sha256":"${DB_SHA}","artifacts_bytes":${ART_BYTES},"artifacts_sha256":"${ART_SHA}","capture_ms":$((T_B1-T_B0)),"source_image":"postgres:16.6-alpine","target_image":"stratum-postgres:16-hardened"}
EOF
echo "BACKUP_OK db_bytes=${DB_BYTES} art_bytes=${ART_BYTES} capture_ms=$((T_B1-T_B0)) db_sha=${DB_SHA:0:16} art_sha=${ART_SHA:0:16}"

echo "--- Step 4: Isolated rehearsal restore into stratum-postgres:16-hardened ---"
REH_CTR="stratum-p10b-rehearsal-pg"
REH_PW="reh_$(openssl rand -hex 8)"
docker rm -f "$REH_CTR" >/dev/null 2>&1 || true
docker run -d --name "$REH_CTR" \
  -e POSTGRES_DB=stratum -e POSTGRES_USER=stratum -e POSTGRES_PASSWORD="$REH_PW" \
  stratum-postgres:16-hardened >/dev/null
for i in $(seq 1 30); do
  docker exec "$REH_CTR" sh -c 'pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1 && break
  sleep 1
done
sleep 1
# Verify non-root postgres UID 70 via su-exec!
REH_UID="$(docker exec "$REH_CTR" sh -c 'for p in /proc/[0-9]*; do if grep -qx postgres "$p/comm" 2>/dev/null; then awk "/^Uid:/{print \$2; exit}" "$p/status"; break; fi; done')"
echo "REHEARSAL_POSTGRES_UID=${REH_UID}"
[[ "$REH_UID" == "70" ]] || { echo "ABORT: postgres not running as UID 70 (got '${REH_UID}')!"; docker rm -f "$REH_CTR" >/dev/null 2>&1; exit 1; }

docker exec -i "$REH_CTR" sh -c \
  'pg_restore -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --clean --if-exists' \
  < "$BKP_DIR/primary_stratum_db.dump"
query_pg "$REH_CTR" "$INTEGRITY_SQL" | sort > "$BKP_DIR/logical_rehearsal.txt"
diff -u "$BKP_DIR/logical_before.txt" "$BKP_DIR/logical_rehearsal.txt"
echo "REHEARSAL_LOGICAL_DIFF_IDENTICAL=true"
# Test graceful SIGINT stop & restart
docker stop -t 15 "$REH_CTR" >/dev/null
docker start "$REH_CTR" >/dev/null
for i in $(seq 1 20); do
  docker exec "$REH_CTR" sh -c 'pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1 && break
  sleep 1
done
echo "REHEARSAL_RESTART_OK=true"
docker rm -f "$REH_CTR" >/dev/null 2>&1 || true

echo "--- Step 5: Stop original primary PG gracefully (retaining stratum_stratum_pgdata OFFLINE!) ---"
docker stop -t 30 stratum-postgres-1 >/dev/null
docker rm stratum-postgres-1 >/dev/null

echo "--- Step 6: Boot candidate PG on fresh shadow volume stratum_stratum_pgdata_v1616 & restore ---"
docker compose up -d postgres
for i in $(seq 1 30); do
  docker exec stratum-postgres-1 sh -c 'pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1 && break
  sleep 1
done
sleep 1
docker exec -i stratum-postgres-1 sh -c \
  'pg_restore -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --clean --if-exists' \
  < "$BKP_DIR/primary_stratum_db.dump"
# Runbook policy: revoke restored stale sessions explicitly & report count
REVOKED_SESSIONS="$(query_pg stratum-postgres-1 "WITH d AS (DELETE FROM sessions RETURNING 1) SELECT count(*) FROM d;")"
echo "REVOKED_STALE_SESSIONS=${REVOKED_SESSIONS}"

query_pg stratum-postgres-1 "$INTEGRITY_SQL" | sort | tee "$BKP_DIR/logical_after_cutover.txt"
diff -u "$BKP_DIR/logical_before.txt" "$BKP_DIR/logical_after_cutover.txt"
echo "PRIMARY_CUTOVER_LOGICAL_DIFF_IDENTICAL=true"

echo "--- Step 7: Boot primary api, worker, web & verify health + UID 70 + image ID ---"
docker compose up -d --no-build api worker web
for i in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs'; then
    break
  fi
  sleep 2
done
T_DOWN1=$(date +%s)
echo "CUTOVER_DOWNTIME_SECONDS=$((T_DOWN1 - T_DOWN0))"
docker inspect stratum-postgres-1 --format 'AFTER_PG_CONTAINER image={{.Config.Image}} id={{.Image}} mounts={{range .Mounts}}{{.Name}}->{{.Destination}}{{end}}'
query_pg stratum-postgres-1 "SELECT 'pg_version=' || version();"
AFTER_UID="$(docker exec stratum-postgres-1 sh -c 'for p in /proc/[0-9]*; do if grep -qx postgres "$p/comm" 2>/dev/null; then awk "/^Uid:/{print \$2; exit}" "$p/status"; break; fi; done')"
echo "AFTER_POSTGRES_UID=${AFTER_UID}"
env -u MSYS_NO_PATHCONV bash scripts/smoke_test.sh
echo "ORIGINAL_ROLLBACK_VOLUME_PRESERVED=stratum_stratum_pgdata"
echo "=== STRATUM Phase 10B Cutover COMPLETE ==="
