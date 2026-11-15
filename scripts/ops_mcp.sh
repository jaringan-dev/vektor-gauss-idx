#!/usr/bin/env bash
# Start `vg ops-mcp` (src/vg/opsmcp.py) for the chat agent. The agent runs as the Linux user `hermes`, which may run exactly this
# script as `ubuntu` and nothing else (deploy/hermes/sudoers-hermes), so it never reads .env and has no shell on the app account.
# Takes no arguments. stdout belongs to the MCP protocol: print nothing here.
set -u
export HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"   # sudo may keep the caller's HOME; logs and the code store live in ours
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME" >&2; exit 1; }
[ -f .env ] && { set -a; . ./.env; set +a; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
exec python -m vg ops-mcp
