#!/usr/bin/env bash
# Send ONE Telegram reminder to the owner (the agenda is AGENDA-VPS.md). Used by dated lines in deploy/vps/crontab.
#   bash scripts/remind.sh "text"          # silent no-op when Telegram is not configured
set -u
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .env ] && { set -a; . ./.env; set +a; }
msg="${1:-}"
[ -n "$msg" ] || { echo 'usage: remind.sh "text"'; exit 2; }
[ -n "${VG_TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${VG_TELEGRAM_CHAT_ID:-}" ] || { echo "Telegram not configured: nothing sent"; exit 0; }
curl -s -m 15 "https://api.telegram.org/bot${VG_TELEGRAM_BOT_TOKEN}/sendMessage" \
  --data-urlencode "chat_id=${VG_TELEGRAM_CHAT_ID}" --data-urlencode "text=🔔 Agenda VPS: ${msg}" >/dev/null 2>&1 || true
echo "reminder sent: ${msg}"
