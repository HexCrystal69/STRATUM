#!/usr/bin/env bash
# STRATUM Phase 09 — Isolated Live Fixture P1 (stratum) C0->C3 + Interactive Mobile (390x844) E2E
# Closes the two narrow open Phase 08 prerequisites without touching primary stack (8001/3000).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PROJ="stratum-p09-e2e"
API_PORT=8012
WEB_PORT=3012
SIDECAR_PORT=8092
TEST_USER="p09_admin"
TEST_PASS="P09Isolated!$(openssl rand -hex 6)"
PG_PW="p09pg_$(openssl rand -hex 8)"
TOKEN="$(openssl rand -hex 24)"
OVERRIDE="$REPO_ROOT/.compose.p09_e2e.override.yaml"
SIDECAR_LOG="$REPO_ROOT/artifacts/.p09_cpu_sidecar.log"
SIDECAR_PID=""

cleanup() {
  if [[ "${1:-0}" != "0" ]]; then
    echo "[p09-e2e] --- Worker logs on failure ---"
    docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" logs --tail=40 worker 2>&1 || true
    echo "[p09-e2e] --- API logs on failure ---"
    docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" logs --tail=40 api 2>&1 || true
  fi
  if [[ -n "$SIDECAR_PID" ]]; then
    kill "$SIDECAR_PID" >/dev/null 2>&1 || true
    wait "$SIDECAR_PID" >/dev/null 2>&1 || true
  fi
  docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" down -v >/dev/null 2>&1 || true
  rm -f "$OVERRIDE" "$SIDECAR_LOG"
}
trap 'cleanup $?' EXIT

echo "[p09-e2e] 1. Starting offline CPU fixture sidecar on 127.0.0.1:${SIDECAR_PORT}..."
STRATUM_ML_SIDECAR_TOKEN="$TOKEN" .venv-ml/Scripts/python.exe scripts/serve_ml_sidecar.py \
  --cpu-fixture-only --host 127.0.0.1 --port "$SIDECAR_PORT" > "$SIDECAR_LOG" 2>&1 &
SIDECAR_PID=$!

READY=0
for i in $(seq 1 30); do
  if curl -sf -H "Authorization: Bearer ${TOKEN}" "http://127.0.0.1:${SIDECAR_PORT}/health" | grep -q '"cpu_fixture_only": true'; then
    READY=1
    break
  fi
  if ! kill -0 "$SIDECAR_PID" >/dev/null 2>&1; then
    echo "ERROR: CPU sidecar failed:"
    cat "$SIDECAR_LOG"
    exit 1
  fi
  sleep 1
done
[[ "$READY" -eq 1 ]] || { echo "ERROR: CPU sidecar timeout"; cat "$SIDECAR_LOG"; exit 1; }

cat > "$OVERRIDE" <<EOF
services:
  postgres:
    environment:
      POSTGRES_DB: stratum_p09
      POSTGRES_USER: stratum_p09
      POSTGRES_PASSWORD: ${PG_PW}
  migrate:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_p09:${PG_PW}@postgres:5432/stratum_p09
      STRATUM_BOOTSTRAP_ADMIN_USERNAME: ${TEST_USER}
      STRATUM_BOOTSTRAP_ADMIN_PASSWORD: ${TEST_PASS}
  api:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_p09:${PG_PW}@postgres:5432/stratum_p09
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${TOKEN}
    ports: !override
      - "127.0.0.1:${API_PORT}:8000"
  worker:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_p09:${PG_PW}@postgres:5432/stratum_p09
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${TOKEN}
  web:
    ports: !override
      - "127.0.0.1:${WEB_PORT}:8080"
EOF

export POSTGRES_DB=stratum_p09
export POSTGRES_USER=stratum_p09
export POSTGRES_PASSWORD="$PG_PW"
export STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p09:${PG_PW}@postgres:5432/stratum_p09"

echo "[p09-e2e] 2. Booting isolated Compose stack (-p ${PROJ})..."
docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" up -d postgres
for i in $(seq 1 30); do
  docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p09 -d stratum_p09 -c "SELECT 1" >/dev/null 2>&1 && break
  sleep 1
done
sleep 2
docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" run --rm migrate
docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" up -d api worker web

for i in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:${API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs'; then
    break
  fi
  sleep 2
done
echo "[p09-e2e] Ready: $(curl -sS http://127.0.0.1:${API_PORT}/health/ready)"

echo "[p09-e2e] 3. Registering real CPU fixture anchor checkpoint..."
docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" exec -T api python - <<'PY'
from stratum_core.config import get_settings
from stratum_core.storage.db import create_db_engine, create_session_factory
from stratum_core.storage.models import ModelCheckpoint

settings = get_settings()
engine = create_db_engine(settings)
factory = create_session_factory(engine)
with factory() as db:
    db.add(ModelCheckpoint(
        checkpoint_key="cpu_fixture_c0_anchor_v1",
        mode="cpu_fixture_demo",
        role="cpu_demo",
        architecture="stratum_tiny_char_causal_lm_v1",
        base_model_id="stratum_tiny_char_causal_lm_v1",
        base_model_revision="local_first_party_v1",
        license_id="Apache-2.0",
        adapter_or_weights_sha256="90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
        tokenizer_sha256="61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c",
        target_format_version="stratum_addr_v1",
        dataset_id="stratum-fixture-py",
        dataset_manifest_sha256="90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
        seed=42,
        status="verified",
        artifact_rel_path="artifacts/checkpoints/cpu_fixture_c0_anchor",
        is_cpu_fixture_only=True,
        metadata_json={"note": "Strictly C0-anchor-only CPU fixture model"},
    ))
    db.commit()
print("Registered cpu_fixture_c0_anchor_v1.")
PY

echo "[p09-e2e] 4. Running phase09_p1_and_mobile.spec.ts..."
export STRATUM_E2E_BASE_URL="http://localhost:${WEB_PORT}"
export STRATUM_E2E_USERNAME="$TEST_USER"
export STRATUM_E2E_PASSWORD="$TEST_PASS"
(
  cd apps/web
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test phase09_p1_and_mobile.spec.ts --project=desktop-chrome --reporter=list
)
echo "[p09-e2e] PASSED live P1 stratum (C0->C3) + interactive mobile tap-through (390x844)!"
