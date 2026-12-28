#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${REPO_ROOT}/.venv/bin/python"
if [[ ! -x "${PY}" ]]; then
  PY="python3"
fi

"${PY}" "${REPO_ROOT}/scripts/export_openapi.py" "${REPO_ROOT}/apps/web/openapi.json"
(cd "${REPO_ROOT}/apps/web" && npm run gen:api)
