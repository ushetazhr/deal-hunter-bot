#!/usr/bin/env bash
# Install cron watchdog (every 5 min) + daily logrotate for deal-hunter-bot.
# Usage: bash deploy/install-cron.sh [BOT_DIR]
# Idempotent: replaces any previous deal-hunter lines in the crontab.
set -euo pipefail

BOT_DIR="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
WATCHDOG="$BOT_DIR/deploy/watchdog.sh"
LOGROTATE_SRC="$BOT_DIR/deploy/logrotate/deal-hunter"
LOGROTATE_DST="/etc/logrotate.d/deal-hunter"

chmod +x "$WATCHDOG" 2>/dev/null || true
if [ -f "$LOGROTATE_SRC" ]; then
  sed "s|/opt/deal-hunter-bot|$BOT_DIR|g" "$LOGROTATE_SRC" > /tmp/.deal-hunter-logrotate.tmp
  dest_dir="$(dirname "$LOGROTATE_DST")"
  if [ -w "$dest_dir" ] || [ "$(id -u)" -eq 0 ]; then
    cp /tmp/.deal-hunter-logrotate.tmp "$LOGROTATE_DST"
    echo "logrotate installed: $LOGROTATE_DST"
  else
    echo "logrotate skipped (no write access to $dest_dir); install manually:"
    echo "  sudo cp /tmp/.deal-hunter-logrotate.tmp $LOGROTATE_DST"
  fi
  rm -f /tmp/.deal-hunter-logrotate.tmp
fi

CRON_LINE="*/5 * * * * $WATCHDOG >>/dev/null 2>&1  # deal-hunter-watchdog"
( crontab -l 2>/dev/null | grep -v 'deal-hunter-watchdog' || true; echo "$CRON_LINE" ) | crontab -

echo "cron watchdog installed (every 5 min):"
echo "  $CRON_LINE"
echo "Check with: crontab -l ; tail of $BOT_DIR/logs/watchdog.log"
