"""Count every HTTP request sent to the data feed, per command and endpoint, so the daily quota use is measured, not estimated.

Why (17 Nov 2026): the steady-state need (~1,700 calls per trading day) was an estimate, and the plan quota drops from 61,000 to
1,000 a day around 17 Dec 2026. The renewal decision needs the real number per EOD step.

How: every feed request goes through `get()` (a thin wrapper over `httpx.get`). Each attempt is counted, retries included, because the
feed counts each request it receives. When a `vg` command ends, `flush()` adds the counts to `feed_call_log` (one row per WIB day,
command and endpoint) and prints one summary line, which lands in the EOD log. The WebSocket recorder (`vg record-trades`) does not
use REST quota and is not counted. A process that never calls `start()` (the web server) counts nothing.
"""

from __future__ import annotations

import atexit
import sys
from collections import defaultdict
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

WIB = ZoneInfo("Asia/Jakarta")

_command: str | None = None
_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])   # endpoint -> [calls, failed calls]
_registered = False


def endpoint(url: str) -> str:
    """`https://host/api/broker-summary/BBCA` -> `/api/broker-summary`: the ticker is dropped so one endpoint is one row."""
    parts = [p for p in urlsplit(url).path.split("/") if p]
    if len(parts) >= 3 and parts[0] == "api":
        parts = parts[:2]
    return "/" + "/".join(parts)


def start(command: str) -> None:
    """Name the running `vg` command and arrange for `flush()` when the process ends."""
    global _command, _registered
    _command = command
    _counts.clear()
    if not _registered:
        atexit.register(flush)
        _registered = True


def record(url: str, ok: bool) -> None:
    c = _counts[endpoint(url)]
    c[0] += 1
    if not ok:
        c[1] += 1


def get(url: str, **kw) -> httpx.Response:
    """`httpx.get` that counts the attempt. A transport error (no answer) counts as one failed call: the request may have been sent."""
    try:
        resp = httpx.get(url, **kw)
    except httpx.HTTPError:
        record(url, False)
        raise
    record(url, resp.status_code < 400)
    return resp


def summary() -> str:
    total = sum(c[0] for c in _counts.values())
    failed = sum(c[1] for c in _counts.values())
    per = ", ".join(f"{ep} {c[0]}" for ep, c in sorted(_counts.items()))
    return f"feed calls: {total} ({failed} failed) - {per}"


def flush(*, day=None, connect=None) -> None:
    """Add this run's counts to `feed_call_log` and print the summary. Nothing is printed or stored when no call was made.
    A database failure is reported on stderr (never swallowed) but never changes the command's exit code."""
    if not _command or not _counts:
        return
    print(summary())
    day = day or datetime.now(WIB).date()
    try:
        if connect is None:
            from .db import connect as _connect
            connect = _connect
        with connect() as conn, conn.cursor() as cur:
            for ep, (calls, failed) in sorted(_counts.items()):
                cur.execute(
                    "INSERT INTO feed_call_log (day, command, endpoint, calls, failed) VALUES (%s, %s, %s, %s, %s) "
                    "ON CONFLICT (day, command, endpoint) DO UPDATE SET calls = feed_call_log.calls + EXCLUDED.calls, "
                    "failed = feed_call_log.failed + EXCLUDED.failed, updated_at = now()",
                    (day, _command, ep, calls, failed))
    except Exception as exc:  # noqa: BLE001 - reported, and the run's own result must not change
        print(f"feed-call log NOT stored: {type(exc).__name__}: {exc}", file=sys.stderr)
    _counts.clear()


def report(days: int = 14, *, connect=None) -> list[str]:
    """Lines for `vg feed-calls`: per WIB day, calls per command and endpoint, with the day total (read-only)."""
    if connect is None:
        from .db import connect as _connect
        connect = _connect
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT day, command, endpoint, calls, failed FROM feed_call_log WHERE day > current_date - %s "
                    "ORDER BY day DESC, calls DESC", (days,))
        rows = cur.fetchall()
    if not rows:
        return ["no feed calls logged yet (counting starts with the first run after this was deployed)"]
    out: list[str] = []
    for day in sorted({r[0] for r in rows}, reverse=True):
        mine = [r for r in rows if r[0] == day]
        out.append(f"{day}  total {sum(r[3] for r in mine):>7,}  (failed {sum(r[4] for r in mine):,})")
        out += [f"    {r[1]:<26} {r[2]:<28} {r[3]:>7,}  failed {r[4]}" for r in mine]
    return out
