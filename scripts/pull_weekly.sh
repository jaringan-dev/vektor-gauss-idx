#!/usr/bin/env bash
# Weekly pull of the VPS backup to THIS PC: encrypted DB dump (scripts/pull_backup.sh) + raw archive copy (rsync, incremental), then keep
# only the newest VG_PULL_KEEP dumps. Run by the user systemd timer deploy/pc/vg-pull.timer (daily 23:30 WIB, but only acts when the last
# good pull is older than VG_PULL_DUE_DAYS, so a PC that was off on the due day catches up the next night).
#
#   bash scripts/pull_weekly.sh [--if-due]
#
#   VG_PULL_DIR        dump folder on a mounted partition (required)      VG_PULL_ARCHIVE_DIR  raw archive copy (required)
#   VG_PULL_SSH, VG_PULL_KEY, VG_PULL_REMOTE_HOME   as in pull_backup.sh
#   VG_PULL_KEEP       dumps to keep (default 3)       VG_PULL_DUE_DAYS  (default 6)       VG_STATE_DIR  (default ~/.local/state/vg)
# Not a restore check: that stays manual (it needs ~12 GB of the system disk). Exit 0 and no state change when pull_backup.sh says
# "not now" (4 = market/EOD window, 3 = no space); any other failure exits non-zero and is logged.
# Test hooks: VG_PULL_SCRIPT (replaces pull_backup.sh), VG_PULL_RSYNC_CMD (replaces the archive rsync).
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IF_DUE=0; [ "${1:-}" = "--if-due" ] && IF_DUE=1
OUT_DIR="${VG_PULL_DIR:-}"; ARCHIVE_DIR="${VG_PULL_ARCHIVE_DIR:-}"
STATE_DIR="${VG_STATE_DIR:-$HOME/.local/state/vg}"
KEEP="${VG_PULL_KEEP:-3}"; DUE_DAYS="${VG_PULL_DUE_DAYS:-6}"
SSH_TARGET="${VG_PULL_SSH:-ubuntu@vektorgauss.biz.id}"; KEY="${VG_PULL_KEY:-$HOME/.ssh/vg_helipod}"
REMOTE_HOME="${VG_PULL_REMOTE_HOME:-vektor-gauss}"
PULL="${VG_PULL_SCRIPT:-$HERE/pull_backup.sh}"
LAST_OK="$STATE_DIR/pull_last_ok"
log() { echo "$(date -Is) pull_weekly: $*"; }

[ -n "$OUT_DIR" ] && [ -n "$ARCHIVE_DIR" ] || { echo "VG_PULL_DIR and VG_PULL_ARCHIVE_DIR are required" >&2; exit 2; }
mkdir -p "$STATE_DIR"
exec 9>"$STATE_DIR/pull.lock"; flock -n 9 || { log "already running - skip"; exit 0; }

if [ "$IF_DUE" = 1 ] && [ -s "$LAST_OK" ]; then
  age=$(( ( $(date +%s) - $(date -d "$(cat "$LAST_OK")" +%s) ) / 86400 ))
  [ "$age" -ge "$DUE_DAYS" ] || { log "not due (last good $(cat "$LAST_OK"), ${age} d < ${DUE_DAYS} d)"; exit 0; }
fi

# the partitions are udisks mounts under /run/media (and /run itself is tmpfs): when one is unmounted, a mkdir would write to RAM or to the
# system disk. Require the folder to sit on a real filesystem that is neither / nor a tmpfs.
for d in "$OUT_DIR" "$ARCHIVE_DIR"; do
  if [ -z "${VG_PULL_SKIP_MOUNT_CHECK:-}" ]; then
    probe="$d"; while [ ! -e "$probe" ] && [ "$probe" != / ]; do probe="$(dirname "$probe")"; done
    read -r tgt fst <<< "$(findmnt -no TARGET,FSTYPE -T "$probe" 2>/dev/null)"
    case "${fst:-}" in ""|tmpfs|ramfs|devtmpfs) tgt=/ ;; esac
    [ "${tgt:-/}" != / ] || { log "FAILED: $d is not on a mounted partition (is the disk mounted?)"; exit 1; }
  fi
done

log "dump -> $OUT_DIR"
VG_PULL_DIR="$OUT_DIR" bash "$PULL"; rc=$?
case $rc in
  0) ;;
  3|4) log "deferred (pull_backup.sh exit $rc: no space or market/EOD window); next try tomorrow"; exit 0 ;;
  *) log "FAILED: pull_backup.sh exit $rc"; exit 1 ;;
esac

log "raw archive -> $ARCHIVE_DIR"
if [ -n "${VG_PULL_RSYNC_CMD:-}" ]; then bash -c "$VG_PULL_RSYNC_CMD"; else
  mkdir -p "$ARCHIVE_DIR" && rsync -rt --no-perms --no-owner --no-group -z --rsync-path="nice -n 10 ionice -c3 rsync" \
    -e "ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o ServerAliveInterval=30" \
    "$SSH_TARGET:$REMOTE_HOME/data/artifacts/" "$ARCHIVE_DIR/"
fi || { log "FAILED: raw archive rsync (the dump is kept)"; exit 1; }

# newest KEEP dumps stay (names carry the date); the .counts files of removed dumps go with them
ls -1 "$OUT_DIR"/vg_*.dump.gpg 2>/dev/null | sort -r | tail -n +"$((KEEP + 1))" | while read -r f; do
  log "removing old dump $(basename "$f")"; rm -f "$f" "$f.counts"
done
date +%F > "$LAST_OK"
log "done"
