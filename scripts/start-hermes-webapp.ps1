# Entity: Hermes Webapp Integration
# Relationship: Installs only the repo-owned native plugin runtime, builds the existing LiquidAIty UI once in its existing dist directory, then starts the official Hermes browser host against that exact bundle.

param([switch]$SignInOnly, [switch]$SkipBuild, [switch]$NoOpen)

$ErrorActionPreference = 'Stop'

function Get-Sha256([string]$Path) {
  $algorithm = [System.Security.Cryptography.SHA256]::Create()
  $stream = [System.IO.File]::OpenRead($Path)
  try {
    return ([System.BitConverter]::ToString($algorithm.ComputeHash($stream))).Replace('-', '')
  } finally {
    $stream.Dispose()
    $algorithm.Dispose()
  }
}

$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$hermesRoot = Join-Path $repoRoot 'HermesLatest'
$hermesHome = Join-Path $hermesRoot '.hermes'
$hermesPython = Join-Path $hermesRoot '.venv\Scripts\python.exe'
$railsPython = Join-Path $repoRoot 'apps\python-models\.venv\Scripts\python.exe'
$webappDist = Join-Path $repoRoot 'client\dist'
$nativePluginSource = Join-Path $repoRoot 'apps\hermes-liquidaity-plugin'
$nativePluginFiles = @(
  '__init__.py',
  'card_script_runtime.py',
  'graph_context.py',
  'plugin.yaml',
  'taskgraph_runtime.py'
)
$retiredNativePluginFiles = @('navigation_map.py')

if (-not (Test-Path -LiteralPath $hermesPython -PathType Leaf)) {
  throw "Hermes Python runtime is unavailable: $hermesPython"
}
foreach ($name in $nativePluginFiles) {
  $source = Join-Path $nativePluginSource $name
  if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
    throw "The native LiquidAIty Hermes plugin source is unavailable: $source"
  }
}

$profileDiscovery = @'
import json, pathlib, sys, yaml
root = pathlib.Path(sys.argv[1])
homes = [root]
for profile in sorted((root / 'profiles').iterdir()):
    config = profile / 'config.yaml'
    if not config.is_file():
        continue
    plugins = (yaml.safe_load(config.read_text(encoding='utf-8')) or {}).get('plugins', {})
    if 'liquidaity' in plugins.get('enabled', []) and 'liquidaity' not in plugins.get('disabled', []):
        homes.append(profile)
print(json.dumps([str(home) for home in homes]))
'@
$pluginHomes = & $railsPython -X utf8 -c $profileDiscovery $hermesHome
if ($LASTEXITCODE -ne 0) {
  throw 'Could not read the profiles that enable the application plugin.'
}
foreach ($pluginHome in $(if ($SignInOnly) { @() } else { $pluginHomes | ConvertFrom-Json })) {
  $nativePluginRoot = Join-Path $pluginHome 'plugins\liquidaity'
  New-Item -ItemType Directory -Path $nativePluginRoot -Force | Out-Null
  if (Test-Path -LiteralPath (Join-Path $nativePluginRoot 'dashboard')) {
    throw "Rejected Hermes Dashboard residue is present under $nativePluginRoot."
  }
  foreach ($name in $retiredNativePluginFiles) {
    $retired = Join-Path $nativePluginRoot $name
    if (Test-Path -LiteralPath $retired -PathType Leaf) {
      Remove-Item -LiteralPath $retired -Force
    }
  }
  foreach ($name in $nativePluginFiles) {
    $source = Join-Path $nativePluginSource $name
    $destination = Join-Path $nativePluginRoot $name
    if (Test-Path -LiteralPath $destination -PathType Leaf) {
      if ((Get-Sha256 -Path $source) -eq (Get-Sha256 -Path $destination)) {
        continue
      }
    }
    Copy-Item -LiteralPath $source -Destination $destination -Force
  }
}

Push-Location $repoRoot
try {
  if (-not $SignInOnly -and -not $SkipBuild) {
    # Already-open tabs can still request hashed lazy chunks from the previous build.
    & npm.cmd --workspace client run build -- --no-emptyOutDir
    if ($LASTEXITCODE -ne 0) {
      throw "LiquidAIty UI builds failed with exit code $LASTEXITCODE."
    }
  }
} finally {
  Pop-Location
}

$env:HERMES_HOME = $hermesHome
# Hermes's supported managed environment supplies the one shared stack MCP
# credential to its profiles; startup never mints or copies per-Card credentials.
if ([string]::IsNullOrWhiteSpace($env:HERMES_MANAGED_DIR)) {
  $env:HERMES_MANAGED_DIR = Join-Path $hermesHome 'managed'
}
$webappDist = (Resolve-Path -LiteralPath $webappDist).Path
$env:HERMES_WEBAPP_DIST = $webappDist
Write-Output "LiquidAIty Webapp renderer: $webappDist"

Push-Location $hermesRoot
try {
  # The official webapp launcher starts/attaches its own host. No separate
  # application Gateway management command belongs in this launch path.
  $launchArguments = @('-X', 'utf8', '-m', 'hermes_cli.main', 'webapp', '--skip-build')
  if ($NoOpen) { $launchArguments += '--no-open' }
  $launchOutput = & $hermesPython @launchArguments
  if ($LASTEXITCODE -ne 0) {
    throw ('Hermes Webapp sign-in failed: ' + ($launchOutput -join [Environment]::NewLine))
  }
  Write-Output $launchOutput
  exit 0
} finally {
  Pop-Location
}
