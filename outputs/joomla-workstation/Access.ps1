param([ValidateSet('Editor','Administrator')][string]$Role='Editor')
# Reveal only the selected independent local account to the signed-in Windows user.
$ErrorActionPreference='Stop'
$keyFile = Join-Path $PSScriptRoot '.local\keys\accounts.dpapi'
if ((Test-Path -LiteralPath $keyFile)) {
    $encrypted=[IO.File]::ReadAllBytes($keyFile)
    $clear=[Security.Cryptography.ProtectedData]::Unprotect($encrypted,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
    try { $account = [Text.Encoding]::UTF8.GetString($clear) | ConvertFrom-Json }
    finally { [Array]::Clear($clear,0,$clear.Length) }
} else {
    $account=Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '.local\keys\local.json') | ConvertFrom-Json
}
if ($Role -eq 'Editor') {
    Write-Output 'https://127.0.0.1:8443/index.php?option=com_users&view=login'
    Write-Output 'canvas-editor'
    Write-Output $account.editor
} else {
    Write-Output 'https://127.0.0.1:8443/administrator/'
    Write-Output 'workstation-admin'
    Write-Output $account.admin
}
