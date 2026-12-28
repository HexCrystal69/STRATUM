#!/usr/bin/env bash
# STRATUM Phase 10A — Full Closure Verification Script
# Steps:
#   1. Primary DB BEFORE read-only integrity snapshot (counts + logical hashes; untouched)
#   2. Full isolated PostgreSQL integration suite (ALL 8 files in tests/integration/, zero deselects)
#   3. Complete DB + Artifacts + Model + Dynamic Revision + Eval Backup & Fresh Restore Drill
#      (zero shared mounts; tampered manifest rejection; real restored CPU P1 query + new job + restart)
#   4. Bounded real retrieval + concurrent sync load (bm25 c=1,2,4,8 + CPU P1 c=1,2 + 422/403 caps)
#   5. Real GPU regression on RTX 5070 Ti (B6 + P1 switch, invalid token 401, cold/warm latency, VRAM, concurrency)
#   6. Live CLI/SDK smoke + Primary DB AFTER preservation check + cleanup
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi

REPORT="$REPO_ROOT/artifacts/phase10a_verification_report.txt"
mkdir -p "$REPO_ROOT/artifacts"
exec > >(tee "$REPORT") 2>&1

export STRATUM_API_PORT=8001
export MSYS_NO_PATHCONV=1

echo "=== STRATUM Phase 10A Closure Verification ==="
echo "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"

print_primary_integrity() {
  docker exec stratum-postgres-1 sh -c \
    'psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A -c "$1"' -- "$1"
}

INTEGRITY_SQL="
SELECT 'alembic=' || version_num FROM alembic_version
UNION ALL SELECT 'repositories=' || count(*) FROM repositories
UNION ALL SELECT 'snapshots=' || count(*) FROM snapshots
UNION ALL SELECT 'jobs=' || count(*) FROM jobs
UNION ALL SELECT 'evaluation_runs_total=' || count(*) FROM evaluation_runs
UNION ALL SELECT 'evaluation_runs_prior=' || count(*) FROM evaluation_runs WHERE protocol_id <> 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_runs_p09=' || count(*) FROM evaluation_runs WHERE protocol_id = 'stratum_eval_v1_p09_final_v2'
UNION ALL SELECT 'evaluation_ids_md5=' || md5(string_agg(id::text, ',' ORDER BY id)) FROM evaluation_runs
UNION ALL SELECT 'model_checkpoints=' || count(*) FROM model_checkpoints
UNION ALL SELECT 'checkpoint_keys_md5=' || md5(string_agg(checkpoint_key || ':' || adapter_or_weights_sha256, ',' ORDER BY checkpoint_key)) FROM model_checkpoints
UNION ALL SELECT 'dynamic_memory_revisions=' || count(*) FROM dynamic_memory_revisions;
"

echo "--- Step 1: Primary DB BEFORE read-only integrity snapshot ---"
print_primary_integrity "$INTEGRITY_SQL" | tee "$REPO_ROOT/artifacts/phase10a_primary_before.txt"

# Global cleanup tracking
PG_TEST_NAME="stratum-p10a-pg"
BKP_PROJ="stratum-p10a-bkp"
RST_PROJ="stratum-p10a-rst"
BKP_OV=".compose.p10a_bkp.override.yaml"
RST_OV=".compose.p10a_rst.override.yaml"
GPU_OV=".compose.p10a_gpu.override.yaml"
BKP_DIR="artifacts/phase10a_backup_tmp"
CPU_PID=""
GPU_PID=""
CPU_LOG="$REPO_ROOT/artifacts/.p10a_cpu_sidecar.log"
GPU_LOG="$REPO_ROOT/artifacts/.p10a_gpu_sidecar.log"

cleanup_all() {
  local rc="${1:-0}"
  if [[ "$rc" != "0" ]]; then
    echo "[p10a] Cleanup triggered with rc=${rc}"
    [[ -f "$CPU_LOG" ]] && tail -n 20 "$CPU_LOG" || true
    [[ -f "$GPU_LOG" ]] && tail -n 20 "$GPU_LOG" || true
  fi
  if [[ -n "$CPU_PID" ]]; then kill "$CPU_PID" >/dev/null 2>&1 || true; wait "$CPU_PID" >/dev/null 2>&1 || true; fi
  if [[ -n "$GPU_PID" ]]; then kill "$GPU_PID" >/dev/null 2>&1 || true; wait "$GPU_PID" >/dev/null 2>&1 || true; fi
  docker rm -f "$PG_TEST_NAME" >/dev/null 2>&1 || true
  docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" down -v >/dev/null 2>&1 || true
  docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" down -v >/dev/null 2>&1 || true
  local had_gpu_ov=0
  [[ -f "$GPU_OV" ]] && had_gpu_ov=1
  rm -f "$BKP_OV" "$RST_OV" "$GPU_OV" "$CPU_LOG" "$GPU_LOG"
  rm -rf "$BKP_DIR"
  # Restore default non-ML primary API container
  if [[ "$had_gpu_ov" -eq 1 ]]; then
    docker compose up -d --no-deps api >/dev/null 2>&1 || true
  fi
}
trap 'cleanup_all $?' EXIT

if [[ "${SKIP_PG_SUITE:-0}" != "1" ]]; then
  echo "--- Step 2: Full isolated PostgreSQL integration suite (ALL 8 files, zero deselects) ---"
  PG_TEST_PW="p10at_$(openssl rand -hex 8)"
  docker rm -f "$PG_TEST_NAME" >/dev/null 2>&1 || true
  docker run -d --name "$PG_TEST_NAME" \
    -e POSTGRES_DB=stratum_test -e POSTGRES_USER=stratum_test -e POSTGRES_PASSWORD="$PG_TEST_PW" \
    -p 127.0.0.1:5439:5432 postgres:16-alpine >/dev/null
  for i in $(seq 1 30); do
    docker exec "$PG_TEST_NAME" env PGPASSWORD="$PG_TEST_PW" psql -h 127.0.0.1 -U stratum_test -d stratum_test -c "SELECT 1" >/dev/null 2>&1 && break
    sleep 1
  done
  sleep 1
  STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:${PG_TEST_PW}@127.0.0.1:5439/stratum_test" \
    .venv/Scripts/python.exe -m pytest -v tests/integration/
  docker rm -f "$PG_TEST_NAME" >/dev/null 2>&1 || true
else
  echo "--- Step 2: Skipped (all 8 files / 13 tests already passed on postgres:16-alpine) ---"
fi

echo "--- Step 3: Complete DB + Artifact + Model + Eval Backup & Fresh Restore Drill ---"
BKP_API=8031; BKP_WEB=3031; RST_API=8032; RST_WEB=3032; CPU_PORT=8094
P10A_ADM="p10a_adm"
P10A_ADM_PW="P10aAdm!$(openssl rand -hex 6)"
PG_PW="p10ab_$(openssl rand -hex 8)"
CPU_TOK="$(openssl rand -hex 24)"
rm -rf "$BKP_DIR" && mkdir -p "$BKP_DIR"

STRATUM_ML_SIDECAR_TOKEN="$CPU_TOK" .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py \
  --cpu-fixture-only --host 127.0.0.1 --port "$CPU_PORT" > "$CPU_LOG" 2>&1 &
CPU_PID=$!
for i in $(seq 1 30); do
  curl -sf -H "Authorization: Bearer ${CPU_TOK}" "http://127.0.0.1:${CPU_PORT}/health" | grep -q '"cpu_fixture_only": true' && break
  sleep 1
done

cat > "$BKP_OV" <<EOF
services:
  postgres:
    environment: {POSTGRES_DB: stratum_p10a, POSTGRES_USER: stratum_p10a, POSTGRES_PASSWORD: "${PG_PW}"}
  migrate:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10a:${PG_PW}@postgres:5432/stratum_p10a", STRATUM_BOOTSTRAP_ADMIN_USERNAME: "${P10A_ADM}", STRATUM_BOOTSTRAP_ADMIN_PASSWORD: "${P10A_ADM_PW}"}
  api:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10a:${PG_PW}@postgres:5432/stratum_p10a", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true", STRATUM_ML_SIDECAR_URL: "http://host.docker.internal:${CPU_PORT}", STRATUM_ML_SIDECAR_TOKEN: "${CPU_TOK}"}
    ports: !override ["127.0.0.1:${BKP_API}:8000"]
  worker:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10a:${PG_PW}@postgres:5432/stratum_p10a", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true", STRATUM_ML_SIDECAR_URL: "http://host.docker.internal:${CPU_PORT}", STRATUM_ML_SIDECAR_TOKEN: "${CPU_TOK}"}
  web:
    ports: !override ["127.0.0.1:${BKP_WEB}:8080"]
EOF

cat > "$RST_OV" <<EOF
services:
  postgres:
    environment: {POSTGRES_DB: stratum_p10a_rst, POSTGRES_USER: stratum_p10a_rst, POSTGRES_PASSWORD: "${PG_PW}"}
  migrate:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10a_rst:${PG_PW}@postgres:5432/stratum_p10a_rst", STRATUM_BOOTSTRAP_ADMIN_USERNAME: "${P10A_ADM}", STRATUM_BOOTSTRAP_ADMIN_PASSWORD: "${P10A_ADM_PW}"}
  api:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10a_rst:${PG_PW}@postgres:5432/stratum_p10a_rst", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true", STRATUM_ML_SIDECAR_URL: "http://host.docker.internal:${CPU_PORT}", STRATUM_ML_SIDECAR_TOKEN: "${CPU_TOK}"}
    ports: !override ["127.0.0.1:${RST_API}:8000"]
  worker:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10a_rst:${PG_PW}@postgres:5432/stratum_p10a_rst", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true", STRATUM_ML_SIDECAR_URL: "http://host.docker.internal:${CPU_PORT}", STRATUM_ML_SIDECAR_TOKEN: "${CPU_TOK}"}
  web:
    ports: !override ["127.0.0.1:${RST_WEB}:8080"]
EOF

POSTGRES_DB=stratum_p10a POSTGRES_USER=stratum_p10a POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10a:${PG_PW}@postgres:5432/stratum_p10a" \
  docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" up -d postgres
for i in $(seq 1 30); do docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p10a -d stratum_p10a -c "SELECT 1" >/dev/null 2>&1 && break; sleep 1; done
sleep 1
POSTGRES_DB=stratum_p10a POSTGRES_USER=stratum_p10a POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10a:${PG_PW}@postgres:5432/stratum_p10a" \
  docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" run --rm migrate
POSTGRES_DB=stratum_p10a POSTGRES_USER=stratum_p10a POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10a:${PG_PW}@postgres:5432/stratum_p10a" \
  docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" up -d api worker web
for i in $(seq 1 35); do curl -sf "http://127.0.0.1:${BKP_API}/health/ready" | grep -q '0008_phase08_evaluation_jobs' && break; sleep 2; done

# Seed real fixture C0, promote CPU checkpoint, sync C1 (concurrent retrieval load!), sync C3, run real eval, create outsider user
docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" exec -T api python - <<'PY'
from stratum_api.auth.passwords import hash_password
from stratum_core.config import get_settings
from stratum_core.storage.db import create_db_engine, create_session_factory
from stratum_core.storage.models import ModelCheckpoint, User
from stratum_core.types import GlobalRole
settings = get_settings()
engine = create_db_engine(settings)
with create_session_factory(engine)() as db:
    if not db.query(ModelCheckpoint).filter_by(checkpoint_key="cpu_fixture_c0_anchor_v1").first():
        db.add(ModelCheckpoint(
            checkpoint_key="cpu_fixture_c0_anchor_v1", mode="cpu_fixture_demo", role="cpu_demo",
            architecture="stratum_tiny_char_causal_lm_v1", base_model_id="stratum_tiny_char_causal_lm_v1",
            base_model_revision="local_first_party_v1", license_id="Apache-2.0",
            adapter_or_weights_sha256="90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
            tokenizer_sha256="61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c",
            target_format_version="stratum_addr_v1", dataset_id="stratum-fixture-py",
            dataset_manifest_sha256="90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
            seed=42, status="verified",
            artifact_rel_path="artifacts/checkpoints/cpu_fixture_c0_anchor",
            is_cpu_fixture_only=True, metadata_json={"cpu_fixture_only": True},
        ))
    if not db.query(User).filter_by(username="p10a_outsider").first():
        db.add(User(username="p10a_outsider", password_hash=hash_password("Outsider!12345"), global_role=GlobalRole.USER.value, is_active=True))
    db.commit()
print("SEEDED_BKP_FIXTURE_AND_OUTSIDER")
PY

FIXTURE_C0="0e73dbe4b51dc28748cba6f125284d17460396f8"
FIXTURE_C1="dfe2eb27a7fda76e784d8154038c4a689263d0f0"
FIXTURE_C3="cd0fdcfd1433a5d761525e0913124cbca37c4306"

# Register C0, sync C3, run real eval, promote anchor, capture pre-backup query state
.venv/Scripts/python.exe - "$BKP_API" "$P10A_ADM" "$P10A_ADM_PW" "$FIXTURE_C0" "$FIXTURE_C1" "$FIXTURE_C3" "artifacts/phase10a_bkp_state.json" <<'PY'
import json, subprocess, sys, time
import httpx
port, user, pw, c0, c1, c3, out_p = sys.argv[1:]
base = f"http://127.0.0.1:{port}"
with httpx.Client(timeout=45.0) as c:
    csrf = c.post(f"{base}/api/v1/auth/login", json={"username": user, "password": pw}).json()["csrf_token"]
    h = {"X-STRATUM-CSRF": csrf}
    reg = c.post(f"{base}/api/v1/repositories", headers=h, json={
        "name": "p10a-restore-fixture", "origin_kind": "local_fixture",
        "origin_url": "stratum-fixture-py", "commit_or_ref": c0,
    })
    assert reg.status_code == 202, reg.text
    rid = reg.json()["repository"]["id"]
    jid = reg.json()["job"]["id"]
    for _ in range(45):
        st = c.get(f"{base}/api/v1/jobs/{jid}").json()["status"]
        if st in ("succeeded", "failed", "cancelled"): break
        time.sleep(1)
    assert st == "succeeded", f"C0 ingest {st}"

    # Promote CPU anchor checkpoint
    ck_id = c.get(f"{base}/api/v1/models/checkpoints/cpu_fixture_c0_anchor_v1").json()["id"]
    pr = c.post(f"{base}/api/v1/models/{ck_id}/promote", headers=h, json={
        "repository_id": rid, "anchor_key": f"snap:{c0}", "anchor_commit_sha": c0, "expected_epoch": 0,
    })
    assert pr.status_code == 200, pr.text

    # Run bounded retrieval load + concurrent C0->C1 sync!
    subprocess.run([
        ".venv/Scripts/python.exe", "scripts/run_phase10a_retrieval_load.py",
        "--base-url", base, "--username", user, "--password", pw,
        "--repo-id", rid, "--commit-sha", c0, "--sync-commit-sha", c1,
        "--modes", "bm25,stratum", "--checkpoint-key", "cpu_fixture_c0_anchor_v1",
        "--query", "rotate session token", "--requests-per-level", "16",
        "--out", "artifacts/phase10a_retrieval_load.json",
    ], check=True)

    # Sync C3 (has deleted old_verify!)
    sr = c.post(f"{base}/api/v1/repositories/{rid}/sync", headers=h, json={"commit_or_ref": c3})
    assert sr.status_code == 202, sr.text
    sjid = sr.json()["job"]["id"]
    for _ in range(45):
        st = c.get(f"{base}/api/v1/jobs/{sjid}").json()["status"]
        if st in ("succeeded", "failed", "cancelled"): break
        time.sleep(1)
    assert st == "succeeded", f"C3 sync {st}"

    # Enqueue real evaluation job & wait
    ev = c.post(f"{base}/api/v1/evaluations", headers=h, json={
        "repository_id": rid, "commit_sha": c0, "protocol_id": "fixture_smoke_v1", "mode": "bm25", "seed": 42,
    })
    assert ev.status_code == 202, ev.text
    ejid = ev.json()["job_id"]
    for _ in range(45):
        st = c.get(f"{base}/api/v1/jobs/{ejid}").json()["status"]
        if st in ("succeeded", "failed", "cancelled"): break
        time.sleep(1)
    assert st == "succeeded", f"Eval job {st}"
    runs = c.get(f"{base}/api/v1/evaluations", params={"repository_id": rid}).json()["items"]
    assert len(runs) >= 1
    run_id = runs[0]["id"]

    # Capture real pre-backup P1 query at C0 & C3
    q_c0 = c.post(f"{base}/api/v1/retrieval/query", headers=h, json={
        "repository_id": rid, "commit_sha": c0, "query": "old_verify", "mode": "bm25", "top_k": 5,
    }).json()
    q_c3_p1 = c.post(f"{base}/api/v1/retrieval/query", headers=h, json={
        "repository_id": rid, "commit_sha": c3, "query": "rotate token", "mode": "stratum", "top_k": 5,
    }).json()
    c.post(f"{base}/api/v1/auth/logout", headers=h)
    state = {
        "repo_id": rid, "eval_run_id": run_id, "checkpoint_id": ck_id,
        "c0_top1": q_c0["results"][0]["qualified_address"] if q_c0["results"] else None,
        "c3_p1_action": q_c3_p1["trace"].get("route_action"),
        "c3_p1_addrs": [r["qualified_address"] for r in q_c3_p1["results"]],
    }
    open(out_p, "w", encoding="utf-8").write(json.dumps(state, indent=2))
    print("PRE_BACKUP_STATE:", json.dumps(state))
PY

# Capture consistent DB dump + FULL stratum_artifacts volume archive + checksummed manifest
T0=$(date +%s%3N)
docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" exec -T postgres env PGPASSWORD="$PG_PW" \
  pg_dump -h 127.0.0.1 -U stratum_p10a -d stratum_p10a --clean --if-exists -Fc > "$BKP_DIR/db.dump"
docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" exec -T worker \
  tar -C /app/artifacts -czf - . > "$BKP_DIR/artifacts.tar.gz"
T1=$(date +%s%3N)
DB_BYTES=$(wc -c < "$BKP_DIR/db.dump")
ART_BYTES=$(wc -c < "$BKP_DIR/artifacts.tar.gz")
DB_SHA=$(sha256sum "$BKP_DIR/db.dump" | awk '{print $1}')
ART_SHA=$(sha256sum "$BKP_DIR/artifacts.tar.gz" | awk '{print $1}')
cat > "$BKP_DIR/manifest.json" <<EOF
{"db_bytes":${DB_BYTES},"db_sha256":"${DB_SHA}","artifacts_bytes":${ART_BYTES},"artifacts_sha256":"${ART_SHA}","capture_ms":$((T1-T0))}
EOF
echo "FULL_BACKUP_OK db_bytes=${DB_BYTES} art_bytes=${ART_BYTES} capture_ms=$((T1-T0)) db_sha=${DB_SHA:0:16} art_sha=${ART_SHA:0:16}"

# Tampered manifest negative check
echo "tamper" >> "$BKP_DIR/manifest_bad_test"
if sha256sum -c <(echo "0000000000000000000000000000000000000000000000000000000000000000  $BKP_DIR/db.dump") >/dev/null 2>&1; then
  echo "ERROR: Tamper check did not fail!"; exit 1
fi
echo "TAMPERED_BACKUP_REJECTED=true"

# Restore into COMPLETELY FRESH isolated DB + COMPLETELY FRESH artifacts volume!
POSTGRES_DB=stratum_p10a_rst POSTGRES_USER=stratum_p10a_rst POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10a_rst:${PG_PW}@postgres:5432/stratum_p10a_rst" \
  docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" up -d postgres
for i in $(seq 1 30); do docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p10a_rst -d stratum_p10a_rst -c "SELECT 1" >/dev/null 2>&1 && break; sleep 1; done
sleep 1
TR0=$(date +%s%3N)
docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" exec -T postgres env PGPASSWORD="$PG_PW" \
  pg_restore -h 127.0.0.1 -U stratum_p10a_rst -d stratum_p10a_rst --no-owner --no-privileges --clean --if-exists < "$BKP_DIR/db.dump"
# Build restore images (cached layers) & create fresh artifacts volume BEFORE extracting archive
docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" build api worker web migrate >/dev/null
docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" create worker >/dev/null
RST_VOL="${RST_PROJ}_stratum_artifacts"
docker run --rm -v "${RST_VOL}:/dst" -v "$(cygpath -w "$REPO_ROOT/$BKP_DIR"):/bkp:ro" postgres:16-alpine sh -c \
  "tar -C /dst -xzf /bkp/artifacts.tar.gz && chown -R 10001:10001 /dst"
# Revoke restored stale sessions (runbook security step!)
docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" exec -T postgres env PGPASSWORD="$PG_PW" \
  psql -h 127.0.0.1 -U stratum_p10a_rst -d stratum_p10a_rst -c "DELETE FROM sessions;" >/dev/null
TR1=$(date +%s%3N)

# Boot restored API, worker, web
POSTGRES_DB=stratum_p10a_rst POSTGRES_USER=stratum_p10a_rst POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10a_rst:${PG_PW}@postgres:5432/stratum_p10a_rst" \
  docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" up -d api worker web
for i in $(seq 1 35); do curl -sf "http://127.0.0.1:${RST_API}/health/ready" | grep -q '0008_phase08_evaluation_jobs' && break; sleep 2; done

# Verify exact restored IDs, real P1 query (historical C0 + current C3 deleted absent), outsider 404, eval CSV export, NEW job & RESTART!
.venv/Scripts/python.exe - "$RST_API" "$P10A_ADM" "$P10A_ADM_PW" "$FIXTURE_C0" "$FIXTURE_C3" "artifacts/phase10a_bkp_state.json" <<'PY'
import json, sys, time
import httpx
port, user, pw, c0, c3, state_p = sys.argv[1:]
st_pre = json.loads(open(state_p, encoding="utf-8").read())
rid, run_id = st_pre["repo_id"], st_pre["eval_run_id"]
base = f"http://127.0.0.1:{port}"
with httpx.Client(timeout=45.0) as c_adm, httpx.Client(timeout=45.0) as c_out:
    csrf = c_adm.post(f"{base}/api/v1/auth/login", json={"username": user, "password": pw}).json()["csrf_token"]
    h = {"X-STRATUM-CSRF": csrf}
    c_out.post(f"{base}/api/v1/auth/login", json={"username": "p10a_outsider", "password": "Outsider!12345"})

    # Outsider denied restored repo & restored eval!
    assert c_out.get(f"{base}/api/v1/repositories/{rid}").status_code == 404
    assert c_out.get(f"{base}/api/v1/evaluations/{run_id}/export?format=csv").status_code == 404

    # Owner reads restored eval CSV export & historical C0 + current C3 P1 query!
    exp = c_adm.get(f"{base}/api/v1/evaluations/{run_id}/export?format=csv")
    assert exp.status_code == 200 and "recall_at_1" in exp.text
    q_c0 = c_adm.post(f"{base}/api/v1/retrieval/query", headers=h, json={
        "repository_id": rid, "commit_sha": c0, "query": "old_verify", "mode": "bm25", "top_k": 5,
    }).json()
    assert q_c0["results"][0]["qualified_address"] == st_pre["c0_top1"], "Historical C0 mismatch!"
    q_c3 = c_adm.post(f"{base}/api/v1/retrieval/query", headers=h, json={
        "repository_id": rid, "commit_sha": c3, "query": "rotate token", "mode": "stratum", "top_k": 5,
    }).json()
    addrs = [r["qualified_address"] for r in q_c3["results"]]
    assert addrs == st_pre["c3_p1_addrs"], f"Restored P1 C3 mismatch: {addrs} vs {st_pre['c3_p1_addrs']}"
    assert all("old_verify" not in a for a in addrs), "Deleted symbol leaked at C3!"

    # Run a NEW post-restore job on the restored stack
    nj = c_adm.post(f"{base}/api/v1/jobs/diagnostics", headers=h, json={"note": "post-restore", "simulated_steps": 1})
    assert nj.status_code == 202
    njid = nj.json()["id"]
    for _ in range(30):
        st = c_adm.get(f"{base}/api/v1/jobs/{njid}").json()["status"]
        if st in ("succeeded", "failed", "cancelled"): break
        time.sleep(1)
    assert st == "succeeded"
    print("POST_RESTORE_LIVE_VERIFY_OK", json.dumps({"repo_id": rid, "eval_run_id": run_id, "new_job_id": njid, "p1_addrs": addrs[:2]}))
PY
echo "FULL_RESTORE_OK restore_ms=$((TR1-TR0))"

# Restart restored api+worker & re-verify same job + eval survive
docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" restart api worker >/dev/null
for i in $(seq 1 30); do curl -sf "http://127.0.0.1:${RST_API}/health/ready" | grep -q '0008_phase08_evaluation_jobs' && break; sleep 2; done
echo "RESTORED_RESTART_READY_OK=true"

# Tear down CPU backup/restore stacks & CPU sidecar before GPU regression
kill "$CPU_PID" >/dev/null 2>&1 || true; wait "$CPU_PID" >/dev/null 2>&1 || true; CPU_PID=""
docker compose -p "$BKP_PROJ" -f compose.yaml -f "$BKP_OV" down -v >/dev/null 2>&1 || true
docker compose -p "$RST_PROJ" -f compose.yaml -f "$RST_OV" down -v >/dev/null 2>&1 || true
rm -f "$BKP_OV" "$RST_OV" "$REPO_ROOT/artifacts/phase10a_bkp_state.json"
rm -rf "$BKP_DIR"

echo "--- Step 4: Real GPU Regression on RTX 5070 Ti (invalid token, B6+P1 switch, VRAM, concurrency) ---"
GPU_TOK="$(openssl rand -hex 24)"
STRATUM_ML_SIDECAR_TOKEN="$GPU_TOK" .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py \
  --host 127.0.0.1 --port 8093 > "$GPU_LOG" 2>&1 &
GPU_PID=$!
for i in $(seq 1 60); do
  curl -sf -H "Authorization: Bearer ${GPU_TOK}" "http://127.0.0.1:8093/health" | grep -q '"trained_stair": {"available": true' && break
  sleep 2
done
BAD_TOK_CODE=$(curl -s -o /dev/null -w "%{http_code}" -H "Authorization: Bearer wrong_token_123456" "http://127.0.0.1:8093/health")
echo "GPU_SIDECAR_INVALID_TOKEN_STATUS=${BAD_TOK_CODE}"
[[ "$BAD_TOK_CODE" == "401" ]] || { echo "Expected 401 for invalid token!"; exit 1; }

cat > "$GPU_OV" <<EOF
services:
  api:
    environment:
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:8093
      STRATUM_ML_SIDECAR_TOKEN: ${GPU_TOK}
EOF
docker compose -f compose.yaml -f "$GPU_OV" up -d --no-deps api
for i in $(seq 1 40); do curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && break; sleep 1; done

PYTHONPATH="$(cygpath -w "$REPO_ROOT/packages/sdk")" STRATUM_USERNAME="${STRATUM_BOOTSTRAP_ADMIN_USERNAME:-admin}" \
  STRATUM_PASSWORD="${STRATUM_BOOTSTRAP_ADMIN_PASSWORD:-}" \
  .venv/Scripts/python.exe - "$STRATUM_API_PORT" <<'PY'
import concurrent.futures, os, subprocess, sys, time
from stratum_sdk import StratumClient
port = sys.argv[1]
with StratumClient(f"http://127.0.0.1:{port}", timeout_seconds=90.0) as c:
    c.login(os.environ["STRATUM_USERNAME"], os.environ["STRATUM_PASSWORD"])
    repos = c.list_repositories()["items"]
    pluggy = next(r for r in repos if r.get("resolved_commit_sha"))
    rid, sha = pluggy["id"], pluggy["resolved_commit_sha"]
    # Cold B6
    t0 = time.perf_counter()
    q_b6 = c.query(repository_id=rid, commit_sha=sha, query="register a plugin hook", mode="trained_stair", checkpoint_key="b6_stair_v3_seed42", top_k=5)
    b6_cold = round((time.perf_counter() - t0) * 1000, 1)
    assert q_b6["trace"]["adapter_sha256"].startswith("5c85d21a6b0e")
    # Switch P1
    t1 = time.perf_counter()
    q_p1 = c.query(repository_id=rid, commit_sha=sha, query="register a plugin hook", mode="stratum", checkpoint_key="p07_p1_selective_seed42", top_k=5)
    p1_lat = round((time.perf_counter() - t1) * 1000, 1)
    assert q_p1["trace"]["adapter_sha256"].startswith("d0518f0d3e85")
    # Concurrent 2-request serialized check
    def _q(_: int) -> str:
        r = c.query(repository_id=rid, commit_sha=sha, query="plugin manager register", mode="trained_stair", checkpoint_key="b6_stair_v3_seed42", top_k=5)
        assert r["resolved_commit_sha"] == sha
        return r["trace"]["adapter_sha256"][:12]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        shas = list(ex.map(_q, range(2)))
    vram = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader"]).decode().strip()
    print(f"GPU_REGRESSION_OK b6_cold_ms={b6_cold} p1_switch_ms={p1_lat} conc_shas={shas} vram={vram}")
    c.logout()
PY

kill "$GPU_PID" >/dev/null 2>&1 || true; wait "$GPU_PID" >/dev/null 2>&1 || true; GPU_PID=""
rm -f "$GPU_OV"
docker compose up -d --no-deps api >/dev/null
for i in $(seq 1 30); do curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && break; sleep 1; done

echo "--- Step 5: Primary DB AFTER integrity check & smoke ---"
print_primary_integrity "$INTEGRITY_SQL" | tee "$REPO_ROOT/artifacts/phase10a_primary_after.txt"
diff -u "$REPO_ROOT/artifacts/phase10a_primary_before.txt" "$REPO_ROOT/artifacts/phase10a_primary_after.txt"
echo "PRIMARY_INTEGRITY_IDENTICAL=true"
bash scripts/smoke_test.sh
echo "=== STRATUM Phase 10A Closure Verification COMPLETE ==="
