# P6.3 — Keeps the vision worker running: restarts it 5 s after it exits or crashes.
# Started at boot by the scheduled task from install_task.ps1. Logs: vision\logs\
$ErrorActionPreference = "Continue"
$visionDir = Split-Path -Parent $PSScriptRoot
$python = Join-Path $visionDir ".venv\Scripts\python.exe"
$logDir = Join-Path $visionDir "logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$supervisorLog = Join-Path $logDir "supervisor.log"

Set-Location $visionDir
while ($true) {
    Add-Content -Path $supervisorLog -Value "$(Get-Date -Format s) starting worker"
    & $python main.py
    Add-Content -Path $supervisorLog -Value "$(Get-Date -Format s) worker exited with code $LASTEXITCODE; restarting in 5 s"
    Start-Sleep -Seconds 5
}
