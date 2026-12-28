#!/usr/bin/env bash
# STRATUM Phase 01 local .env bootstrap (Bash)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${REPO_ROOT}/.env"
FORCE="${1:-}"

if [[ -f "${ENV_FILE}" && "${FORCE}" != "--force" ]]; then
  echo ".env already exists. Re-run with --force to regenerate."
  exit 0
fi

PG_PASS=""
ADMIN_PASS=""
resolve_python() {
  if command -v python3 >/dev/null 2>&1 && python3 -c "import sys" >/dev/null 2>&1; then
    echo "python3"
  elif [[ -x "${REPO_ROOT}/.venv/Scripts/python.exe" ]]; then
    echo "${REPO_ROOT}/.venv/Scripts/python.exe"
  elif command -v python >/dev/null 2>&1 && python -c "import sys" >/dev/null 2>&1; then
    echo "python"
  else
    echo "ERROR: Python 3 interpreter not found." >&2
    exit 1
  fi
}
PY_BIN="$(resolve_python)"

PG_PASS="$("${PY_BIN}" -c 'import secrets; print(secrets.token_hex(24))')"
ADMIN_PASS="$("${PY_BIN}" -c 'import secrets; print(secrets.token_hex(16))')"

umask 077
cat > "${ENV_FILE}" <<EOF
# Generated locally by scripts/bootstrap.sh. NEVER commit this file.
STRATUM_ENV=local
STRATUM_LOG_LEVEL=INFO
STRATUM_LOG_FORMAT=json

POSTGRES_DB=stratum
POSTGRES_USER=stratum_app
POSTGRES_PASSWORD=${PG_PASS}
STRATUM_DATABASE_URL=postgresql+psycopg://stratum_app:${PG_PASS}@postgres:5432/stratum

STRATUM_SESSION_TTL_SECONDS=43200
STRATUM_COOKIE_SECURE=false
STRATUM_COOKIE_NAME=stratum_session
STRATUM_CSRF_HEADER=X-STRATUM-CSRF
STRATUM_LOGIN_MAX_ATTEMPTS=5
STRATUM_LOGIN_WINDOW_SECONDS=300

STRATUM_BOOTSTRAP_ADMIN_USERNAME=admin
STRATUM_BOOTSTRAP_ADMIN_PASSWORD=${ADMIN_PASS}

STRATUM_WORKER_POLL_INTERVAL_SECONDS=1.0
STRATUM_WORKER_HEARTBEAT_INTERVAL_SECONDS=10.0
STRATUM_WORKER_LEASE_SECONDS=60
STRATUM_WORKER_READY_MAX_AGE_SECONDS=35
STRATUM_JOB_MAX_ATTEMPTS=3

STRATUM_API_HOST=0.0.0.0
STRATUM_API_PORT=8000
STRATUM_WEB_PORT=3000
STRATUM_CORS_ALLOWED_ORIGINS=http://localhost:5173
STRATUM_MODEL_MODE_ENABLED=false
EOF

echo "Created ${ENV_FILE} with generated local secrets (values not printed)."
