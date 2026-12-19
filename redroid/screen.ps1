$ErrorActionPreference = 'Stop'
$bin = Join-Path $PSScriptRoot '../scrcpy-win64-v5.1'
$adb = Join-Path $bin 'adb.exe'
$serial = '127.0.0.1:25555'
$tunnel = Start-Process -FilePath 'ssh.exe' -ArgumentList '-N -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -L 127.0.0.1:25555:127.0.0.1:15555 avito-host' -WindowStyle Hidden -PassThru
$connected = $false
try {
    for ($i=0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        if ($tunnel.HasExited) { throw 'SSH tunnel failed. Check port 25555 and ssh avito-host.' }
        if (Test-NetConnection -ComputerName 127.0.0.1 -Port 25555 -InformationLevel Quiet -WarningAction SilentlyContinue) { break }
    }
    if ($tunnel.HasExited) { throw 'SSH tunnel stopped' }
    & $adb connect $serial
    $connected = $true
    if ((& $adb -s $serial get-state) -ne 'device') { throw 'Android is not available via ADB.' }
    & (Join-Path $bin 'scrcpy.exe') -s $serial --no-audio --no-clipboard-autosync --max-fps=30
} finally {
    if ($connected) { & $adb disconnect $serial }
    if (!$tunnel.HasExited) { $tunnel.Kill() }
}
