"""One feed backfill at a time, whoever starts it (cron, a shell, a chat agent).

17 Nov 2026: `vg broker-illiquid` was started twice at once by hand (07:22); both runs spent the shared feed quota in parallel and
both stopped after 10 consecutive errors, leaving 152 calls for the evening EOD. A written rule did not prevent it, so the backfill
commands now take an exclusive, non-blocking lock first: a second run while one is going prints who holds it and exits.

The lock is an flock on a file in the temp directory; the kernel releases it when the process ends, crash or not, so a stale lock
file never blocks anything. `broker-deep` and `broker-illiquid` share one lock (they spend the same quota); `--plan` reads only and
takes no lock.
"""

from __future__ import annotations

import fcntl
import os
import tempfile
from pathlib import Path

FEED_BACKFILL = "vg-feed-backfill"


def path(name: str) -> Path:
    return Path(os.environ.get("VG_LOCK_DIR") or tempfile.gettempdir()) / f"{name}.lock"


def acquire(name: str, what: str):
    """The open lock file (keep it referenced for the life of the run), or None when another process holds the lock.
    The holder's pid and command are written into the file, so the refusal can say who is running."""
    p = path(name)
    fh = open(p, "a+", encoding="utf-8")  # noqa: SIM115 — must stay open (and locked) until the process ends
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.seek(0)
        holder = fh.read().strip()
        fh.close()
        acquire.last_holder = holder or "unknown"
        return None
    fh.seek(0)
    fh.truncate()
    fh.write(f"pid {os.getpid()}: {what}")
    fh.flush()
    return fh


acquire.last_holder = ""
