#!/usr/bin/env bash
# Every 10 minutes (deploy/vps/crontab): when the EOD of the last session ran without the home relay (no IDX price rows) and the relay
# is connected now, run the EOD again. Silent when there is nothing to do, except that it leaves a trace in its log:
#   - once an hour while a session is missing its IDX prices and the relay is still down ("relay still down"),
#   - once per session when the relay is back only AFTER the rerun hours (a Telegram note; it does NOT rerun, see below).
#
# Reruns start only 19:00-22:59 (the day's own session) or 00:30-06:59 (yesterday's): the frozen signals count for the forward test when
# captured before 08:00 the next day (observation mode, AGENTS.md section 8), and nothing may start close to the 00:10 feed backfill (one
# feed job at a time, AGENTS.md 3). From 07:00 to 18:29 a missing session is only reported; running it then is the owner's decision.
#
#   VG_EOD_RETRY_MAX  attempts per session (default 2): IDX refusing for another reason must not loop all night
#   VG_NOW, VG_EOD_SCRIPT, VG_EOD_LOG, VG_STATE_DIR, VG_BUSY_PATTERN  overrides used by the tests
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VG_HOME="${VG_HOME:-$(dirname "$HERE")}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
ENVF="${VG_ENV_FILE:-.env}"
[ -f "$ENVF" ] && { set -a; . "./$ENVF"; set +a; }
. "$HERE/_relay.sh"

NOW="${VG_NOW:-now}"
HM=$((10#$(TZ=Asia/Jakarta date -d "$NOW" +%H%M)))
MIN=$((10#$(TZ=Asia/Jakarta date -d "$NOW" +%M)))
TODAY=$(TZ=Asia/Jakarta date -d "$NOW" +%F)
MODE=run
if [ "$HM" -ge 1900 ] && [ "$HM" -lt 2300 ]; then DAY="$TODAY"
elif [ "$HM" -ge 30 ] && [ "$HM" -lt 700 ]; then DAY=$(date -d "$TODAY -1 day" +%F)
elif [ "$HM" -ge 700 ] && [ "$HM" -lt 1830 ]; then DAY=$(date -d "$TODAY -1 day" +%F); MODE=late   # report only
else exit 0
fi

[ -n "${VG_IDX_PROXY:-}" ] || exit 0
vg is-trading-day --date "$DAY" >/dev/null || exit 0
flock -n "${VG_LOCK:-/tmp/vg-eod.lock}" true || exit 0                                       # the EOD itself is still running
pgrep -f "${VG_BUSY_PATTERN:-bin/vg (broker-deep|broker-illiquid|collect-)}" >/dev/null && exit 0   # another job is using the feed or IDX
vg idx-price-stored --date "$DAY" >/dev/null
case $? in
  0) exit 0 ;;                                  # that session has its IDX prices: nothing to repair
  3) ;;                                         # missing: go on
  *) echo "$(date -Is) idx-price-stored failed for $DAY; not retrying"; exit 1 ;;
esac

STATE="${VG_STATE_DIR:-$HOME/.cache/vg}"
mkdir -p "$STATE"
if ! relay_up; then
  [ "$MODE" = run ] && [ "$MIN" -lt 10 ] && echo "$(date -Is) relay still down: $DAY has no IDX prices (reruns start 19:00-22:59 and 00:30-06:59 once the relay connects)"
  exit 0
fi
if [ "$MODE" = late ]; then   # the relay is up, but the rerun hours are over: say so once and leave the decision to the owner
  LATE="$STATE/eod-retry-late-$DAY"
  [ -e "$LATE" ] && exit 0
  date -Is > "$LATE"
  echo "$(date -Is) relay is up but $DAY has no IDX prices and the rerun hours are over: not running"
  notify "ℹ️ Vektor Gauss: relay tersambung, tetapi EOD $DAY belum punya harga IDX dan jendela ulang otomatis sudah lewat (sinyal beku harus sebelum 08:00). Ambil ulang hanya bila Anda minta."
  exit 0
fi
MARK="$STATE/eod-retry-$DAY"
[ "$(cat "$MARK" 2>/dev/null | wc -l)" -lt "${VG_EOD_RETRY_MAX:-2}" ] || exit 0
date -Is >> "$MARK"

echo "$(date -Is) relay is up and $DAY has no IDX prices: running the EOD again (log: ${VG_EOD_LOG:-$HOME/eod.log})"
notify "🔁 Vektor Gauss: relay tersambung, EOD $DAY diulang otomatis."
VG_EOD_RERUN_FOR="$DAY" VG_EOD_FORCE=1 VG_RELAY_WAIT_MINUTES=0 bash "${VG_EOD_SCRIPT:-$VG_HOME/scripts/eod.sh}" >> "${VG_EOD_LOG:-$HOME/eod.log}" 2>&1
echo "$(date -Is) rerun for $DAY ended with exit $?"
