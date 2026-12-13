#!/usr/bin/env bash
# Install the deal-hunter systemd service on the VPS.
#
# Usage (run on the VPS, from the bot checkout):
#   sudo bash deploy/install-systemd.sh [BOT_DIR] [BOT_USER]
#
# Defaults: BOT_DIR = current checkout dir, BOT_USER = $SUDO_USER or whoami.
# Edits the unit template in place (sed) then installs it as
# /etc/systemd/system/deal-hunter.service, daemon-reloads and ENABLES it
# (starts at boot) WITHOUT starting it now. Start with:
#   sudo systemctl start deal-hunter
set -euo pipefail

BOT_DIR="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
BOT_USER="${2:-${SUDO_USER:-$(whoami)}}"
UNIT_SRC="$BOT_DIR/deploy/systemd/deal-hunter.service"
UNIT_DST="/etc/systemd/system/deal-hunter.service"

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: run with sudo (needs to write $UNIT_DST and systemctl)." >&2
  exit 1
fi
if [ ! -f "$UNIT_SRC" ]; then
  echo "ERROR: unit template not found: $UNIT_SRC" >&2
  exit 1
fi
if [ ! -x "$BOT_DIR/.venv/bin/python" ]; then
  echo "ERROR: venv python not found/executable: $BOT_DIR/.venv/bin/python" >&2
  echo "       Create it first: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi
if [ ! -f "$BOT_DIR/.env" ]; then
  echo "ERROR: .env not found in $BOT_DIR (needs TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID)" >&2
  exit 1
fi

TMP="$(mktemp)"
# Placeholder values in the template are /opt/deal-hunter-bot and dealhunter.
sed -e "s|/opt/deal-hunter-bot|$BOT_DIR|g" -e "s|^User=dealhunter$|User=$BOT_USER|" \
    -e "s|^Group=dealhunter$|Group=$BOT_USER|" "$UNIT_SRC" > "$TMP"

install -m 0644 "$TMP" "$UNIT_DST"
rm -f "$TMP"
systemctl daemon-reload
systemctl enable deal-hunter.service

echo "Installed + enabled (starts at boot): $UNIT_DST"
echo "  Bot dir : $BOT_DIR"
echo "  Bot user: $BOT_USER"
echo "Not started now. Start it with:"
echo "  sudo systemctl start deal-hunter"
echo "Logs: journalctl -u deal-hunter -f"
