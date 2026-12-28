#!/usr/bin/env bash
# STRATUM Phase 10B — Final Verification on Patched ML (.venv-ml setuptools 84.2.1),
# WCAG-fixed web (0369a1), and Cutover stratum-postgres:16-hardened (16.16, su-exec, 0 H+C).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi

REPORT="artifacts/phase10b_final_checks_report.txt"
exec > >(tee "$REPORT") 2>&1

export STRATUM_API_PORT=8001

echo "=== 1. Rebuild & refresh WCAG-fixed web (primary 3000) ==="
docker compose build web
docker compose up -d --no-deps web
docker inspect stratum-web:latest --format 'stratum-web:latest id={{.Id}} created={{.Created}}' > artifacts/phase10b_scans/web_final_id.txt
cat artifacts/phase10b_scans/web_final_id.txt

echo "=== 2. Isolated full-stack E2E: axe-core a11y + live P1 C0->C3 + mobile (on stratum-postgres:16-hardened) ==="
PROJ="stratum-p10b-e2e"
API_PORT=8014
WEB_PORT=3014
CPU_PORT=8094
E2E_USER="p10b_admin"
E2E_PASS="P10bIsolated!$(openssl rand -hex 6)"
PG_PW="p10bpg_$(openssl rand -hex 8)"
CPU_TOK="$(openssl rand -hex 24)"
OV=".compose.p10b_e2e.override.yaml"
CPU_LOG="artifacts/.p10b_cpu.log"
GPU_OV=".compose.p10b_gpu.override.yaml"
GPU_LOG="artifacts/.p10b_gpu.log"
CPU_PID=""
GPU_PID=""

cleanup() {
  local rc=$?
  local had_gpu=0
  [[ -f "$GPU_OV" ]] && had_gpu=1
  if [[ -n "$CPU_PID" ]]; then kill "$CPU_PID" >/dev/null 2>&1 || true; wait "$CPU_PID" >/dev/null 2>&1 || true; fi
  if [[ -n "$GPU_PID" ]]; then kill "$GPU_PID" >/dev/null 2>&1 || true; wait "$GPU_PID" >/dev/null 2>&1 || true; fi
  docker compose -p "$PROJ" -f compose.yaml -f "$OV" down -v >/dev/null 2>&1 || true
  docker rm -f stratum-p10b-pg >/dev/null 2>&1 || true
  rm -f "$OV" "$CPU_LOG" "$GPU_OV" "$GPU_LOG"
  if [[ "$had_gpu" -eq 1 ]]; then
    docker compose up -d --no-deps api >/dev/null 2>&1 || true
  fi
  exit "$rc"
}
trap cleanup EXIT

STRATUM_ML_SIDECAR_TOKEN="$CPU_TOK" .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py \
  --cpu-fixture-only --host 127.0.0.1 --port "$CPU_PORT" > "$CPU_LOG" 2>&1 &
CPU_PID=$!
for i in $(seq 1 30); do
  H="$(curl -sS -H "Authorization: Bearer ${CPU_TOK}" "http://127.0.0.1:${CPU_PORT}/health" 2>/dev/null || true)"
  [[ "$H" == *'"cpu_fixture_only": true'* ]] && break
  sleep 1
done

cat > "$OV" <<EOF
services:
  postgres:
    environment: {POSTGRES_DB: stratum_p10b, POSTGRES_USER: stratum_p10b, POSTGRES_PASSWORD: "${PG_PW}"}
  migrate:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10b:${PG_PW}@postgres:5432/stratum_p10b", STRATUM_BOOTSTRAP_ADMIN_USERNAME: "${E2E_USER}", STRATUM_BOOTSTRAP_ADMIN_PASSWORD: "${E2E_PASS}"}
  api:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10b:${PG_PW}@postgres:5432/stratum_p10b", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true", STRATUM_ML_SIDECAR_URL: "http://host.docker.internal:${CPU_PORT}", STRATUM_ML_SIDECAR_TOKEN: "${CPU_TOK}"}
    ports: !override ["127.0.0.1:${API_PORT}:8000"]
  worker:
    environment: {STRATUM_DATABASE_URL: "postgresql+psycopg://stratum_p10b:${PG_PW}@postgres:5432/stratum_p10b", STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true", STRATUM_ML_SIDECAR_URL: "http://host.docker.internal:${CPU_PORT}", STRATUM_ML_SIDECAR_TOKEN: "${CPU_TOK}"}
  web:
    ports: !override ["127.0.0.1:${WEB_PORT}:8080"]
EOF

POSTGRES_DB=stratum_p10b POSTGRES_USER=stratum_p10b POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10b:${PG_PW}@postgres:5432/stratum_p10b" \
  docker compose -p "$PROJ" -f compose.yaml -f "$OV" up -d postgres
for i in $(seq 1 30); do docker compose -p "$PROJ" -f compose.yaml -f "$OV" exec -T postgres sh -c 'pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1 && break; sleep 1; done
sleep 1
POSTGRES_DB=stratum_p10b POSTGRES_USER=stratum_p10b POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10b:${PG_PW}@postgres:5432/stratum_p10b" \
  docker compose -p "$PROJ" -f compose.yaml -f "$OV" run --rm migrate
POSTGRES_DB=stratum_p10b POSTGRES_USER=stratum_p10b POSTGRES_PASSWORD="$PG_PW" STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p10b:${PG_PW}@postgres:5432/stratum_p10b" \
  docker compose -p "$PROJ" -f compose.yaml -f "$OV" up -d --build web api worker
for i in $(seq 1 40); do curl -sf "http://127.0.0.1:${API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs' && break; sleep 2; done

docker compose -p "$PROJ" -f compose.yaml -f "$OV" exec -T api python - <<'PY'
from stratum_core.config import get_settings
from stratum_core.storage.db import create_db_engine, create_session_factory
from stratum_core.storage.models import ModelCheckpoint
with create_session_factory(create_db_engine(get_settings()))() as db:
    db.add(ModelCheckpoint(
        checkpoint_key="cpu_fixture_c0_anchor_v1", mode="cpu_fixture_demo", role="cpu_demo",
        architecture="stratum_tiny_char_causal_lm_v1", base_model_id="stratum_tiny_char_causal_lm_v1",
        base_model_revision="local_first_party_v1", license_id="Apache-2.0",
        adapter_or_weights_sha256="90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
        tokenizer_sha256="61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c",
        target_format_version="stratum_addr_v1", dataset_id="stratum-fixture-py",
        dataset_manifest_sha256="90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
        seed=42, status="verified", artifact_rel_path="artifacts/checkpoints/cpu_fixture_c0_anchor",
        is_cpu_fixture_only=True, metadata_json={"note": "C0-anchor CPU fixture"},
    ))
    db.commit()
PY

(
  cd apps/web
  STRATUM_E2E_BASE_URL="http://localhost:${WEB_PORT}" STRATUM_E2E_USERNAME="$E2E_USER" STRATUM_E2E_PASSWORD="$E2E_PASS" \
    NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test phase09_p1_and_mobile.spec.ts phase10b_a11y.spec.ts --project=desktop-chrome --workers=1 --reporter=list
)

kill "$CPU_PID" >/dev/null 2>&1 || true; wait "$CPU_PID" >/dev/null 2>&1 || true; CPU_PID=""
docker compose -p "$PROJ" -f compose.yaml -f "$OV" down -v >/dev/null 2>&1 || true
rm -f "$OV" "$CPU_LOG"

echo "=== 3. Isolated PG GPU lease/CAS/rollback test on stratum-postgres:16-hardened ==="
PG_LPW="p10bl_$(openssl rand -hex 8)"
docker run -d --name stratum-p10b-pg -e POSTGRES_DB=stratum_test -e POSTGRES_USER=stratum_test -e POSTGRES_PASSWORD="$PG_LPW" \
  -p 127.0.0.1:5439:5432 stratum-postgres:16-hardened >/dev/null
for i in $(seq 1 30); do docker exec stratum-p10b-pg sh -c 'pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1 && break; sleep 1; done
sleep 1
STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:${PG_LPW}@127.0.0.1:5439/stratum_test" \
  .venv/Scripts/python.exe -m pytest -v tests/integration/test_phase07_lifecycle_pg.py
docker rm -f stratum-p10b-pg >/dev/null 2>&1 || true

echo "=== 4. Post-patch RTX 5070 Ti GPU Regression (after setuptools 84.2.1!) ==="
GPU_TOK="$(openssl rand -hex 24)"
STRATUM_ML_SIDECAR_TOKEN="$GPU_TOK" .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py \
  --host 127.0.0.1 --port 8093 > "$GPU_LOG" 2>&1 &
GPU_PID=$!
for i in $(seq 1 60); do
  H="$(curl -sS -H "Authorization: Bearer ${GPU_TOK}" "http://127.0.0.1:8093/health" 2>/dev/null || true)"
  [[ "$H" == *'"trained_stair": {"available": true'* ]] && break
  sleep 2
done
BAD_TOK="$(.venv/Scripts/python.exe -c "import httpx; print(httpx.get('http://127.0.0.1:8093/health', headers={'Authorization':'Bearer wrong_token_123456'}, timeout=5).status_code)")"
echo "GPU_INVALID_TOKEN_STATUS=${BAD_TOK}"
[[ "$BAD_TOK" == "401" ]]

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
import json, os, subprocess, sys, time
from stratum_sdk import StratumClient
port = sys.argv[1]
with StratumClient(f"http://127.0.0.1:{port}", timeout_seconds=90.0) as c:
    c.login(os.environ["STRATUM_USERNAME"], os.environ["STRATUM_PASSWORD"])
    repos = c.list_repositories()["items"]
    pluggy = next(r for r in repos if r.get("resolved_commit_sha"))
    rid, sha = pluggy["id"], pluggy["resolved_commit_sha"]
    t0 = time.perf_counter()
    qb = c.query(repository_id=rid, commit_sha=sha, query="register a plugin hook", mode="trained_stair", checkpoint_key="b6_stair_v3_seed42", top_k=5)
    b6_ms = round((time.perf_counter() - t0) * 1000, 1)
    assert qb["trace"]["adapter_sha256"].startswith("5c85d21a6b0e")
    t1 = time.perf_counter()
    qp = c.query(repository_id=rid, commit_sha=sha, query="register a plugin hook", mode="stratum", checkpoint_key="p07_p1_selective_seed42", top_k=5)
    p1_ms = round((time.perf_counter() - t1) * 1000, 1)
    assert qp["trace"]["adapter_sha256"].startswith("d0518f0d3e85")
    vram = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader"]).decode().strip()
    out = {"b6_ms": b6_ms, "b6_sha": qb["trace"]["adapter_sha256"][:12], "p1_ms": p1_ms, "p1_sha": qp["trace"]["adapter_sha256"][:12], "vram": vram}
    print("POST_PATCH_GPU_OK " + json.dumps(out))
    open("artifacts/phase10b_gpu_post_patch.json", "w", encoding="utf-8").write(json.dumps(out, indent=2) + "\n")
    c.logout()
PY

kill "$GPU_PID" >/dev/null 2>&1 || true; wait "$GPU_PID" >/dev/null 2>&1 || true; GPU_PID=""
rm -f "$GPU_OV" "$GPU_LOG"
docker compose up -d --no-deps api >/dev/null
for i in $(seq 1 30); do curl -sf "http://127.0.0.1:${STRATUM_API_PORT}/health/ready" >/dev/null 2>&1 && break; sleep 1; done

echo "=== 5. Primary final health & smoke ==="
env -u MSYS_NO_PATHCONV bash scripts/smoke_test.sh
docker exec stratum-postgres-1 sh -c 'psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A -c "SELECT '\''evaluation_runs_total='\'' || count(*) FROM evaluation_runs UNION ALL SELECT '\''evaluation_ids_md5='\'' || md5(string_agg(id::text, '\'','\'' ORDER BY id)) FROM evaluation_runs UNION ALL SELECT '\''model_checkpoints='\'' || count(*) FROM model_checkpoints UNION ALL SELECT '\''checkpoint_keys_md5='\'' || md5(string_agg(checkpoint_key || '\'':'\'' || adapter_or_weights_sha256, '\'','\'' ORDER BY checkpoint_key)) FROM model_checkpoints;"'
echo "=== Phase 10B Final Checks COMPLETE ==="
