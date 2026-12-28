# STRATUM Phase 01 local .env bootstrap (PowerShell)
# Generates cryptographically random local secrets into .env without printing them.
param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$EnvPath = Join-Path $RepoRoot ".env"

if ((Test-Path $EnvPath) -and -not $Force) {
    Write-Output ".env already exists. Re-run with -Force to regenerate (overwrites local secrets)."
    exit 0
}

function New-RandomHex([int]$NumBytes = 24) {
    $bytes = New-Object byte[] $NumBytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ([System.BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant()
}

$pgPass = New-RandomHex 24
$adminUser = "admin"
$adminPass = New-RandomHex 16

$content = @"
# Generated locally by scripts/bootstrap.ps1. NEVER commit this file.
STRATUM_ENV=local
STRATUM_LOG_LEVEL=INFO
STRATUM_LOG_FORMAT=json

POSTGRES_DB=stratum
POSTGRES_USER=stratum_app
POSTGRES_PASSWORD=$pgPass
STRATUM_DATABASE_URL=postgresql+psycopg://stratum_app:${pgPass}@postgres:5432/stratum

STRATUM_SESSION_TTL_SECONDS=43200
STRATUM_COOKIE_SECURE=false
STRATUM_COOKIE_NAME=stratum_session
STRATUM_CSRF_HEADER=X-STRATUM-CSRF
STRATUM_LOGIN_MAX_ATTEMPTS=5
STRATUM_LOGIN_WINDOW_SECONDS=300

# One-time bootstrap admin credentials (read from .env by migrate service; never logged)
STRATUM_BOOTSTRAP_ADMIN_USERNAME=$adminUser
STRATUM_BOOTSTRAP_ADMIN_PASSWORD=$adminPass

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
"@

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$lfContent = $content -replace "`r`n", "`n"
[System.IO.File]::WriteAllText($EnvPath, $lfContent, $utf8NoBom)
Write-Output "Created $EnvPath with generated local secrets (UTF-8 no BOM, values not printed). Inspect privately for initial admin login."
