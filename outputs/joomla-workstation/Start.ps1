$ErrorActionPreference = 'Stop'
$privatePath = Join-Path $PSScriptRoot '.local'
if (!(Test-Path -LiteralPath "$privatePath\www\configuration.php")) {throw 'Configure the independent site first.'}
if (!(Get-NetTCPConnection -LocalPort 13316 -State Listen -ErrorAction SilentlyContinue)) {
    $database = Start-Process -WindowStyle Hidden -PassThru -FilePath "$privatePath\maria\bin\mariadbd.exe" -WorkingDirectory $privatePath -ArgumentList @("--defaults-file=""$privatePath\db.ini""","--console") -RedirectStandardOutput "$privatePath\logs\db-out.log" -RedirectStandardError "$privatePath\logs\db-err.log"
    for ($i=0; $i -lt 24; $i++) {
        if ($database.HasExited) {throw 'The private database did not start. Check its local log.'}
        if (Get-NetTCPConnection -State Listen -LocalPort 13316 -ErrorAction SilentlyContinue) {break}
        Start-Sleep -Milliseconds 500
    }
}
$databasePort = Get-NetTCPConnection -LocalPort 13316 -State Listen -ErrorAction Stop
if ((Get-Process -Id $databasePort.OwningProcess).Path -ne "$privatePath\maria\bin\mariadbd.exe") {throw 'Unexpected database process.'}
if (!(Get-NetTCPConnection -LocalPort 8443 -State Listen -ErrorAction SilentlyContinue)) {
    $server = Start-Process -WindowStyle Hidden -PassThru -FilePath (Get-Command node.exe).Source -WorkingDirectory $PSScriptRoot -ArgumentList @('server.cjs') -RedirectStandardOutput "$privatePath\logs\web.log" -RedirectStandardError "$privatePath\logs\web-error.log"
    $server.Id | Set-Content -LiteralPath "$privatePath\web.pid"
    for ($i=0; $i -lt 45; $i++) {
        if ($server.HasExited) {throw 'The local server stopped. Check the private web error log.'}
        if (Get-NetTCPConnection -LocalPort 8443 -State Listen -ErrorAction SilentlyContinue) {break}
        Start-Sleep -Milliseconds 500
    }
}
$webPort = Get-NetTCPConnection -State Listen -LocalPort 8443 -ErrorAction Stop
if ($webPort.LocalAddress -ne '127.0.0.1' -or $webPort.OwningProcess -ne [int](Get-Content -LiteralPath "$privatePath\web.pid")) {throw 'Unexpected HTTPS listener.'}
Write-Output 'https://127.0.0.1:8443/'
