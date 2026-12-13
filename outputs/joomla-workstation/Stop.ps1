$ErrorActionPreference='Stop'
$base=(Resolve-Path (Join-Path $PSScriptRoot '.local')).Path
$pidFile = Join-Path $base 'web.pid'
if(Test-Path -LiteralPath $pidFile){
    $idValue = [int](Get-Content -LiteralPath $pidFile)
    $proc=Get-CimInstance Win32_Process -Filter "ProcessId=$idValue"
    $listener=Get-NetTCPConnection -State Listen -LocalPort 8443 -ErrorAction SilentlyContinue
    if($proc -and $listener -and $proc.Name -eq 'node.exe' -and $proc.CommandLine -match 'server\.cjs"?$' -and $listener.OwningProcess -eq $idValue -and $listener.LocalAddress -eq '127.0.0.1'){
        Stop-Process -Id $idValue
    } elseif ($proc -or $listener) {throw 'Unexpected process. The server was left running.'}
}
$dbListener=Get-NetTCPConnection -State Listen -LocalPort 13316 -ErrorAction SilentlyContinue
if ($dbListener){
    if ((Get-Process -Id $dbListener.OwningProcess).Path -ne "$base\maria\bin\mariadbd.exe") {throw 'Unexpected database process. It was left running.'}
    $cipher=[IO.File]::ReadAllBytes("$base\keys\accounts.dpapi")
    $clear=[Security.Cryptography.ProtectedData]::Unprotect($cipher,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
    try {
        $rootKey=([Text.Encoding]::UTF8.GetString($clear) | ConvertFrom-Json).root
        $rootKey | & "$base\php\php.exe" -r '$d=mysqli_init();$d->ssl_set(null,null,$argv[1],null,null);$d->options(MYSQLI_OPT_SSL_VERIFY_SERVER_CERT,true);$d->real_connect("127.0.0.1","root",trim(fgets(STDIN)),null,13316,null,MYSQLI_CLIENT_SSL);$d->query("SHUTDOWN");' "$base\keys\ca.crt"
        if ($LASTEXITCODE -ne 0) {throw 'Local database shutdown failed.'}
    } finally { [Array]::Clear($clear,0,$clear.Length) }
}
