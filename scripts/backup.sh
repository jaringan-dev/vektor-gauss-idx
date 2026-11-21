#!/usr/bin/env bash
# Vektor Gauss backup - protects what research depends on: the live Postgres DB (price/KSEI/disclosure/broker history +
# signal_log outcomes) and the raw artifact archive (every API response kept as bytes, see src/vg/artifacts.py). Both live on
# one home-PC disk; the read-only VPS replica (scripts/sync_replica.sh) is the only other live copy.
#
# What it does (user directive 10 Nov 2026: data pulled from an API must never be lost):
#   1. pg_dump (custom format) -> ENCRYPTED with gpg AES256 -> checked (decrypts + the dump's table of contents reads back)
#   2. raw archive, INCREMENTAL: only files not uploaded before (local manifest) -> tar.gz -> encrypted -> split under 2 GB
#   3. both uploaded as GitHub Release assets (gh CLI). The repo is PUBLIC (the user's decision), so NOTHING leaves unencrypted.
#        backup-YYYY-MM-DD     the DB dump; only the newest VG_BACKUP_KEEP are kept (each one is complete on its own)
#        artifacts-YYYY-MM-DD  the new raw files of that run; NEVER pruned (together they are the whole archive)
#   4. EVERY backup is restore-checked (scripts/restore_check.sh: restore into a scratch DB + row counts + sha256 sample); on a weekday
#      morning or when the disk is short the dump is parked and scripts/weekly.sh checks it on Sunday evening (weekly since 21 Nov 2026,
#      it was the first backup of each month: status warns when no check has passed for 8 days, watch.PERIODIC)
#
# Key: VG_BACKUP_KEY_FILE (default ~/.config/vg/backup.key). Created on the first run if missing. KEEP A COPY OFF THIS PC
# (password manager): without it no backup can be read. Decrypt by hand:
#   gpg --batch --pinentry-mode loopback --passphrase-file KEY -d vg_DATE.dump.gpg > vg.dump
#   cat vg-artifacts_DATE.tar.gz.gpg.part-* | gpg --batch --pinentry-mode loopback --passphrase-file KEY -d | tar -xz
#
# Run by: scripts/status.sh every morning with --if-due (weekly, independent of the EOD), scripts/eod.sh on Sunday, or by hand.
#
#   --if-due               do nothing when the last good backup is younger than VG_BACKUP_DUE_DAYS (default 6)
#   --restore-check        run the restore check even when VG_BACKUP_NO_RESTORE_CHECK=1 (every backup is checked by default)
#   VG_HOME                repo checkout with .venv + .env          (default: parent of this script)
#   VG_BACKUP_REPO         "owner/repo" for `gh release`            (default: jaringan-dev/vektor-gauss-idx)
#   VG_BACKUP_KEEP         DB dumps to keep                          (default: 8)
#   VG_BACKUP_DIR          scratch dir for the dump/tar files        (default: /tmp/vg-backup)
#   VG_STATE_DIR           last-good date, upload manifest, lock    (default: ~/.local/state/vg)
set -u

IF_DUE=0; FORCE_CHECK=0
for a in "$@"; do
  case "$a" in
    --if-due) IF_DUE=1 ;;
    --restore-check) FORCE_CHECK=1 ;;
    *) echo "unknown option: $a"; exit 2 ;;
  esac
done

VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
# .env holds VG_DATABASE_URL + Telegram secrets - simple KEY=VALUE, safe to source.
[ -f .env ] && { set -a; . ./.env; set +a; }

REPO="${VG_BACKUP_REPO:-jaringan-dev/vektor-gauss-idx}"
KEEP="${VG_BACKUP_KEEP:-8}"
DUE_DAYS="${VG_BACKUP_DUE_DAYS:-6}"
WORKDIR="${VG_BACKUP_DIR:-/tmp/vg-backup}"
STATE_DIR="${VG_STATE_DIR:-$HOME/.local/state/vg}"
KEY_FILE="${VG_BACKUP_KEY_FILE:-$HOME/.config/vg/backup.key}"
STAMP=$(date +%F)
DB_URL="${VG_DATABASE_URL:-postgresql://vg:vg@localhost:5432/vektorgauss}"
# The password travels in PGPASSWORD (readable only by this user under /proc), never in an argument: `ps` shows every process's arguments
# to every user, and the 21 Nov 2026 restore showed the vg password in pg_restore's command line. URL-encoded passwords are not decoded.
if [[ "$DB_URL" =~ ^([a-z]+://[^:/@]+):([^@]*)@(.*)$ ]]; then
  export PGPASSWORD="${BASH_REMATCH[2]}"
  DB_URL="${BASH_REMATCH[1]}@${BASH_REMATCH[3]}"
fi

ARTIFACT_DIR="${VG_ARTIFACT_DIR:-$VG_HOME/data/artifacts}"
LAST_OK="$STATE_DIR/backup_last_ok"
MANIFEST="$STATE_DIR/backup_artifacts.manifest"
CHECKED="$STATE_DIR/restore_check_last"
PART_SIZE="1900M"                      # GitHub release assets must stay under 2 GB each

mkdir -p "$WORKDIR" "$STATE_DIR"
touch "$MANIFEST"

notify() {
  # Best-effort Telegram ping - a silent backup failure is worse than a noisy one.
  [ -n "${VG_TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${VG_TELEGRAM_CHAT_ID:-}" ] || return 0
  curl -s -m 10 "https://api.telegram.org/bot${VG_TELEGRAM_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${VG_TELEGRAM_CHAT_ID}" --data-urlencode "text=$1" >/dev/null 2>&1 || true
}
fail() { echo "FAILED: $1"; notify "⚠️ Vektor Gauss backup ${STAMP} GAGAL: $1"; rm -f "$WORKDIR"/*"_${STAMP}"*; exit 1; }

# One backup at a time (the morning task and the Sunday EOD may meet).
exec 9>"$STATE_DIR/backup.lock"
flock -n 9 || { echo "backup already running - skip"; exit 0; }

if [ "$IF_DUE" = 1 ] && [ -s "$LAST_OK" ]; then
  last=$(cat "$LAST_OK")
  age=$(( ( $(date +%s) - $(date -d "$last" +%s) ) / 86400 ))
  if [ "$age" -lt "$DUE_DAYS" ]; then
    echo "backup not due (last good $last, ${age} d < ${DUE_DAYS} d)"; exit 0
  fi
fi

echo "===================== BACKUP $(date -Is) ====================="

if [ ! -s "$KEY_FILE" ]; then
  mkdir -p "$(dirname "$KEY_FILE")"
  ( umask 077; head -c 48 /dev/urandom | base64 -w0 > "$KEY_FILE" ) || fail "cannot create the key file"
  echo "new backup key created at $KEY_FILE"
  notify "🔑 Vektor Gauss: kunci enkripsi backup BARU dibuat di $(hostname):$KEY_FILE. Salin isinya ke password manager / tempat di luar mesin ini - tanpa kunci itu backup tidak bisa dibuka."
fi
GPG=(gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$KEY_FILE")
ENC=("${GPG[@]}" --symmetric --cipher-algo AES256)

# Space guard (10 Nov 2026: a test restore filled the Windows C: drive and took WSL + Postgres down). WSL's disk is a vhdx that grows
# on the HOST drive, so `df /` inside WSL means nothing; check the host. Everything below streams through gpg (no plaintext temp
# files), so the peak is ~ the encrypted dump + the new raw files' parts.
# Not under WSL (the VPS has no /mnt/c): measure `/`, the disk the dump and the archive parts are written to (20 Nov 2026).
if [ -n "${VG_HOST_DRIVE:-}" ]; then HOST_DIR="$VG_HOST_DRIVE"
elif [ -d /mnt/c ]; then HOST_DIR=/mnt/c
else HOST_DIR=/
fi
if [ -d "$HOST_DIR" ]; then
  free_gb=$(( $(df -Pk "$HOST_DIR" | awk 'NR==2 {print $4}') / 1048576 ))
  [ "$free_gb" -ge "${VG_HOST_MIN_FREE_GB:-8}" ] || fail "drive host $HOST_DIR tinggal ${free_gb} GB (< ${VG_HOST_MIN_FREE_GB:-8} GB) - kosongkan dulu"
fi

echo "-- pg_dump (encrypted on the fly) --"
DUMP="$WORKDIR/vg_${STAMP}.dump.gpg"
set -o pipefail
# Row counts of the restore-checked tables just before and just after the dump (21 Nov 2026): the dump's snapshot lies between the two,
# so the restore check judges the restored rows against these and not against a live table that keeps growing.
bash "$VG_HOME/scripts/restore_check.sh" --count-tables "$WORKDIR/before_${STAMP}.txt" || true
pg_dump -Fc "$DB_URL" | "${ENC[@]}" -o "$DUMP" || fail "pg_dump/enkripsi gagal"
bash "$VG_HOME/scripts/restore_check.sh" --count-tables "$WORKDIR/after_${STAMP}.txt" || true
join <(sort "$WORKDIR/before_${STAMP}.txt") <(sort "$WORKDIR/after_${STAMP}.txt") > "$DUMP.counts" 2>/dev/null || rm -f "$DUMP.counts"
rm -f "$WORKDIR/before_${STAMP}.txt" "$WORKDIR/after_${STAMP}.txt"
# Read-back: (a) a full decrypt proves the file is whole (gpg checks its integrity code at the end); (b) the dump's table of contents
# parses. pg_restore -l stops reading early, so gpg then sees a closed pipe: judge (b) by pg_restore's own status only.
"${GPG[@]}" -d -o /dev/null "$DUMP" || fail "dump terenkripsi rusak (gpg tidak bisa membuka utuh)"
"${GPG[@]}" -d "$DUMP" 2>/dev/null | pg_restore -l >/dev/null
[ "${PIPESTATUS[1]}" -eq 0 ] || fail "isi dump tidak terbaca pg_restore"
echo "   encrypted + read back OK  $(du -h "$DUMP" | cut -f1)"

echo "-- raw archive, new files only ($ARTIFACT_DIR) --"
ART_ASSETS=()
NEW_LIST="$WORKDIR/new_${STAMP}.txt"
if [ -d "$ARTIFACT_DIR" ]; then
  base="$(basename "$ARTIFACT_DIR")"
  ( cd "$(dirname "$ARTIFACT_DIR")" && find "$base" -type f | LC_ALL=C sort ) > "$WORKDIR/all_${STAMP}.txt"
  LC_ALL=C sort -u "$MANIFEST" -o "$MANIFEST"
  LC_ALL=C comm -23 "$WORKDIR/all_${STAMP}.txt" "$MANIFEST" > "$NEW_LIST"
  rm -f "$WORKDIR/all_${STAMP}.txt"
  n_new=$(wc -l < "$NEW_LIST")
  echo "   $n_new new files"
  if [ "$n_new" -gt 0 ]; then
    TAR="$WORKDIR/vg-artifacts_${STAMP}.tar.gz"
    ( cd "$(dirname "$ARTIFACT_DIR")" && tar -czf - -T "$NEW_LIST" ) | "${ENC[@]}" \
      | split -b "$PART_SIZE" -d -a 3 - "$TAR.gpg.part-" || fail "tar/enkripsi/split arsip mentah gagal"
    for p in "$TAR".gpg.part-*; do ART_ASSETS+=("$p"); done
    echo "   $(du -ch "${ART_ASSETS[@]}" | tail -1 | cut -f1) in ${#ART_ASSETS[@]} part(s)"
  fi
else
  echo "   (skip - $ARTIFACT_DIR not found)"
fi

publish() {   # tag title notes files... ; a rerun on the same day adds/replaces the assets of the existing release
  local tag="$1" title="$2" notes="$3"; shift 3
  if gh release view "$tag" -R "$REPO" >/dev/null 2>&1; then
    gh release upload "$tag" "$@" -R "$REPO" --clobber
  else
    gh release create "$tag" "$@" -R "$REPO" -t "$title" -n "$notes" --prerelease
  fi
}

echo "-- upload ($REPO) --"
publish "backup-${STAMP}" "Backup ${STAMP} (encrypted)" \
  "Automated encrypted pg_dump (gpg AES256). Decrypt with the backup key; see scripts/backup.sh." "$DUMP" \
  || fail "upload dump ke GitHub Releases gagal"
if [ "${#ART_ASSETS[@]}" -gt 0 ]; then
  publish "artifacts-${STAMP}" "Raw archive ${STAMP} (encrypted, incremental)" \
    "New raw API responses since the previous upload (gpg AES256, split). Never pruned: all artifacts-* releases together = the archive." \
    "${ART_ASSETS[@]}" || fail "upload arsip mentah ke GitHub Releases gagal"
  cat "$NEW_LIST" >> "$MANIFEST"          # only after the upload succeeded: a failed run re-sends the same files next time
fi

echo "-- prune DB dumps beyond VG_BACKUP_KEEP=$KEEP (raw archive releases are never pruned) --"
OLD_TAGS=$(gh release list -R "$REPO" --limit 200 --json tagName,createdAt \
  --jq '[.[] | select(.tagName | startswith("backup-"))] | sort_by(.tagName) | reverse | .[].tagName' \
  | tail -n +"$((KEEP + 1))")
for t in $OLD_TAGS; do
  echo "   deleting $t"
  gh release delete "$t" -R "$REPO" --yes --cleanup-tag || true
done

echo "$STAMP" > "$LAST_OK"

month=$(date +%Y-%m)
if [ "${VG_BACKUP_NO_RESTORE_CHECK:-0}" != 1 ] || [ "$FORCE_CHECK" = 1 ]; then
  echo "-- restore check --"
  bash "$VG_HOME/scripts/restore_check.sh" "$DUMP"
  rc_check=$?
  case $rc_check in
    0) echo "$month" > "$CHECKED" ;;
    3|4) # 3 = not enough room (status shows WARN), 4 = market hours (the morning run of status.sh). Either way park the dump: scripts/weekly.sh
       # checks it on Sunday evening with its smaller disk margin (restore_check.sh --pending).
       [ "$rc_check" = 3 ] && notify "ℹ️ Vektor Gauss: uji restore backup ${STAMP} DILEWATI - ruang kosong kurang (lihat ~/restore_check.log). Dump diparkir untuk dicoba lagi Minggu malam."
       mv -f "$DUMP" "$STATE_DIR/restore_pending.dump.gpg" && { [ -f "$DUMP.counts" ] && mv -f "$DUMP.counts" "$STATE_DIR/restore_pending.dump.gpg.counts"; }
       echo "   restore check deferred to the weekly job (dump parked in $STATE_DIR)" ;;
    *) notify "⚠️ Vektor Gauss: uji restore backup ${STAMP} GAGAL - lihat ~/restore_check.log." ;;
  esac
fi

rm -f "$DUMP" "$DUMP.counts" "${ART_ASSETS[@]}" "$NEW_LIST"
echo "----- backup done $(date -Is) -----"
