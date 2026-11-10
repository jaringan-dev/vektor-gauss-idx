# Sourced (". scripts/_detach.sh") as the FIRST step of every script a Windows scheduled task starts: eod.sh, deep_backfill.sh,
# status.sh, record_trades.sh. Makes the run survive its wsl.exe being closed half-way.
#
# Why: the tasks are "Interactive", so wsl.exe runs in a visible console window. Closing that window (or wsl.exe dying for any other
# reason) hangs up the terminal, and every process attached to it gets SIGHUP and dies at once: no "Killed", no error, no "done"
# line. That is how the 8 Nov EOD died during backfill-outcomes (diagnosis in CHECKPOINT.md, 10 Nov, PR #1).
#
# Fix: re-run the calling script once in a NEW session (setsid: no controlling terminal, so no hang-up can reach it), with SIGHUP
# ignored (inherited by every child) and stdin from /dev/null. `-w` keeps the original process waiting for the run and passes its
# exit code back, so wsl.exe still holds the session open for the whole run, exactly as before, while the window stays open.
# Output goes where the caller already sends it (eod.log / the script's own log), never to the console.
# VG_DETACHED=1 marks the re-run (and lets you skip the re-run by hand when you want Ctrl-C to reach the job).
if [ -z "${VG_DETACHED:-}" ]; then
  export VG_DETACHED=1
  trap '' HUP
  exec setsid -w bash "$0" "$@" < /dev/null
fi
