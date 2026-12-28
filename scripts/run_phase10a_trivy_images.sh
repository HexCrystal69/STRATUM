#!/usr/bin/env bash
# STRATUM Phase 10A — Trivy 0.77.0 Python (.venv/.venv-ml) & Exported Docker Image Scans
# ZERO Docker socket mounted inside Trivy! Uses read-only tar archives deleted right after scan.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

SCAN_DIR="$REPO_ROOT/artifacts/phase10a_scans"
CACHE_DIR="$REPO_ROOT/artifacts/trivy_cache"
TAR_DIR="$SCAN_DIR/tmp_tars"
REQ_DIR="$SCAN_DIR/req_dir"
rm -rf "$TAR_DIR" "$REQ_DIR"
mkdir -p "$TAR_DIR" "$REQ_DIR/venv" "$REQ_DIR/venv_ml"

cleanup() {
  rm -rf "$TAR_DIR" "$REQ_DIR"
}
trap cleanup EXIT

W_CACHE="$(cygpath -w "$CACHE_DIR")"
W_SCAN="$(cygpath -w "$SCAN_DIR")"
W_TAR="$(cygpath -w "$TAR_DIR")"
W_REQ="$(cygpath -w "$REQ_DIR")"

echo "=== 1. Scanning exported .venv & .venv-ml (requirements.txt) + dev-deps uv.lock/npm ==="
cp "$SCAN_DIR/requirements_venv.txt" "$REQ_DIR/venv/requirements.txt"
cp "$SCAN_DIR/requirements_venv_ml.txt" "$REQ_DIR/venv_ml/requirements.txt"
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "${W_CACHE}:/root/.cache/trivy" \
  -v "${W_REQ}:/req:ro" \
  -v "${W_SCAN}:/out" \
  aquasec/trivy:latest fs \
  --scanners vuln --skip-db-update --include-dev-deps \
  --format json --output /out/trivy_python_envs.json /req

echo "=== 2. Scanning owned Docker images via read-only tar archives (NO docker.sock) ==="
for pair in "stratum-api:latest api" "stratum-worker:latest worker" "stratum-web:latest web" "postgres:16-alpine postgres"; do
  set -- $pair
  IMG="$1"
  NAME="$2"
  echo "--- Exporting & scanning ${IMG} ---"
  docker save -o "artifacts/phase10a_scans/tmp_tars/${NAME}.tar" "$IMG"
  MSYS_NO_PATHCONV=1 docker run --rm \
    -v "${W_CACHE}:/root/.cache/trivy" \
    -v "${W_TAR}:/tars:ro" \
    -v "${W_SCAN}:/out" \
    aquasec/trivy:latest image \
    --input "/tars/${NAME}.tar" \
    --scanners vuln,secret --skip-db-update \
    --format json --output "/out/trivy_image_${NAME}.json"
  rm -f "artifacts/phase10a_scans/tmp_tars/${NAME}.tar"
done

echo "=== 3. Recording Trivy version & DB freshness ==="
MSYS_NO_PATHCONV=1 docker run --rm -v "${W_CACHE}:/root/.cache/trivy" \
  aquasec/trivy:latest --version --format json > "$SCAN_DIR/trivy_version.json"
cat "$SCAN_DIR/trivy_version.json"
echo "=== DONE ==="
