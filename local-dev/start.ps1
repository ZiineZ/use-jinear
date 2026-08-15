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

if (-not $env:ONEDRIVE_AUTOPILOT_PATH) {
    $oneDriveCandidates = @(
        (Join-Path $env:USERPROFILE "OneDrive - TU Eindhoven"),
        (Join-Path $env:USERPROFILE "OneDrive")
    )
    $oneDriveRoot = $oneDriveCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Container } | Select-Object -First 1
    if ($oneDriveRoot) {
        $oneDriveWorkspacePath = Join-Path $oneDriveRoot "Apps\Jinear Autopilot"
        New-Item -ItemType Directory -Path $oneDriveWorkspacePath -Force | Out-Null
        $env:ONEDRIVE_AUTOPILOT_PATH = $oneDriveWorkspacePath
        $env:ONEDRIVE_AUTOPILOT_LABEL = "$(Split-Path -Leaf $oneDriveRoot) / Apps / Jinear Autopilot"
        Write-Host "Using the protected OneDrive workspace: $oneDriveWorkspacePath"
    }
}

$previousErrorActionPreference = $ErrorActionPreference
try {
    # Windows PowerShell 5.1 promotes redirected native stderr warnings to errors.
    # Docker can emit harmless capability warnings, so its exit code is authoritative.
    $ErrorActionPreference = "Continue"
    docker info *> $null
    $dockerInfoExitCode = $LASTEXITCODE
}
finally {
    $ErrorActionPreference = $previousErrorActionPreference
}

if ($dockerInfoExitCode -ne 0) {
    throw "Docker Desktop is not running. Start it, then run this script again."
}

try {
    $ErrorActionPreference = "Continue"
    docker compose --env-file $environmentFile -f $composeFile up --build
    $dockerComposeExitCode = $LASTEXITCODE
}
finally {
    $ErrorActionPreference = $previousErrorActionPreference
}

if ($dockerComposeExitCode -ne 0) {
    throw "Docker Compose stopped with exit code $dockerComposeExitCode."
}
