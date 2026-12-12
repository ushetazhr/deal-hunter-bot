# start_bot.ps1 - Start deal-hunter-bot in the background (pythonw, no console).
#
# Duplicate guard: a PID file (logs\bot.pid) is written on start; if the
# recorded process is still alive, this script refuses to launch a second
# instance.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_bot.ps1 [-RegisterTaskScheduler]
#
# -RegisterTaskScheduler also registers "DealHunterBot" in Windows Task
# Scheduler to start at logon (auto-restart on failure).

[CmdletBinding()]
param(
    [switch]$RegisterTaskScheduler
)

$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $PSScriptRoot
$PythonW = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
$MainPy = Join-Path $ProjectDir "main.py"
$LogDir = Join-Path $ProjectDir "logs"
$PidFile = Join-Path $LogDir "bot.pid"

function Get-RunningBotPid {
    if (-not (Test-Path $PidFile)) { return $null }

    $stored = (Get-Content $PidFile -Raw).Trim()
    if ($stored -notmatch '^\d+$') { return $null }

    $pidValue = [int]$stored
    $proc = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
    if ($null -eq $proc) { return $null }
    if ($proc.ProcessName -notmatch 'python') { return $null }
    return $pidValue
}

if (-not (Test-Path $PythonW)) {
    throw "pythonw.exe not found at $PythonW - create the venv first (python -m venv .venv)."
}
if (-not (Test-Path $MainPy)) {
    throw "main.py not found at $MainPy."
}
if (-not (Test-Path (Join-Path $ProjectDir ".env"))) {
    throw ".env not found in $ProjectDir - the bot needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID."
}

$existingPid = Get-RunningBotPid
if ($null -ne $existingPid) {
    Write-Host "Bot already running (PID $existingPid); refusing duplicate start."
    exit 0
}

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Write-Host "Starting deal-hunter-bot..."
$proc = Start-Process -FilePath $PythonW -ArgumentList "`"$MainPy`"" -WorkingDirectory $ProjectDir -PassThru -WindowStyle Hidden
$proc.Id | Set-Content -Path $PidFile -Encoding ascii
Write-Host "Bot started (PID $($proc.Id)). PID file: $PidFile"

if ($RegisterTaskScheduler) {
    $TaskName = "DealHunterBot"
    $action = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$MainPy`"" -WorkingDirectory $ProjectDir
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit 0 `
        -MultipleInstances IgnoreNew

    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Description "Deal Hunter Bot - marketplace deal monitor (pythonw main.py)" | Out-Null
    Write-Host "Task Scheduler task '$TaskName' registered (starts at logon)."
}
