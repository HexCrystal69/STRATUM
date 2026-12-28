# Strict Phase 01 runtime verification (exits nonzero on any failure).
# Expects services running via `docker compose up --build -d` and credentials in .env.
param(
    [string]$BaseUrl = "http://localhost:3000",
    [string]$EnvFile = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $EnvFile) { $EnvFile = Join-Path $RepoRoot ".env" }
if (-not (Test-Path $EnvFile)) { throw "Missing .env file at $EnvFile. Run scripts/bootstrap.ps1 first." }

$envMap = @{}
Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^([A-Z0-9_]+)=(.*)$') { $envMap[$matches[1]] = $matches[2].Trim() }
}
$username = $envMap["STRATUM_BOOTSTRAP_ADMIN_USERNAME"]
$password = $envMap["STRATUM_BOOTSTRAP_ADMIN_PASSWORD"]
if (-not $username -or -not $password) { throw "Bootstrap admin credentials missing in .env." }

Write-Output "[1/6] Checking /health/live ..."
$live = Invoke-RestMethod -Uri "$BaseUrl/health/live" -Method Get -TimeoutSec 10
if ($live.status -ne "ok") { throw "Liveness check failed: $($live | ConvertTo-Json -Compress)" }

Write-Output "[2/6] Checking /health/ready ..."
$ready = Invoke-RestMethod -Uri "$BaseUrl/health/ready" -Method Get -TimeoutSec 10
if ($ready.status -ne "ready") { throw "Readiness failed: $($ready | ConvertTo-Json -Compress)" }
if ($ready.model_availability.available -ne $false) { throw "Phase 01 model_availability must be false." }
Write-Output "  DB=$($ready.database.detail) Migrations=$($ready.migrations.detail) Worker=$($ready.worker.detail) Model=$($ready.model_availability.status)"

Write-Output "[3/6] Verifying unauthenticated /api/v1/auth/me returns 401 ..."
$unauthOk = $false
try {
    Invoke-RestMethod -Uri "$BaseUrl/api/v1/auth/me" -Method Get -TimeoutSec 10 | Out-Null
} catch {
    if ($_.Exception.Response.StatusCode.value__ -eq 401) { $unauthOk = $true } else { throw }
}
if (-not $unauthOk) { throw "Expected 401 for unauthenticated /api/v1/auth/me" }

Write-Output "[4/6] Logging in ..."
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$loginBody = @{ username = $username; password = $password } | ConvertTo-Json
$loginResp = Invoke-RestMethod -Uri "$BaseUrl/api/v1/auth/login" -Method Post -ContentType "application/json" -Body $loginBody -WebSession $session -TimeoutSec 10
$csrf = $loginResp.csrf_token
if (-not $csrf) { throw "Missing CSRF token in login response." }
$headers = @{ "X-STRATUM-CSRF" = $csrf }

Write-Output "[5/6] Enqueuing diagnostic job and polling for succeeded ..."
$jobBody = @{ note = "phase01-smoke-ps1"; simulated_steps = 1 } | ConvertTo-Json
$job = Invoke-RestMethod -Uri "$BaseUrl/api/v1/jobs/diagnostics" -Method Post -ContentType "application/json" -Headers $headers -Body $jobBody -WebSession $session -TimeoutSec 10
$jobId = $job.id
$deadline = (Get-Date).AddSeconds(30)
do {
    Start-Sleep -Milliseconds 700
    $job = Invoke-RestMethod -Uri "$BaseUrl/api/v1/jobs/$jobId" -Method Get -WebSession $session -TimeoutSec 10
} while (($job.status -eq "queued" -or $job.status -eq "running") -and (Get-Date) -lt $deadline)
if ($job.status -ne "succeeded") { throw "Diagnostic job did not succeed. Final status: $($job.status)" }
$jobsList = Invoke-RestMethod -Uri "$BaseUrl/api/v1/jobs?limit=25&offset=0" -Method Get -WebSession $session -TimeoutSec 10
$found = $jobsList.items | Where-Object { $_.id -eq $jobId }
if (-not $found) { throw "Succeeded job $jobId not found in GET /api/v1/jobs history." }
$reposList = Invoke-RestMethod -Uri "$BaseUrl/api/v1/repositories?limit=25&offset=0" -Method Get -WebSession $session -TimeoutSec 10
if ($null -eq $reposList.total) { throw "Invalid response from GET /api/v1/repositories." }
Write-Output "  Job $jobId succeeded and persisted (elapsed_ms=$($job.result.elapsed_ms), rev=$($job.result.alembic_revision), repos_total=$($reposList.total))"

Write-Output "[6/6] Logging out and verifying revoked session returns 401 ..."
Invoke-RestMethod -Uri "$BaseUrl/api/v1/auth/logout" -Method Post -Headers $headers -WebSession $session -TimeoutSec 10 | Out-Null
$revokedOk = $false
try {
    Invoke-RestMethod -Uri "$BaseUrl/api/v1/auth/me" -Method Get -WebSession $session -TimeoutSec 10 | Out-Null
} catch {
    if ($_.Exception.Response.StatusCode.value__ -eq 401) { $revokedOk = $true } else { throw }
}
if (-not $revokedOk) { throw "Expected 401 after logout." }

Write-Output "PHASE_01_SMOKE_PASS"
