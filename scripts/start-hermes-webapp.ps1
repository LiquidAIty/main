# Entity: Hermes Webapp Integration
# Relationship: Starts the native host with the selected renderer and refreshes changed plugins and idle MCP schemas.
# Entity: Credentials
# Relationship: Passes the explicitly configured OpenAI Card credential to the Webapp without inheriting unrelated shell keys.

param([switch]$SignInOnly, [switch]$SkipBuild, [switch]$NoOpen, [switch]$Joomla)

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
$webappDist = if ($Joomla) {
  Join-Path $repoRoot 'dist\packages\nx-joomla\workspace\client'
} else {
  Join-Path $repoRoot 'client\dist'
}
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
$updatedProfiles = [System.Collections.Generic.HashSet[string]]::new()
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
    [void]$updatedProfiles.Add($pluginHome)
  }
}

Push-Location $repoRoot
try {
  if (-not $Joomla -and -not $SignInOnly -and -not $SkipBuild) {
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
  # A running owner keeps the imported callbacks in memory even after the file changes.
  if ($updatedProfiles.Count -gt 0) {
    $refresh = @'
import hermes_bootstrap
from gateway.control_socket import reload_gateway_plugins
from pathlib import Path
import sys
home = Path(sys.argv[1])
for updated in sys.argv[2:]:
    profile = Path(updated)
    answer = reload_gateway_plugins(home, profile_home=profile)
    if answer is not None and not answer.get('reloaded'):
        print('Plugin refresh deferred for ' + profile.name)
'@
    $profilesToRefresh = @($updatedProfiles)
    & $hermesPython -X utf8 -c $refresh $hermesHome @profilesToRefresh
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Hermes could not refresh the installed plugin callbacks.' }
  }
  # After a supervised catalog restart an idle owner can still hold the previous schemas.
  # Never run this on sign-in, open a chat, or bring up a cold profile.
  if (-not $SignInOnly -and -not $SkipBuild -and $env:LIQUIDAITY_INTERNAL_MCP_URL -eq 'http://127.0.0.1:8765/mcp') {
    try {
      $ready = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health/ready' -TimeoutSec 3
      if ($ready.sourceCurrent -eq $true -and $ready.catalogReady -eq $true) {
        $refreshMcp = @'
import hermes_bootstrap
import asyncio
import hermes_yaml as yaml
import sys
from pathlib import Path
from hermes_cli.gateway_runtime import discover_gateway_endpoint
from hermes_cli.gateway_client import connect_gateway

async def refresh(profile):
    config = yaml.safe_load((profile / 'config.yaml').read_text(encoding='utf-8')) or {}
    if 'liquidaity' not in (config.get('mcp_servers') or {}):
        return
    endpoint = discover_gateway_endpoint(profile)
    if endpoint.state != 'ready' or not endpoint.endpoint:
        return
    async with connect_gateway(endpoint=endpoint.endpoint) as client:
        state = await client.rpc('session.active_list', profile=profile.name)
        if any(item.get('status') != 'idle' for item in state['sessions']):
            print('Busy profile, MCP refresh deferred for ' + profile.name)
            return
        chats = await client.rpc('session.list', profile=profile.name, title='Bot Chat', limit=2, include_hidden=False)
        matches = [item for item in chats['sessions'] if item.get('title') == 'Bot Chat']
        if len(matches) != 1:
            return
        reply = await client.rpc('reload.mcp', session_id=matches[0]['id'], profile=profile.name, confirm=True)
        state = 'unavailable' if reply.get('unavailable') else reply.get('session') or reply.get('status')
        print('MCP ' + profile.name + ' ' + str(state))

async def run():
    for path in sys.argv[1:]:
        try:
            await asyncio.wait_for(refresh(Path(path)), timeout=8)
        except Exception as exc:
            print('MCP refresh deferred for ' + Path(path).name + ' (' + type(exc).__name__ + ')')

asyncio.run(run())
'@
        $owners = @($pluginHomes | ConvertFrom-Json | ForEach-Object { $_ } | Where-Object { $_ -ne $hermesHome })
        & $hermesPython -X utf8 -c $refreshMcp @owners
        if ($LASTEXITCODE -ne 0) { Write-Warning 'Hermes MCP refresh did not complete.' }
      } else {
        Write-Warning 'MCP source is out of date. Refresh deferred until the next supervised startup.'
      }
    } catch {
      Write-Warning 'MCP readiness unavailable. Retaining the existing Hermes tool inventory.'
    }
  }
  # The official webapp launcher starts/attaches its own host. No separate
  # application Gateway management command belongs in this launch path.
  $launchArguments = @('-X', 'utf8', '-m', 'hermes_cli.main', 'webapp', '--skip-build')
  if ($NoOpen) { $launchArguments += '--no-open' }
  # Limit the credential to the child process. Neither the key nor a bearer URL appears in arguments.
  $launchHost = @'
const {spawnSync}=require('node:child_process');
const path=require('node:path');
const childEnv={...process.env};
delete childEnv.OPENAI_API_KEY;
delete childEnv.OPENAI_API_KEY_FILE;
const home=path.resolve(process.cwd(),'..');
require(require.resolve('tsx/cjs',{paths:[home]}));
const {cardOpenAIEnvironment}=require(path.join(home,'apps/backend/src/config/env.ts'));
Object.assign(childEnv,cardOpenAIEnvironment());
const result=spawnSync(process.argv[1],process.argv.slice(2),{env:childEnv,windowsHide:true,stdio:'inherit'});
process.exitCode=result.status??1;
'@
  $launchOutput = & node -e $launchHost $hermesPython @launchArguments
  if ($LASTEXITCODE -ne 0) {
    throw ('Hermes Webapp sign-in failed: ' + ($launchOutput -join [Environment]::NewLine))
  }
  Write-Output $launchOutput
  exit 0
} finally {
  Pop-Location
}
