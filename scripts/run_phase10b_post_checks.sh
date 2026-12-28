#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "$REPO_ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.env"
  set +a
fi

REPORT="artifacts/phase10b_post_checks_report.txt"
exec > >(tee "$REPORT") 2>&1
export STRATUM_API_PORT=8001

GPU_OV=".compose.p10b_gpu.override.yaml"
GPU_LOG="artifacts/.p10b_gpu.log"
GPU_PID=""

cleanup() {
  local rc=$?
  local had_gpu=0
  [[ -f "$GPU_OV" ]] && had_gpu=1
  if [[ -n "$GPU_PID" ]]; then kill "$GPU_PID" >/dev/null 2>&1 || true; wait "$GPU_PID" >/dev/null 2>&1 || true; fi
  docker rm -f stratum-p10b-pg >/dev/null 2>&1 || true
  rm -f "$GPU_OV" "$GPU_LOG" "artifacts/phase10b_scans/tmp_tars/web_final.tar"
  if [[ "$had_gpu" -eq 1 ]]; then docker compose up -d --no-deps api >/dev/null 2>&1 || true; fi
  exit "$rc"
}
trap cleanup EXIT

echo "=== 1. Isolated PG GPU lease/CAS/rollback test on stratum-postgres:16-hardened ==="
PG_LPW="p10bl_$(openssl rand -hex 8)"
docker run -d --name stratum-p10b-pg -e POSTGRES_DB=stratum_test -e POSTGRES_USER=stratum_test -e POSTGRES_PASSWORD="$PG_LPW" \
  -p 127.0.0.1:5439:5432 stratum-postgres:16-hardened >/dev/null
for i in $(seq 1 30); do
  docker exec stratum-p10b-pg sh -c 'pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1 && break
  sleep 1
done
sleep 1
STRATUM_TEST_DATABASE_URL="postgresql+psycopg://stratum_test:${PG_LPW}@127.0.0.1:5439/stratum_test" \
  .venv/Scripts/python.exe -m pytest -v tests/integration/test_phase07_lifecycle_pg.py
docker rm -f stratum-p10b-pg >/dev/null 2>&1 || true

echo "=== 2. Post-patch RTX 5070 Ti GPU Regression (after setuptools 84.2.1!) ==="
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

echo "=== 3. Trivy rescan of final stratum-web:latest image ID ==="
mkdir -p artifacts/phase10b_scans/tmp_tars
docker save -o artifacts/phase10b_scans/tmp_tars/web_final.tar stratum-web:latest
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "$(cygpath -w "$REPO_ROOT/artifacts/trivy_cache"):/root/.cache/trivy" \
  -v "$(cygpath -w "$REPO_ROOT/artifacts/phase10b_scans/tmp_tars"):/tars:ro" \
  -v "$(cygpath -w "$REPO_ROOT/artifacts/phase10b_scans"):/out" \
  aquasec/trivy:latest image --input /tars/web_final.tar --scanners vuln,secret --skip-db-update \
  --format json --output /out/trivy_image_web_final.json
rm -f artifacts/phase10b_scans/tmp_tars/web_final.tar
.venv/Scripts/python.exe - <<'PY'
import collections, json, pathlib
d = json.loads(pathlib.Path("artifacts/phase10b_scans/trivy_image_web_final.json").read_text("utf-8"))
print("WEB_FINAL_VULNS:", dict(collections.Counter(v["Severity"] for r in d.get("Results", []) for v in (r.get("Vulnerabilities") or []))))
print("WEB_FINAL_SECRETS:", sum(len(r.get("Secrets") or []) for r in d.get("Results", [])))
PY

echo "=== 4. Primary final smoke & logical MD5 check ==="
env -u MSYS_NO_PATHCONV bash scripts/smoke_test.sh
docker exec stratum-postgres-1 sh -c 'psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A -c "$1"' -- \
  "SELECT 'evaluation_runs_total=' || count(*) FROM evaluation_runs UNION ALL SELECT 'evaluation_ids_md5=' || md5(string_agg(id::text, ',' ORDER BY id)) FROM evaluation_runs UNION ALL SELECT 'model_checkpoints=' || count(*) FROM model_checkpoints UNION ALL SELECT 'checkpoint_keys_md5=' || md5(string_agg(checkpoint_key || ':' || adapter_or_weights_sha256, ',' ORDER BY checkpoint_key)) FROM model_checkpoints;"
echo "=== DONE Phase 10B Post-Checks ==="
