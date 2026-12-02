"""Complete broker tables (`vg collect-broker-full`): for each stock and day, EVERY broker that traded it, into `broker_flows_full`.

Why a table of its own. `broker_flows` keeps the 20 biggest NET BUYERS of each stock-day (that is what the feed returns by default): no net
seller, and a broker's days outside the top 20 missing. The BROKER-* signals under forward test are computed from it, so it must not change
under them. The feed's `all_data=true` returns every broker for the same 1 call (BBCA, 6 Nov 2026: 71 brokers, bought 817B = sold 817B), and this
module stores that in a separate table that only the broker stalker and inventory pages read. Nothing computed from `broker_flows` reads it.

A table is stored only when it is COMPLETE: bought and sold value agree within 1% (every trade has two sides). Anything else is reported as
`no_data` and left out, so a partial table can never pass for a full one. Every raw response (complete or not) is archived under
`vektorgauss_full/<ticker>/<sha>.json` and each row carries its `raw_sha` (user directive 10 Nov 2026: data pulled from an API is kept for
research; the feed's quota shrinks ≈ 6 Dec 2026, so a response not kept then cannot be fetched again).

Quota: one call per stock-day, the same universe as `collect-broker-summary --full` (watchlist, holdings, every liquid name and the radar
extras: about 165 calls for a day, measured 6 Nov 2026).
"""

from __future__ import annotations

from datetime import date

from . import artifacts
from .collect import (
    CollectOutcome,
    _feed_loop,
    _log,
    _log_error,
    _with_feed_notes,
    plan_broker_full,
)
from .config import CONFIG
from .db import connect, upsert_many
from .sources.vektorgauss import VgFullBrokerSource

PHASE = "collect_broker_full"
TABLE = "broker_flows_full"
TOLERANCE = 0.01                      # bought vs sold value, relative
_COLS = ("session_date", "ticker", "broker_code", "side_flag", "buy_val", "sell_val", "buy_vol", "sell_vol", "raw_sha")


def archive(source: str, session_date: date, ticker: str, raw: bytes | None) -> str | None:
    """Keep the exact response bytes (immutable, deduped by sha256) and record them in raw_artifacts; returns the sha256 for row lineage.
    A failure to archive is logged but never stops the parsed rows from being stored."""
    if not raw:
        return None
    try:
        path, sha, n = artifacts.store(source, session_date, raw, stem=ticker)
        with connect() as conn, conn.cursor() as cur:
            artifacts.record(cur, source, session_date, path, sha, n)
        return sha
    except Exception as exc:  # noqa: BLE001
        _log_error(session_date, exc, f"{PHASE}_archive")
        return None


# ---- Illiquid history before the feed quota shrinks (user decision 10 Nov 2026) ------------------------------------------------
# K7 (`vg broker-deep`) only ever fetched liquid / sticky / radar names, so ~533k traded stock-days since 2023 have no broker table at
# all (2023: 0% of illiquid names). The feed's quota drops to 1k/day around 6 Dec 2026, after which they could not be fetched in any
# useful time. User chose: stock-days that traded more than Rp0.1B (~260k calls), as COMPLETE tables (all_data) into this table.
# Every response is archived raw (see `archive`). Runs after K7 in the nightly task, inside the same call budget, newest day first.
ILLIQUID_PHASE = "broker_illiquid"
ILLIQUID_MIN_VALUE = 100_000_000          # Rp0.1B traded that day
ILLIQUID_START = date(2023, 1, 2)
HOST_MIN_FREE_GB = 10                     # stop when the Windows drive that holds WSL's disk gets this low (10 Nov: C: filled up once)


def host_free_gb(path: str | None = None) -> float | None:
    """Free space of the HOST drive (WSL's virtual disk grows there; `df /` inside WSL says nothing). None where there is no such
    mount (e.g. the VPS), in which case no guard applies."""
    import os
    import shutil

    p = path or os.environ.get("VG_HOST_DRIVE", "/mnt/c")
    if not os.path.isdir(p):
        return None
    return shutil.disk_usage(p).free / 1024**3


def plan_illiquid(start: date = ILLIQUID_START, end: date | None = None, *, min_value: float = ILLIQUID_MIN_VALUE) -> list[tuple[date, list[str]]]:
    """(day, tickers) newest day first: stock-days that traded more than `min_value` and have NO broker data yet: not in broker_flows,
    not in broker_flows_full, and no archived all_data response (an incomplete table is archived but not stored: never ask twice)."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT p.session_date, array_agg(p.ticker ORDER BY p.value DESC)
            FROM price_bars p
            WHERE p.session_date BETWEEN %(s)s AND coalesce(%(e)s, p.session_date) AND p.value > %(v)s
              AND NOT EXISTS (SELECT 1 FROM broker_flows b WHERE b.session_date = p.session_date AND b.ticker = p.ticker)
              AND NOT EXISTS (SELECT 1 FROM {TABLE} f WHERE f.session_date = p.session_date AND f.ticker = p.ticker)
              AND NOT EXISTS (SELECT 1 FROM raw_artifacts r WHERE r.source = %(src)s AND r.logical_date = p.session_date
                              AND r.path LIKE '%%/' || %(src)s || '/' || p.ticker || '/%%')
            GROUP BY p.session_date ORDER BY p.session_date DESC
            """,
            {"s": start, "e": end, "v": min_value, "src": VgFullBrokerSource.name},
        )
        return [(d, list(t)) for d, t in cur.fetchall()]


def backfill_illiquid(start: date = ILLIQUID_START, end: date | None = None, *, budget: int, delay: float | None = None,
                      min_value: float = ILLIQUID_MIN_VALUE, min_free_gb: float = HOST_MIN_FREE_GB, plan_only: bool = False,
                      free_gb=host_free_gb) -> dict:
    """Fill the illiquid stock-days inside a call budget, newest day first; a day is started only when it fits the budget left and the
    host drive has room. Stops at a day that fails outright (quota / ban). Resumable: what is stored or archived is never asked again."""
    plan = plan_illiquid(start, end, min_value=min_value)
    out = {"pending_days": len(plan), "pending_calls": sum(len(t) for _d, t in plan), "calls": 0, "filled": [], "stored": 0,
           "outcomes": [], "stopped": None}
    if plan_only or not plan:
        return out
    pause = CONFIG.feed_delay_seconds if delay is None else delay
    for d, todo in plan:
        if out["calls"] + len(todo) > budget:
            out["stopped"] = "budget"
            break
        free = free_gb()
        if free is not None and free < min_free_gb:
            out["stopped"] = f"host drive has {free:.1f} GB free (< {min_free_gb} GB): free space, then it carries on"
            break
        run = _feed_loop(todo, lambda t, d=d: collect_one(d, t, use_date=True), pause)
        out["calls"] += run.ok + run.no_data + run.errors
        out["stored"] += run.ok
        out["outcomes"].extend(run.failures)
        if run.aborted:
            out["stopped"] = _with_feed_notes(run, f"feed failed on {d}")
            break
        out["filled"].append(d)
    left = [(d, t) for d, t in plan if d not in set(out["filled"])]
    out["pending_days"], out["pending_calls"] = len(left), sum(len(t) for _d, t in left)
    try:
        with connect() as conn, conn.cursor() as cur:
            _log(cur, out["filled"][0] if out["filled"] else date.today(), "error" if out["stopped"] not in (None, "budget") else "ok",  # noqa: DTZ011
                 out["stored"], f"{out['calls']} calls, {len(out['filled'])} days; {out['pending_calls']:,} calls left"
                 + (f"; stopped: {out['stopped']}" if out["stopped"] else ""), ILLIQUID_PHASE)
    except Exception:  # noqa: BLE001, S110 - a failed log line must not hide the run
        pass
    return out


def complete(rows) -> tuple[bool, float, float]:
    """(is the table complete, total bought, total sold). Complete = something was traded and bought and sold agree within TOLERANCE."""
    buy = float(sum((r.buy_val or 0) for r in rows))
    sell = float(sum((r.sell_val or 0) for r in rows))
    return (buy > 0 and abs(buy - sell) <= TOLERANCE * buy), buy, sell


def collect_one(session_date: date, ticker: str, *, use_date: bool) -> CollectOutcome:
    """One stock, one day: fetch, check, store. Never raises."""
    try:
        res = VgFullBrokerSource().fetch(session_date, ticker, use_date=use_date)
    except Exception as exc:  # noqa: BLE001
        _log_error(session_date, exc, PHASE)
        return CollectOutcome(session_date, "error", 0, f"{ticker}: {exc}")
    sha = archive(res.source, session_date, ticker, res.raw_bytes)   # every response, incomplete ones too: the bytes are the research record
    if res.status != "ok":
        return CollectOutcome(session_date, res.status, 0, f"{ticker}: {res.detail}" if res.detail else ticker)
    ok, buy, sell = complete(res.rows)
    if not ok:
        return CollectOutcome(session_date, "no_data", 0, f"{ticker}: incomplete table (bought {buy:,.0f} vs sold {sell:,.0f}) - not stored")
    rows = [(session_date, ticker, r.broker_code, r.side_flag, r.buy_val, r.sell_val, r.buy_vol, r.sell_vol, sha) for r in res.rows]
    try:
        with connect() as conn, conn.cursor() as cur:
            n = upsert_many(cur, TABLE, _COLS, rows, conflict=("ticker", "session_date", "broker_code"),
                            update=("side_flag", "buy_val", "sell_val", "buy_vol", "sell_vol", "raw_sha"))
    except Exception as exc:  # noqa: BLE001
        _log_error(session_date, exc, PHASE)
        return CollectOutcome(session_date, "error", 0, f"{ticker}: {exc}")
    return CollectOutcome(session_date, "ok", n, ticker)


def _collect_day(session_date: date | None, delay: float | None, budget: int | None, core_only: bool = False) -> tuple[list[CollectOutcome], int]:
    plan = plan_broker_full(session_date=session_date, have_table=TABLE, core_only=core_only)
    latest = plan["latest"]
    if latest is None:
        return [CollectOutcome(session_date or date.today(), "error", 0, plan.get("reason") or "no trading_calendar rows - run collect-price first")], 0  # noqa: DTZ011
    todo = plan["todo"] if budget is None else plan["todo"][: max(0, int(budget))]
    dated = latest != plan["newest"]
    pause = CONFIG.feed_delay_seconds if delay is None else delay
    run = _feed_loop(todo, lambda t: collect_one(latest, t, use_date=dated), pause)
    calls = run.ok + run.no_data + run.errors
    left = len(plan["todo"]) - len(todo)
    detail = (f"{len(plan['universe'])} names{' (liquid first)' if core_only else ''}: stored {run.ok}, not stored {run.no_data} (no data or incomplete), errors {run.errors}, "
              f"already had {len(plan['have'])}" + (f", {left} left for the budget" if left else ""))
    detail = _with_feed_notes(run, detail)
    status = "error" if run.aborted else "ok"
    try:
        with connect() as conn, conn.cursor() as cur:
            _log(cur, latest, status, run.rows, detail, PHASE)
    except Exception:  # noqa: BLE001, S110 - a failed log line must not hide the run
        pass
    return [*run.failures, CollectOutcome(latest, status, run.rows, detail)], calls


def collect_day(*, session_date: date | None = None, delay: float | None = None, budget: int | None = None, core_only: bool = False) -> list[CollectOutcome]:
    """The full pass for one day: the newest trading day by default, or `session_date` (history, dated request). Idempotent: names already
    stored are skipped (0 calls). `budget` caps the calls of this day. Returns the failures plus one summary line, which is also logged."""
    return _collect_day(session_date, delay, budget, core_only)[0]


def recent_sessions(n: int) -> list[date]:
    """The newest `n` trading days, newest first."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date FROM trading_calendar ORDER BY session_date DESC LIMIT %s", (int(n),))
        return [r[0] for r in cur.fetchall()]


def collect_recent(sessions: int = 1, *, budget: int | None = None, delay: float | None = None, core_only: bool = False) -> list[CollectOutcome]:
    """The newest `sessions` trading days, NEWEST FIRST, inside an overall call budget (None = no cap). Stops at the first day that fails
    outright, or when the budget is used up; a rerun carries on, because stored names are skipped. `core_only` (CLI `--liquid-first`): watchlist, holdings and the
    names liquid ON THE DAY only (no sticky or radar extras), so a history backfill gets the liquid names for every day before it widens to the rest."""
    left = budget
    out: list[CollectOutcome] = []
    for d in recent_sessions(sessions):
        if left is not None and left <= 0:
            break
        res, calls = _collect_day(d, delay, left, core_only)
        out.extend(res)
        if left is not None:
            left -= calls
        if res[-1].status == "error":
            break
    return out
