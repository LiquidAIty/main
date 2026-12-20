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
function Get-WorkspaceDigest([string] $Path) {
    $algorithm = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::OpenRead((Resolve-Path -LiteralPath $Path).Path)
    try {
        return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant()
    } finally {
        $stream.Dispose()
        $algorithm.Dispose()
    }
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
    # A package update installs on the existing site. Keep open WebSockets on
    # the running proxy when its Apache configuration is unchanged.
    $reuseProxy = $false
    if (!$BuildOnly) {
        $proxy = docker @compose ps --status running -q workspace
        if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect the Joomla workspace proxy.' }
        if ($proxy) {
            $remote = docker exec $proxy sha256sum /etc/apache2/sites-available/000-default.conf
            if ($LASTEXITCODE -ne 0) { throw 'Cannot verify the running Joomla proxy configuration.' }
            $reuseProxy = ($remote -split ' ')[0] -eq (Get-WorkspaceDigest 'deploy/joomla/workspace.conf')
        }
    }
    if (!$reuseProxy) {
        $image = "$output/image"
        New-Item -ItemType Directory -Path $image -Force | Out-Null
        Copy-Item -LiteralPath 'deploy/joomla/Dockerfile','deploy/joomla/workspace.conf',$package -Destination $image -Force
        Invoke-WorkspaceCommand 'docker' ($compose + @('build','workspace'))
    }
    if ($BuildOnly) { return }
    $site = 'main-project-site-1'
    $mounts = docker inspect $site --format '{{json .Mounts}}' | ConvertFrom-Json
    $volume = ($mounts | Where-Object Destination -eq '/var/www/html').Name
    if ($LASTEXITCODE -ne 0 -or $volume -ne 'project-site-data') { throw 'Expected the existing project-site-data Joomla installation.' }
    $running = docker inspect $site --format '{{.State.Running}}'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect the Project Joomla container.' }
    if ($running -ne 'true') { Invoke-WorkspaceCommand 'docker' @('start',$site) }
    $hash = Get-WorkspaceDigest $package
    $receipt = '/var/www/.project-workspace-sha256'
    $installed = docker exec $site sh -c "if test -f $receipt; then cat $receipt; fi"
    if ($LASTEXITCODE -ne 0) { throw 'Start the existing Project Joomla container before updating.' }
    if ($installed -ne $hash) {
        Invoke-WorkspaceCommand 'docker' @('cp',$package,($site + ':/tmp/pkg_projectsite.zip'))
        Invoke-WorkspaceCommand 'docker' @('exec',$site,'php','-d','memory_limit=512M','cli/joomla.php','extension:install','--path=/tmp/pkg_projectsite.zip','--no-interaction')
        Invoke-WorkspaceCommand 'docker' @('exec',$site,'sh','-c',"echo $hash > $receipt")
    }
    if (!$reuseProxy) { Invoke-WorkspaceCommand 'docker' ($compose + @('up','-d','--no-build')) }
    Write-Host 'Joomla administration remains on 8087. The private workspace uses 4173. Hermes Webapp must be running on 9120.'
    # The plugin is independent of this Joomla process and its build-only path.
    & "$PSScriptRoot\apps\python-models\.venv\Scripts\python.exe" -B "$PSScriptRoot\scripts\shared_connection.py" start
    if ($LASTEXITCODE) { Write-Warning 'Shared connection unavailable. Joomla remains running.' }
    if ($SignIn) { & "$PSScriptRoot\fix-hermes-preview-signin.ps1" -Joomla -ProjectId $ProjectId }
} finally {
    Pop-Location
}
