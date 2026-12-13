# stop_bot.ps1 - Stop the deal-hunter-bot background process tree.
# Reads logs\bot.pid and kills the whole descendant tree (pythonw -> Playwright
# node driver -> chrome-headless-shell) so no orphan browser is left behind,
# plus the scheduled task if present.

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

# --- Safety: verify the recorded PID really is THIS bot before killing ---
# A stale logs\bot.pid must never cause us to kill an unrelated python
# process whose PID was reused (TESTER-11 M-7). We require the command line
# to reference this repo's main.py.
function Test-IsDealHunterBot {
    param([int]$ProcessId)
    try {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction Stop
    } catch {
        return $false
    }
    if ($null -eq $proc) { return $false }
    $exePath = [string]$proc.ExecutablePath
    if ([string]::IsNullOrEmpty($exePath)) { $exePath = '' }
    $name = [System.IO.Path]::GetFileName($exePath)
    if ($name -notin @('python.exe', 'pythonw.exe', 'python3.exe', '')) {
        # pythonw3.13.exe / any python* variant is fine; anything else is not.
        if ($name -notlike 'python*') { return $false }
    }
    $cmd = [string]$proc.CommandLine
    if ($cmd -notmatch 'main\.py') { return $false }
    # Verify the script path belongs to this repo. $PSScriptRoot is unreliable
    # from git-bash launchers (may be empty or MSYS-style), so compare the
    # repo's main.py path (native + MSYS forms) against the command line.
    $repoDir = Split-Path -Parent $PSScriptRoot
    if ([string]::IsNullOrEmpty($repoDir)) {
        $repoDir = Join-Path (Get-Location).Path '20261212_deal-hunter-bot'
    }
    $mainPyNative = Join-Path $repoDir 'main.py'
    $mainPyMsys = $mainPyNative -replace '^([a-zA-Z]):', '/$1'
    $mainPyMsys = $mainPyMsys -replace '\\', '/'
    return ($cmd -match [regex]::Escape($mainPyNative)) -or ($cmd -match [regex]::Escape($mainPyMsys))
}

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

# Safety gate (M-7): refuse to kill when the recorded PID is not verified
# as this bot (stale PID file / PID reuse). The bot is left untouched and
# the PID file is removed so a later start is not blocked by a phantom.
if (-not (Test-IsDealHunterBot -ProcessId $pidValue)) {
    Write-Warning "PID $pidValue does not look like this bot (command line check failed); NOT killing it. Removing stale PID file."
    Remove-Item $PidFile -Force
    exit 0
}

$targets = @(Get-DescendantPids -RootPid $pidValue) + @($pidValue)
foreach ($targetPid in ($targets | Select-Object -Unique)) {
    Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
}
Write-Host "Bot stopped (PID $pidValue, tree of $($targets.Count) process(es))."
Remove-Item $PidFile -Force
