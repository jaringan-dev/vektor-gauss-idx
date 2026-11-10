"""`vg collect-hsc` + the cached read the dashboard uses for its HSC badge.

HSC = the exchange's official list of stocks with a highly concentrated shareholding (sources/hsc.py). On the dashboard it is a RISK
MARKER only (user decision 10 Nov 2026): a few holders own nearly every share, so the price moves on little and broker / flow
readings mean less. Nothing in the engine reads it; no tag, signal or forward test changes.

The page is archived raw on every run (immutable, deduped by sha256; user directive 10 Nov 2026) and every event row keeps the
sha256 of the page it came from.
"""

from __future__ import annotations

import threading
import time
from datetime import date, datetime

from . import artifacts
from .sources.hsc import ADD, HscEvent, IdxHscPageSource, active_on

PHASE = "collect_hsc"
_CACHE_SECONDS = 600
_cache: dict = {"at": 0.0, "events": None}
_lock = threading.Lock()


def collect() -> tuple[str, int, str]:
    """Fetch the page, archive it, upsert every event. Returns (status, events stored, detail); logs one run_log row."""
    from .db import connect, upsert_many

    res = IdxHscPageSource().fetch()
    today = date.today()  # noqa: DTZ011 - same local-date convention as the other collectors
    sha = None
    try:
        with connect() as conn, conn.cursor() as cur:
            if res.raw_bytes:
                path, sha, n = artifacts.store(res.source, today, res.raw_bytes, ext=res.raw_ext, stem=today.isoformat(), immutable=True)
                artifacts.record(cur, res.source, today, path, sha, n)
            n_rows = 0
            if res.status == "ok":
                n_rows = upsert_many(
                    cur, "hsc_events",
                    ("ticker", "action", "event_at", "description", "pdf_url", "source", "source_tier", "raw_sha"),
                    [(e.ticker, e.action, e.event_at, e.description, e.pdf_url, res.source, res.source_tier, sha) for e in res.rows],
                    conflict=("ticker", "action", "event_at"), update=("description", "pdf_url", "raw_sha"),
                )
                detail = f"{len(res.rows)} events, {len(active_on(res.rows, today))} stocks on the list today"
            else:
                detail = res.detail
            cur.execute("INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at) "
                        "VALUES (%s, %s, %s, %s, %s, now())", (PHASE, today, res.status, n_rows, None if res.status == "ok" else detail))
    except Exception as exc:  # noqa: BLE001
        return "error", 0, f"{type(exc).__name__}: {exc}"
    invalidate()
    return res.status, n_rows, detail


def load_events() -> list[HscEvent]:
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT ticker, action, event_at, coalesce(description, ''), coalesce(pdf_url, '') FROM hsc_events ORDER BY event_at")
        return [HscEvent(*r) for r in cur.fetchall()]


def invalidate() -> None:
    with _lock:
        _cache.update(at=0.0, events=None)


def current(day: date | None = None, *, loader=None, clock=time.monotonic) -> dict[str, HscEvent]:
    """Ticker -> the ADD event, for the list on `day` (today by default). Cached 10 min; a database problem gives an empty list
    (the badge then simply does not show), never an error on a page. `loader` defaults to `load_events`, looked up at call time."""
    with _lock:
        if _cache["events"] is None or clock() - _cache["at"] > _CACHE_SECONDS:
            try:
                _cache["events"] = (loader or load_events)()
            except Exception:  # noqa: BLE001
                _cache["events"] = []
            _cache["at"] = clock()
        events = _cache["events"]
    return active_on(events, day or date.today())  # noqa: DTZ011


def info(ticker: str) -> dict | None:
    """What the badge needs for one stock, or None when it is not on the list today."""
    e = current().get((ticker or "").upper())
    if e is None or e.action != ADD:
        return None
    since = e.event_at.date() if isinstance(e.event_at, datetime) else e.event_at
    return {"since": since.isoformat(), "since_text": f"{since:%d %b %Y}", "pdf": e.pdf_url}
