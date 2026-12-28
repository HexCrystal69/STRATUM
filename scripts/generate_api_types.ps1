$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    throw "Project .venv not found at $Py"
}
& $Py (Join-Path $RepoRoot "scripts\export_openapi.py") (Join-Path $RepoRoot "apps\web\openapi.json")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Push-Location (Join-Path $RepoRoot "apps\web")
try {
    cmd /c "npm run gen:api"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
