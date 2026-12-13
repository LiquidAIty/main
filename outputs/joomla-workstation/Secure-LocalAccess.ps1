$ErrorActionPreference='Stop'
$keys=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '.local\keys')).Path
$source=Join-Path $keys 'local.json'
$sealed=Join-Path $keys 'accounts.dpapi'
if (!(Test-Path -LiteralPath $source)) {
    if (Test-Path -LiteralPath $sealed) { Write-Output 'Local account vault already protected.'; return }
    throw 'No credentials available'
}
if ((Get-Item -LiteralPath $source).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected link' }
$clear=[IO.File]::ReadAllBytes($source)
try {
    if (!(Test-Path -LiteralPath $sealed)) {
        $protected=[Security.Cryptography.ProtectedData]::Protect($clear,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
        $target=[IO.File]::Open($sealed,'CreateNew','Write','None')
        try { $target.Write($protected,0,$protected.Length) } finally { $target.Dispose() }
    }
    $check=[Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($sealed),$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
    if ([Convert]::ToBase64String($check) -cne [Convert]::ToBase64String($clear)) { throw 'Account protection failed' }
    $account=[Text.Encoding]::UTF8.GetString($check) | ConvertFrom-Json
    if (!$account.admin -or !$account.editor -or !$account.root) { throw 'Invalid local account file' }
    [Array]::Clear($check,0,$check.Length)
    Remove-Item -LiteralPath $source
    Write-Output 'Account vault verified and protected for the current Windows user.'
} finally { [Array]::Clear($clear,0,$clear.Length) }
