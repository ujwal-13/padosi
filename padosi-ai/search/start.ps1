# Start the Padosi search service on :8001 (Windows PowerShell). Run from anywhere:
#   powershell -ExecutionPolicy Bypass -File padosi-ai\search\start.ps1
# Uses padosi-ai\search\.env (Qdrant Cloud by default). Add -Local to use the docker Qdrant instead.
param([switch]$Local, [switch]$Ingest)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if ($Local) {
    docker compose up -d | Out-Null
    $env:QDRANT_URL = "http://localhost:6333"
    $env:QDRANT_API_KEY_FILE = ""
}
if ($Ingest) { python ingest.py }
$busy = Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue
if ($busy) { Write-Host "port 8001 already in use (PID $($busy.OwningProcess)) - search is probably running"; exit 0 }
Write-Host "starting search on http://localhost:8001 ..."
python -m uvicorn app:app --host 0.0.0.0 --port 8001
