$ErrorActionPreference = 'Stop'
$platformDir = Split-Path -Parent $PSScriptRoot
$workspaceDir = Split-Path -Parent (Split-Path -Parent $platformDir)
Push-Location $platformDir
try {
    # Read configuration from the existing local API without printing secrets.
    $configJson = (@'
import json
from sqlalchemy.engine import make_url
from app.config import settings
print(json.dumps({
    "database": make_url(settings.database_url).set(database="waylanta_fresh_20261207").render_as_string(hide_password=False),
    "reviewers": settings.identity_review_credentials or "{}",
}))
'@ | docker compose exec -T api python - | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $configJson) { throw 'Could not read the existing local API configuration.' }
    $config = $configJson | ConvertFrom-Json
    $env:WAYLANTA_FRESH_DATABASE_URL = $config.database
    $env:WAYLANTA_FRESH_REVIEW_CREDENTIALS = $config.reviewers
    $env:WAYLANTA_LOCAL_CA_FILE = Join-Path $workspaceDir '.local-ca\ca-certificates.crt'
    if (-not (Test-Path -LiteralPath $env:WAYLANTA_LOCAL_CA_FILE)) { throw 'The local proxy CA bundle was not found.' }
    docker compose -f docker-compose.fresh-preview.yml up -d --build
    if ($LASTEXITCODE -ne 0) { throw 'The fresh preview did not start.' }
    Write-Output 'Fresh preview: http://localhost:3001'
} finally {
    Remove-Item Env:WAYLANTA_FRESH_DATABASE_URL, Env:WAYLANTA_FRESH_REVIEW_CREDENTIALS, Env:WAYLANTA_LOCAL_CA_FILE -ErrorAction SilentlyContinue
    Pop-Location
}
