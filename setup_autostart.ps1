# setup_autostart.ps1 - Persistent background runner for deal-hunter-bot.
#
# Registers a Windows Task Scheduler task that launches
# .venv\Scripts\pythonw.exe main.py from this project directory.
# Task runs at startup (and logon), auto-restarts on failure, and keeps
# running until stopped via -Action Stop/Restart.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\setup_autostart.ps1 [-Action Install|Start|Stop|Restart|Status|Uninstall]
#
# Default action is Install (register + start).

[CmdletBinding()]
param(
    [ValidateSet("Install", "Start", "Stop", "Restart", "Status", "Uninstall")]
    [string]$Action = "Install"
)

$ErrorActionPreference = "Stop"

$TaskName = "DealHunterBot"
$ProjectDir = $PSScriptRoot
$PythonW = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
$MainPy = Join-Path $ProjectDir "main.py"

function Assert-Prerequisites {
    if (-not (Test-Path $PythonW)) {
        throw "pythonw.exe not found at $PythonW - create the venv first (python -m venv .venv)."
    }
    if (-not (Test-Path $MainPy)) {
        throw "main.py not found at $MainPy."
    }
    if (-not (Test-Path (Join-Path $ProjectDir ".env"))) {
        throw ".env not found in $ProjectDir - the bot needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID."
    }
}

function Install-Task {
    Assert-Prerequisites

    # Quote the script path: an unquoted spaced path (e.g. under
    # "<user-profile>\...") would be split by Task Scheduler.
    $action = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$MainPy`"" -WorkingDirectory $ProjectDir
    # AtStartup = boot (even before any logon); AtLogOn covers the normal
    # user session. MultipleInstances IgnoreNew prevents a duplicate if
    # both triggers fire close together. NOTE: AtStartup runs as SYSTEM,
    # so the bot's file access (DB/logs/browser profiles) uses the system
    # profile - for the per-user interactive profile, prefer AtLogOn only
    # and remove the AtStartup trigger below.
    $triggers = @(
        (New-ScheduledTaskTrigger -AtStartup),
        (New-ScheduledTaskTrigger -AtLogOn)
    )
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit 0 `
        -MultipleInstances IgnoreNew

    # Re-register cleanly if the task already exists.
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $triggers `
        -Settings $settings `
        -Description "Deal Hunter Bot - marketplace deal monitor (pythonw main.py)" | Out-Null

    Write-Host "Task '$TaskName' registered (runs at startup/logon, auto-restarts on failure)."
    Start-Task
}

function Start-Task {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        throw "Task '$TaskName' is not registered. Run with -Action Install first."
    }
    if ($task.State -ne "Running") {
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "Task '$TaskName' started."
    }
    else {
        Write-Host "Task '$TaskName' is already running."
    }
}

function Stop-Task {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Host "Task '$TaskName' is not registered; nothing to stop."
        return
    }
    if ($task.State -eq "Running") {
        Stop-ScheduledTask -TaskName $TaskName
        Write-Host "Task '$TaskName' stopped."
    }
    else {
        Write-Host "Task '$TaskName' is not running (state: $($task.State))."
    }
}

function Restart-Task {
    Stop-Task
    Start-Sleep -Seconds 2
    Start-Task
}

function Show-Status {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Host "Task '$TaskName': NOT REGISTERED"
        return
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "Task '$TaskName': $($task.State)"
    Write-Host "  Last run result : $($info.LastRunTime) / $($info.LastTaskResult)"
    Write-Host "  Next run        : $($info.NextRunTime)"
}

function Uninstall-Task {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Task '$TaskName' removed."
    }
    else {
        Write-Host "Task '$TaskName' was not registered."
    }
}

switch ($Action) {
    "Install"   { Install-Task }
    "Start"     { Start-Task }
    "Stop"      { Stop-Task }
    "Restart"   { Restart-Task }
    "Status"    { Show-Status }
    "Uninstall" { Uninstall-Task }
}
