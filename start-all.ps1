# Padosi: start every service with one command (Windows PowerShell).
#
#   powershell -ExecutionPolicy Bypass -File start-all.ps1           # start what isn't running (demo data untouched)
#   powershell -ExecutionPolicy Bypass -File start-all.ps1 -Reset    # ...and reset demo data (do this right before a demo, not while sessions are testing)
#   powershell -ExecutionPolicy Bypass -File start-all.ps1 -Status   # only show health
#
# Each service opens in its own PowerShell window so you can watch its logs.
# Services already listening on their port are left alone.
#
#   Postgres/PostGIS  :5433  docker container padosi-postgis (padosi-ai\backend\docker-compose.yml)
#   Search (Qdrant)   :8001  padosi-ai\search\start.ps1 (Qdrant Cloud via search\.env)
#   LLM agent         :8002  padosi-ai\agent\.venv  uvicorn app:app
#   Node.js backend   :3000  padosi-ai\backend  npm run dev
#   Merchant web      :3100  padosi-ai\merchant-web  npm run dev
param([switch]$Status, [switch]$Reset)

$ErrorActionPreference = "Stop"
$root = Join-Path $PSScriptRoot "padosi-ai"

function Test-Port([int]$port) {
    [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

function Get-Health([string]$url) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 10 $url
        # backend /health answers 200 with "status":"degraded" when Postgres or the agent is down
        if ($r.Content -match '"status"\s*:\s*"degraded"') { return "degraded: $($r.Content)" }
        return "$($r.StatusCode)"
    } catch { return "down" }
}

function Start-ServiceWindow([string]$name, [int]$port, [string]$dir, [string]$command) {
    if (Test-Port $port) { Write-Host ("  {0,-16} :{1}  already running" -f $name, $port); return }
    Write-Host ("  {0,-16} :{1}  starting..." -f $name, $port)
    $full = "`$host.UI.RawUI.WindowTitle = 'Padosi $name :$port'; Set-Location '$dir'; $command"
    Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $full | Out-Null
}

function Wait-Health([string]$name, [string]$url, [int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if ((Get-Health $url) -eq "200") { Write-Host ("  {0,-16} ok" -f $name); return $true }
        Start-Sleep -Seconds 2
    }
    Write-Host ("  {0,-16} NOT healthy after {1}s ({2})" -f $name, $seconds, $url) -ForegroundColor Red
    return $false
}

$checks = @(
    @{ Name = "search";       Url = "http://localhost:8001/health" },
    @{ Name = "agent";        Url = "http://localhost:8002/health" },
    @{ Name = "backend";      Url = "http://localhost:3000/health" },
    @{ Name = "merchant-web"; Url = "http://localhost:3100/" }
)

if ($Status) {
    foreach ($c in $checks) { Write-Host ("  {0,-16} {1}" -f $c.Name, (Get-Health $c.Url)) }
    exit 0
}

function Test-Docker {
    $job = Start-Job { docker info --format "{{.ServerVersion}}" 2>$null; $LASTEXITCODE }
    if (-not (Wait-Job $job -Timeout 10)) { Remove-Job $job -Force; return $false }
    $out = Receive-Job $job; Remove-Job $job
    return ($out | Select-Object -Last 1) -eq 0
}

Write-Host "1/3 database"
if (-not (Test-Docker)) {
    $exe = @("$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe",
             "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $exe) { Write-Host "  Docker Desktop not found. Install or start it, then re-run." -ForegroundColor Red; exit 1 }
    Write-Host "  Docker engine not running, starting Docker Desktop (up to 3 min)..."
    Start-Process $exe
    $deadline = (Get-Date).AddMinutes(3)
    while (-not (Test-Docker)) {
        if ((Get-Date) -gt $deadline) {
            Write-Host "  Docker didn't come up. Check Docker Desktop; if it reports 'remove ...sock: The file cannot be accessed by the system', see README-DEMO.md." -ForegroundColor Red
            exit 1
        }
        Start-Sleep -Seconds 3
    }
}
Push-Location (Join-Path $root "backend")
docker compose up -d --wait db | Out-Null
Pop-Location
Write-Host "  postgres         :5433  up (docker padosi-postgis)"

Write-Host "2/3 services"
Start-ServiceWindow "search"       8001 (Join-Path $root "search")       "powershell -ExecutionPolicy Bypass -File .\start.ps1"
Start-ServiceWindow "agent"        8002 (Join-Path $root "agent")        ".\.venv\Scripts\python -m uvicorn app:app --host 0.0.0.0 --port 8002"
Start-ServiceWindow "backend"      3000 (Join-Path $root "backend")      "npm run dev"
Start-ServiceWindow "merchant-web" 3100 (Join-Path $root "merchant-web") "npm run dev"

Write-Host "3/3 health"
$ok = $true
foreach ($c in $checks) { if (-not (Wait-Health $c.Name $c.Url 90)) { $ok = $false } }

if ($ok -and $Reset) {
    # retry: right after Postgres (re)starts, the backend's pool can fail the first query
    for ($try = 1; $try -le 3; $try++) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Method Post -TimeoutSec 60 -ContentType "application/json" -Body "{}" "http://localhost:3000/demo/reset"
            Write-Host "  demo data reset: $($r.Content)"
            break
        } catch {
            if ($try -eq 3) { Write-Host "  demo reset failed: $($_.Exception.Message)" -ForegroundColor Yellow }
            else { Start-Sleep -Seconds 3 }
        }
    }
}

Write-Host ""
Write-Host "Merchant dashboard: http://localhost:3100"
Write-Host "Backend API:        http://localhost:3000   (phone: adb reverse tcp:3000 tcp:3000)"
if (-not $ok) { exit 1 }
