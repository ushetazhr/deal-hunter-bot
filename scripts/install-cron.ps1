# install-cron.ps1 - Register the 5-minute watchdog task (Windows VPS/local).
#
# Registers "DealHunterBotWatchdog" in Task Scheduler: every 5 minutes it
# runs scripts\watchdog.ps1, which starts the bot only if it is not already
# running. This is the Windows equivalent of the Linux cron watchdog in
# deploy\install-cron.sh.
#
# Usage (on the target machine only - this does NOT start the bot now;
# the watchdog trigger fires on its 5-minute schedule):
#   powershell -ExecutionPolicy Bypass -File .\scripts\install-cron.ps1 [-Action Install|Uninstall|Status]
#
# Default action is Install.

[CmdletBinding()]
param(
    [ValidateSet("Install", "Uninstall", "Status")]
    [string]$Action = "Install"
)

$ErrorActionPreference = "Stop"

$TaskName = "DealHunterBotWatchdog"
$ProjectDir = Split-Path -Parent $PSScriptRoot
$WatchdogPs1 = Join-Path $PSScriptRoot "watchdog.ps1"
$PowerShellExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"

function Install-WatchdogTask {
    if (-not (Test-Path $WatchdogPs1)) {
        throw "watchdog.ps1 not found at $WatchdogPs1"
    }
    $args = "-NoProfile -ExecutionPolicy Bypass -File `"$WatchdogPs1`""
    $action = New-ScheduledTaskAction -Execute $PowerShellExe -Argument $args -WorkingDirectory $ProjectDir
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 2) `
        -MultipleInstances IgnoreNew

    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Description "Deal Hunter Bot watchdog - every 5 min, starts bot if down" | Out-Null

    Write-Host "Watchdog task '$TaskName' registered (every 5 minutes). Bot NOT started now."
    Write-Host "Check: powershell -ExecutionPolicy Bypass -File .\scripts\install-cron.ps1 -Action Status"
}

function Uninstall-WatchdogTask {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Watchdog task '$TaskName' removed."
    }
    else {
        Write-Host "Watchdog task '$TaskName' was not registered."
    }
}

function Show-WatchdogStatus {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Host "Watchdog task '$TaskName': NOT REGISTERED"
        return
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "Watchdog task '$TaskName': $($task.State)"
    Write-Host "  Last run : $($info.LastRunTime) / $($info.LastTaskResult)"
    Write-Host "  Next run : $($info.NextRunTime)"
}

switch ($Action) {
    "Install"   { Install-WatchdogTask }
    "Uninstall" { Uninstall-WatchdogTask }
    "Status"    { Show-WatchdogStatus }
}
