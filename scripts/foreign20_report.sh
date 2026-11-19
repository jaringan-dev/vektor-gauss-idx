#!/usr/bin/env bash
# Interim report of the FORWARD test of the foreign-houses entry area at 20 sessions (PRAREGISTRASI-UJI-ASING-20HARI-DRAF.md, frozen in b3be7c0).
# Dated lines in deploy/vps/crontab run it at 22:00 on the last day of Feb, May, Aug and Nov 2027; cron repeats dated lines yearly, so the script
# itself only works in 2027. It reads stored rows only (no feed, no IDX), saves the report to analysis_snapshot (foreign20_forward_v1) and sends the
# headline to Telegram. An interim report is NOT a decision and has no stopping rule: the decision comes only at 30 effective blocks.
set -u
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ "$(date +%Y)" = "2027" ] || { echo "$(date -Is) skip: the interim reports are scheduled for 2027 only"; exit 0; }
[ -f .env ] && { set -a; . ./.env; set +a; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
echo "$(date -Is) foreign20 interim report: start"
out=$(timeout 3000 nice python -m vg research-foreign20 --reps 2000 --save 2>&1)
rc=$?
echo "$out"
echo "$(date -Is) foreign20 interim report: rc=$rc"
if [ -n "${VG_TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${VG_TELEGRAM_CHAT_ID:-}" ]; then
  if [ $rc -eq 0 ]; then
    head_txt=$(echo "$out" | grep -E "D = AT - ABOVE|effective blocks|INTERIM|DECISION" | head -n 4)
    msg="📊 Laporan antara uji ke depan (asing, 20 sesi), bukan keputusan:
${head_txt}"
  else
    msg="🔴 Laporan antara uji ke depan (asing, 20 sesi) gagal (rc=${rc}); lihat ~/foreign20_report.log"
  fi
  curl -s -m 15 "https://api.telegram.org/bot${VG_TELEGRAM_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${VG_TELEGRAM_CHAT_ID}" --data-urlencode "text=${msg}" >/dev/null 2>&1 || true
fi
exit $rc
