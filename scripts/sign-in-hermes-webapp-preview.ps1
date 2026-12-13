$ErrorActionPreference = 'Stop'

$launcher = Join-Path $PSScriptRoot 'start-hermes-webapp.ps1'
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
  throw "The Hermes Webapp launcher is unavailable: $launcher"
}

Write-Host 'Requesting a fresh, one-use Hermes Webapp sign-in link.'
Write-Host 'No browser will be opened. Paste the printed link into the in-app Preview within 60 seconds.'
& $launcher -SkipBuild -NoOpen
exit $LASTEXITCODE
