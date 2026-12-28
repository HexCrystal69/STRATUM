#!/usr/bin/env bash
# STRATUM v1.0.0-rc.1 — Clean Source-Export Independent Release Verification
# Authorized substitute for a literal git clone (leaves all Git history untouched).
# Uses an isolated Compose project (-p stratum-rc1), fresh DB/artifact volumes,
# and free loopback ports (API 8041, Web 3041, CPU sidecar 8096).
# Does NOT touch primary stack (8001/3000), primary volume, or host port 8000.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="$REPO_ROOT/dist/release"
ARCHIVE="$DIST_DIR/STRATUM-v1.0.0-rc.1-source.zip"
CLEAN_DIR="${STRATUM_RC_CLEAN_DIR:-E:/STRATUM_rc1_clean}"
PROJ="stratum-rc1"
API_PORT=8041
WEB_PORT=3041
SIDECAR_PORT=8096
ADMIN_USER="rc1_admin"
ADMIN_PASS="Rc1Clean!$(openssl rand -hex 6)"
PG_PW="rc1pg_$(openssl rand -hex 8)"
SIDECAR_TOKEN="$(openssl rand -hex 24)"
SIDECAR_PID=""
SIDECAR_LOG="$REPO_ROOT/artifacts/.rc1_cpu_sidecar.log"
REPORT="$REPO_ROOT/artifacts/phase11_clean_export_report.txt"
WHEEL_VENV="$REPO_ROOT/artifacts/.rc1_wheel_venv"
KEEP_CLEAN_DIR="${STRATUM_KEEP_CLEAN_DIR:-0}"

cleanup() {
  local rc="${1:-0}"
  if [[ "$rc" != "0" && -d "$CLEAN_DIR" ]]; then
    echo "[verify_release] --- Failure logs (api/worker) ---" >&2
    docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1.override.yaml" logs --tail=40 api worker 2>&1 || true
  fi
  if [[ -n "$SIDECAR_PID" ]]; then
    kill "$SIDECAR_PID" >/dev/null 2>&1 || true
    wait "$SIDECAR_PID" >/dev/null 2>&1 || true
  fi
  if [[ -f "$CLEAN_DIR/.compose.rc1.override.yaml" ]]; then
    docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1.override.yaml" down -v >/dev/null 2>&1 || true
  fi
  rm -f "$SIDECAR_LOG"
  rm -rf "$WHEEL_VENV"
  if [[ "$KEEP_CLEAN_DIR" != "1" ]]; then
    rm -rf "$CLEAN_DIR"
  fi
}
trap 'cleanup $?' EXIT

mkdir -p "$REPO_ROOT/artifacts"
exec > >(tee "$REPORT") 2>&1

echo "=== STRATUM v1.0.0-rc.1 Clean Source-Export Verification ==="
echo "Started UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "Mode: checksum-verified clean source export (Git history untouched)"

# 1. Verify release checksums
echo "[1/8] Verifying dist/release/SHA256SUMS.txt..."
(cd "$DIST_DIR" && sha256sum -c SHA256SUMS.txt)

# 2. Extract into fresh isolated directory & verify EVERY file against source_manifest.json
echo "[2/8] Extracting archive to fresh directory: $CLEAN_DIR"
rm -rf "$CLEAN_DIR"
mkdir -p "$CLEAN_DIR"
"$REPO_ROOT/.venv/Scripts/python.exe" - "$ARCHIVE" "$DIST_DIR/source_manifest.json" "$CLEAN_DIR" <<'PY'
import hashlib, json, sys, zipfile
from pathlib import Path

archive = Path(sys.argv[1])
manifest = json.loads(Path(sys.argv[2]).read_text("utf-8"))
dest = Path(sys.argv[3])

with zipfile.ZipFile(archive, "r") as zf:
    zf.extractall(dest)

checked = 0
for entry in manifest["files"]:
    p = dest / entry["path"]
    assert p.is_file(), f"Missing extracted file: {p}"
    got = hashlib.sha256(p.read_bytes()).hexdigest()
    assert got == entry["sha256"], f"SHA mismatch on {entry['path']}: {got} != {entry['sha256']}"
    checked += 1

assert not (dest / ".git").exists(), ".git must not exist in clean source export!"
assert not (dest / ".env").exists(), ".env must not exist in clean source export!"
assert not (dest / "artifacts" / "protected_primary_backup_10b").exists(), "backup must not exist!"
print(f"CLEAN_EXPORT_VERIFIED_FILES={checked}")
PY

# 3. Bootstrap fresh .env (no copied secrets) & regenerate deterministic local fixture Git repo
echo "[3/8] Bootstrapping fresh .env & regenerating deterministic fixture repo (stratum-fixture-py)..."
(cd "$CLEAN_DIR" && bash scripts/bootstrap.sh)
test -f "$CLEAN_DIR/.env"
"$REPO_ROOT/.venv/Scripts/python.exe" "$CLEAN_DIR/scripts/generate_fixture.py"
git -C "$CLEAN_DIR/data/fixtures/stratum-fixture-py" cat-file -e 0e73dbe4b51dc28748cba6f125284d17460396f8
git -C "$CLEAN_DIR/data/fixtures/stratum-fixture-py" cat-file -e cd0fdcfd1433a5d761525e0913124cbca37c4306
echo "RC1_FIXTURE_REGENERATED_EXACT_SHAS=PASS"

# 4. Build & boot fresh Docker stack (-p stratum-rc1) with optional offline CPU fixture sidecar
# (Host sidecar loads existing local CPU fixture checkpoint; external model weights are intentionally excluded from the source zip.)
echo "[4/8] Starting offline CPU fixture sidecar on 127.0.0.1:${SIDECAR_PORT}..."
STRATUM_ML_SIDECAR_TOKEN="$SIDECAR_TOKEN" "$REPO_ROOT/.venv-ml/Scripts/python.exe" \
  "$REPO_ROOT/scripts/serve_ml_sidecar.py" --cpu-fixture-only --host 127.0.0.1 --port "$SIDECAR_PORT" > "$SIDECAR_LOG" 2>&1 &
SIDECAR_PID=$!
for i in $(seq 1 30); do
  if curl -sf -H "Authorization: Bearer ${SIDECAR_TOKEN}" "http://127.0.0.1:${SIDECAR_PORT}/health" | grep -q '"cpu_fixture_only": true'; then
    break
  fi
  sleep 1
done
curl -sf -H "Authorization: Bearer ${SIDECAR_TOKEN}" "http://127.0.0.1:${SIDECAR_PORT}/health" | grep -q '"cpu_fixture_only": true'

cat > "$CLEAN_DIR/.compose.rc1.override.yaml" <<EOF
services:
  postgres:
    environment:
      POSTGRES_DB: stratum_rc1
      POSTGRES_USER: stratum_rc1
      POSTGRES_PASSWORD: ${PG_PW}
  migrate:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1:${PG_PW}@postgres:5432/stratum_rc1
      STRATUM_BOOTSTRAP_ADMIN_USERNAME: ${ADMIN_USER}
      STRATUM_BOOTSTRAP_ADMIN_PASSWORD: ${ADMIN_PASS}
  api:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1:${PG_PW}@postgres:5432/stratum_rc1
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${SIDECAR_TOKEN}
    ports: !override
      - "127.0.0.1:${API_PORT}:8000"
  worker:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1:${PG_PW}@postgres:5432/stratum_rc1
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${SIDECAR_TOKEN}
  web:
    ports: !override
      - "127.0.0.1:${WEB_PORT}:8080"
EOF

echo "[5/8] Building & starting fresh isolated Compose stack (-p $PROJ, empty DB)..."
(
  cd "$CLEAN_DIR"
  export POSTGRES_DB=stratum_rc1
  export POSTGRES_USER=stratum_rc1
  export POSTGRES_PASSWORD="$PG_PW"
  export STRATUM_DATABASE_URL="postgresql+psycopg://stratum_rc1:${PG_PW}@postgres:5432/stratum_rc1"
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1.override.yaml build
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1.override.yaml up -d postgres
  for i in $(seq 1 30); do
    docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1.override.yaml exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_rc1 -d stratum_rc1 -c "SELECT 1" >/dev/null 2>&1 && break
    sleep 1
  done
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1.override.yaml exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_rc1 -d stratum_rc1 -c "SELECT version();"
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1.override.yaml run --rm migrate
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1.override.yaml up -d api worker web
)

for i in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:${API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs'; then
    break
  fi
  sleep 2
done

# Verify PostgreSQL UID 70 (non-root) via /proc/*/status
PG_UID_CHECK="$(docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1.override.yaml" exec -T postgres sh -c 'for f in /proc/[0-9]*/comm; do if [ "$(cat "$f" 2>/dev/null)" = "postgres" ]; then awk "/^Uid:/{print \$2}" "$(dirname "$f")/status"; break; fi; done')"
echo "RC1_POSTGRES_UID=$PG_UID_CHECK"
test "$PG_UID_CHECK" = "70"

STRATUM_SMOKE_API_URL="http://127.0.0.1:${API_PORT}" \
STRATUM_SMOKE_WEB_URL="http://127.0.0.1:${WEB_PORT}" \
  bash "$CLEAN_DIR/scripts/smoke_test.sh"

# Register CPU fixture anchor checkpoint (mirrors Phase 09 live E2E)
docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1.override.yaml" exec -T api python - <<'PY'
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
print("REGISTERED_RC1_ANCHOR=true")
PY

# 6. Install built SDK + CLI wheels in a fresh isolated venv and smoke-test live API
echo "[6/8] Installing release wheels into fresh venv and running live CLI/SDK smoke..."
rm -rf "$WHEEL_VENV"
"$REPO_ROOT/.tools/uv/uv.exe" venv --python 3.11 "$WHEEL_VENV"
UV_CACHE_DIR="$REPO_ROOT/.tools/uv-cache" "$REPO_ROOT/.tools/uv/uv.exe" pip install --python "$WHEEL_VENV/Scripts/python.exe" --offline \
  "$DIST_DIR/wheels/"stratum_sdk-*.whl "$DIST_DIR/wheels/"stratum_cli-*.whl
"$WHEEL_VENV/Scripts/python.exe" - "http://127.0.0.1:${API_PORT}" "$ADMIN_USER" "$ADMIN_PASS" <<'PY'
import sys
from stratum_sdk import StratumClient

base_url, user, pwd = sys.argv[1], sys.argv[2], sys.argv[3]
with StratumClient(base_url) as client:
    r = client.health_ready()
    assert r["status"] == "ready", r
    me = client.login(user, pwd)
    assert me.get("user", {}).get("username") == user, me
    repos = client.list_repositories()
    assert isinstance(repos.get("items"), list) and "total" in repos, repos
    client.logout()
print("RC1_WHEEL_SDK_SMOKE=PASS")
PY
"$WHEEL_VENV/Scripts/stratum.exe" --help >/dev/null
echo "RC1_WHEEL_CLI_HELP=PASS"

# 7. Run live browser E2E (P1 C0->C3 + mobile + axe-core WCAG incl. /benchmarks) against the clean-export stack
echo "[7/8] Running live Playwright E2E + axe-core WCAG 2 AA (incl. /benchmarks)..."
(
  cd "$REPO_ROOT/apps/web"
  export STRATUM_E2E_BASE_URL="http://localhost:${WEB_PORT}"
  export STRATUM_E2E_USERNAME="$ADMIN_USER"
  export STRATUM_E2E_PASSWORD="$ADMIN_PASS"
  NODE_PATH="$REPO_ROOT/apps/web/node_modules" npx playwright test \
    phase09_p1_and_mobile.spec.ts phase10b_a11y.spec.ts \
    --project=desktop-chrome --workers=1 --reporter=list
)

# 8. Restart persistence verification on the exact same clean-export DB
echo "[8/8] Verifying restart persistence on clean export stack..."
REPO_COUNT_BEFORE="$(docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1.override.yaml" exec -T postgres env PGPASSWORD="$PG_PW" psql -tA -h 127.0.0.1 -U stratum_rc1 -d stratum_rc1 -c "SELECT count(*) FROM repositories;")"
docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1.override.yaml" restart api worker postgres
for i in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:${API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs'; then
    break
  fi
  sleep 2
done
REPO_COUNT_AFTER="$(docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1.override.yaml" exec -T postgres env PGPASSWORD="$PG_PW" psql -tA -h 127.0.0.1 -U stratum_rc1 -d stratum_rc1 -c "SELECT count(*) FROM repositories;")"
echo "RC1_RESTART_REPO_COUNT_BEFORE=$REPO_COUNT_BEFORE AFTER=$REPO_COUNT_AFTER"
test "$REPO_COUNT_BEFORE" -ge 1
test "$REPO_COUNT_BEFORE" = "$REPO_COUNT_AFTER"

echo "Completed UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "VERIFY_RELEASE_STATUS=PASS"
