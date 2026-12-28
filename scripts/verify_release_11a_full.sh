#!/usr/bin/env bash
# STRATUM v1.0.0-rc.1 — Phase 11A Complete Clean Source-Export Acceptance Suite
# Exercises against the EXACT final dist/release/STRATUM-v1.0.0-rc.1-source.zip:
#   1. SHA256SUMS.txt + per-file source_manifest.json verification into fresh dir
#   2. Fresh .env bootstrap + deterministic fixture C0-C4 regeneration
#   3. Fresh empty DB init (PostgreSQL 16.16, UID 70, alembic=0008) + smoke_test.sh
#   4. Offline release wheels install (stratum-sdk + stratum-cli) + auth smoke
#   5. Live Playwright P1 C0->C3 + mobile + axe-core WCAG (0/0/0/0 incl. /benchmarks)
#   6. Real CPU trained_stair + promote/rollback + Benchmark Lab job/metrics/CSV export
#   7. Exact restart-persisted IDs/tuple/eval + fresh post-restart diagnostic job
#   8. Bounded negative test proving corrupted SHA256SUMS.txt exits nonzero
#
# Never touches primary stack (8001/3000), primary volume, rollback volume, or port 8000.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="$REPO_ROOT/dist/release"
ARCHIVE="$DIST_DIR/STRATUM-v1.0.0-rc.1-source.zip"
CLEAN_DIR="E:/STRATUM_rc1a_clean"
NEG_DIR="$REPO_ROOT/artifacts/.rc1a_neg_test"
PROJ="stratum-rc1a"
API_PORT=8041
WEB_PORT=3041
SIDECAR_PORT=8096
ADMIN_USER="rc1a_admin"
ADMIN_PASS="Rc1aClean!$(openssl rand -hex 6)"
PG_PW="rc1apg_$(openssl rand -hex 8)"
SIDECAR_TOKEN="$(openssl rand -hex 24)"
SIDECAR_PID=""
SIDECAR_LOG="$REPO_ROOT/artifacts/.rc1a_cpu_sidecar.log"
WHEEL_VENV="$REPO_ROOT/artifacts/.rc1a_wheel_venv"
REPORT="$REPO_ROOT/artifacts/phase11a_clean_export_report.txt"

cleanup() {
  local rc="${1:-0}"
  if [[ "$rc" != "0" && -f "$CLEAN_DIR/.compose.rc1a.override.yaml" ]]; then
    echo "[rc1a] --- Failure logs (api/worker) ---" >&2
    docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1a.override.yaml" logs --tail=30 api worker 2>&1 || true
  fi
  if [[ -n "$SIDECAR_PID" ]]; then
    kill "$SIDECAR_PID" >/dev/null 2>&1 || true
    wait "$SIDECAR_PID" >/dev/null 2>&1 || true
  fi
  if [[ -f "$CLEAN_DIR/.compose.rc1a.override.yaml" ]]; then
    docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1a.override.yaml" down -v >/dev/null 2>&1 || true
  fi
  rm -rf "$WHEEL_VENV" "$NEG_DIR" "$CLEAN_DIR"
  rm -f "$SIDECAR_LOG"
}
trap 'cleanup $?' EXIT

mkdir -p "$REPO_ROOT/artifacts"
exec > >(tee "$REPORT") 2>&1

echo "=== STRATUM v1.0.0-rc.1 Phase 11A Complete Clean-Export Verification ==="
echo "Started UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "Archive SHA-256: $(sha256sum "$ARCHIVE" | awk '{print $1}')"

echo "[1/8] Verifying dist/release/SHA256SUMS.txt..."
(cd "$DIST_DIR" && sha256sum -c SHA256SUMS.txt)

echo "[2/8] Extracting clean export & verifying every file against source_manifest.json..."
rm -rf "$CLEAN_DIR"
mkdir -p "$CLEAN_DIR"
"$REPO_ROOT/.venv/Scripts/python.exe" - "$ARCHIVE" "$DIST_DIR/source_manifest.json" "$CLEAN_DIR" <<'PY'
import hashlib, json, sys, zipfile
from pathlib import Path

archive, manifest_p, dest = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
manifest = json.loads(manifest_p.read_text("utf-8"))
with zipfile.ZipFile(archive, "r") as zf:
    zf.extractall(dest)
for e in manifest["files"]:
    p = dest / e["path"]
    assert p.is_file(), f"Missing: {p}"
    got = hashlib.sha256(p.read_bytes()).hexdigest()
    assert got == e["sha256"], f"Mismatch: {e['path']}"
assert not (dest / ".git").exists()
assert not (dest / ".env").exists()
assert not (dest / "artifacts" / "protected_primary_backup_10b").exists()
print(f"CLEAN_EXPORT_VERIFIED_FILES={len(manifest['files'])}")
PY

echo "[3/8] Bootstrapping fresh .env & regenerating deterministic fixture C0-C4..."
(cd "$CLEAN_DIR" && bash scripts/bootstrap.sh)
"$REPO_ROOT/.venv/Scripts/python.exe" "$CLEAN_DIR/scripts/generate_fixture.py"
git -C "$CLEAN_DIR/data/fixtures/stratum-fixture-py" cat-file -e 0e73dbe4b51dc28748cba6f125284d17460396f8
git -C "$CLEAN_DIR/data/fixtures/stratum-fixture-py" cat-file -e cd0fdcfd1433a5d761525e0913124cbca37c4306
echo "RC1A_FIXTURE_SHAS=PASS"

echo "[4/8] Starting offline CPU fixture sidecar on 127.0.0.1:${SIDECAR_PORT}..."
STRATUM_ML_SIDECAR_TOKEN="$SIDECAR_TOKEN" "$REPO_ROOT/.venv-ml/Scripts/python.exe" \
  "$REPO_ROOT/scripts/serve_ml_sidecar.py" --cpu-fixture-only --host 127.0.0.1 --port "$SIDECAR_PORT" > "$SIDECAR_LOG" 2>&1 &
SIDECAR_PID=$!
for i in $(seq 1 30); do
  curl -sf -H "Authorization: Bearer ${SIDECAR_TOKEN}" "http://127.0.0.1:${SIDECAR_PORT}/health" | grep -q '"cpu_fixture_only": true' && break
  sleep 1
done
curl -sf -H "Authorization: Bearer ${SIDECAR_TOKEN}" "http://127.0.0.1:${SIDECAR_PORT}/health" | grep -q '"cpu_fixture_only": true'

cat > "$CLEAN_DIR/.compose.rc1a.override.yaml" <<EOF
services:
  postgres:
    environment:
      POSTGRES_DB: stratum_rc1a
      POSTGRES_USER: stratum_rc1a
      POSTGRES_PASSWORD: ${PG_PW}
  migrate:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1a:${PG_PW}@postgres:5432/stratum_rc1a
      STRATUM_BOOTSTRAP_ADMIN_USERNAME: ${ADMIN_USER}
      STRATUM_BOOTSTRAP_ADMIN_PASSWORD: ${ADMIN_PASS}
  api:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1a:${PG_PW}@postgres:5432/stratum_rc1a
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${SIDECAR_TOKEN}
    ports: !override
      - "127.0.0.1:${API_PORT}:8000"
  worker:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1a:${PG_PW}@postgres:5432/stratum_rc1a
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${SIDECAR_TOKEN}
  web:
    ports: !override
      - "127.0.0.1:${WEB_PORT}:8080"
EOF

echo "[5/8] Building & starting fresh isolated Compose stack (-p $PROJ)..."
(
  cd "$CLEAN_DIR"
  export POSTGRES_DB=stratum_rc1a POSTGRES_USER=stratum_rc1a POSTGRES_PASSWORD="$PG_PW"
  export STRATUM_DATABASE_URL="postgresql+psycopg://stratum_rc1a:${PG_PW}@postgres:5432/stratum_rc1a"
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a.override.yaml build
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a.override.yaml up -d postgres
  for i in $(seq 1 30); do
    docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a.override.yaml exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_rc1a -d stratum_rc1a -c "SELECT 1" >/dev/null 2>&1 && break
    sleep 1
  done
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a.override.yaml run --rm migrate
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a.override.yaml up -d api worker web
)
for i in $(seq 1 40); do
  curl -sf "http://127.0.0.1:${API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs' && break
  sleep 2
done
PG_UID="$(docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1a.override.yaml" exec -T postgres sh -c 'for f in /proc/[0-9]*/comm; do if [ "$(cat "$f" 2>/dev/null)" = "postgres" ]; then awk "/^Uid:/{print \$2}" "$(dirname "$f")/status"; break; fi; done')"
echo "RC1A_POSTGRES_UID=$PG_UID"
test "$PG_UID" = "70"
STRATUM_SMOKE_API_URL="http://127.0.0.1:${API_PORT}" STRATUM_SMOKE_WEB_URL="http://127.0.0.1:${WEB_PORT}" bash "$CLEAN_DIR/scripts/smoke_test.sh"

# Register BOTH real CPU fixture checkpoints (anchor + demo) for promote + rollback proof
docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1a.override.yaml" exec -T api python - <<'PY'
from stratum_core.config import get_settings
from stratum_core.storage.db import create_db_engine, create_session_factory
from stratum_core.storage.models import ModelCheckpoint

settings = get_settings()
factory = create_session_factory(create_db_engine(settings))
with factory() as db:
    db.add_all([
        ModelCheckpoint(
            checkpoint_key="cpu_fixture_c0_anchor_v1",
            mode="cpu_fixture_demo", role="cpu_demo",
            architecture="stratum_tiny_char_causal_lm_v1",
            base_model_id="stratum_tiny_char_causal_lm_v1",
            base_model_revision="local_first_party_v1",
            license_id="Apache-2.0",
            adapter_or_weights_sha256="90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
            tokenizer_sha256="61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c",
            target_format_version="stratum_addr_v1",
            dataset_id="stratum-fixture-py",
            dataset_manifest_sha256="90c602eb89a12fb4ab0dd9ae81d24f0c224c03e0bd46ddce4884e704fc2ae7fa",
            seed=42, status="verified",
            artifact_rel_path="artifacts/checkpoints/cpu_fixture_c0_anchor",
            is_cpu_fixture_only=True,
            metadata_json={"note": "C0 anchor CPU fixture"},
        ),
        ModelCheckpoint(
            checkpoint_key="cpu_fixture_demo_v1",
            mode="cpu_fixture_demo", role="cpu_demo",
            architecture="stratum_tiny_char_causal_lm_v1",
            base_model_id="stratum_tiny_char_causal_lm_v1",
            base_model_revision="local_first_party_v1",
            license_id="Apache-2.0",
            adapter_or_weights_sha256="01bc69aa3ed3f1eeed6c6f7b4b2126eb17393fd14207b47be933bbf1ebbdb991",
            tokenizer_sha256="61cb276895617f32124dc12ffbfa6b2f0f3f87e9a4339e320be32d28361d419c",
            target_format_version="stratum_addr_v1",
            dataset_id="stratum-fixture-py",
            dataset_manifest_sha256="01bc69aa3ed3f1eeed6c6f7b4b2126eb17393fd14207b47be933bbf1ebbdb991",
            seed=42, status="verified",
            artifact_rel_path="artifacts/checkpoints/cpu_fixture_demo",
            is_cpu_fixture_only=True,
            metadata_json={"note": "Demo CPU fixture for promote/rollback proof"},
        ),
    ])
    db.commit()
print("REGISTERED_2_CPU_CHECKPOINTS=true")
PY

echo "[6/8] Live Playwright E2E (P1 C0->C3 + mobile + axe-core WCAG incl. /benchmarks)..."
(
  cd "$REPO_ROOT/apps/web"
  export STRATUM_E2E_BASE_URL="http://localhost:${WEB_PORT}"
  export STRATUM_E2E_USERNAME="$ADMIN_USER"
  export STRATUM_E2E_PASSWORD="$ADMIN_PASS"
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test \
    phase09_p1_and_mobile.spec.ts phase10b_a11y.spec.ts \
    --project=desktop-chrome --workers=1 --reporter=list
)

echo "[7/8] Installed SDK/CLI full auth workflow, trained_stair, promote/rollback, Benchmark Lab job/export, exact restart IDs + fresh post-restart job..."
rm -rf "$WHEEL_VENV"
"$REPO_ROOT/.tools/uv/uv.exe" venv --python 3.11 "$WHEEL_VENV"
UV_CACHE_DIR="$REPO_ROOT/.tools/uv-cache" "$REPO_ROOT/.tools/uv/uv.exe" pip install --python "$WHEEL_VENV/Scripts/python.exe" --offline \
  "$DIST_DIR/wheels/"stratum_sdk-*.whl "$DIST_DIR/wheels/"stratum_cli-*.whl
"$WHEEL_VENV/Scripts/stratum.exe" --help >/dev/null

STATE_FILE="$REPO_ROOT/artifacts/.rc1a_state.json"
"$WHEEL_VENV/Scripts/python.exe" - "http://127.0.0.1:${API_PORT}" "$ADMIN_USER" "$ADMIN_PASS" "$STATE_FILE" <<'PY'
import json, sys, time
import httpx
from stratum_sdk import StratumClient

base_url, user, pwd, state_p = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
C0 = "0e73dbe4b51dc28748cba6f125284d17460396f8"

with StratumClient(base_url) as client:
    assert client.health_ready()["status"] == "ready"
    login_data = client.login(user, pwd)
    assert login_data["user"]["username"] == user
    csrf = login_data["csrf_token"]
    headers = {"X-STRATUM-CSRF": csrf}

    repos = client.list_repositories()["items"]
    assert len(repos) >= 1, repos
    repo = repos[0]
    repo_id = repo["id"]

    # 1. Real trained_stair query against pinned C0
    q_stair = client._http.post(
        "/api/v1/retrieval/query",
        json={"repository_id": repo_id, "commit_sha": C0, "query": "verify token", "mode": "trained_stair", "top_k": 5, "allow_degraded": False},
        headers=headers,
    )
    assert q_stair.status_code == 200, q_stair.text
    stair_body = q_stair.json()
    assert stair_body["mode"] == "trained_stair"
    print(f"RC1A_TRAINED_STAIR_OK results={len(stair_body.get('results', []))}")

    # 2. Real promote (cpu_fixture_demo_v1 -> epoch 2) AND rollback (-> epoch 3)
    models = client._http.get(f"/api/v1/models?repository_id={repo_id}").json()
    demo_ckpt = next(c for c in models["checkpoints"] if c["checkpoint_key"] == "cpu_fixture_demo_v1")
    anchor_ckpt = next(c for c in models["checkpoints"] if c["checkpoint_key"] == "cpu_fixture_c0_anchor_v1")
    cur_epoch = models["active_tuple"]["epoch"]
    prom = client._http.post(
        f"/api/v1/models/{demo_ckpt['id']}/promote",
        json={
            "repository_id": repo_id, "namespace_key": "default", "expected_epoch": cur_epoch,
            "anchor_key": "cpu_fixture_c0_anchor_v1", "checksum_verified": True, "compatibility_match": True,
            "published_violations": 0, "parent_val_retention_r1": 0.5, "candidate_val_retention_r1": 0.6,
            "parent_val_acquisition_r1": 0.5, "candidate_val_acquisition_r1": 0.6,
            "val_retention_n": 5, "val_acquisition_n": 5,
            "router_policy_version": "router_policy_v1", "reason": "rc1a_promote_proof",
        },
        headers=headers,
    )
    assert prom.status_code == 200, prom.text
    epoch_after_promote = prom.json()["active_tuple"]["epoch"]
    assert epoch_after_promote == cur_epoch + 1

    rb = client._http.post(
        f"/api/v1/models/{anchor_ckpt['id']}/rollback",
        json={"repository_id": repo_id, "namespace_key": "default", "expected_epoch": epoch_after_promote, "reason": "rc1a_rollback_proof"},
        headers=headers,
    )
    assert rb.status_code == 200, rb.text
    epoch_after_rollback = rb.json()["active_tuple"]["epoch"]
    assert epoch_after_rollback == epoch_after_promote + 1
    print(f"RC1A_PROMOTE_ROLLBACK_OK epochs={cur_epoch}->{epoch_after_promote}->{epoch_after_rollback}")

    # 3. Benchmark Lab: enqueue fixture evaluation job, wait succeeded, verify persisted eval + CSV export
    enq = client._http.post(
        "/api/v1/evaluations",
        json={"repository_id": repo_id, "commit_sha": C0, "protocol_id": "fixture_smoke_v1", "mode": "bm25", "top_k": 5, "allow_degraded": False, "seed": 42},
        headers={**headers, "Idempotency-Key": f"rc1a-eval-{int(time.time())}"},
    )
    assert enq.status_code in (200, 201, 202), enq.text
    eval_job_id = enq.json()["job_id"]
    for _ in range(45):
        ej = client._http.get(f"/api/v1/jobs/{eval_job_id}").json()
        if ej["status"] in ("succeeded", "failed"):
            break
        time.sleep(1)
    assert ej["status"] == "succeeded", ej
    ev_list = client._http.get(f"/api/v1/evaluations?repository_id={repo_id}&limit=10").json()["items"]
    assert len(ev_list) >= 1, ev_list
    eval_id = ev_list[0]["id"]
    det = client._http.get(f"/api/v1/evaluations/{eval_id}").json()
    assert det["status"] == "succeeded", det
    csv_r = client._http.get(f"/api/v1/evaluations/{eval_id}/export?format=csv")
    assert csv_r.status_code == 200 and "text/csv" in csv_r.headers.get("content-type", ""), csv_r.headers
    first_line = csv_r.text.splitlines()[0]
    assert first_line and not first_line.startswith(("=", "+", "-", "@")), first_line
    print(f"RC1A_EVAL_AND_CSV_OK job_id={eval_job_id} eval_id={eval_id} rows={len(csv_r.text.splitlines())}")

    state = {"repo_id": repo_id, "eval_id": eval_id, "epoch": epoch_after_rollback}
    open(state_p, "w", encoding="utf-8").write(json.dumps(state))
    client.logout()
PY

# Restart api, worker, postgres and verify EXACT SAME IDs/epoch + fresh post-restart job
docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1a.override.yaml" restart api worker postgres
for i in $(seq 1 40); do
  curl -sf "http://127.0.0.1:${API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs' && break
  sleep 2
done
"$WHEEL_VENV/Scripts/python.exe" - "http://127.0.0.1:${API_PORT}" "$ADMIN_USER" "$ADMIN_PASS" "$STATE_FILE" <<'PY'
import json, sys, time
from stratum_sdk import StratumClient

base_url, user, pwd, state_p = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
before = json.loads(open(state_p, encoding="utf-8").read())

with StratumClient(base_url) as client:
    login_data = client.login(user, pwd)
    headers = {"X-STRATUM-CSRF": login_data["csrf_token"]}
    repo_ids = [r["id"] for r in client.list_repositories()["items"]]
    assert before["repo_id"] in repo_ids, (before, repo_ids)
    ev = client._http.get(f"/api/v1/evaluations/{before['eval_id']}").json()
    assert ev["id"] == before["eval_id"] and ev["status"] == "succeeded", ev
    models = client._http.get(f"/api/v1/models?repository_id={before['repo_id']}").json()
    assert models["active_tuple"]["epoch"] == before["epoch"], models["active_tuple"]

    # Fresh post-restart diagnostic job must succeed via recovered worker
    diag = client._http.post("/api/v1/jobs/diagnostics", json={"simulated_steps": 1, "note": "rc1a-post-restart"}, headers=headers)
    assert diag.status_code in (200, 201, 202), diag.text
    jid = diag.json()["id"]
    for _ in range(30):
        j = client._http.get(f"/api/v1/jobs/{jid}").json()
        if j["status"] in ("succeeded", "failed"):
            break
        time.sleep(1)
    assert j["status"] == "succeeded", j
    print(f"RC1A_EXACT_RESTART_AND_POST_JOB_OK repo_id={before['repo_id']} eval_id={before['eval_id']} epoch={before['epoch']} post_job_id={jid}")
    client.logout()
PY
rm -f "$STATE_FILE"

echo "[8/8] Bounded negative test: corrupted SHA256SUMS.txt MUST fail nonzero..."
rm -rf "$NEG_DIR"
cp -r "$DIST_DIR" "$NEG_DIR"
sed -i '1s/^[0-9a-f]/f/' "$NEG_DIR/SHA256SUMS.txt"
if (cd "$NEG_DIR" && sha256sum -c SHA256SUMS.txt >/dev/null 2>&1); then
  echo "ERROR: Corrupted SHA256SUMS.txt unexpectedly passed!" >&2
  exit 1
fi
echo "RC1A_NEGATIVE_CHECKSUM_TEST_FAIL_CLOSED=PASS"

echo "Completed UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "VERIFY_RELEASE_11A_STATUS=PASS"
