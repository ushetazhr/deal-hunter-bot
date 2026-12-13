# watchdog.ps1 - Ensure deal-hunter-bot is alive (Windows cron equivalent).
#
# Called every 5 minutes by the "DealHunterBotWatchdog" scheduled task
# (registered by scripts\install-cron.ps1). If no process for this repo's
# main.py is running, it starts the bot detached via start_bot.ps1 and
# logs the restart to logs\watchdog.log. Harmless alongside the
# setup_autostart.ps1 task: a running bot is detected and left alone.
#
# Manual run:
#   powershell -ExecutionPolicy Bypass -File .\scripts\watchdog.ps1

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$ProjectDir = Split-Path -Parent $PSScriptRoot
$MainPy = Join-Path $ProjectDir 'main.py'
$LogDir = Join-Path $ProjectDir 'logs'
$WatchdogLog = Join-Path $LogDir 'watchdog.log'
$PidFile = Join-Path $LogDir 'bot.pid'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Write-WatchdogLog {
    param([string]$Message)
    $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Add-Content -Path $WatchdogLog -Value "$ts watchdog: $Message"
}

# 1) PID file points at a live python running this repo's main.py?
if (Test-Path $PidFile) {
    $stored = (Get-Content $PidFile -Raw).Trim()
    if ($stored -match '^\d+$') {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $stored" -ErrorAction SilentlyContinue
        if ($null -ne $proc -and [string]$proc.CommandLine -match [regex]::Escape($MainPy)) {
            exit 0
        }
    }
}

# 2) Any process running this repo's main.py (task-scheduler launched)?
$found = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { [string]$_.CommandLine -match [regex]::Escape($MainPy) }
if ($found) { exit 0 }

# 3) Not running -> start detached via the canonical launcher.
Write-WatchdogLog 'bot not running, starting via start_bot.ps1'
& powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'start_bot.ps1') | Out-Null
Write-WatchdogLog 'start requested'
