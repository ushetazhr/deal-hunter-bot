# stop_bot.ps1 - Stop the deal-hunter-bot background process tree.
# Reads logs\bot.pid and kills the whole descendant tree (pythonw -> Playwright
# node driver -> chrome-headless-shell) so no orphan browser is left behind,
# plus the scheduled task if present.

[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $ProjectDir "logs\bot.pid"
$TaskName = "DealHunterBot"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -ne $task -and $task.State -eq "Running") {
    Stop-ScheduledTask -TaskName $TaskName
    Write-Host "Scheduled task '$TaskName' stopped."
}

if (-not (Test-Path $PidFile)) {
    Write-Host "No PID file found ($PidFile); bot is not tracked as running."
    exit 0
}

$stored = (Get-Content $PidFile -Raw).Trim()
if ($stored -notmatch '^\d+$') {
    Write-Host "PID file is invalid; removing it."
    Remove-Item $PidFile -Force
    exit 0
}

function Get-DescendantPids {
    param([int]$RootPid)
    $all = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue
    $byParent = @{}
    foreach ($p in $all) {
        $k = [int]$p.ParentProcessId
        if (-not $byParent.ContainsKey($k)) { $byParent[$k] = @() }
        $byParent[$k] += [int]$p.ProcessId
    }
    $collected = @()
    $queue = New-Object System.Collections.Generic.Queue[int]
    $queue.Enqueue($RootPid)
    while ($queue.Count -gt 0) {
        $current = $queue.Dequeue()
        if ($byParent.ContainsKey($current)) {
            foreach ($child in $byParent[$current]) {
                $collected += $child
                $queue.Enqueue($child)
            }
        }
    }
    return $collected
}

$pidValue = [int]$stored
$proc = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
if ($null -eq $proc) {
    Write-Host "Process $pidValue is not running; removing stale PID file."
    Remove-Item $PidFile -Force
    exit 0
}

$targets = @(Get-DescendantPids -RootPid $pidValue) + @($pidValue)
foreach ($targetPid in ($targets | Select-Object -Unique)) {
    Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
}
Write-Host "Bot stopped (PID $pidValue, tree of $($targets.Count) process(es))."
Remove-Item $PidFile -Force
