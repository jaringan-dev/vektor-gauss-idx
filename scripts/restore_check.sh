#!/usr/bin/env bash
# Proves a backup can actually be restored (a backup never restored is a hope, not a backup).
#
#   bash scripts/restore_check.sh /tmp/vg-backup/vg_2026-11-10.dump.gpg   (an encrypted dump made by backup.sh; .dump also works)
#   bash scripts/restore_check.sh --count-tables FILE                     (backup.sh: write "table rows" lines for the checked tables)
#   bash scripts/restore_check.sh --pending                               (weekly.sh: check the dump backup.sh parked in the market hours)
#
#   1. restore the dump into a scratch database (vg_restore_check, dropped again at the end)
#   2. row counts of the main tables against the rows that existed WHEN THE DUMP WAS TAKEN (21 Nov 2026, audit stage 3 #2: comparing with
#      the live table failed a good dump because the recorder kept adding trade_flow_1m rows during the hours the restore ran):
#        - with <dump>.counts (backup.sh counts every table just before and just after pg_dump): restored must lie between the two counts
#          (2% slack below for rows deleted in between);
#        - without it (an older dump, e.g. one downloaded from GitHub): both sides are counted only for days BEFORE the dump's date (from
#          its name vg_YYYY-MM-DD), within 2% of each other (the deep broker backfill keeps adding old days to the live table);
#   3. 25 random raw_artifacts paths: the file on disk still has (one of) the recorded sha256 (the raw archive is intact)
# Never STARTED between 07:00 and 16:45 WIB Mon-Fri (the recorder writes 08:55-16:30, and a restore takes up to an hour, so a start at
# 08:20 after the morning backup would run into the session): exit 4, run_log 'deferred'. VG_RESTORE_FORCE=1 overrides.
# Everything it prints also goes to $VG_RESTORE_LOG (default ~/restore_check.log), so a failed check can be read afterwards.
# Writes one run_log row (phase 'restore_check') and exits non-zero on any failure. watch.PERIODIC turns a failed last run into BAD.
set -u
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .env ] && { set -a; . ./.env; set +a; }

DB_URL="${VG_DATABASE_URL:-postgresql://vg:vg@localhost:5432/vektorgauss}"
STATE_DIR="${VG_STATE_DIR:-$HOME/.local/state/vg}"
PENDING="$STATE_DIR/restore_pending.dump.gpg"
KEY_FILE="${VG_BACKUP_KEY_FILE:-$HOME/.config/vg/backup.key}"
SCRATCH="vg_restore_check"
# The password travels in PGPASSWORD (readable only by this user under /proc), never in an argument: `ps` shows every process's arguments
# to every user, and the 21 Nov 2026 restore showed the vg password in pg_restore's command line. URL-encoded passwords are not decoded.
if [[ "$DB_URL" =~ ^([a-z]+://[^:/@]+):([^@]*)@(.*)$ ]]; then
  export PGPASSWORD="${BASH_REMATCH[2]}"
  DB_URL="${BASH_REMATCH[1]}@${BASH_REMATCH[3]}"
fi
SCRATCH_URL="${DB_URL%/*}/$SCRATCH"
TABLES="price_bars broker_flows broker_flows_full broker_levels ownership_monthly disclosure_holdings free_float_monthly signal_log raw_artifacts trade_flow_1m"
# the day column each table is cut at when there is no counts file (rows of the dump's own day and later are left out on both sides)
day_col() {
  case "$1" in
    ownership_monthly|free_float_monthly) echo month_end ;;
    disclosure_holdings) echo filed_date ;;
    raw_artifacts) echo logical_date ;;
    *) echo session_date ;;
  esac
}
problems=()

q() { psql "$1" -Atqc "$2"; }
log_run() { q "$DB_URL" "INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at)
                VALUES ('restore_check', current_date, '$1', $2, \$\$$3\$\$, now())" >/dev/null 2>&1 || true; }

if [ "${1:-}" = "--count-tables" ]; then
  out="${2:?usage: restore_check.sh --count-tables FILE}"
  : > "$out"
  for t in $TABLES; do
    n=$(q "$DB_URL" "SELECT count(*) FROM $t" 2>/dev/null) && echo "$t $n" >> "$out"
  done
  exit 0
fi

if [ "${1:-}" = "--pending" ]; then
  [ -f "$PENDING" ] || { echo "no parked dump - nothing to check"; exit 0; }
  set -- "$PENDING"
fi
DUMP="${1:?usage: restore_check.sh <dump[.gpg]> | --count-tables FILE | --pending}"

LOG="${VG_RESTORE_LOG:-$HOME/restore_check.log}"
exec > >(tee -a "$LOG") 2>&1
echo "===================== RESTORE CHECK $(date -Is) $DUMP ====================="

# Market hours: the recorder writes trade_flow_1m and trade_tape then, and a restore competes with it for the disk.
read -r dow hhmm <<< "${VG_RESTORE_CLOCK:-$(TZ=Asia/Jakarta date +'%u %H%M')}"
if [ "${VG_RESTORE_FORCE:-0}" != 1 ] && [ "$dow" -le 5 ] && [ "$((10#$hhmm))" -ge 700 ] && [ "$((10#$hhmm))" -lt 1645 ]; then
  msg="skipped: market hours (no start Mon-Fri 07:00-16:45 WIB); run it after the close or on a weekend"
  echo "RESTORE CHECK $msg"; log_run deferred 0 "$msg"; exit 4
fi

# Space guard (10 Nov 2026: the first test restore filled the Windows C: drive and took WSL + Postgres down). WSL's disk is a vhdx
# file that grows on the HOST drive, so `df /` inside WSL (hundreds of GB "free") says nothing; measure the host drive instead and
# demand 2x the live DB (the vhdx does not shrink back). On a plain Linux disk (the VPS, 20 Nov 2026: /mnt/c does not exist there, so
# the guard used to be skipped) measure `/`, where Postgres keeps its data, and demand 1x the live DB: the dump streams through gpg
# into pg_restore and the scratch DB is dropped at the end. Always + a margin: VG_RESTORE_MIN_FREE_GB, else VG_HOST_MIN_FREE_GB, else 8 GB
# (weekly.sh sets 5: the VPS has ~18 GB free for a ~10 GB database, 21 Nov 2026). Not enough room: skip loudly (run_log 'skipped').
if [ -n "${VG_HOST_DRIVE:-}" ]; then HOST_DIR="$VG_HOST_DRIVE"
elif [ -d /mnt/c ]; then HOST_DIR=/mnt/c
else HOST_DIR=/
fi
case "$HOST_DIR" in /mnt/*) copies=2 ;; *) copies=1 ;; esac
copies="${VG_RESTORE_DB_COPIES:-$copies}"
db_bytes=$(q "$DB_URL" "SELECT pg_database_size(current_database())" 2>/dev/null || echo 0)
margin_gb="${VG_RESTORE_MIN_FREE_GB:-${VG_HOST_MIN_FREE_GB:-8}}"
need_kb=$(( db_bytes * copies / 1024 + margin_gb * 1024 * 1024 ))
free_kb=$(df -Pk "$HOST_DIR" 2>/dev/null | awk 'NR==2 {print $4}')
if [ -z "$free_kb" ] || [ "$free_kb" -lt "$need_kb" ]; then
  msg="skipped: $HOST_DIR has $(( ${free_kb:-0} / 1048576 )) GB free, a restore needs ~$(( need_kb / 1048576 )) GB"
  echo "RESTORE CHECK $msg"; log_run skipped 0 "$msg"; exit 3
fi
echo "-- space: $HOST_DIR has $(( free_kb / 1048576 )) GB free, needs ~$(( need_kb / 1048576 )) GB --"

echo "-- restore $DUMP -> $SCRATCH --"
q "$DB_URL" "DROP DATABASE IF EXISTS $SCRATCH" && q "$DB_URL" "CREATE DATABASE $SCRATCH" || { log_run error 0 "cannot create $SCRATCH"; exit 1; }
start=$(date +%s)
if [[ "$DUMP" == *.gpg ]]; then
  gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$KEY_FILE" -d "$DUMP" | pg_restore --no-owner -d "$SCRATCH_URL" 2> /tmp/vg_restore_check.err
else
  pg_restore --no-owner -d "$SCRATCH_URL" "$DUMP" 2> /tmp/vg_restore_check.err
fi
rc=$?
# pg_restore exits 1 on harmless warnings too (e.g. an extension comment); judge by the row counts below, show the stderr tail.
[ "$rc" -ne 0 ] && { echo "   pg_restore exit $rc:"; tail -3 /tmp/vg_restore_check.err; }
echo "   restored in $(( $(date +%s) - start )) s"

COUNTS="${DUMP}.counts"                   # "table before after" lines written by backup.sh around pg_dump
DUMP_DAY=$(basename "$DUMP" | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}' | head -n 1)
if [ -s "$COUNTS" ]; then
  echo "-- row counts (restored / rows at dump time, from $(basename "$COUNTS")) --"
elif [ -n "$DUMP_DAY" ]; then
  echo "-- row counts (restored / live), days before $DUMP_DAY only (no counts file) --"
else
  echo "-- row counts (restored / live) - no counts file and no date in the name: the live table may have grown since --"
fi
for t in $TABLES; do
  if [ -s "$COUNTS" ]; then
    read -r before after <<< "$(awk -v t="$t" '$1 == t {print $2, $3}' "$COUNTS")"
    [ -n "${before:-}" ] || { echo "   $t: not counted at dump time - skip"; continue; }
    got=$(q "$SCRATCH_URL" "SELECT count(*) FROM $t" 2>/dev/null || echo "missing")
    lo=$(( before < after ? before : after )); hi=$(( before > after ? before : after ))
    printf "   %-22s %12s / %12s .. %s\n" "$t" "$got" "$lo" "$hi"
    if [ "$got" = "missing" ]; then problems+=("$t missing"); continue; fi
    if [ "$hi" -gt 0 ] && { [ "$got" -le 0 ] || [ "$got" -gt "$hi" ] || [ $(( got * 100 )) -lt $(( lo * 98 )) ]; }; then
      problems+=("$t $got/$lo..$hi")
    fi
    continue
  fi
  where=""
  [ -n "$DUMP_DAY" ] && where=" WHERE $(day_col "$t") < DATE '$DUMP_DAY'"
  live=$(q "$DB_URL" "SELECT count(*) FROM $t$where" 2>/dev/null) || { echo "   $t: not in live DB - skip"; continue; }
  got=$(q "$SCRATCH_URL" "SELECT count(*) FROM $t$where" 2>/dev/null || echo "missing")
  printf "   %-22s %12s / %12s\n" "$t" "$got" "$live"
  if [ "$got" = "missing" ]; then problems+=("$t missing"); continue; fi
  if [ -n "$DUMP_DAY" ]; then
    # both sides cut at the same day: they should agree, up to 2% either way (old days backfilled or stale rows deleted since the dump)
    if [ "$live" -gt 0 ] && { [ "$got" -le 0 ] || [ $(( got * 100 )) -lt $(( live * 98 )) ] || [ $(( got * 100 )) -gt $(( live * 102 )) ]; }; then
      problems+=("$t $got/$live")
    fi
  elif [ "$live" -gt 0 ] && { [ "$got" -le 0 ] || [ "$got" -gt "$live" ] || [ $(( got * 100 )) -lt $(( live * 98 )) ]; }; then
    problems+=("$t $got/$live")
  fi
done

echo "-- raw archive sample (sha256) --"
bad=0; n=0
while IFS='|' read -r path sha; do
  [ -z "$path" ] && continue
  n=$((n + 1))
  f="$path"; [ "${f:0:1}" = "/" ] || f="$VG_HOME/$f"
  if [ ! -f "$f" ]; then
    bad=$((bad + 1)); echo "   MISSING $path"
  elif [ "${path%.jsonl.gz}" = "$path" ] && [[ ",$sha," != *",$(sha256sum "$f" | cut -d' ' -f1),"* ]]; then
    bad=$((bad + 1)); echo "   CHANGED $path"         # a recorder tape (.jsonl.gz) is appended to after its row: skip its hash
  fi
done < <(q "$SCRATCH_URL" "SELECT path, string_agg(DISTINCT sha256, ',') FROM raw_artifacts GROUP BY path ORDER BY random() LIMIT 25")
# 25 random PATHS, each passing when the file matches any sha recorded for it. Since 20 Nov 2026 artifacts.store never overwrites
# (one file per sha), but until then many sources rewrote one path per ticker/date: those paths carry several rows, only the last
# bytes survive, and the older rows can never match. That loss happened before the backup, so it is counted, not failed.
rewritten=$(q "$SCRATCH_URL" "SELECT count(*) FROM (SELECT path FROM raw_artifacts GROUP BY path HAVING count(DISTINCT sha256) > 1) x" 2>/dev/null)
echo "   paths rewritten before the archive stopped overwriting (older rows' bytes gone, not a backup fault): ${rewritten:-?}"
echo "   $n checked, $bad bad"
[ "$bad" -gt 0 ] && problems+=("$bad of $n raw files missing/changed")

q "$DB_URL" "DROP DATABASE IF EXISTS $SCRATCH" >/dev/null 2>&1 || true

[ "$DUMP" = "$PENDING" ] && rm -f "$PENDING" "$PENDING.counts"     # the parked copy has done its job (the release on GitHub stays)

if [ "${#problems[@]}" -eq 0 ]; then
  [ "$DUMP" = "$PENDING" ] && { mkdir -p "$STATE_DIR"; date +%Y-%m > "$STATE_DIR/restore_check_last"; }   # backup.sh: this month is checked
  echo "RESTORE CHECK OK"
  log_run ok "$n" "restored $(basename "$DUMP"); tables + $n raw files OK"
  exit 0
fi
echo "RESTORE CHECK FAILED: ${problems[*]}"
log_run error 0 "$(basename "$DUMP"): ${problems[*]}"
exit 1
