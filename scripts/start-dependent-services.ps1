# Entity: Application Startup
# Relationship: Starts missing local services after backend readiness and gates the optional public tunnel on MCP readiness.

param(
  [switch]$StartMissing,
  [switch]$WaitForMcpReadiness,
  [switch]$StartFrontendAfterApplicationReadiness
)

$ErrorActionPreference = 'Stop'

if (@(
  [bool]$StartMissing,
  [bool]$WaitForMcpReadiness,
  [bool]$StartFrontendAfterApplicationReadiness
).Where({ $_ }).Count -gt 1) {
  throw 'Dependent-service startup modes are mutually exclusive.'
}

if ($StartMissing -or $WaitForMcpReadiness) {
  & "$PSScriptRoot\..\apps\python-models\.venv\Scripts\python.exe" -B "$PSScriptRoot\shared_connection.py" $(if ($WaitForMcpReadiness) {'ensure'} else {'start'})
  if ($LASTEXITCODE) { Write-Warning 'Shared connection not ready. Run npm run plugin:status for diagnostics.' }
  if ($WaitForMcpReadiness) { exit $LASTEXITCODE }
}

if ($StartMissing) {
  $ports = [ordered]@{
    'python-rails' = 8003
    'knowgraph' = 8001
    'worldview' = 4174
    'hermes-webapp' = 9120
  }
  $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
  $names = @($ports.Keys | Where-Object { $listeners -notcontains $ports[$_] })
  if (!$names.Count) {
    Write-Host 'Application ports already in use. No services restarted.'
    exit 0
  }
  $commands = @(foreach ($name in $names) { "npm run dev:$name" })
  & "$PSScriptRoot\..\node_modules\.bin\concurrently.cmd" --success all --names ($names -join ',') @commands
  exit $LASTEXITCODE
}

if ($StartFrontendAfterApplicationReadiness) {
  $pythonRailsHealthUrl = 'http://127.0.0.1:8003/health'
  $mcpReadinessUrl = 'http://127.0.0.1:8765/health/ready'
  $lastFrontendState = ''
  $lastFrontendNotice = [DateTimeOffset]::UtcNow

  while ($true) {
    $pythonRailsReady = $false
    $mcpReady = $false
    try {
      $pythonHealth = Invoke-RestMethod -Uri $pythonRailsHealthUrl -Method Get -TimeoutSec 2
      $pythonRailsReady = [string]$pythonHealth.status -eq 'ok'
    } catch {
      $pythonRailsReady = $false
    }
    try {
      $mcpResponse = Invoke-WebRequest -Uri $mcpReadinessUrl -Method Get -UseBasicParsing -TimeoutSec 2
      $mcpReady = [int]$mcpResponse.StatusCode -eq 200
    } catch {
      $mcpReady = $false
    }
    if ($pythonRailsReady -and $mcpReady) {
      break
    }

    $frontendState = "python-rails=$pythonRailsReady mcp=$mcpReady"
    if ($frontendState -ne $lastFrontendState) {
      Write-Host "Frontend readiness: $frontendState"
      $lastFrontendState = $frontendState
    }
    $now = [DateTimeOffset]::UtcNow
    if (($now - $lastFrontendNotice).TotalMinutes -ge 1) {
      Write-Warning "Frontend is waiting for application services: $frontendState"
      $lastFrontendNotice = $now
    }
    Start-Sleep -Seconds 1
  }

  Write-Host 'Python rails and MCP are ready; starting the frontend.'
  & npm.cmd --workspace client run dev -- --strictPort
  exit $LASTEXITCODE
}

$backendHealthUrl = 'http://127.0.0.1:4000/api/health'
$lastState = ''
$lastReasonabilityNotice = [DateTimeOffset]::UtcNow

while ($true) {
  $state = 'backend unavailable'
  try {
    $health = Invoke-RestMethod -Uri $backendHealthUrl -Method Get
    if ([string]$health.status -eq 'ok') {
      break
    }
    $state = "backend responded with status=$([string]$health.status)"
  } catch {
    $state = 'backend unavailable'
  }

  if ($state -ne $lastState) {
    Write-Host "Backend readiness: $state"
    $lastState = $state
  }
  $now = [DateTimeOffset]::UtcNow
  if (($now - $lastReasonabilityNotice).TotalMinutes -ge 1) {
    Write-Warning "Backend is still starting; current state: $state"
    $lastReasonabilityNotice = $now
  }
  Start-Sleep -Seconds 1
}

Write-Host 'Backend ready; starting dependent services.'

& npm.cmd run dev:dependent-services
exit $LASTEXITCODE
