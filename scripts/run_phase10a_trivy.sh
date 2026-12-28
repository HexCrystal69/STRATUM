#!/usr/bin/env bash
# STRATUM Phase 10A — Real Trivy 0.77.0 Supply-Chain, Secret, Misconfig & Image Scans
# ZERO Docker socket mounted inside scanner! Images exported read-only to temp tars & deleted after scan.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

SCAN_DIR="$REPO_ROOT/artifacts/phase10a_scans"
CACHE_DIR="$REPO_ROOT/artifacts/trivy_cache"
TAR_DIR="$SCAN_DIR/tmp_tars"
mkdir -p "$SCAN_DIR" "$CACHE_DIR" "$TAR_DIR"

cleanup() {
  rm -rf "$TAR_DIR"
}
trap cleanup EXIT

export MSYS_NO_PATHCONV=1

echo "=== Step 1: Export exact Python .venv and .venv-ml installed packages ==="
.venv/Scripts/python.exe scripts/export_python_reqs.py \
  artifacts/phase10a_scans/requirements_venv.txt \
  artifacts/phase10a_scans/licenses_venv.json
.venv-ml/Scripts/python.exe scripts/export_python_reqs.py \
  artifacts/phase10a_scans/requirements_venv_ml.txt \
  artifacts/phase10a_scans/licenses_venv_ml.json

echo "=== Step 2: Record exact owned Docker image IDs & digests ==="
docker inspect stratum-api:latest stratum-migrate:latest stratum-worker:latest stratum-web:latest postgres:16.6-alpine \
  --format '{{index .RepoTags 0}} id={{.Id}} created={{.Created}} os={{.Os}}/{{.Architecture}}' \
  > "$SCAN_DIR/scanned_image_ids.txt"
cat "$SCAN_DIR/scanned_image_ids.txt"

SKIP_DIRS=".git,.venv,.venv-ml,.python-install,.mypy_cache,.ruff_cache,.pytest_cache,.cache,apps/web/node_modules,apps/web/dist,artifacts,data/generated,data/fixtures,experiments/results,models/adapters,__pycache__,test-results,playwright-report"

echo "=== Step 3: Trivy 0.77.0 version & FS scan (vuln, secret, misconfig) ==="
docker run --rm -v "${CACHE_DIR}:/root/.cache/trivy" -v "${REPO_ROOT}:/src:ro" -v "${SCAN_DIR}:/out" \
  aquasec/trivy:latest fs \
  --scanners vuln,secret,misconfig \
  --skip-db-update \
  --skip-files ".env" \
  --skip-dirs "$SKIP_DIRS" \
  --format json --output /out/trivy_fs_report.json \
  /src

echo "=== Step 4: Trivy FS scan on exported .venv & .venv-ml requirements ==="
REQ_TMP="$SCAN_DIR/req_dir"
rm -rf "$REQ_TMP" && mkdir -p "$REQ_TMP"
cp "$SCAN_DIR/requirements_venv.txt" "$SCAN_DIR/requirements_venv_ml.txt" "$REQ_TMP/"
docker run --rm -v "${CACHE_DIR}:/root/.cache/trivy" -v "${REQ_TMP}:/req:ro" -v "${SCAN_DIR}:/out" \
  aquasec/trivy:latest fs \
  --scanners vuln \
  --skip-db-update \
  --format json --output /out/trivy_python_envs.json \
  /req
rm -rf "$REQ_TMP"

echo "=== Step 5: Trivy CycloneDX SBOM cross-check of repo ==="
docker run --rm -v "${CACHE_DIR}:/root/.cache/trivy" -v "${REPO_ROOT}:/src:ro" -v "${SCAN_DIR}:/out" \
  aquasec/trivy:latest fs \
  --skip-dirs "$SKIP_DIRS" \
  --skip-db-update \
  --format cyclonedx --output /out/trivy_sbom_cyclonedx.json \
  /src

echo "=== Step 6: Export owned images read-only & scan with Trivy (NO docker.sock mount!) ==="
for pair in "stratum-api:latest api" "stratum-worker:latest worker" "stratum-web:latest web" "postgres:16.6-alpine postgres"; do
  set -- $pair
  IMG="$1"
  NAME="$2"
  echo "--- Exporting & scanning ${IMG} ---"
  docker save -o "${TAR_DIR}/${NAME}.tar" "$IMG"
  docker run --rm -v "${CACHE_DIR}:/root/.cache/trivy" -v "${TAR_DIR}:/tars:ro" -v "${SCAN_DIR}:/out" \
    aquasec/trivy:latest image \
    --input "/tars/${NAME}.tar" \
    --scanners vuln,secret \
    --skip-db-update \
    --format json --output "/out/trivy_image_${NAME}.json"
  rm -f "${TAR_DIR}/${NAME}.tar"
done

echo "=== Step 7: DB metadata snapshot ==="
docker run --rm -v "${CACHE_DIR}:/root/.cache/trivy" aquasec/trivy:latest --version --format json \
  > "$SCAN_DIR/trivy_version.json"
cat "$SCAN_DIR/trivy_version.json"
echo "=== DONE: Trivy 0.77.0 scans complete ==="
