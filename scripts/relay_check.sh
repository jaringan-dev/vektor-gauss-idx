#!/usr/bin/env bash
# 18:35 on weekdays (deploy/vps/crontab): say early that the home relay is not connected, while there is still time before the
# 18:45 EOD stops waiting for it (19:15). Reads one local port; no IDX or feed request, nothing stored.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VG_HOME="${VG_HOME:-$(dirname "$HERE")}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
ENVF="${VG_ENV_FILE:-.env}"
[ -f "$ENVF" ] && { set -a; . "./$ENVF"; set +a; }
. "$HERE/_relay.sh"

[ -n "${VG_IDX_PROXY:-}" ] || exit 0          # this machine reaches IDX directly
vg is-trading-day >/dev/null || exit 0
if relay_up; then echo "$(date -Is) relay up"; exit 0; fi
echo "$(date -Is) relay DOWN"
notify "⚠️ Vektor Gauss: relay rumah belum tersambung. EOD mulai 18:45 dan menunggu sampai 19:15. Nyalakan PC rumah (Task VektorGauss-Relay)."
