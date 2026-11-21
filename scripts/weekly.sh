#!/usr/bin/env bash
# Vektor Gauss weekly jobs, Sunday evening (they used to ride on the Sunday EOD, which is now skipped: the exchange is closed).
# Database only: no IDX, no home relay, no feed quota. Run by cron on the VPS (deploy/vps/crontab) / by hand.
#   VG_HOME   repo checkout with .venv + .env (default: parent of this script)
#   VG_LOCK   flock path (default: /tmp/vg-weekly.lock)
set -u
. "$(dirname "${BASH_SOURCE[0]}")/_detach.sh"
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
[ -f .env ] && { set -a; . ./.env; set +a; }
exec 9>"${VG_LOCK:-/tmp/vg-weekly.lock}"
flock -n 9 || { echo "$(date -Is) another weekly run holds the lock; skip"; exit 0; }

echo "===================== WEEKLY $(date -Is) ====================="
echo "-- backup if due (encrypted pg_dump + new raw files -> GitHub Releases; also tried every morning by status.sh) --"
# Restore-check disk margin on this host (21 Nov 2026): ~18 GB free for a ~10 GB database, so the default 8 GB margin would skip every check.
# 5 GB still leaves room for the WAL (max_wal_size 1 GB, no archiving, no slots) while the scratch copy is restored, and nothing else runs on a
# Sunday evening. Used by the backup's own check below and by --pending. Only restore_check.sh reads it.
export VG_RESTORE_MIN_FREE_GB="${VG_RESTORE_MIN_FREE_GB:-5}"
bash "$VG_HOME/scripts/backup.sh" --if-due || true
echo "-- restore check of a dump the morning backup parked during the market hours (no-op when none; ~/restore_check.log) --"
if bash "$VG_HOME/scripts/restore_check.sh" --pending; then
  :
else
  echo "restore check FAILED or skipped (see ~/restore_check.log; status shows it under 'backup restore check')"
fi
echo "-- refresh the stop/target test shown at /risk-test (~10-15 min since the 13 Nov 2026 audit: exit kinds, MAE/MFE, inference; bounded, best-effort) --"
nice -n 10 timeout 2400 vg risk-eval --save > /dev/null || echo "risk-eval FAILED or timed out (the page keeps the previous snapshot)"
echo "-- refresh the edge analysis shown at /research (~5 min since the 13 Nov 2026 audit: sector + momentum adjusted edge on indexed temp tables; bounded, best-effort) --"
nice -n 10 timeout 2400 vg research --save > /dev/null || echo "research FAILED or timed out (the page keeps the previous snapshot)"
echo "-- refresh the retail-flow test shown at /retail-flow (~2 min; the /retail-flow rule through the same research machinery, 17 Nov 2026) --"
nice -n 10 timeout 1800 vg research-retail --save > /dev/null || echo "research-retail FAILED or timed out (the page keeps the previous snapshot)"
echo "----- done $(date -Is) -----"
