#!/usr/bin/env bash
# Vektor Gauss daily EOD sequence.
#
# Rolling window self-heals a few missed days (all upserts are idempotent).
# Run by: cron on the VPS (deploy/vps/crontab) / by hand. (The GitHub Actions self-hosted runner was removed, audit BL-06.)
#
#   VG_HOME             repo checkout with .venv + .env   (default: parent of this script)
#   VG_EOD_WINDOW_DAYS  rolling backfill window            (default: 5)
#   VG_LOCK            flock path to guard overlap         (default: /tmp/vg-eod.lock)
#   VG_EOD_FORCE        1 = run the full sequence even on a weekend/exchange holiday (by hand). Default: those days are skipped
#                       (`vg is-trading-day`, scripts/_trading_day_guard.sh). Holiday list: src/vg/tradeflow.py.
#   VG_HEALTHCHECK_URL  healthchecks.io ping URL (optional) — "is the whole machine/
#                       cron still alive" dead-man's-switch. Empty/unset = skipped.
#                       See README.md "Uptime monitoring" for setup.
#   VG_ENV_FILE         env file to load instead of .env (shadow rehearsal: .env.shadow)
#   VG_EOD_MODE         full (default) | shadow: IDX/KSEI + quality gate + compute only, no feed quota, no backup/replica/ping
#   VG_RELAY_WAIT_MINUTES  how long to wait for the home relay (VG_IDX_PROXY port) before going on without it (default 30)
#   VG_EOD_RERUN_FOR    YYYY-MM-DD, set by scripts/eod_retry.sh (or by hand) when an earlier session is run again: no weekly digest, and
#                       after midnight no market cap / rankings / screener (they are stored under today's date)
#
# Writes to stdout (so it shows in the Actions log). Redirect yourself for cron.
set -u
. "$(dirname "${BASH_SOURCE[0]}")/_detach.sh"   # survive the task window being closed (PR #1, 8 Nov EOD)

VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
ENVF="${VG_ENV_FILE:-.env}"       # the shadow rehearsal uses .env.shadow (its own VG_DATABASE_URL, no Telegram); everything else .env
[ -f "$ENVF" ] && { set -a; . "./$ENVF"; set +a; }

exec 9>"${VG_LOCK:-/tmp/vg-eod.lock}"
flock -n 9 || { echo "$(date -Is) another run holds the lock; skip"; exit 0; }

WINDOW="${VG_EOD_WINDOW_DAYS:-5}"
FAILED_STEPS=""   # core steps (run_or_alert, the quality gate) that failed tonight; named in the summary line and the exit code below
TODAY=$(date +%F)
BACK=$(date -d "$TODAY -${WINDOW} days" +%F)

# VG_EOD_MODE=shadow: rehearsal on a SECOND machine while the master still runs the full EOD. It runs the IDX/KSEI steps, the quality
# gate and `compute`, and skips every step that spends the shared feed quota (the key allows ONE account's quota per day) and every
# side effect (backup, research, replica sync, dead-man's-switch ping). Compare the result with the master via scripts/compare_shadow.sh.
MODE="${VG_EOD_MODE:-full}"
feed() { if [ "$MODE" = shadow ]; then echo "-- shadow: skipped (feed step): $*"; return 0; fi; "$@"; }

# Trading-day guard: weekends and exchange holidays are skipped here (weekly jobs: scripts/weekly.sh). VG_EOD_FORCE=1 overrides.
. "$(dirname "${BASH_SOURCE[0]}")/_trading_day_guard.sh"

notify() {
  # Best-effort Telegram ping (same pattern as backup.sh). Silent when the token is unset (e.g. during the shadow rehearsal).
  [ -n "${VG_TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${VG_TELEGRAM_CHAT_ID:-}" ] || return 0
  curl -s -m 10 "https://api.telegram.org/bot${VG_TELEGRAM_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${VG_TELEGRAM_CHAT_ID}" --data-urlencode "text=$1" >/dev/null 2>&1 || true
}

# run_or_alert <label> <cmd...>: jalankan perintah; kalau gagal, telurkan ke log + kirim Telegram (bukan diam-diam).
# usage: run_or_alert "<nama langkah>" vg collect-x ...
run_or_alert() {
  local step="$1" out rc detail
  shift
  echo "==> $step ..."
  out=$("$@" 2>&1)
  rc=$?
  if [ $rc -ne 0 ]; then
    echo "!! EOD $TODAY — ${step} GAGAL" >&2
    FAILED_STEPS="${FAILED_STEPS}${FAILED_STEPS:+, }${step}"
    echo "$out" | grep -Ei 'http|fail|error|403|401|500|timeout|gagal' | head -n 3 >&2
    if [ -n "${VG_TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${VG_TELEGRAM_CHAT_ID:-}" ]; then
      detail=$(echo "$out" | grep -Ei 'http|fail|error|403|401|500|timeout|gagal' | head -n 1)
      notify "🔴 ${step} gagal malam ini: ${detail:-hasil gagal}"
    fi
    return 1
  fi
  return 0
}

# Relay pre-check. Where the machine is a datacenter VPS, IDX is reached through the home PC (VG_IDX_PROXY=socks5h://127.0.0.1:1080 opened
# by `ssh -R` from the PC's Task "VektorGauss-Relay"). If the tunnel is not up yet, wait for it (VG_RELAY_WAIT_MINUTES, default 30);
# if the PC never opens it, say so loudly and go on without IDX data; scripts/eod_retry.sh runs the EOD again when the relay connects.
RELAY_OK=1
if [ -n "${VG_IDX_PROXY:-}" ]; then
  _hp="${VG_IDX_PROXY#*://}"; _hp="${_hp%%/*}"; RHOST="${_hp%:*}"; RPORT="${_hp##*:}"
  _deadline=$(( SECONDS + ${VG_RELAY_WAIT_MINUTES:-30} * 60 ))
  until timeout 3 bash -c "exec 3<>/dev/tcp/$RHOST/$RPORT" 2>/dev/null; do
    [ "$SECONDS" -lt "$_deadline" ] || { RELAY_OK=0; break; }
    echo "-- waiting for the home relay on $RHOST:$RPORT ($(( (_deadline - SECONDS) / 60 )) min left) --"; sleep 30
  done
  if [ "$RELAY_OK" -eq 0 ]; then
    echo "!! home relay on $RHOST:$RPORT is DOWN: IDX steps will fail tonight (is the home PC on? Task VektorGauss-Relay)"
    notify "⚠️ Vektor Gauss EOD $TODAY: relay rumah mati (port $RPORT). Data IDX belum diambil, jadi harga hari ini belum ada. Nyalakan PC rumah: EOD diulang otomatis bila relay tersambung (19:00-22:59 atau 00:30-06:59)."
  fi
fi

echo "===================== EOD $(date -Is) (mode $MODE) ====================="
echo "-- window $BACK .. $TODAY --"
# Apply db/schema.sql first. It is idempotent (CREATE/ALTER ... IF NOT EXISTS) and is how a deploy that adds a column
# (e.g. the signal_components broker-scoring columns) reaches the database; without it `compute` would fail on INSERT.
vg init-db || echo "!! init-db failed - compute may fail on a missing column"
run_or_alert "IDX stock price"    vg collect-price       --backfill "$BACK" "$TODAY"
run_or_alert "IDX index summary" vg collect-index       --backfill "$BACK" "$TODAY"
# Cloudflare-free fallback: gap-fill watchlist+holdings OHLCV+foreign flow from the
# VG feed (Tier 3) so a 403 on the IDX price feed above never starves the pipeline.
# Never overwrites Tier-0 rows; also confirms trading days so `compute` can still run.
feed vg collect-price-history --universe || true
run_or_alert "IDX disclosure"    vg collect-disclosure  --backfill "$BACK" "$TODAY"
vg parse-disclosure    # Phase B: catch up on anything unparsed (cheap — usually 0-15/day)
run_or_alert "IDX halts"            vg collect-halts       --backfill "$BACK" "$TODAY"
# Real free float from the issuers' monthly registry reports (LBRE), for FLOAT2-ASING-PADAT. Before compute, so a report announced
# today can be used tonight. Announcements already stored are skipped; busy days (5th-12th of a month) ~200 PDFs. Best-effort.
vg collect-free-float --recent 10 || true
# Official HSC list (one IDX page, whole history; dashboard risk badge only, nothing computed reads it). Best-effort.
vg collect-hsc || true
vg collect-corpevents --days 5 || true   # corporate-event announcements (buy-back, public expose, split, RUPS; IDX feed through the relay): a few requests a day, best-effort, stock page only
vg collect-holders1pct --pending || true   # shareholders >1% (IDX/KSEI monthly workbook, through the relay like collect-hsc): 1 page read a day, a workbook only for a new month
# Corporate-action schedule from KSEI (dividends, rights, bonus; one request, ~3 s, no feed quota). EVERY trading day since 17 Nov 2026:
# it used to run on the 1st-5th of the month only, so actions announced after the 5th (KSEI adds a few a day) were missing for up to
# four weeks (0 upcoming ex-dates stored on 17 Nov, 11 after a catch-up) and compute-adj below missed their factors. Best-effort.
vg collect-corpactions --year "$(date +%Y)" || true
vg detect-ca
# Quality gate (ARSITEKTUR-DATA-v1 K4): if today's inputs are broken (price gap, OHLC violations) compute
# would turn them into wrong signals that eval later scores. A BLOCK finding skips compute and alerts.
GATE_OK=1
vg quality-gate || GATE_OK=0
if [ "$GATE_OK" -eq 1 ]; then
run_or_alert "compute (pass 1)" vg compute --backfill "$BACK" "$TODAY"   # pass 1 — produces the radar candidates
else
  echo "!! quality gate BLOCKED — skipping compute (both passes); fix the inputs, then re-run"
  FAILED_STEPS="${FAILED_STEPS}${FAILED_STEPS:+, }quality gate BLOCKED (compute skipped)"
fi
# Broker summary (vektorgauss, Tier 3) for watchlist + holdings + EVERY liquid name
# (> Rp5B traded) + today's radar extras, then recompute so the broker signals + the RADAR
# broker line land. Two-pass: needs pass-1 `compute` above (radar names). Idempotent: names
# already stored are skipped. ~190 calls/day at VG_FEED_DELAY_SECONDS (default 1s). It used
# to be `--radar` (a 60-name cap) which let daily coverage silently sag to ~60 (checklist G3).
# Best-effort — a Tier-3 outage must never abort EOD.
feed vg collect-broker-summary --full || true
# The COMPLETE broker tables (every broker that traded, ~960 calls) for the stalker / inventory pages. A separate table: nothing computed
# from broker_flows reads it, so the BROKER-* signals are untouched. After the line above so that day is already published. Best-effort.
feed vg collect-broker-full --sessions 1 || true
# Broker check AFTER both collections (the pre-compute gate cannot see rows that are not fetched yet): stored names vs tonight's universe,
# and since 20 Nov 2026 the gross ladder vs the complete table rung by rung (needs the line above). WARN only, Telegram alert on a
# finding; `feed` so the shadow rehearsal (which skips the collection) does not warn about nothing.
feed vg quality-gate --broker || true
# Done-details (HAKA/HAKI) for the WATCHLIST (+ VG_LQ45_TICKERS if set) only - never the whole market (~130 calls per
# stock-day). Time-boxed by VG_DONE_BUDGET_MINUTES (default 15) so it cannot hold up pass 2 and the digest.
# Feeds the Aggressor Ratio in pass 2. Best-effort Tier 3; a ticker already stored for the day costs 0 calls.
# VG_DONE_DETAILS=0 turns the harvest off (free feed quota, 1,000 calls a day); watch.py then stops expecting it.
if [ "${VG_DONE_DETAILS:-1}" != "0" ]; then
T_DONE=$SECONDS
# --max-pages 400 (default 200) until the recorder-vs-done-details check (`vg compare-flow`) has its verdict: BBCA/BBRI/TLKM run
# 214-326 pages a day, and a capped day cannot be compared. ~+500 calls/day; set back to the default once decided (CHECKPOINT.md).
feed vg collect-done-details --watchlist-only --max-pages 400 || true
echo "-- order-flow harvest took $((SECONDS - T_DONE))s (budget ${VG_DONE_BUDGET_MINUTES:-15} min) --"
fi
if [ "$GATE_OK" -eq 1 ]; then
  run_or_alert "compute (pass 2)" vg compute --backfill "$BACK" "$TODAY"
fi
# Broker inventory (~80 td cum net per broker) for watchlist+holdings — historical
# feed data for the Transaction/Inventory/Compare charts. Best-effort, Tier 3.
feed vg collect-broker-inventory --universe || true
# Company data from the arjum feed (26 Nov 2026; web pages only, nothing in the engine reads it): the whole market's market cap (~20 requests), the feed's
# daily rankings (4) and its screener list (1). Best-effort. The statements and insider backfills are NOT here: they are run by hand, outside this
# window, with the owner's permission and a daily cap (vg collect-financials / collect-insiders --plan).
if [ -n "${VG_EOD_RERUN_FOR:-}" ] && [ "$VG_EOD_RERUN_FOR" != "$TODAY" ]; then
  echo "-- rerun for $VG_EOD_RERUN_FOR: market cap, rankings and screener skipped (they are stored under today's date) --"
else
  feed vg collect-market-cap || true
  feed vg collect-movers || true
  feed vg collect-screener || true
fi
# Rebuild the split/bonus/dividend factors from today's corp_actions (~1 min) so adjusted prices and returns never run on
# factors that miss a newly announced action (audit 2026-11-07: they were last rebuilt by hand, days behind). Best-effort.
vg compute-adj || true
vg backfill-outcomes
# Outcome v2 (audit 2026-11-07): VWAP(t+1) entry, IDX-reference-price + dividend adjusted -> signal_log.ret2_*, market_breadth2.
# Writes only v2 columns (~2 min: builds a price grid). The forward-test gate reads these (engine.eval_tags). Best-effort.
vg backfill-outcomes2 || true
# Data-quality flags (signals whose input was known broken at the time), rebuilt whole (~1 min). Shown beside the edge.
vg flag-signals || true
vg paper-update        # open/resolve FLOAT-ASING-PADAT / TIKET-BESAR-AKUM paper trades

# KSEI's monthly ownership file appears a few days after month-end, on a day we cannot predict. Ask every day until last month's
# file is stored; once it is, this is a no-op (no download). Best-effort and idempotent.
vg collect-ownership --pending || true

if [ "$(date +%u)" -eq 1 ] && [ -z "${VG_EOD_RERUN_FOR:-}" ]; then
  echo "-- Monday: weekly eval --"
  vg digest --weekly || true
fi

vg digest || true

# Tell the owner how the run went (silent when everything is fine, with a sound when something is not).
vg status --telegram --kind evening || true

# One-off checklist for the first healthy EOD after the broker-scoring release. It sends ONCE, only after a successful
# compute with the new columns present (`vg remind-verify --force` resends). Last on purpose and always `|| true`:
# it cannot change what `vg digest` or the status report above did.
vg remind-verify || true

# Daily: tonight's automatic checks (broker coverage, iceberg-proxy counts, frozen signals, v2 tags) + the open items of
# CHECKPOINT.md, once per session, so nothing waiting is forgotten when a work session ended suddenly. Always `|| true`.
vg remind-checkpoint || true

# Is each pattern's edge more than luck, and does it clear costs? (audit 2026-11-12: market-excess, winsorized, episodes only,
# block-bootstrap CI, BH q over every pattern x horizon, rolling portfolio and drawdown.) Writes only the analysis_snapshot row
# `edge_inference_v1` that /track-record reads (~2 min on the VPS, 124 s measured). AFTER everything the owner waits for (digest,
# status report) and before the dead-man's-switch ping; `timeout` + `nice` + `|| true` so it can never hold EOD up or fail it.
if [ "$MODE" != shadow ]; then
  echo "-- edge inference snapshot (/track-record) --"
  nice -n 10 timeout 1200 vg edge-inference --reps 1000 --save > /dev/null || echo "edge-inference FAILED or timed out (the page keeps the previous snapshot)"
fi

if [ -n "${VG_HEALTHCHECK_URL:-}" ] && [ "$MODE" != shadow ]; then
  # Dead-man's-switch: tells an OUTSIDE service the machine/cron is still alive.
  # Catches "PC/WSL/internet died entirely" (Task Scheduler never even fires this
  # script), which nothing running ON this machine can ever detect about itself.
  # Deliberately unconditional (reached even after upstream `|| true` failures) —
  # this checks "did the run happen at all", not "did every step succeed"; the
  # latter belongs to the superadmin dashboard's per-collector view (RENCANA-UI-UX.md).
  curl -fsS -m 10 --retry 2 "$VG_HEALTHCHECK_URL" >/dev/null 2>&1 || true
fi

# One line for whoever reads the log (and a non-zero exit at the very end, after the replica sync): which CORE steps failed tonight.
# The best-effort steps (`|| true`) are not counted: they are allowed to fail without stopping EOD. The "done" line below is unchanged.
if [ -n "$FAILED_STEPS" ]; then echo "-- EOD summary: FAILED core steps: $FAILED_STEPS --"; else echo "-- EOD summary: all core steps ok --"; fi
echo "----- done $(date -Is) -----"

# After "done" on purpose: while the PC is the master, the VPS is a read-only copy for the public dashboard (scripts/sync_replica.sh).
# Unset VG_REPLICA_SSH = no replica (the VPS itself, once it is the master). A failed sync never touches tonight's data here; the copy
# just stays one night older. Never in shadow mode.
if [ -n "${VG_REPLICA_SSH:-}" ] && [ "$MODE" != shadow ]; then
  echo "-- replica sync (PC -> VPS) --"
  bash scripts/sync_replica.sh || echo "replica sync FAILED (the VPS keeps its previous copy)"
fi

[ -z "$FAILED_STEPS" ] || exit 1   # a core step failed (see the summary line above): the exit code says so to a wrapper; cron ignores it
