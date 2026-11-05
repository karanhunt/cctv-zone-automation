# P6.3 — Register the vision worker to start at PC boot (no login needed) and restart on crash.
# Run once in an ADMIN PowerShell:   powershell -ExecutionPolicy Bypass -File vision\service\install_task.ps1
# Remove:                             Unregister-ScheduledTask -TaskName "CCTV Vision Worker" -Confirm:$false
#
# Before installing: vision\.venv exists with requirements.txt installed, vision\.env is filled in,
# vision\zones.json is calibrated, and `python main.py` works by hand.

#Requires -RunAsAdministrator
$taskName = "CCTV Vision Worker"
$runner = Join-Path $PSScriptRoot "run_worker.ps1"

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runner`""
$trigger = New-ScheduledTaskTrigger -AtStartup
# SYSTEM account: runs without anyone logged in (T18).
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings -Force | Out-Null
Write-Host "Registered '$taskName'. Start it now with:  Start-ScheduledTask -TaskName '$taskName'"

# The worker must keep running: stop the PC from sleeping on mains power.
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
Write-Host "PC sleep/hibernate on AC power disabled."
