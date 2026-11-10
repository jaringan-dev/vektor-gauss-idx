#!/usr/bin/env bash
# Daily status report to Telegram (morning). Run by a Windows scheduled task, independent of the EOD script, so it can also tell you
# when the EOD did NOT run. Optionally pings an external dead-man's-switch so you hear about it when the whole PC is off:
#   VG_STATUS_HEALTHCHECK_URL  healthchecks.io ping URL for this task (optional; see README "Uptime monitoring")
set -u
. "$(dirname "${BASH_SOURCE[0]}")/_detach.sh"   # survive the task window being closed (PR #1, 8 Nov EOD)
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .env ] && { set -a; . ./.env; set +a; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
vg status --telegram --kind "${1:-morning}"
rc=$?
if [ -n "${VG_STATUS_HEALTHCHECK_URL:-}" ]; then
  curl -fsS -m 10 --retry 2 "$VG_STATUS_HEALTHCHECK_URL" >/dev/null 2>&1 || true
fi
# Weekly encrypted backup, independent of the EOD (10 Nov 2026: the 8 Nov EOD died before its Sunday block, so no backup that week).
# --if-due makes it a no-op on most mornings; after the status message so a long upload never delays it. Never changes the exit code.
if [ "${1:-morning}" = "morning" ]; then
  bash "$VG_HOME/scripts/backup.sh" --if-due >> "$VG_HOME/backup.log" 2>&1 || true
fi
exit $rc
