"""Progress of the LBRE backfill (`scripts/backfill_lbre.sh`) for the /health page, so nobody has to ask how far it has got.

What the backfill does: it reads the monthly registry reports (LBRE) announced on IDX since Jul 2023 into `free_float_monthly` (holder counts for the
"number of shareholders" test), one announcement month at a time, newest first, slowly (a pause between PDFs, a daily cap, a stop on IDX HTTP 429).

Two sources, and the page says which one a number comes from:
  * the DATABASE: reports stored per announcement month (`free_float_monthly`), and how many were fetched in the last hour (the pace);
  * the script's own FILES in the scratch folder (`lbre-backfill.done`, `.count`, `.log`; `VG_LBRE_DIR` overrides the folder, default `<repo's parent>/vg-scratch`):
    which months are finished, how many PDFs today against the daily cap, and the last start / chunk / STOP event with its reason.
Whether the process is running is INFERRED (rows were fetched in the last ACTIVE_MINUTES, or the log's last event is recent): the page says so; nothing here
can see a process. Without the files the page still shows the database numbers and marks the rest as not available.

`parse_*` and `view` are pure and tested; `load*` are the only parts that touch the database or the file system (SELECT / read only).
"""

from __future__ import annotations

import math
import os
import re
from datetime import date, datetime
from pathlib import Path
from statistics import median

FIRST_MONTH = date(2023, 7, 1)      # IDX has LBRE announcements from Jul 2023
DAILY_CAP = 7000                    # the same default as LBRE_DAILY_CAP in scripts/backfill_lbre.sh
ACTIVE_MINUTES = 30                 # rows fetched within this many minutes = working. A day's work is committed at once and its rows carry the time the day STARTED;
                                    # most reports are announced on 2-3 days of the month (up to ~370), so a busy day takes ~20 minutes before its rows appear
RECENT_LOG_MINUTES = 90             # a log event this recent also counts as "working" (a chunk takes ~1 h between two log lines)
TAIL_BYTES = 200_000
STALE_PAUSE_MINUTES = 24 * 60        # an end-of-day pause older than this was never resumed
MIN_PACE = 300                     # reports an hour below which no estimate is made: a run that has just restarted (or was stopped) would give a silly figure
TYPICAL_REPORTS = 880               # reports in a normal month, used only until months have finished to measure it from
_DONE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{4}-\d{2}-\d{2}) (?:skip|refetch) ok\b")
_COUNT = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d+)\s*$")
_LOG = re.compile(r"^(\d{4}-\d{2}-\d{2}T\S+) (.*)$")


def month_start(d: date) -> date:
    return d.replace(day=1)


def months_between(first: date, last: date) -> list[date]:
    """Month starts from `first` to `last` inclusive, NEWEST first (the backfill's own order)."""
    out, y, m = [], first.year, first.month
    while (y, m) <= (last.year, last.month):
        out.append(date(y, m, 1))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out[::-1]


def parse_done(text: str) -> set[date]:
    """Announcement months whose chunk finished: lines like `2026-04-01 2026-04-30 skip ok errors=1` of the done file."""
    out = set()
    for line in text.splitlines():
        m = _DONE.match(line)
        if m:
            out.add(month_start(date.fromisoformat(m.group(1))))
    return out


def parse_count(text: str, day: date) -> int:
    """Announcements processed on `day` (the cap counts per calendar day): lines like `2026-11-18 912` of the count file."""
    return sum(int(m.group(2)) for m in (_COUNT.match(ln) for ln in text.splitlines()) if m and m.group(1) == day.isoformat())


def parse_log(text: str) -> list[dict]:
    """Events of the log, oldest first: {at, kind, text}; kind is start / chunk / warning / stop / finished / other."""
    events = []
    for line in text.splitlines():
        m = _LOG.match(line)
        if not m:
            continue
        try:
            at = datetime.fromisoformat(m.group(1))
        except ValueError:
            continue
        msg = m.group(2).strip()
        kind = ("stop" if msg.startswith("STOP:") else "start" if msg.startswith("LBRE backfill start") else "finished" if msg.startswith("LBRE backfill finished")
                else "warning" if msg.startswith("WARNING") else "chunk" if " done in " in msg else "other")
        events.append({"at": at, "kind": kind, "text": msg})
    return events


def stop_reason(text: str) -> tuple[str, str]:
    """(plain label, level) for a `STOP: ...` log line. The cap is a planned pause, everything else needs a look."""
    t = text.removeprefix("STOP:").strip()
    if "cap of" in t:
        return "paused for today: the daily cap was reached, it continues when the script is started again tomorrow", "warn"
    if "streak" in t:
        return "stopped by IDX: a streak of failed downloads (it refused or the session went bad). Wait, probe with one request, then start the script again", "bad"
    if "429" in t:
        return "stopped by IDX: HTTP 429 (rate limit). Do not restart at once; wait, then probe with one request", "bad"
    if "relay" in t:
        return "stopped: the relay to the home connection is down (open it again, then start the script)", "warn"
    if "EOD" in t or "eod" in t:
        return "paused for the end-of-day window (it never runs into it); start it again after the EOD", "warn"
    if "still has errors" in t:
        return "stopped: a chunk kept failing after 3 tries (stored rows stay)", "bad"
    return "stopped: " + t[:160], "bad"


def _ago(minutes: float) -> str:
    if minutes < 1:
        return "just now"
    if minutes < 90:
        return f"{round(minutes)} min ago"
    return f"{minutes / 60:.1f} h ago" if minutes < 2880 else f"{minutes / 1440:.1f} days ago"


def view(db: dict | None, files: dict | None, now: datetime) -> dict | None:
    """Template data, or None when there is nothing to show (no stored report and no backfill file).
    db = {"months": [(month_start, reports, with_holders)], "recent": n fetched in the last ACTIVE_MINUTES, "hour": n in the last 60 min,
          "last_fetch": datetime | None}; files = {"done": str | None, "count": str | None, "log": str | None} or None."""
    if not db or not db.get("months"):
        if not files or not files.get("log"):
            return None
        db = {"months": [], "recent": 0, "hour": 0, "last_fetch": None}
    by_month = {m: (r, h) for m, r, h in db["months"]}
    target = months_between(FIRST_MONTH, month_start(now.date()))
    have_files = bool(files and (files.get("done") is not None or files.get("log") is not None))
    done = parse_done(files["done"]) if have_files and files.get("done") else set()
    events = parse_log(files["log"]) if have_files and files.get("log") else []

    peak = max((r for r, _h in by_month.values()), default=0) or 1
    rows = []
    for m in target:
        r, h = by_month.get(m, (0, 0))
        if have_files and m in done:
            status, cls = "done", "pos"
        elif r > 0:
            status, cls = ("in progress or partial" if have_files else "stored"), ""
        else:
            status, cls = "waiting", "na"
        rows.append({"month": m.strftime("%b %Y"), "reports": f"{r:,}", "holders": f"{h:,}", "pct": round(r / peak * 100), "status": status, "cls": cls})
    n_done = sum(1 for m in target if m in done) if have_files else sum(1 for m in target if by_month.get(m, (0, 0))[0] > 0)
    total_holders = sum(h for _r, h in by_month.values())

    # state: from the log's last event, confirmed (or not) by the rows fetched lately
    last_fetch = db.get("last_fetch")
    since_fetch = (now - last_fetch).total_seconds() / 60 if last_fetch else None
    active = bool(db.get("recent")) or (since_fetch is not None and since_fetch <= ACTIVE_MINUTES)
    last = events[-1] if events else None
    since_log = (now - last["at"]).total_seconds() / 60 if last else None
    if not have_files or not events:
        state, level, why = ("working" if active else "no log here"), ("ok" if active else "warn"), (
            f"rows were fetched in the last {ACTIVE_MINUTES} minutes" if active else "the backfill log is not available on this machine")
    elif last["kind"] == "stop":
        why, level = stop_reason(last["text"])
        state = "stopped"
        if why.startswith("paused for the end-of-day window") and since_log is not None and since_log > STALE_PAUSE_MINUTES:
            # 3 Dec 2026: the page still said "paused for the EOD window" six days after the 27 Nov stop; a pause that old is a stop.
            why = f"stopped for the end-of-day window {_ago(since_log)} and not started again since; start it again outside the EOD window"
    elif last["kind"] == "finished":
        state, level, why = "finished", "ok", "every chunk of the plan has run"
    elif active or (since_log is not None and since_log <= RECENT_LOG_MINUTES):
        state, level, why = "working", "ok", f"rows were fetched {_ago(since_fetch)}" if since_fetch is not None else "the log's last line is recent"
    else:
        gap = _ago(since_fetch) if since_fetch is not None else "a long time"
        state, level, why = "no activity", "warn", f"nothing fetched for {gap}: the process may have ended or been killed"

    # pace and a rough estimate of what is left
    done_counts = [by_month[m][0] for m in target if m in done and by_month.get(m, (0, 0))[0] >= 100]
    typical = round(median(done_counts)) if len(done_counts) >= 3 else TYPICAL_REPORTS
    remaining = sum(max(0, typical - by_month.get(m, (0, 0))[0]) for m in target if m not in done) if have_files else None
    hour = int(db.get("hour") or 0)
    est = None
    if remaining is not None and remaining > 0 and hour >= MIN_PACE and state == "working":
        est = (f"about {remaining:,} reports to go: ~{remaining / hour:.0f} h of running at this pace, "
               f"~{max(1, math.ceil(remaining / DAILY_CAP))} day(s) with the {DAILY_CAP:,} a day cap")
    today_n = parse_count(files["count"], now.date()) if have_files and files.get("count") else (0 if have_files else None)       # the count file appears when a chunk ends
    return {
        "level": level, "state": state, "why": why, "last_event": (
            {"at": last["at"].strftime("%d %b %H:%M"), "text": last["text"][:220], "kind": last["kind"]} if last else None),
        "months_done": n_done, "months_total": len(target), "months_pct": round(n_done / len(target) * 100) if target else 0,
        "holders_total": f"{total_holders:,}", "hour": f"{hour:,}", "rate_known": hour > 0, "estimate": est,
        "remaining": None if remaining is None else f"{remaining:,}", "typical": f"{typical:,}",
        "today": None if today_n is None else f"{today_n:,}", "today_pct": None if today_n is None else min(100, round(today_n / DAILY_CAP * 100)),
        "cap": f"{DAILY_CAP:,}", "files": have_files, "rows": rows,
        "last_fetch": None if last_fetch is None else last_fetch.strftime("%d %b %H:%M:%S"),
    }


# ---- the parts that touch the outside world ------------------------------------------------------------------------------------------

def scratch_dir() -> Path:
    """VG_LBRE_DIR, else `<repo's parent>/vg-scratch` (where the one-off script and its files live on the VPS; AGENTS.md section 2)."""
    env = os.environ.get("VG_LBRE_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[3].parent / "vg-scratch"


def _read(path: Path, tail: bool = False) -> str | None:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if tail and size > TAIL_BYTES:
                fh.seek(size - TAIL_BYTES)
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None


def load_files(folder: Path | None = None) -> dict | None:
    """The three files of the script; None when none of them exists (the backfill never ran on this machine)."""
    d = folder or scratch_dir()
    out = {"done": _read(d / "lbre-backfill.done"), "count": _read(d / "lbre-backfill.count"), "log": _read(d / "lbre-backfill.log", tail=True)}
    return out if any(v is not None for v in out.values()) else None


def load_db() -> dict:
    """Reports per announcement month and the recent pace (SELECT only)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT date_trunc('month', announced_at)::date, count(*), count(holders) FROM free_float_monthly "
                    "WHERE announced_at >= %s GROUP BY 1 ORDER BY 1", (FIRST_MONTH,))
        months = cur.fetchall()
        cur.execute("SELECT count(*) FILTER (WHERE fetched_at > now() - make_interval(mins => %s)), "
                    "count(*) FILTER (WHERE fetched_at > now() - interval '60 minutes'), max(fetched_at) FROM free_float_monthly", (ACTIVE_MINUTES,))
        recent, hour, last = cur.fetchone()
    return {"months": [(m, int(r), int(h)) for m, r, h in months], "recent": int(recent or 0), "hour": int(hour or 0), "last_fetch": last}


def load() -> tuple[dict | None, dict | None]:
    """(database numbers, script files). Each part fails on its own: a missing file never hides the database numbers."""
    return load_db(), load_files()
