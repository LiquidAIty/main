param([switch] $Joomla, [Guid] $ProjectId, [switch] $PassThru)

$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path -LiteralPath $PSScriptRoot).Path
$hermesRoot = Join-Path $repoRoot 'HermesLatest'
$hermesHome = Join-Path $hermesRoot '.hermes'
$hermesPython = Join-Path $hermesRoot '.venv\Scripts\python.exe'
$webappDist = Join-Path $repoRoot 'client\dist'

if (-not (Test-Path -LiteralPath $hermesPython -PathType Leaf)) {
  throw "Hermes Python runtime is unavailable: $hermesPython"
}
if ($Joomla) {
  $binding = & docker compose -f (Join-Path $repoRoot 'deploy\joomla\compose.yml') port workspace 80
  if ($LASTEXITCODE -ne 0 -or $binding -ne '127.0.0.1:4173') {
    throw 'The Joomla workspace container is not bound to its local Preview port.'
  }
  $gateway = 'http://127.0.0.1:4173'
  $workspace = Invoke-WebRequest -Uri "$gateway/agentbuilder" -UseBasicParsing -TimeoutSec 8 -MaximumRedirection 0
  if ($workspace.Content -notmatch '/media/com_projectapp/client/assets/' -or $workspace.Content -notmatch 'class="workspacepaper"') {
    throw 'Start the local Joomla workspace before requesting its sign-in link.'
  }
  $health = Invoke-RestMethod -Uri "$gateway/api/health" -TimeoutSec 10 -MaximumRedirection 0
  if ($health.ok -ne $true -or $health.auth_required -isnot [bool]) { throw 'Workspace sign-in is unavailable.' }
  if ($health.auth_required) {
    $link = "$gateway/agentbuilder"
    if ($ProjectId -and $ProjectId -ne [Guid]::Empty) { $link += "?projectId=$ProjectId&workspace=home" }
    if ($PassThru) { return $link }
    Set-Clipboard -Value $link
    Write-Host 'The local Project address is on the clipboard. Open it in Preview.'
    return
  }
}

# The running Hermes listener also checks its own renderer before handing off
# to Joomla. Preserve hashed chunks still referenced by other open tabs.
if (-not (Test-Path -LiteralPath (Join-Path $webappDist 'index.html') -PathType Leaf)) {
  Push-Location $repoRoot
  try {
    & npm.cmd --workspace client run build -- --no-emptyOutDir | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Could not build the production Hermes Webapp renderer.' }
  } finally {
    Pop-Location
  }
}

$env:HERMES_HOME = $hermesHome
if ([string]::IsNullOrWhiteSpace($env:HERMES_MANAGED_DIR)) {
  $env:HERMES_MANAGED_DIR = Join-Path $hermesHome 'managed'
}
$env:HERMES_WEBAPP_DIST = (Resolve-Path -LiteralPath $webappDist).Path

Push-Location $hermesRoot
try {
  $output = @(& $hermesPython -X utf8 -m hermes_cli.main webapp --skip-build --no-open 2>&1)
  $commandExit = $LASTEXITCODE
} finally {
  Pop-Location
}

$text = ($output | ForEach-Object { $_.ToString() }) -join [Environment]::NewLine
$textWithoutTicket = [regex]::Replace($text, 'https?://\S+/webapp/launch#\S+', '[private launch link]')
if ($commandExit -ne 0) {
  Write-Host $textWithoutTicket
  throw "Hermes Webapp launch failed (exit $commandExit)."
}
$ticketMatch = [regex]::Match($text, 'http://127\.0\.0\.1:9120/webapp/launch#ticket=[A-Za-z0-9_-]+')
if (-not $ticketMatch.Success) {
  Write-Host $textWithoutTicket
  throw 'Hermes did not return a one-use Preview sign-in link. No browser was opened.'
}

$link = $ticketMatch.Value
if ($Joomla) {
  $link = $link.Replace('http://127.0.0.1:9120', $gateway)
}
if ($ProjectId -and $ProjectId -ne [Guid]::Empty) {
  $link += '&query=' + [Uri]::EscapeDataString("projectId=$ProjectId&workspace=home")
}
if ($PassThru) { return $link }
Set-Clipboard -Value $link
Write-Output $textWithoutTicket
Write-Host ''
Write-Host 'Preview sign-in link copied to the clipboard.'
Write-Host 'In the existing in-app Preview tab, press Ctrl+L, Ctrl+V, then Enter within 60 seconds.'
Write-Host 'No browser was opened and no Gateway restart was requested.'
