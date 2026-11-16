#!/usr/bin/env bash
# Vektor Gauss 4-hour EOD progress monitor.
#
# Cron: 0 */4 * * *  (every 4 hours)
# Tails the last 25 lines of $VG_HOME/eod.log, extracts the run markers, and
# sends a compact progress summary to Telegram. Fails visible: any curl error
# is reported to the monitor log (no silent swallowing), and the whole script
# uses `|| true` only so a send failure never aborts the cron job.
#
# Safety: keep running under `set -u` (no `set -e`); a failed step must be
# visible, never silently swallowed.
set -u

VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
EOD_LOG="${VG_EOD_LOG:-$VG_HOME/eod.log}"
LOCK="${VG_EOD_MONITOR_LOCK:-/tmp/vg_eod_monitor.lock}"
TG_TOKEN="${VG_TELEGRAM_BOT_TOKEN:-}"
TG_CHAT_ID="${VG_TELEGRAM_CHAT_ID:-}"
PARSE_MODE="plain"   # digest HTML fallback fix: plain avoids Telegram parse errors

# Do not run while the EOD window holds the lock (race with eod.sh itself).
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "$(date -Is) monitor: another instance holds the lock; skip"
  exit 0
fi

# --- pick markers the monitor actually reacts to ---------------------------
MARKERS="✅|⚠️|🔴|👉|EOD|compute \(pass [12]\)|Gerbang kualitas|after-EOD|status|relay"
# --- tail the last N lines; -n +1 starts at line 1, so -25 gives 25 lines
TAIL_LINES="${VG_EOD_MONITOR_LINES:-25}"

# --- build the summary text -------------------------------------------------
SUMMARY=$(tail -n "$TAIL_LINES" "$EOD_LOG" 2>/dev/null | grep -E "$MARKERS" || true)

if [ -z "$SUMMARY" ]; then
  SUMMARY="(tidak ada marker di eod.log selama 4 jam — EOD mungkin belum dimulai atau log kosong)"
fi

BODY=$(cat <<EOF
🔍 Vektor Gauss Lanjutan 4 Jam

$(printf '%s\n' "$SUMMARY" | sed 's/^/  /')

$(date -Is) — ini adalah ringkasan progress EOD.
EOF
)

# --- post to Telegram (curl only; no new Telegram code in eod.sh) -----------
send_progress() {
  if [ -z "$TG_TOKEN" ] || [ -z "$TG_CHAT_ID" ]; then
    echo "$(date -Is) monitor: token/chat-id belum diset; ringkasan masuk ke $EOD_LOG.tmp"
    echo "$BODY" >> "$EOD_LOG.progress"
    return 0
  fi
  local rc
  rc=0
  curl -s -m 15 "https://api.telegram.org/bot${TG_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${TG_CHAT_ID}" \
    --data-urlencode "text=${BODY}" \
    --data-urlencode "parse_mode=${PARSE_MODE}" \
    >/dev/null 2>"$EOD_LOG.curl_err" || rc=$?
  if [ $rc -ne 0 ]; then
    echo "$(date -Is) monitor: sendMessage gagal (rc=$rc): $(cat "$EOD_LOG.curl_err" 2>/dev/null)" >&2
    return 1
  fi
  return 0
}

if ! send_progress; then
  # Fail visible: log the failure to the monitor log; never stop the cron job.
  echo "$(date -Is) monitor: progress ringkasan gagal dikirim ke Telegram" >> "$EOD_LOG" 2>/dev/null || true
  exit 1
fi

exit 0
