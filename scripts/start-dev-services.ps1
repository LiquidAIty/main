# Entity: Application Startup
# Relationship: Validates workstation credentials, brings up Docker data services and Joomla, then starts missing application services without stopping live ones.

$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')

function Read-SelectedEnvValue([string]$Path, [string]$Name) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
    throw "Required environment file is unavailable: $Path"
  }
  $prefix = "$Name="
  $line = Get-Content -LiteralPath $Path | Where-Object {
    $_.StartsWith($prefix, [System.StringComparison]::Ordinal)
  } | Select-Object -Last 1
  if ($null -eq $line) {
    return ''
  }
  $value = $line.Substring($prefix.Length).Trim()
  if ($value.Length -ge 2 -and (
    ($value.StartsWith('"') -and $value.EndsWith('"')) -or
    ($value.StartsWith("'") -and $value.EndsWith("'"))
  )) {
    $value = $value.Substring(1, $value.Length - 2)
  }
  return $value
}

$backendEnvPath = 'apps/backend/.env'
if (-not [string]::IsNullOrWhiteSpace($env:DATABASE_URL)) {
  $databaseUrl = $env:DATABASE_URL
} else {
  $databaseUrl = Read-SelectedEnvValue -Path $backendEnvPath -Name 'DATABASE_URL'
}
if ([string]::IsNullOrWhiteSpace($databaseUrl)) {
  throw 'DATABASE_URL is required to start PostgreSQL.'
}
if ([string]::IsNullOrWhiteSpace($env:POSTGRES_PASSWORD)) {
  $databaseUri = [Uri]$databaseUrl
  $databaseIdentity = $databaseUri.UserInfo.Split(':', 2)
  if ($databaseIdentity.Count -ne 2 -or [string]::IsNullOrWhiteSpace($databaseIdentity[1])) {
    throw 'DATABASE_URL does not contain the PostgreSQL credential required by Compose.'
  }
  $env:POSTGRES_PASSWORD = [Uri]::UnescapeDataString($databaseIdentity[1])
}
if ([string]::IsNullOrWhiteSpace($env:NEO4J_PASSWORD)) {
  $env:NEO4J_PASSWORD = Read-SelectedEnvValue -Path $backendEnvPath -Name 'NEO4J_PASSWORD'
}
if ([string]::IsNullOrWhiteSpace($env:NEO4J_PASSWORD)) {
  throw 'NEO4J_PASSWORD is required to start Neo4j.'
}

$internalMcpSecret = if (-not [string]::IsNullOrWhiteSpace($env:LIQUIDAITY_INTERNAL_MCP_SECRET)) {
  $env:LIQUIDAITY_INTERNAL_MCP_SECRET
} else {
  Read-SelectedEnvValue -Path $backendEnvPath -Name 'LIQUIDAITY_INTERNAL_MCP_SECRET'
}
if ([string]::IsNullOrWhiteSpace($internalMcpSecret)) {
  $secretBytes = New-Object byte[] 32
  $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  try {
    $generator.GetBytes($secretBytes)
  } finally {
    $generator.Dispose()
  }
  $internalMcpSecret = [Convert]::ToBase64String($secretBytes)
  $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
  [System.IO.File]::AppendAllText(
    (Resolve-Path -LiteralPath $backendEnvPath),
    [Environment]::NewLine + "LIQUIDAITY_INTERNAL_MCP_SECRET=$internalMcpSecret" + [Environment]::NewLine,
    $utf8NoBom
  )
}
if ($internalMcpSecret.Length -lt 32) {
  throw 'LIQUIDAITY_INTERNAL_MCP_SECRET must contain at least 32 characters.'
}

$env:LIQUIDAITY_INTERNAL_MCP_SECRET = $internalMcpSecret
$env:LIQUIDAITY_INTERNAL_MCP_URL = 'http://127.0.0.1:8765/mcp'
$env:HERMES_HOME = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\HermesLatest\.hermes')).Path
# Supervised startup must never pause the backend build for an editor-extension
# installation prompt. The extension is optional and unrelated to runtime
# readiness; keep all Nx prompts disabled inside this service process tree.
$env:NX_SKIP_VSCODE_EXTENSION_INSTALL = 'true'
$env:NX_INTERACTIVE = 'false'
$env:NX_ISOLATE_PLUGINS = 'false'

& docker info --format '{{.ServerVersion}}' | Out-Null
if ($LASTEXITCODE -ne 0) {
  & docker desktop start
  if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop could not start.' }
}
& docker compose --env-file apps/backend/.env -f docker-compose.yml up -d --wait
if ($LASTEXITCODE -ne 0) { throw 'Database startup failed.' }

& (Join-Path $PSScriptRoot '..\start-joomla-workspace.ps1')

if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 4000) {
  $health = Invoke-RestMethod -Uri 'http://127.0.0.1:4000/api/health'
  if ($health.status -ne 'ok') { throw 'Port 4000 is occupied and the application backend is unavailable.' }
  & npm.cmd run dev:after-backend
} else {
  & npm.cmd run dev:services
}
exit $LASTEXITCODE
