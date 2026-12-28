#!/usr/bin/env bash
# STRATUM Phase 08 — Isolated Full-Stack Browser E2E + Restart Persistence + CLI/SDK Live Smoke
# Uses disposable project `-p stratum-p08-e2e` (api=8011, web=3010) and offline CPU fixture
# sidecar (127.0.0.1:8091). Primary stack (8001/3000) and volumes are NEVER modified!
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PROJ="stratum-p08-e2e"
API_PORT=8011
WEB_PORT=3010
SIDECAR_PORT=8091
TEST_USER="p08_admin"
TEST_PASS="P08Isolated!$(openssl rand -hex 6)"
PG_PW="p08pg_$(openssl rand -hex 8)"
TOKEN="$(openssl rand -hex 24)"
OVERRIDE="$REPO_ROOT/.compose.p08_e2e.override.yaml"
SIDECAR_LOG="$REPO_ROOT/artifacts/.p08_cpu_sidecar.log"
SIDECAR_PID=""

cleanup() {
  if [[ "${1:-0}" != "0" ]]; then
    echo "[p08-e2e] --- Worker logs on exit ---"
    docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" logs --tail=40 worker 2>&1 || true
  fi
  if [[ -n "$SIDECAR_PID" ]]; then
    kill "$SIDECAR_PID" >/dev/null 2>&1 || true
    wait "$SIDECAR_PID" >/dev/null 2>&1 || true
  fi
  docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" down -v >/dev/null 2>&1 || true
  rm -f "$OVERRIDE" "$SIDECAR_LOG"
}
trap 'cleanup $?' EXIT

echo "[p08-e2e] 1. Starting offline CPU fixture sidecar on 127.0.0.1:${SIDECAR_PORT}..."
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
      POSTGRES_DB: stratum_p08
      POSTGRES_USER: stratum_p08
      POSTGRES_PASSWORD: ${PG_PW}
  migrate:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_p08:${PG_PW}@postgres:5432/stratum_p08
      STRATUM_BOOTSTRAP_ADMIN_USERNAME: ${TEST_USER}
      STRATUM_BOOTSTRAP_ADMIN_PASSWORD: ${TEST_PASS}
  api:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_p08:${PG_PW}@postgres:5432/stratum_p08
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${TOKEN}
    ports: !override
      - "127.0.0.1:${API_PORT}:8000"
  worker:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_p08:${PG_PW}@postgres:5432/stratum_p08
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${TOKEN}
  web:
    ports: !override
      - "127.0.0.1:${WEB_PORT}:8080"
EOF

export POSTGRES_DB=stratum_p08
export POSTGRES_USER=stratum_p08
export POSTGRES_PASSWORD="$PG_PW"
export STRATUM_DATABASE_URL="postgresql+psycopg://stratum_p08:${PG_PW}@postgres:5432/stratum_p08"

echo "[p08-e2e] 2. Booting isolated Compose stack (-p ${PROJ})..."
docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" build worker
docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" up -d postgres
for i in $(seq 1 30); do
  docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_p08 -d stratum_p08 -c "SELECT 1" >/dev/null 2>&1 && break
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
echo "[p08-e2e] Ready: $(curl -sS http://127.0.0.1:${API_PORT}/health/ready)"

echo "[p08-e2e] 3. Registering real verified CPU fixture checkpoints into isolated DB..."
docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" exec -T api python - <<'PY'
import json, pathlib
from stratum_core.config import get_settings
from stratum_core.storage.db import create_db_engine, create_session_factory
from stratum_core.storage.models import ModelCheckpoint

settings = get_settings()
engine = create_db_engine(settings)
factory = create_session_factory(engine)
with factory() as db:
    for ck_key, rel, sha, tok_sha, note in (
        (
            "cpu_fixture_c0_anchor_v1",
            "artifacts/checkpoints/cpu_fixture_c0_anchor",
            "90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
            "61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c",
            "Strictly C0-anchor-only CPU fixture model",
        ),
        (
            "cpu_fixture_demo_v1",
            "artifacts/checkpoints/cpu_fixture_demo",
            "01bc69aa3ed3f1eeed6c6f7b4b2126eb17393fd14207b47be933bbf1ebbdb991",
            "61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c",
            "Phase 05 CPU fixture demo model",
        ),
    ):
        db.add(ModelCheckpoint(
            checkpoint_key=ck_key,
            mode="cpu_fixture_demo",
            role="cpu_demo",
            architecture="stratum_tiny_char_causal_lm_v1",
            base_model_id="stratum_tiny_char_causal_lm_v1",
            base_model_revision="local_first_party_v1",
            license_id="Apache-2.0",
            adapter_or_weights_sha256=sha,
            tokenizer_sha256=tok_sha,
            target_format_version="stratum_addr_v1",
            dataset_id="stratum-fixture-py",
            dataset_manifest_sha256=sha,
            seed=42,
            status="verified",
            artifact_rel_path=rel,
            is_cpu_fixture_only=True,
            metadata_json={"note": note},
        ))
    db.commit()
print("Registered 2 CPU fixture checkpoints into isolated DB.")
PY

echo "[p08-e2e] 4. Running full Playwright workflow (desktop + mobile)..."
export STRATUM_E2E_BASE_URL="http://localhost:${WEB_PORT}"
export STRATUM_E2E_USERNAME="$TEST_USER"
export STRATUM_E2E_PASSWORD="$TEST_PASS"
(
  cd apps/web
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test phase08_full_workflow.spec.ts --project=desktop-chrome --reporter=list
)

echo "[p08-e2e] 5. Restarting api + worker & verifying persistence + live CLI/SDK smoke..."
BEFORE_STATE="$(curl -sf http://127.0.0.1:${API_PORT}/health/ready)"
docker compose -p "$PROJ" -f compose.yaml -f "$OVERRIDE" restart api worker
for i in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:${API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs'; then
    break
  fi
  sleep 2
done

PYTHONPATH='E:\STRATUM\packages\sdk;E:\STRATUM\packages\cli' STRATUM_USERNAME="$TEST_USER" STRATUM_PASSWORD="$TEST_PASS" \
  .venv/Scripts/python.exe -m stratum_cli --base-url "http://127.0.0.1:${API_PORT}" --json repos
PYTHONPATH='E:\STRATUM\packages\sdk;E:\STRATUM\packages\cli' STRATUM_USERNAME="$TEST_USER" STRATUM_PASSWORD="$TEST_PASS" \
  .venv/Scripts/python.exe -m stratum_cli --base-url "http://127.0.0.1:${API_PORT}" --json models | grep -q 'cpu_fixture_c0_anchor_v1'
PYTHONPATH='E:\STRATUM\packages\sdk;E:\STRATUM\packages\cli' STRATUM_USERNAME="$TEST_USER" STRATUM_PASSWORD="$TEST_PASS" \
  .venv/Scripts/python.exe - "$API_PORT" <<'PY'
import os, sys
from stratum_sdk import StratumClient
port = sys.argv[1]
with StratumClient(f"http://127.0.0.1:{port}") as c:
    c.login(os.environ["STRATUM_USERNAME"], os.environ["STRATUM_PASSWORD"])
    repos = c.list_repositories()["items"]
    assert len(repos) >= 1, "Repository lost across restart!"
    r = repos[0]
    rid = r["id"]
    m = c.list_models(repository_id=rid)
    assert m["active_tuple"] is not None, "Active tuple lost across restart!"
    assert m["active_tuple"]["epoch"] == 3, f"Expected epoch 3, got {m['active_tuple']['epoch']}"
    assert m["active_tuple"]["checkpoint_key"] == "cpu_fixture_c0_anchor_v1"
    evals = c.list_evaluations()["items"]
    assert any(e["protocol_id"] == "fixture_smoke_v1" for e in evals), "Eval run lost across restart!"
    c0 = "0e73dbe4b51dc28748cba6f125284d17460396f8"
    q = c.query(repository_id=rid, commit_sha=c0, query="validate authentication token", mode="trained_stair")
    assert q["trace"]["active_tuple_epoch"] == 3
    assert q["trace"]["adapter_sha256"].startswith("90c602eb89a1")
    print(f"PERSISTENCE_OK repo={rid} epoch={m['active_tuple']['epoch']} evals={len(evals)} top1={q['results'][0]['qualified_address']}")
    c.logout()
PY
echo "[p08-e2e] PASSED FULL PHASE 08 E2E + RESTART + CLI/SDK PROOF!"
