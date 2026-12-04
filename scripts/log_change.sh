#!/usr/bin/env bash
# Append one change to today's daily note: daily-notes/YYYY-MM-DD.md of THIS repo (git is the only copy; nothing is copied to the VPS by hand,
# AGENTS.md section 1: a note reaches the server with the normal commit -> push -> deploy flow).
#
#   scripts/log_change.sh "<description of the change>"
#
#   VG_NOTES_DIR   where the notes live (default: <repo>/daily-notes)
#
# Writes only what it is told (description, time, user); it never invents a result: the "Hasil" and "Catatan tambahan" lines stay "belum diisi" until a person
# or an agent fills them with what was actually checked (AGENTS.md section 6).
set -u

DIR="${VG_NOTES_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/daily-notes}"
[ $# -ge 1 ] && [ -n "$1" ] || { echo "usage: $0 \"<description of the change>\"" >&2; exit 2; }
# WIB = UTC+7 all year (no daylight saving). A POSIX TZ string needs no tz database; "Asia/Jakarta" does, and Git Bash on Windows has none,
# so there it silently fell back to UTC (4 Dec 2026: an 08:38 WIB entry was written as 01:39).
WIB_TZ="WIB-7"
DAY=$(TZ=$WIB_TZ date +%F)
FILE="$DIR/$DAY.md"
mkdir -p "$DIR"
[ -s "$FILE" ] || printf '# Catatan harian - %s (WIB)\n' "$DAY" > "$FILE"
{
  printf '\n---\n- Waktu: %s WIB\n- Pembuat: %s\n- Perubahan: %s\n\n## Hasil\n- belum diisi\n\n## Catatan tambahan\n- belum diisi\n' \
    "$(TZ=$WIB_TZ date +%H:%M)" "$(whoami)" "$1"
} >> "$FILE"
echo "Logged to $FILE"
