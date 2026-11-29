# Keeps the phone voice path up: adb reverse ports (USB reconnects drop them) and the voice agent on :8022.
# Run:  powershell -ExecutionPolicy Bypass -File padosi-ai\voice\watchdog.ps1
# Checks every 5 s. Restarts the agent only if /health fails 3 times in a row (it never restarts a healthy agent).
$ErrorActionPreference = 'SilentlyContinue'
$device = if ($env:PADOSI_ADB_DEVICE) { $env:PADOSI_ADB_DEVICE } else { '05f3cac00407' }
$ports = 3000, 8022, 8000, 3478
$agentDir = Join-Path $PSScriptRoot '..\agent'
$log = Join-Path $PSScriptRoot 'agent_dev.log'
$fails = 0; $bfails = 0
Write-Host "Padosi voice watchdog: device $device, ports $($ports -join ', '), agent :8022"
while ($true) {
    # 1. adb reverse
    $list = (& adb -s $device reverse --list 2>$null) -join "`n"
    if ($LASTEXITCODE -eq 0) {
        foreach ($p in $ports) {
            if ($list -notmatch "tcp:$p tcp:$p") {
                & adb -s $device reverse "tcp:$p" "tcp:$p" | Out-Null
                Write-Host "$(Get-Date -f HH:mm:ss) re-added adb reverse tcp:$p"
            }
        }
    }
    # 2. agent health
    try {
        Invoke-RestMethod http://127.0.0.1:8022/voice/v1/models -TimeoutSec 4 | Out-Null
        $fails = 0
    } catch {
        $fails++
        if ($fails -ge 3) {
            Write-Host "$(Get-Date -f HH:mm:ss) agent :8022 down, restarting"
            $c = Get-NetTCPConnection -LocalPort 8022 -State Listen
            if ($c) { Stop-Process -Id $c.OwningProcess -Force }
            Start-Process -FilePath (Join-Path $agentDir '.venv\Scripts\python.exe') `
                -ArgumentList '-m', 'uvicorn', 'app:app', '--host', '0.0.0.0', '--port', '8022' `
                -WorkingDirectory $agentDir -WindowStyle Hidden `
                -RedirectStandardOutput $log -RedirectStandardError "$log.err"
            $fails = -12   # give it ~60 s to load before checking again
        }
    }
    # 3. backend :3000 (the voice tools read all payment data from it)
    try {
        Invoke-RestMethod http://127.0.0.1:3000/health -TimeoutSec 4 | Out-Null
        $bfails = 0
    } catch {
        $bfails++
        if ($bfails -ge 3 -and -not (Get-NetTCPConnection -LocalPort 3000 -State Listen)) {
            Write-Host "$(Get-Date -f HH:mm:ss) backend :3000 down, starting it"
            $full = "`$host.UI.RawUI.WindowTitle = 'Padosi backend :3000'; Set-Location '$((Resolve-Path (Join-Path $PSScriptRoot '..\backend')).Path)'; npm run dev"
            Start-Process powershell -ArgumentList '-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $full | Out-Null
            $bfails = -12
        }
    }
    Start-Sleep -Seconds 5
}
