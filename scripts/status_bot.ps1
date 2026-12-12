# status_bot.ps1 - Show deal-hunter-bot process, PID file, scheduled task, and latest log lines.

[CmdletBinding()]
param(
    [int]$LogTail = 15
)

$ProjectDir = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $ProjectDir "logs\bot.pid"
$TaskName = "DealHunterBot"

Write-Host "=== deal-hunter-bot status ==="

$runningPid = $null
if (Test-Path $PidFile) {
    $stored = (Get-Content $PidFile -Raw).Trim()
    if ($stored -match '^\d+$') {
        $proc = Get-Process -Id ([int]$stored) -ErrorAction SilentlyContinue
        if ($null -ne $proc -and $proc.ProcessName -match 'python') {
            $runningPid = [int]$stored
        }
    }
}

if ($null -ne $runningPid) {
    Write-Host "Process : RUNNING (PID $runningPid)"
}
else {
    Write-Host "Process : STOPPED"
}

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -eq $task) {
    Write-Host "Task    : NOT REGISTERED"
}
else {
    Write-Host "Task    : $($task.State)"
}

$LogDir = Join-Path $ProjectDir "logs"
$latestLog = Get-ChildItem -Path $LogDir -Filter "app_*.log" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1

if ($null -ne $latestLog) {
    Write-Host ""
    Write-Host "--- last $LogTail lines of $($latestLog.Name) ---"
    Get-Content $latestLog.FullName -Tail $LogTail
}
else {
    Write-Host ""
    Write-Host "No app_*.log found in $LogDir yet."
}
