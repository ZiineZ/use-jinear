$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $projectRoot "autopilot.local.compose.yaml"
$environmentFile = Join-Path $projectRoot ".env.autopilot.local"
docker compose --env-file $environmentFile -f $composeFile down
