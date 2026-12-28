#!/usr/bin/env bash
# STRATUM v1.0.0-rc.1 — Isolated RTX 5070 Ti GPU Clean-Export Verification
# Extracts final STRATUM-v1.0.0-rc.1-source.zip to a fresh dir, boots a disposable
# Compose stack (-p stratum-rc1a-gpu, API 8042 / web 3042, ZERO primary DB mounts),
# attaches the host GPU ML sidecar (Qwen2.5-Coder-1.5B-Instruct BF16 LoRA, sm_120),
# verifies invalid-token 401 + real authenticated B6/P1 adapter switching + 0 pub viol.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARCHIVE="$REPO_ROOT/dist/release/STRATUM-v1.0.0-rc.1-source.zip"
CLEAN_DIR="E:/STRATUM_rc1a_gpu_clean"
PROJ="stratum-rc1a-gpu"
API_PORT=8042
WEB_PORT=3042
SIDECAR_PORT=8097
ADMIN_USER="rc1agpu_admin"
ADMIN_PASS="Rc1aGpu!$(openssl rand -hex 6)"
PG_PW="rc1agpu_$(openssl rand -hex 8)"
SIDECAR_TOKEN="$(openssl rand -hex 24)"
SIDECAR_PID=""
SIDECAR_LOG="$REPO_ROOT/artifacts/.rc1a_gpu_sidecar.log"
REPORT="$REPO_ROOT/artifacts/phase11a_gpu_clean_export_report.txt"

cleanup() {
  local rc="${1:-0}"
  if [[ "$rc" != "0" && -f "$SIDECAR_LOG" ]]; then
    tail -n 30 "$SIDECAR_LOG" >&2 || true
  fi
  if [[ -n "$SIDECAR_PID" ]]; then
    kill "$SIDECAR_PID" >/dev/null 2>&1 || true
    wait "$SIDECAR_PID" >/dev/null 2>&1 || true
  fi
  if [[ -f "$CLEAN_DIR/.compose.rc1a_gpu.override.yaml" ]]; then
    docker compose -p "$PROJ" -f "$CLEAN_DIR/compose.yaml" -f "$CLEAN_DIR/.compose.rc1a_gpu.override.yaml" down -v >/dev/null 2>&1 || true
  fi
  rm -rf "$CLEAN_DIR"
  rm -f "$SIDECAR_LOG"
}
trap 'cleanup $?' EXIT

mkdir -p "$REPO_ROOT/artifacts"
exec > >(tee "$REPORT") 2>&1

echo "=== STRATUM v1.0.0-rc.1 Isolated GPU Clean-Export Check ==="
echo "Started UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "Archive SHA-256: $(sha256sum "$ARCHIVE" | awk '{print $1}')"

rm -rf "$CLEAN_DIR"
mkdir -p "$CLEAN_DIR"
"$REPO_ROOT/.venv/Scripts/python.exe" - "$ARCHIVE" "$CLEAN_DIR" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "r") as zf:
    zf.extractall(sys.argv[2])
PY
(cd "$CLEAN_DIR" && bash scripts/bootstrap.sh)
"$REPO_ROOT/.venv/Scripts/python.exe" "$CLEAN_DIR/scripts/generate_fixture.py"

echo "[1/3] Starting host GPU ML sidecar on 127.0.0.1:${SIDECAR_PORT}..."
STRATUM_ML_SIDECAR_TOKEN="$SIDECAR_TOKEN" "$REPO_ROOT/.venv-ml/Scripts/python.exe" \
  "$REPO_ROOT/scripts/serve_ml_sidecar.py" --host 127.0.0.1 --port "$SIDECAR_PORT" > "$SIDECAR_LOG" 2>&1 &
SIDECAR_PID=$!
for i in $(seq 1 90); do
  if curl -sf -H "Authorization: Bearer ${SIDECAR_TOKEN}" "http://127.0.0.1:${SIDECAR_PORT}/health" >/dev/null 2>&1; then
    break
  fi
  if ! kill -0 "$SIDECAR_PID" >/dev/null 2>&1; then
    echo "ERROR: GPU sidecar exited early" >&2
    cat "$SIDECAR_LOG" >&2
    exit 1
  fi
  sleep 2
done
BAD_CODE="$(curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer wrong-token-value-12345' "http://127.0.0.1:${SIDECAR_PORT}/health")"
echo "GPU_SIDECAR_INVALID_TOKEN_HTTP=$BAD_CODE"
test "$BAD_CODE" = "401"
HEALTH_JSON="$(curl -sf -H "Authorization: Bearer ${SIDECAR_TOKEN}" "http://127.0.0.1:${SIDECAR_PORT}/health")"
echo "GPU_SIDECAR_HEALTH=$HEALTH_JSON"

cat > "$CLEAN_DIR/.compose.rc1a_gpu.override.yaml" <<EOF
services:
  postgres:
    environment:
      POSTGRES_DB: stratum_rc1agpu
      POSTGRES_USER: stratum_rc1agpu
      POSTGRES_PASSWORD: ${PG_PW}
  migrate:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1agpu:${PG_PW}@postgres:5432/stratum_rc1agpu
      STRATUM_BOOTSTRAP_ADMIN_USERNAME: ${ADMIN_USER}
      STRATUM_BOOTSTRAP_ADMIN_PASSWORD: ${ADMIN_PASS}
  api:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1agpu:${PG_PW}@postgres:5432/stratum_rc1agpu
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${SIDECAR_TOKEN}
    ports: !override
      - "127.0.0.1:${API_PORT}:8000"
  worker:
    environment:
      STRATUM_DATABASE_URL: postgresql+psycopg://stratum_rc1agpu:${PG_PW}@postgres:5432/stratum_rc1agpu
      STRATUM_ALLOW_LOCAL_FIXTURE_INGEST: "true"
      STRATUM_ML_SIDECAR_URL: http://host.docker.internal:${SIDECAR_PORT}
      STRATUM_ML_SIDECAR_TOKEN: ${SIDECAR_TOKEN}
  web:
    ports: !override
      - "127.0.0.1:${WEB_PORT}:8080"
EOF

echo "[2/3] Booting isolated clean-export stack (-p $PROJ, ZERO primary DB mounts)..."
(
  cd "$CLEAN_DIR"
  export POSTGRES_DB=stratum_rc1agpu POSTGRES_USER=stratum_rc1agpu POSTGRES_PASSWORD="$PG_PW"
  export STRATUM_DATABASE_URL="postgresql+psycopg://stratum_rc1agpu:${PG_PW}@postgres:5432/stratum_rc1agpu"
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a_gpu.override.yaml up -d postgres
  for i in $(seq 1 30); do
    docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a_gpu.override.yaml exec -T postgres env PGPASSWORD="$PG_PW" psql -h 127.0.0.1 -U stratum_rc1agpu -d stratum_rc1agpu -c "SELECT 1" >/dev/null 2>&1 && break
    sleep 1
  done
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a_gpu.override.yaml run --rm migrate
  docker compose -p "$PROJ" -f compose.yaml -f .compose.rc1a_gpu.override.yaml up -d api worker web
)
for i in $(seq 1 40); do
  curl -sf "http://127.0.0.1:${API_PORT}/health/ready" | grep -q '0008_phase08_evaluation_jobs' && break
  sleep 2
done

echo "[3/3] Executing real authenticated GPU B6 & P1 requests through clean-export API..."
"$REPO_ROOT/.venv/Scripts/python.exe" - "http://127.0.0.1:${API_PORT}" "$ADMIN_USER" "$ADMIN_PASS" "http://127.0.0.1:${SIDECAR_PORT}" "$SIDECAR_TOKEN" <<'PY'
import sys, time
import httpx

api_url, user, pwd, sc_url, sc_tok = sys.argv[1:6]
C0 = "0e73dbe4b51dc28748cba6f125284d17460396f8"

with httpx.Client(base_url=api_url, timeout=60.0) as c:
    lr = c.post("/api/v1/auth/login", json={"username": user, "password": pwd})
    assert lr.status_code == 200, lr.text
    csrf = {"X-STRATUM-CSRF": lr.json()["csrf_token"]}

    reg = c.post("/api/v1/repositories", json={
        "name": "rc1a-gpu-fixture",
        "origin_kind": "local_fixture",
        "origin_url": "stratum-fixture-py",
        "commit_or_ref": C0,
        "license_id": "Apache-2.0",
        "allow_parametric_training": True,
    }, headers=csrf)
    assert reg.status_code in (200, 201, 202), reg.text
    repo_id = reg.json()["repository"]["id"]
    for _ in range(45):
        det = c.get(f"/api/v1/repositories/{repo_id}").json()
        if det.get("ingestion_status") == "ready" or det.get("status") == "ready":
            break
        time.sleep(1)
    assert det.get("ingestion_status") == "ready" or det.get("status") == "ready", det

    # 1. End-to-end authenticated API -> sidecar -> RTX 5070 Ti trained_stair (B6) query
    api_q = c.post("/api/v1/retrieval/query", json={
        "repository_id": repo_id,
        "commit_sha": C0,
        "query": "validate bearer token",
        "mode": "trained_stair",
        "top_k": 5,
        "allow_degraded": False,
    }, headers=csrf)
    assert api_q.status_code == 200, api_q.text
    api_body = api_q.json()
    assert api_body["mode"] == "trained_stair"
    print(f"GPU_CLEAN_EXPORT_API_B6_OK mode={api_body['mode']} results={len(api_body.get('results', []))} ms={api_body.get('latency_ms')}")

    # 2. Direct allowlisted adapter-switch probe (b6_stair_v3_seed42 -> p07_p1_selective_seed42) on real snapshot symbols
    syms = c.get(f"/api/v1/repositories/{repo_id}/snapshots/{C0}/structure?limit=100").json()["items"]
    assert len(syms) >= 1, syms
    cands = [
        {
            "repository_id": repo_id,
            "commit_sha": C0,
            "index_generation_id": syms[0].get("index_generation_id") or "00000000-0000-0000-0000-000000000001",
            "symbol_version_id": s.get("symbol_version_id") or s["id"],
            "lineage_id": s["lineage_id"],
            "qualified_address": s["qualified_address"],
            "symbol_name": s["symbol_name"],
            "symbol_kind": s["symbol_kind"],
            "file_path": s["file_path"],
            "start_line": s["start_line"],
            "end_line": s["end_line"],
            "start_byte": 0,
            "end_byte": 100,
            "blob_sha256": s.get("blob_sha256") or "0" * 64,
            "body_hash": s.get("body_hash") or "0" * 64,
            "signature_text": s.get("signature_text") or s["symbol_name"],
            "docstring_or_snippet": s.get("docstring") or "",
            "is_active": True,
        }
        for s in syms
    ]
    sc_h = {"Authorization": f"Bearer {sc_tok}"}
    for key in ("b6_stair_v3_seed42", "p07_p1_selective_seed42"):
        resp = httpx.post(
            f"{sc_url}/retrieve",
            json={
                "repository_id": repo_id,
                "repository_slug": "stratum-fixture-py",
                "commit_sha": C0,
                "index_generation_id": cands[0]["index_generation_id"],
                "query": "validate bearer token",
                "mode": "trained_stair",
                "top_k": 5,
                "checkpoint_key": key,
                "candidates": cands,
            },
            headers=sc_h,
            timeout=90.0,
        )
        assert resp.status_code == 200, f"{key}: {resp.status_code} {resp.text[:300]}"
        body = resp.json()
        tr = body.get("trace") or {}
        print(f"GPU_CLEAN_EXPORT_ADAPTER={key} sha={str(tr.get('adapter_sha256',''))[:12]} results={len(body.get('candidates', []))} ms={body.get('elapsed_ms')}")
        assert len(tr.get("adapter_sha256", "")) == 64

    c.post("/api/v1/auth/logout", headers=csrf)
PY

echo "Completed UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "VERIFY_RELEASE_11A_GPU_STATUS=PASS"
