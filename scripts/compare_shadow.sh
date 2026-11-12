#!/usr/bin/env bash
# Compare the MASTER (this machine's database) with the SHADOW database on the VPS (the rehearsal run by `VG_EOD_MODE=shadow eod.sh`).
# For the last N sessions it prints, for both sides, row counts and checksums of everything the shadow collects from IDX plus the signals
# computed from it, then a diff. Exit 0 = identical, 1 = differences, 2 = could not run.
#
#   bash scripts/compare_shadow.sh [DAYS]            default 5 sessions
#
#   VG_REPLICA_SSH   user@host of the VPS             VG_REPLICA_KEY  ssh key (default ~/.ssh/vg_helipod)
#   VG_SHADOW_DB     shadow database (default vektorgauss_shadow)
#   VG_SHADOW_SKIP_TAGS  regex of tags the shadow cannot reproduce because they read feed (broker) data, which shadow mode does not
#                        fetch (default '^(BROKER|AKUM-NETRAL-WASH)')
#
# Read-only on both sides. Run it on the master (needs VG_DATABASE_URL from .env) the morning after a shadow run.
set -u
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 2; }
[ -f .env ] && { set -a; . ./.env; set +a; }

DAYS="${1:-5}"
case "$DAYS" in ''|*[!0-9]*) echo "DAYS must be a number"; exit 2 ;; esac
[ -n "${VG_REPLICA_SSH:-}" ] || { echo "VG_REPLICA_SSH not set (user@host of the VPS)"; exit 2; }
KEY="${VG_REPLICA_KEY:-$HOME/.ssh/vg_helipod}"
SHADOW="${VG_SHADOW_DB:-vektorgauss_shadow}"
SKIP="${VG_SHADOW_SKIP_TAGS:-^(BROKER|AKUM-NETRAL-WASH)}"
SSH="ssh -i $KEY -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20"
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT

read -r -d '' SQL <<EOF
select 'price  |'||session_date||'|rows='||count(*)||'|close='||round(sum(close))||'|vol='||round(sum(volume))||'|val='||round(sum(value))||'|nonreg='||round(coalesce(sum(nonreg_value),0))||'|bidvol='||round(coalesce(sum(bid_volume),0))||'|listed='||round(coalesce(sum(listed_shares),0))
  from price_bars where source = 'idx_stock_summary' and session_date > current_date - $DAYS group by session_date
union all
select 'index  |'||session_date||'|rows='||count(*)||'|close='||round(sum(close)::numeric, 3)
  from index_bars where session_date > current_date - $DAYS group by session_date
union all
select 'filing |'||filed_date||'|rows='||count(*) from disclosure_filings where filed_date > current_date - $DAYS group by filed_date
union all
select 'halt   |'||filed_date||'|rows='||count(*) from trading_halts where filed_date > current_date - $DAYS group by filed_date
union all
select 'hsc    |all|events='||count(*)||'|stocks='||count(distinct ticker) from hsc_events
union all
select 'signal |'||session_date||'|rows='||count(*)||'|tags='||count(distinct tag)||'|sum_close='||round(coalesce(sum(close),0))
  from signal_log where session_date > current_date - $DAYS and tag !~ '$SKIP' group by session_date
order by 1;
EOF

psql "$VG_DATABASE_URL" -qtAX <<<"$SQL" > "$OUT/master.raw" 2> "$OUT/master.err" || { echo "master query failed:"; cat "$OUT/master.err"; exit 2; }
$SSH "$VG_REPLICA_SSH" "sudo -u postgres psql -d $SHADOW -qtAX" <<<"$SQL" > "$OUT/shadow.raw" 2> "$OUT/shadow.err" \
  || { echo "shadow query failed (is $SHADOW restored? sync_replica.sh --db $SHADOW):"; cat "$OUT/shadow.err"; exit 2; }
LC_ALL=C sort "$OUT/master.raw" > "$OUT/master.txt"
LC_ALL=C sort "$OUT/shadow.raw" > "$OUT/shadow.txt"

echo "== compare master vs $SHADOW@${VG_REPLICA_SSH#*@}: last $DAYS sessions, signals excluding tags ~ $SKIP =="
echo "master lines: $(wc -l < "$OUT/master.txt")   shadow lines: $(wc -l < "$OUT/shadow.txt")"
if diff -u --label master --label shadow "$OUT/master.txt" "$OUT/shadow.txt" > "$OUT/diff.txt"; then
  echo "IDENTICAL: every price/index/filing/halt/HSC/signal line matches."
  exit 0
fi
echo "DIFFERENCES (lines starting with - are the master, + the shadow):"
cat "$OUT/diff.txt"
echo
echo "A day only the master has = the shadow did not run that day (or IDX failed there: check ~/eod.log on the VPS and the relay log on the PC)."
exit 1
