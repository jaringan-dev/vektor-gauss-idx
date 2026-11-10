#!/usr/bin/env bash
# K7 nightly chunk: fill broker history (2023-01 .. 2026-06) newest -> oldest, VG_DEEP_BUDGET feed calls per run (default 15,000; the API allows what the plan says per day, EOD needs ~2k), then compute the filled
# days. Resumable and idempotent: run it every night (just after the 00:00 quota reset) until `vg broker-deep --plan` says nothing
# is left. It uses its own budget, so the 19:15 EOD (~1,000 calls) is never starved. Logs to ~/deep_backfill.log.
#   VG_DEEP_BUDGET (default 15000)  VG_DEEP_BUDGET_WEEKEND (Sat/Sun, default = VG_DEEP_BUDGET)  VG_DEEP_WORKERS (default 1; parallel feed calls, max 8)  VG_DEEP_START (default 2023-01-02)  VG_DEEP_END (default 2026-06-02)
set -u
. "$(dirname "${BASH_SOURCE[0]}")/_detach.sh"   # survive the task window being closed (PR #1, 8 Nov EOD)
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .env ] && { set -a; . ./.env; set +a; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
LOG="${VG_DEEP_LOG:-$HOME/deep_backfill.log}"
# Several feed calls at once: the daily quota is per call, so this only makes the budget run out sooner (hours instead of most of a day).
export VG_FEED_WORKERS="${VG_DEEP_WORKERS:-${VG_FEED_WORKERS:-1}}"
# The task fires just after the midnight quota reset, so it spends the quota of the day it runs on. Saturday and Sunday have no trading day and
# no EOD to leave room for, so those two days get the weekend budget (the whole daily limit minus a small margin).
DOW="$(date +%u)"                                    # 1 = Monday ... 7 = Sunday
if [ "$DOW" -ge 6 ]; then BUDGET="${VG_DEEP_BUDGET_WEEKEND:-${VG_DEEP_BUDGET:-15000}}"; else BUDGET="${VG_DEEP_BUDGET:-15000}"; fi
{
  echo "===== deep backfill $(date -Is) (day $DOW, budget $BUDGET, workers $VG_FEED_WORKERS) ====="
  # --liquid-first: liquid-on-the-day names for EVERY day before the sticky/radar extras (longer history first, for the
  # liquid-scope backtests); once those are done the same command moves on to the extras by itself.
  DEEP_OUT="$(mktemp)"
  vg broker-deep --start "${VG_DEEP_START:-2023-01-02}" --end "${VG_DEEP_END:-2026-06-02}" --budget "$BUDGET" --compute --liquid-first | tee "$DEEP_OUT"
  echo "rc=${PIPESTATUS[0]}  $(date -Is)"
  vg broker-deep --start "${VG_DEEP_START:-2023-01-02}" --end "${VG_DEEP_END:-2026-06-02}" --plan --liquid-first
  # Then the illiquid stock-days K7 never fetched (> Rp0.1B, complete all_data tables; user decision 10 Nov 2026, before the feed
  # quota drops ~6 Dec). Only with what K7 left of tonight's budget; it stops by itself when the Windows drive gets low on space.
  USED="$(grep -oE 'this run: [0-9,]+ calls' "$DEEP_OUT" | grep -oE '[0-9,]+' | tr -d , | tail -1)"
  rm -f "$DEEP_OUT"
  LEFT=$(( BUDGET - ${USED:-$BUDGET} ))
  if [ "${VG_ILLIQUID:-1}" = "1" ] && [ "$LEFT" -gt 500 ]; then
    echo "-- illiquid broker history: $LEFT calls left of the budget ($(date -Is)) --"
    vg broker-illiquid --budget "$LEFT"
    echo "rc=$?  $(date -Is)"
  fi
  vg status --telegram --kind backfill   # progress after every night; loud only when something is wrong
} >> "$LOG" 2>&1
