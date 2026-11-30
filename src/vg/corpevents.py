"""`vg collect-corpevents`: IDX announcements that are corporate events (buy-back, public expose, stock split, RUPS, capital increase)
-> corp_events. Shown in the "Corporate actions and announcements" panel of the stock page; nothing in the engine reads the table.

A window of dates (the last few days on a normal run, months on a backfill) is asked keyword by keyword (sources/idx_events.py). Every
page of the answer is archived as received (artifacts.store; user directive 10 Nov 2026) and every row keeps its announcement number, the
link to its PDF and the node IDX sent. Stored announcements are updated in place, so running a window twice changes nothing.
Requests go through VG_IDX_PROXY on the VPS like every IDX call; the arjum feed quota is not touched.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

from . import artifacts
from .sources.idx_events import CorpEvent, IdxEventsSource

PHASE = "collect_corpevents"
COLS = ("no_pengumuman", "ticker", "announced_at", "announced_date", "event_type", "title", "subject", "jenis", "pdf_url", "raw",
        "source", "source_tier")
CHUNK_DAYS = 31


def _row(e: CorpEvent, source: str, tier: int) -> tuple:
    return (e.no_pengumuman, e.ticker, e.announced_at, e.announced_date, e.event_type, e.title, e.subject, e.jenis, e.pdf_url,
            json.dumps(e.raw, ensure_ascii=False), source, tier)


def windows(start: date, end: date, days: int = CHUNK_DAYS) -> list[tuple[date, date]]:
    """[start, end] cut into runs of at most `days` days, oldest first."""
    out, a = [], start
    while a <= end:
        b = min(a + timedelta(days=days - 1), end)
        out.append((a, b))
        a = b + timedelta(days=1)
    return out


def collect(start: date, end: date, *, src: IdxEventsSource | None = None) -> tuple[str, int, str]:
    """Ask every window of [start, end], store the events. Returns (status, rows stored, detail) and logs one run_log row per window.
    Stops at the first window that fails, so a refusal by IDX is not followed by more requests; the windows already stored stay."""
    from .db import connect, upsert_many

    src = src or IdxEventsSource()
    stored, notes = 0, []
    for a, b in windows(start, end):
        res = src.fetch(a, b)
        try:
            with connect() as conn, conn.cursor() as cur:
                if res.raw_bytes:
                    path, sha, n = artifacts.store(res.source, b, res.raw_bytes, ext=res.raw_ext, stem=f"{a.isoformat()}_{b.isoformat()}")
                    artifacts.record(cur, res.source, b, path, sha, n)
                n_rows = 0
                if res.status == "ok":
                    n_rows = upsert_many(cur, "corp_events", COLS, [_row(e, res.source, res.source_tier) for e in res.rows],
                                         conflict=("no_pengumuman",), update=COLS[1:])
                cur.execute("INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at) "
                            "VALUES (%s, %s, %s, %s, %s, now())", (PHASE, b, res.status, n_rows, res.detail or None))
        except Exception as exc:  # noqa: BLE001
            return "error", stored, f"{a}..{b}: {type(exc).__name__}: {exc}"
        stored += n_rows
        notes.append(f"{a}..{b}: {res.status} {n_rows}")
        if res.status in ("error", "blocked"):
            return res.status, stored, f"{a}..{b}: {res.detail}; later windows not requested"
    return ("ok" if stored else "no_data"), stored, "; ".join(notes)
