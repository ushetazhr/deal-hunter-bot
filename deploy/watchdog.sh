#!/usr/bin/env bash
# Watchdog fallback for the VPS: ensure the bot process is alive.
# Works with systemd, PM2 or nohup runners - it only checks process state.
#
# Install (BOT_DIR defaults to this checkout):
#   crontab -e
#   */5 * * * * /opt/deal-hunter-bot/deploy/watchdog.sh >/dev/null 2>&1
# or: bash deploy/install-cron.sh
#
# Behaviour: if no `main.py` process for this BOT_DIR is running, it starts
# the bot detached (nohup, venv python) and logs the restart. If the bot
# is managed by systemd/PM2, prefer those restart policies and skip cron,
# or keep cron as a last-resort safety net (harmless: it detects the
# running process and exits).
set -u

BOT_DIR="${BOT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
PY="$BOT_DIR/.venv/bin/python"
MAIN="$BOT_DIR/main.py"
LOG_DIR="$BOT_DIR/logs"
STATE="$LOG_DIR/watchdog.log"
mkdir -p "$LOG_DIR"

ts() { date '+%Y-%m-%d %H:%M:%S'; }

# Already running? pgrep matches the main.py path in the command line.
if pgrep -f "$MAIN" >/dev/null 2>&1; then
  exit 0
fi

echo "$(ts) watchdog: bot not running, starting…" >> "$STATE"
if [ ! -x "$PY" ]; then
  echo "$(ts) watchdog: venv python missing at $PY, cannot start." >> "$STATE"
  exit 1
fi
cd "$BOT_DIR" || exit 1
nohup "$PY" "$MAIN" >>"$LOG_DIR/watchdog_stdout.log" 2>&1 &
echo "$(ts) watchdog: started (pid $!)" >> "$STATE"
