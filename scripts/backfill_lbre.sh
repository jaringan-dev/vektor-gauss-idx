#!/usr/bin/env bash
# One-off, re-runnable backfill of the monthly registry reports (LBRE) into free_float_monthly, newest month first.
# Why: the "number of shareholders" test (PRAREGISTRASI-PEMEGANG-SAHAM-DRAF.md) needs holders / holders_prev from every report since
# Jul 2023 (IDX has LBRE announcements back to 2023-07; 2023-06-07 had none). Plan and estimates: RENCANA-BACKFILL-LBRE.md.
#
# Reads IDX only (no arjum feed quota). IDX is reached through the home relay (VG_IDX_PROXY, a SOCKS port on the VPS opened by `ssh -R`
# from a home machine). The EOD relay (Windows Task, port 1080) only runs 18:30-21:00 on trading days, so this script uses ITS OWN port
# (LBRE_PROXY, default socks5h://127.0.0.1:1081): it never touches the EOD relay.
#
#   LBRE_FROM          first day (default 2023-07-01)
#   LBRE_TO            last day (default today)
#   LBRE_REFETCH_FROM  chunks ending on/after this day re-read announcements that are already stored (default 2026-09-25): rows stored
#                      before the parser learned the holder count have holders NULL and are only filled by a re-read. Older chunks skip
#                      what is stored, so a re-run costs one list request per day.
#   LBRE_PROXY         SOCKS proxy for THIS run only (default socks5h://127.0.0.1:1081)
#   LBRE_MAX_CHUNKS    stop after this many chunks (default: all); use 1 for the pilot
#   LBRE_ARTIFACT_DIR  where the raw archive lives (default: CONFIG.artifact_dir); used to check that no announcement DAY was lost
#   LBRE_RETRY_WAIT    seconds to wait before retrying a chunk with errors (default 60)
#   LBRE_DELAY         seconds between PDF downloads (default 1.5; the daily collector uses 0.3). 18 Nov 2026: 4.5 h at ~0.6 PDF/s drew HTTP 429
#                      from IDX on the home IP, which the EOD shares
#   LBRE_LOCK          lock file that allows one run at a time (default /tmp/vg-lbre-backfill.lock); the tests point it at a temp file so they pass while a real run holds the default
#   LBRE_DAILY_CAP     announcements (PDFs) per calendar day, summed over runs (default 7000, ~6 h at the default pace); stops with code 8
#   LBRE_DRY_RUN=1     print the plan, call nothing
#   VG_HOME, VG_ENV_FILE as in eod.sh
#
# HTTP 429 from IDX = STOP at once (code 7), no retry: `collect` stops itself and reports 'blocked'. Do not resume until the block is gone.
# Safety: one run at a time (flock); never starts a chunk that could still be running when the EOD window opens on a trading day
# (stops at 18:45 WIB minus LBRE_CHUNK_MINUTES) and never while eod.sh holds its lock; stops (does not plough on) when the relay is down
# or a chunk keeps failing, because `collect` counts errors instead of raising. Errors are tolerated only when they are single PDFs: every
# weekday of the chunk has its announcement list archived (no day lost) and there are at most max(5, 1% of the announcements) of them (18 Nov
# 2026: one PDF failed the same way on every try, and re-running a whole chunk three times, ~100 min, would have stopped the backfill for it).
# Re-running resumes: stored announcements are skipped.
set -u

VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
FROM="${LBRE_FROM:-2023-07-01}"
TO="${LBRE_TO:-$(date +%F)}"
REFETCH_FROM="${LBRE_REFETCH_FROM:-2026-09-25}"
MAX_CHUNKS="${LBRE_MAX_CHUNKS:-0}"
CHUNK_MIN="${LBRE_CHUNK_MINUTES:-50}"          # a chunk is ~900 announcements: ~45 min at the default pace
DELAY="${LBRE_DELAY:-1.5}"
DAILY_CAP="${LBRE_DAILY_CAP:-7000}"
SCRATCH="${LBRE_SCRATCH:-/home/ubuntu/vg-scratch}"
LOG="$SCRATCH/lbre-backfill.log"
DONE="$SCRATCH/lbre-backfill.done"
COUNT="$SCRATCH/lbre-backfill.count"             # "YYYY-MM-DD announcements" per finished chunk, for the daily cap

# The chunk plan: one calendar month of ANNOUNCEMENT days at a time, newest first.
plan() {
  local cur end s e
  cur=$(date -d "$TO" +%Y-%m-01)
  while [ "$(date -d "$cur" +%s)" -ge "$(date -d "$(date -d "$FROM" +%Y-%m-01)" +%s)" ]; do
    s="$cur"; e=$(date -d "$cur +1 month -1 day" +%F)
    [ "$(date -d "$s" +%s)" -lt "$(date -d "$FROM" +%s)" ] && s="$FROM"
    [ "$(date -d "$e" +%s)" -gt "$(date -d "$TO" +%s)" ] && e="$TO"
    if [ "$(date -d "$e" +%s)" -ge "$(date -d "$REFETCH_FROM" +%s)" ]; then echo "$s $e refetch"; else echo "$s $e skip"; fi
    cur=$(date -d "$cur -1 month" +%F)
  done
}

if [ "${LBRE_DRY_RUN:-0}" = 1 ]; then
  echo "LBRE backfill plan ($FROM .. $TO), newest first:"; plan; echo "chunks: $(plan | wc -l)"; exit 0
fi

mkdir -p "$SCRATCH"
[ -f .venv/bin/activate ] && . .venv/bin/activate
ENVF="${VG_ENV_FILE:-.env}"
[ -f "$ENVF" ] && { set -a; . "./$ENVF"; set +a; }
export VG_IDX_PROXY="${LBRE_PROXY:-socks5h://127.0.0.1:1081}"         # after .env, so it wins; only for this process

exec 9>"${LBRE_LOCK:-/tmp/vg-lbre-backfill.lock}"
flock -n 9 || { echo "$(date -Is) another LBRE backfill is running; exiting"; exit 0; }

log() { echo "$(date -Is) $*" | tee -a "$LOG"; }

hp="${VG_IDX_PROXY#*://}"; hp="${hp%%/*}"; RHOST="${hp%:*}"; RPORT="${hp##*:}"
relay_up() { timeout 3 bash -c "exec 3<>/dev/tcp/$RHOST/$RPORT" 2>/dev/null; }

ART="${LBRE_ARTIFACT_DIR:-$(python -c 'from vg.config import CONFIG; print(CONFIG.artifact_dir)' 2>/dev/null)}"

# True when every weekday S..E has an archived announcement list: no DAY was lost, so remaining errors can only be single PDFs.
days_covered() {
  local d="$1" end="$2"
  [ -n "$ART" ] || return 1
  while [ "$(date -d "$d" +%s)" -le "$(date -d "$end" +%s)" ]; do
    if [ "$(date -d "$d" +%u)" -le 5 ] && ! ls "$ART/idx_lbre/$d"/*.json >/dev/null 2>&1; then return 1; fi
    d=$(date -d "$d +1 day" +%F)
  done
}

# On a trading day the relay opens at 18:30 and the EOD starts at 18:45: do not start a chunk that could run into it (none starts before 23:00).
window_ok() {
  vg is-trading-day >/dev/null 2>&1 || return 0                        # weekend / holiday: no EOD tonight
  local now cutoff reopen
  now=$(date +%s)
  cutoff=$(TZ=Asia/Jakarta date -d "$(TZ=Asia/Jakarta date +%F) 18:45" +%s)
  reopen=$(TZ=Asia/Jakarta date -d "$(TZ=Asia/Jakarta date +%F) 23:00" +%s)
  [ $(( now + CHUNK_MIN * 60 )) -le "$cutoff" ] || [ "$now" -ge "$reopen" ]
}

today_count() { awk -v d="$(date +%F)" '$1 == d { n += $2 } END { print n + 0 }' "$COUNT" 2>/dev/null || echo 0; }

log "LBRE backfill start: $FROM .. $TO, delay ${DELAY}s, daily cap $DAILY_CAP, proxy ${RHOST}:${RPORT}, refetch from $REFETCH_FROM, log $LOG"
n=0; tot_stored=0; tot_ann=0; tot_nt=0
while read -r S E MODE; do
  if [ "$MAX_CHUNKS" -gt 0 ] && [ "$n" -ge "$MAX_CHUNKS" ]; then log "LBRE_MAX_CHUNKS=$MAX_CHUNKS reached; stopping"; break; fi
  if grep -qE "^$S $E $MODE ok" "$DONE" 2>/dev/null && [ "$MODE" = skip ]; then continue; fi     # a finished skip-chunk has nothing left
  flock -n /tmp/vg-eod.lock true || { log "STOP: eod.sh is running (it holds /tmp/vg-eod.lock); re-run later"; exit 3; }
  window_ok || { log "STOP: the EOD window (from 18:45 WIB; no chunk starts again before 23:00) is near; re-run after it (or on a weekend)"; exit 4; }
  [ "$(today_count)" -lt "$DAILY_CAP" ] || { log "STOP: today's cap of $DAILY_CAP announcements is reached ($(today_count)); continue tomorrow (resumes)"; exit 8; }
  relay_up || { log "STOP: relay ${RHOST}:${RPORT} is DOWN. Open it from the home machine (see RENCANA-BACKFILL-LBRE.md), then re-run; it resumes"; exit 5; }
  extra=""; [ "$MODE" = refetch ] && extra="--refetch"
  ok=0
  for try in 1 2 3; do
    t0=$SECONDS
    out=$(vg collect-free-float --backfill "$S" "$E" --delay "$DELAY" $extra 2>&1); rc=$?
    echo "$out" | tail -3 >> "$LOG"
    blk=$(echo "$out" | grep -o "'blocked': [0-9]*" | tail -1 | grep -o '[0-9]*$')
    if [ "${blk:-0}" -gt 0 ] || [ "$rc" -eq 2 ]; then
      log "STOP: IDX answered HTTP 429 (rate limit) or refused a streak of downloads in chunk $S..$E ($(echo "$out" | grep -o "'why': '[^']*'" | tail -1 | cut -c1-200)); NOT retried. Stored rows stay. Wait (hours, or a day), probe with ONE request, then run again"
      exit 7
    fi
    errs=$(echo "$out" | grep -o "'errors': [0-9]*" | tail -1 | grep -o '[0-9]*$'); errs=${errs:-999}        # no stats line = it crashed
    if [ "$errs" -eq 0 ]; then ok=1; break; fi
    an_now=$(echo "$out" | grep -o "'announcements': [0-9]*" | tail -1 | grep -o '[0-9]*$'); an_now=${an_now:-0}
    tol=$(( an_now / 100 )); [ "$tol" -lt 5 ] && tol=5
    if [ "$errs" -le "$tol" ] && days_covered "$S" "$E"; then
      log "WARNING chunk $S..$E: $errs single-PDF error(s) of $an_now announcements (tolerated: every weekday's list is archived); not retried"
      ok=1; break
    fi
    log "chunk $S..$E try $try: errors=$errs rc=$rc; waiting 60 s, relay check, retry"
    sleep "${LBRE_RETRY_WAIT:-60}"
    relay_up || { log "STOP: relay went DOWN during $S..$E; re-run later"; exit 5; }
  done
  [ "$ok" -eq 1 ] || { log "STOP: chunk $S..$E still has errors after 3 tries; nothing was lost (stored rows stay), investigate"; exit 6; }
  st=$(echo "$out" | grep -o "'stored': [0-9]*" | tail -1 | grep -o '[0-9]*$'); an=$(echo "$out" | grep -o "'announcements': [0-9]*" | tail -1 | grep -o '[0-9]*$')
  nt=$(echo "$out" | grep -o "'no_table': [0-9]*" | tail -1 | grep -o '[0-9]*$')
  tot_stored=$(( tot_stored + ${st:-0} )); tot_ann=$(( tot_ann + ${an:-0} )); tot_nt=$(( tot_nt + ${nt:-0} )); n=$(( n + 1 ))
  echo "$S $E $MODE ok errors=$errs" >> "$DONE"
  echo "$(date +%F) ${an:-0}" >> "$COUNT"
  log "chunk $S..$E ($MODE) done in $(( SECONDS - t0 ))s: announcements=${an:-?} stored=${st:-?} no_table=${nt:-?}"
done < <(plan)
log "LBRE backfill finished: $n chunks, announcements=$tot_ann stored=$tot_stored no_table=$tot_nt. Next: vg research-holders --coverage"
