#!/usr/bin/env bash
# Proves a backup can actually be restored (a backup never restored is a hope, not a backup).
#
#   bash scripts/restore_check.sh /tmp/vg-backup/vg_2026-11-10.dump.gpg   (an encrypted dump made by backup.sh; .dump also works)
#
#   1. restore the dump into a scratch database (vg_restore_check, dropped again at the end)
#   2. row counts of the main tables: restored must be > 0, never more than live, and at least 98% of live (the live DB keeps
#      growing after the dump was taken)
#   3. 25 random raw_artifacts rows: the file on disk still has the recorded sha256 (the raw archive is intact)
# Writes one run_log row (phase 'restore_check') and exits non-zero on any failure. Run monthly by backup.sh.
set -u
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .env ] && { set -a; . ./.env; set +a; }

DUMP="${1:?usage: restore_check.sh <dump[.gpg]>}"
DB_URL="${VG_DATABASE_URL:-postgresql://vg:vg@localhost:5432/vektorgauss}"
KEY_FILE="${VG_BACKUP_KEY_FILE:-$HOME/.config/vg/backup.key}"
SCRATCH="vg_restore_check"
SCRATCH_URL="${DB_URL%/*}/$SCRATCH"
TABLES="price_bars broker_flows broker_flows_full broker_levels ownership_monthly disclosure_holdings free_float_monthly signal_log raw_artifacts trade_flow_1m"
problems=()

q() { psql "$1" -Atqc "$2"; }
log_run() { q "$DB_URL" "INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at)
                VALUES ('restore_check', current_date, '$1', $2, \$\$$3\$\$, now())" >/dev/null 2>&1 || true; }

# Space guard (10 Nov 2026: the first test restore filled the Windows C: drive and took WSL + Postgres down). WSL's disk is a vhdx
# file that grows on the HOST drive, so `df /` inside WSL (hundreds of GB "free") says nothing; measure the host drive instead.
# A restore needs about the live DB's size again; demand 2x that + VG_HOST_MIN_FREE_GB (default 8) on the host, or skip loudly.
HOST_DIR="${VG_HOST_DRIVE:-/mnt/c}"
db_bytes=$(q "$DB_URL" "SELECT pg_database_size(current_database())" 2>/dev/null || echo 0)
need_kb=$(( db_bytes * 2 / 1024 + ${VG_HOST_MIN_FREE_GB:-8} * 1024 * 1024 ))
if [ -d "$HOST_DIR" ]; then
  free_kb=$(df -Pk "$HOST_DIR" | awk 'NR==2 {print $4}')
  if [ "${free_kb:-0}" -lt "$need_kb" ]; then
    msg="skipped: host drive $HOST_DIR has $(( free_kb / 1048576 )) GB free, a restore needs ~$(( need_kb / 1048576 )) GB"
    echo "RESTORE CHECK $msg"; log_run skipped 0 "$msg"; exit 3
  fi
fi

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

echo "-- row counts (restored / live) --"
for t in $TABLES; do
  live=$(q "$DB_URL" "SELECT count(*) FROM $t" 2>/dev/null) || { echo "   $t: not in live DB - skip"; continue; }
  got=$(q "$SCRATCH_URL" "SELECT count(*) FROM $t" 2>/dev/null || echo "missing")
  printf "   %-22s %12s / %12s\n" "$t" "$got" "$live"
  if [ "$got" = "missing" ]; then problems+=("$t missing"); continue; fi
  if [ "$live" -gt 0 ] && { [ "$got" -le 0 ] || [ "$got" -gt "$live" ] || [ $(( got * 100 )) -lt $(( live * 98 )) ]; }; then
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
  elif [ "$(sha256sum "$f" | cut -d' ' -f1)" != "$sha" ] && [ "${path%.jsonl.gz}" = "$path" ]; then
    bad=$((bad + 1)); echo "   CHANGED $path"         # a recorder tape (.jsonl.gz) is appended to after its row: skip its hash
  fi
done < <(q "$SCRATCH_URL" "SELECT path, sha256 FROM raw_artifacts ORDER BY random() LIMIT 25")
echo "   $n checked, $bad bad"
[ "$bad" -gt 0 ] && problems+=("$bad of $n raw files missing/changed")

q "$DB_URL" "DROP DATABASE IF EXISTS $SCRATCH" >/dev/null 2>&1 || true

if [ "${#problems[@]}" -eq 0 ]; then
  echo "RESTORE CHECK OK"
  log_run ok "$n" "restored $(basename "$DUMP"); tables + $n raw files OK"
  exit 0
fi
echo "RESTORE CHECK FAILED: ${problems[*]}"
log_run error 0 "$(basename "$DUMP"): ${problems[*]}"
exit 1
