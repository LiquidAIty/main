# Build and update only the existing workstation Joomla site. The running Hermes
# Webapp, backend, Wiki, Cards and databases are never restarted by this command.
[CmdletBinding()]
param(
    [switch] $SkipBuild,
    [switch] $BuildOnly,
    [switch] $SignIn,
    [Guid] $ProjectId = [Guid]::Empty
)
$ErrorActionPreference = 'Stop'
function Invoke-WorkspaceCommand([string] $File, [string[]] $Arguments) {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$File failed with exit code $LASTEXITCODE" }
}
Push-Location $PSScriptRoot
try {
    $output = 'dist/packages/nx-joomla/workspace'
    $package = "$output/pkg_projectsite.zip"
    $compose = @('compose','-f','deploy/joomla/compose.yml')
    if (!$SkipBuild) {
        $oldDaemon = $env:NX_DAEMON
        $oldIsolation = $env:NX_ISOLATE_PLUGINS
        try {
            $env:NX_DAEMON = 'false'
            $env:NX_ISOLATE_PLUGINS = 'false'
            Invoke-WorkspaceCommand '.\node_modules\.bin\nx.cmd' @('run','nx-joomla:workspace','--skip-nx-cache')
        } finally {
            $env:NX_DAEMON = $oldDaemon
            $env:NX_ISOLATE_PLUGINS = $oldIsolation
        }
    }
    if (!(Test-Path -LiteralPath $package -PathType Leaf)) { throw 'Run without -SkipBuild to produce the Joomla package.' }
    $image = "$output/image"
    New-Item -ItemType Directory -Path $image -Force | Out-Null
    Copy-Item -LiteralPath 'deploy/joomla/Dockerfile','deploy/joomla/workspace.conf',$package -Destination $image -Force
    Invoke-WorkspaceCommand 'docker' ($compose + @('build','workspace'))
    if ($BuildOnly) { return }
    $site = 'main-project-site-1'
    $mounts = docker inspect $site --format '{{json .Mounts}}' | ConvertFrom-Json
    $volume = ($mounts | Where-Object Destination -eq '/var/www/html').Name
    if ($LASTEXITCODE -ne 0 -or $volume -ne 'project-site-data') { throw 'Expected the existing project-site-data Joomla installation.' }
    $hash = (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLowerInvariant()
    $receipt = '/var/www/.project-workspace-sha256'
    $installed = docker exec $site sh -c 'if test -f /var/www/.project-workspace-sha256; then cat /var/www/.project-workspace-sha256; fi'
    if ($LASTEXITCODE -ne 0) { throw 'Start the existing Project Joomla container before updating.' }
    if ($installed -ne $hash) {
        Invoke-WorkspaceCommand 'docker' @('cp',$package,($site + ':/tmp/pkg_projectsite.zip'))
        Invoke-WorkspaceCommand 'docker' @('exec',$site,'php','-d','memory_limit=512M','cli/joomla.php','extension:install','--path=/tmp/pkg_projectsite.zip','--no-interaction')
        Invoke-WorkspaceCommand 'docker' @('exec',$site,'sh','-c',"echo $hash > $receipt")
    }
    Invoke-WorkspaceCommand 'docker' ($compose + @('up','-d','--no-build'))
    Write-Host 'Joomla administration remains on 8087. The private workspace uses 4173. Hermes Webapp must be running on 9120.'
    if ($SignIn) { & "$PSScriptRoot\fix-hermes-preview-signin.ps1" -Joomla -ProjectId $ProjectId }
} finally {
    Pop-Location
}
