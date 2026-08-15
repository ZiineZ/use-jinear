$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $projectRoot "autopilot.local.compose.yaml"
$environmentFile = Join-Path $projectRoot ".env.autopilot.local"

if (-not (Test-Path -LiteralPath $environmentFile)) {
    $keyBytes = [byte[]]::new(32)
    $randomGenerator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $randomGenerator.GetBytes($keyBytes)
    }
    finally {
        $randomGenerator.Dispose()
    }
    $tokenEncryptionKey = [Convert]::ToBase64String($keyBytes).Replace("+", "-").Replace("/", "_")
    Set-Content -LiteralPath $environmentFile -Value "AUTOPILOT_TOKEN_ENCRYPTION_KEY=$tokenEncryptionKey" -Encoding utf8
    Write-Host "Created a local OAuth encryption key in .env.autopilot.local"
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running. Start it, then run this script again."
}

docker compose --env-file $environmentFile -f $composeFile up --build
