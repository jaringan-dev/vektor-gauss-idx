#!/usr/bin/env bash
# Pull an encrypted DB backup from the VPS to THIS PC (second copy next to the GitHub Releases of scripts/backup.sh).
#
#   bash scripts/pull_backup.sh
#
# pg_dump runs on the VPS and streams over ssh straight into gpg here: nothing is written on the VPS (its disk is tight) and
# nothing leaves the VPS unencrypted except through the ssh tunnel. The file is checked (full decrypt + pg_restore -l) and a
# partial file is deleted on any failure. Restore test: bash scripts/restore_check.sh <file>  (see its header).
#
# Not started Mon-Fri 07:00-16:45 WIB (the recorder writes then) or 18:45-21:30 WIB (EOD window), AGENTS.md section 2/3,
# unless VG_PULL_FORCE=1. Needs the owner's OK for each run (it reads the production DB).
#
#   VG_PULL_SSH       user@host            (default ubuntu@vektorgauss.biz.id)
#   VG_PULL_KEY       ssh key              (default ~/.ssh/vg_helipod)
#   VG_PULL_DIR       where the .gpg goes  (default: required; use a partition with room, NOT the Postgres disk)
#   VG_PULL_REMOTE_HOME  app folder on the VPS (default vektor-gauss)
#   VG_BACKUP_KEY_FILE  gpg passphrase file (default ~/.config/vg/backup.key; must be the SAME key the VPS backup.sh uses)
#   VG_PULL_MIN_FREE_GB free GB demanded in VG_PULL_DIR (default 20)
#   VG_PULL_SSH_CMD   test hook: replaces the ssh command (reads nothing, writes the dump to stdout)
set -u
umask 077

SSH_TARGET="${VG_PULL_SSH:-ubuntu@vektorgauss.biz.id}"
KEY="${VG_PULL_KEY:-$HOME/.ssh/vg_helipod}"
OUT_DIR="${VG_PULL_DIR:-}"
REMOTE_HOME="${VG_PULL_REMOTE_HOME:-vektor-gauss}"
KEY_FILE="${VG_BACKUP_KEY_FILE:-$HOME/.config/vg/backup.key}"
MIN_FREE_GB="${VG_PULL_MIN_FREE_GB:-20}"
STAMP=$(TZ=WIB-7 date +%F)

die() { echo "FAILED: $1" >&2; rm -f "${DUMP:-}" "${DUMP:-}.part"; exit 1; }

[ -n "$OUT_DIR" ] || { echo "VG_PULL_DIR is required (a folder on a partition with room)" >&2; exit 2; }
[ -s "$KEY_FILE" ] || { echo "backup key not found: $KEY_FILE (copy the VPS's backup.key here first)" >&2; exit 2; }
mkdir -p "$OUT_DIR" || { echo "cannot create $OUT_DIR" >&2; exit 2; }

read -r dow hhmm <<< "${VG_PULL_CLOCK:-$(TZ=Asia/Jakarta date +'%u %H%M')}"
if [ "${VG_PULL_FORCE:-0}" != 1 ] && [ "$dow" -le 5 ]; then
  h=$((10#$hhmm))
  if { [ "$h" -ge 700 ] && [ "$h" -lt 1645 ]; } || { [ "$h" -ge 1845 ] && [ "$h" -lt 2130 ]; }; then
    echo "skipped: market hours / EOD window (Mon-Fri 07:00-16:45 and 18:45-21:30 WIB); VG_PULL_FORCE=1 overrides" >&2
    exit 4
  fi
fi

free_gb=$(( $(df -Pk "$OUT_DIR" | awk 'NR==2 {print $4}') / 1048576 ))
[ "$free_gb" -ge "$MIN_FREE_GB" ] || { echo "skipped: $OUT_DIR has ${free_gb} GB free (< ${MIN_FREE_GB} GB)" >&2; exit 3; }

DUMP="$OUT_DIR/vg_${STAMP}.dump.gpg"
GPG=(gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$KEY_FILE")

# Runs on the VPS: the password goes in PGPASSWORD (never in an argument), the dump goes to stdout.
REMOTE='cd "$HOME/'"$REMOTE_HOME"'" || exit 1; set -a; . ./.env; set +a
u="${VG_DATABASE_URL:?}"
if [[ "$u" =~ ^([a-z]+://[^:/@]+):([^@]*)@(.*)$ ]]; then export PGPASSWORD="${BASH_REMATCH[2]}"; u="${BASH_REMATCH[1]}@${BASH_REMATCH[3]}"; fi
exec nice -n 10 pg_dump -Fc "$u"'

echo "-- pull + encrypt -> $DUMP ($(date -Is)) --"
set -o pipefail
if [ -n "${VG_PULL_SSH_CMD:-}" ]; then
  bash -c "$VG_PULL_SSH_CMD" | "${GPG[@]}" --symmetric --cipher-algo AES256 -o "$DUMP.part"
else
  ssh -i "$KEY" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30 "$SSH_TARGET" "$REMOTE" \
    | "${GPG[@]}" --symmetric --cipher-algo AES256 -o "$DUMP.part"
fi
ps=("${PIPESTATUS[@]}")     # the first `[` below would reset PIPESTATUS
[ "${ps[0]}" -eq 0 ] && [ "${ps[1]}" -eq 0 ] || die "pg_dump over ssh or encryption failed"
mv "$DUMP.part" "$DUMP" || die "cannot move the finished file into place"

"${GPG[@]}" -d -o /dev/null "$DUMP" || die "encrypted dump is damaged (gpg cannot decrypt it whole)"
"${GPG[@]}" -d "$DUMP" 2>/dev/null | pg_restore -l >/dev/null
[ "${PIPESTATUS[1]}" -eq 0 ] || die "pg_restore cannot read the dump's contents"
echo "OK $(du -h "$DUMP" | cut -f1)  $DUMP"
