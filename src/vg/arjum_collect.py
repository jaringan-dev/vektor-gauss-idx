"""Collectors for the company data of the arjum feed: market cap, financial statements, insider transactions, rankings, screener list.

Added 26 Nov 2026 (owner: use more of the feed and fill the company pages). Rules this module follows, each from a past incident:
  * every response is archived raw first (`artifacts.store`, never overwritten) and the rows carry its sha (raw-archive rule, 10 Nov);
  * every request goes through `feedcalls.get` (inside the sources), so `vg feed-calls` shows what these commands cost;
  * a backfill takes the shared feed lock (`runlock.FEED_BACKFILL`): two at once spend the quota twice as fast (17 Nov);
  * a daily cap (`daily_cap`) is read from `feed_call_log`, so reruns cannot silently exceed it; `--budget` can only lower it;
  * no backfill inside the EOD window 18:45-21:30 WIB on weekdays (`in_eod_window`), there is deliberately no switch to override it;
  * the first blocked response (HTTP 401/403/429) stops the run; 10 errors in a row stop it too; nothing is retried here;
  * data already stored costs 0 requests.
Nothing here touches the engine, the ruleset or `outcomes2` (observation mode): the tables are read only by the web pages.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo

from . import artifacts, collect
from .config import CONFIG
from .sources import arjum_company as ac
from .sources.arjum_company import (
    ArjumFinancialsSource,
    ArjumInsidersSource,
    ArjumMarketCapSource,
    ArjumMoversSource,
    ArjumScreenerSource,
)

WIB = ZoneInfo("Asia/Jakarta")
COMMANDS = ("collect-market-cap", "collect-movers", "collect-screener", "collect-financials", "collect-insiders")
CAP_UNTIL = date(2026, 12, 17)        # the plan quota drops from 61,000 to 1,000 a day around this date (AGENDA-VPS.md item 14)
CAP_BEFORE, CAP_AFTER = 1000, 100     # requests a day these commands may add: until / after CAP_UNTIL (owner decision 26 Nov 2026)
EOD_WINDOW = (dtime(18, 45), dtime(21, 30))
MAX_ERROR_STREAK = 10
NO_DATA_RETRY_DAYS = 90               # a stock the feed has no statements for is asked again after this many days (a new listing files later)
UPDATE_MODES = ("first", "rest", "updates")


@dataclass
class RunResult:
    calls: int = 0
    stored: int = 0
    ok: int = 0
    no_data: int = 0
    errors: int = 0
    stopped: str | None = None
    pending: int = 0
    outcomes: list = field(default_factory=list)


def today_wib(now: datetime | None = None) -> date:
    return (now or datetime.now(WIB)).astimezone(WIB).date()


def in_eod_window(now: datetime | None = None) -> bool:
    """Weekdays 18:45-21:30 WIB: the EOD job and its feed quota own that time (AGENTS.md section 2; holidays are not checked: stricter, not looser)."""
    n = (now or datetime.now(WIB)).astimezone(WIB)
    return n.weekday() < 5 and EOD_WINDOW[0] <= n.time() < EOD_WINDOW[1]


def daily_cap(today: date | None = None) -> int:
    """Requests a day these commands may spend: VG_COMPANY_DAILY_CAP, else 1,000 until 17 Dec 2026 and 100 afterwards."""
    env = os.environ.get("VG_COMPANY_DAILY_CAP", "").strip()
    if env.isdigit():
        return int(env)
    return CAP_BEFORE if (today or today_wib()) < CAP_UNTIL else CAP_AFTER


def logged_today(cur, day: date) -> int:
    """Requests these commands already made today (feed_call_log is written when a command ends, so a run in progress is not in it)."""
    cur.execute("SELECT coalesce(sum(calls), 0) FROM feed_call_log WHERE day = %s AND command = ANY(%s)", (day, list(COMMANDS)))
    return int(cur.fetchone()[0])


def budget_for(requested: int | None, *, day: date | None = None) -> int:
    """What this run may spend: the daily cap minus today's earlier runs, lowered further by `requested` (never raised)."""
    from .db import connect

    day = day or today_wib()
    with connect() as conn, conn.cursor() as cur:
        left = max(daily_cap(day) - logged_today(cur, day), 0)
    return left if requested is None else min(requested, left)


def _loop(items: Iterable, fetch_one: Callable, *, budget: int, pause: float = 0.0) -> RunResult:
    """fetch_one(item) -> (CollectOutcome, requests_made). Stops at the budget, at the first blocked response, and after MAX_ERROR_STREAK errors in a row."""
    run, streak = RunResult(), 0
    for item in items:
        if run.calls >= budget:
            run.stopped = "budget"
            break
        out, n = fetch_one(item)
        run.calls += n
        run.stored += out.rows
        run.outcomes.append(out)
        if out.status == "ok":
            run.ok, streak = run.ok + 1, 0
        elif out.status == "no_data":
            run.no_data, streak = run.no_data + 1, 0
        else:
            run.errors, streak = run.errors + 1, streak + 1
            if out.status == "blocked":
                run.stopped = f"blocked: {out.detail}"
                break
            if streak >= MAX_ERROR_STREAK:
                run.stopped = f"{MAX_ERROR_STREAK} errors in a row (quota or feed?): {out.detail}"
                break
        if pause:
            time.sleep(pause)
    return run


def _universe(cur, tickers: list[str] | None = None) -> list[str]:
    """Stocks on the newest session, most traded first, so a run cut short has covered the stocks people look at; or exactly `tickers`."""
    if tickers:
        return [t.upper() for t in dict.fromkeys(tickers)]
    cur.execute("SELECT ticker FROM price_bars WHERE session_date = (SELECT max(session_date) FROM price_bars) "
                "ORDER BY value DESC NULLS LAST, ticker")
    return [r[0] for r in cur.fetchall()]


def _store(res: ac.ArjumResult, logical: date, stem: str):
    """Archive the raw response; the parsed rows are only stored together with its sha."""
    return collect._store_raw(res.source, logical, res.raw_bytes, stem=stem)


def _run_log(phase: str, day: date, run: RunResult, *, note: str = "") -> None:
    from .db import connect

    status = ("blocked" if (run.stopped or "").startswith("blocked") else "error" if run.errors and not run.ok else
              "ok" if run.ok else "no_data")
    detail = "; ".join(x for x in (f"{run.calls} requests", f"{run.errors} errors" if run.errors else "",
                                   f"stopped: {run.stopped}" if run.stopped else "", note) if x)
    try:
        with connect() as conn, conn.cursor() as cur:
            collect._log(cur, day, status, run.stored, detail, phase)
    except Exception as exc:  # noqa: BLE001 - reported, never hidden
        print(f"run_log write failed: {type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------------------------------------------
# Market cap (daily, whole market)
# ---------------------------------------------------------------------------------------------------------------

MC_COLS = ("session_date", "ticker", "name", "close", "listed_shares", "market_cap", "turnover_ratio", "raw_sha", "source", "source_tier")


def _persist_market_cap(cur, res: ac.ArjumResult, sd: date, sha: str | None) -> int:
    from .db import upsert_many

    rows = [(sd, r["ticker"], r["name"], r["close"], r["listed_shares"], r["market_cap"], r["turnover_ratio"], sha, res.source, res.source_tier)
            for r in res.rows]
    return upsert_many(cur, "market_cap_daily", MC_COLS, rows, conflict=("session_date", "ticker"), update=MC_COLS[2:])


def collect_market_cap(day: date | None = None, *, force: bool = False, pause: float | None = None) -> RunResult:
    """The whole market in pages of 50 (~20 requests). The first page says which day the feed is showing and how many stocks it has; when
    that day is already stored the other pages are not requested (1 request)."""
    from .db import connect

    pause = CONFIG.feed_delay_seconds if pause is None else pause
    run = RunResult()
    src = ArjumMarketCapSource()
    first = ArjumMarketCapSource().fetch(1, ac.PER_PAGE_MAX, day)
    run.calls += 1
    sd = (first.meta or {}).get("date") or day or today_wib()
    if first.status != "ok":
        run.errors, run.stopped = (1, first.detail or first.status) if first.status != "no_data" else (0, None)
        run.no_data = 1 if first.status == "no_data" else 0
        run.outcomes.append(collect.CollectOutcome(sd, first.status, 0, first.detail))
        _run_log("collect_market_cap", sd, run)
        return run
    total, pages = first.meta.get("total") or 0, first.meta.get("total_pages") or 1
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM market_cap_daily WHERE session_date = %s", (sd,))
            have = cur.fetchone()[0]
    except Exception as exc:  # noqa: BLE001
        have = 0
        run.outcomes.append(collect.CollectOutcome(sd, "error", 0, f"count: {exc}"))
    if have and total and have >= total - 5 and not force:
        run.no_data = 1
        run.outcomes.append(collect.CollectOutcome(sd, "ok", 0, f"{sd} already stored ({have} of {total} stocks): other pages not requested"))
        _run_log("collect_market_cap", sd, run, note="already stored")
        return run

    def persist(res: ac.ArjumResult, page: int):
        art = _store(res, sd, f"p{page}")
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, sd, *art)
            return _persist_market_cap(cur, res, sd, art[1] if art else None)

    n = persist(first, 1)
    run.ok, run.stored = 1, n
    for page in range(2, pages + 1):
        if pause:
            time.sleep(pause)
        res = src.fetch(page, ac.PER_PAGE_MAX, day if day else sd)
        run.calls += 1
        if res.status == "ok":
            run.ok += 1
            run.stored += persist(res, page)
        else:
            run.errors += 1
            run.outcomes.append(collect.CollectOutcome(sd, res.status, 0, f"page {page}: {res.detail}"))
            run.stopped = f"page {page}: {res.detail or res.status}"
            break
    run.outcomes.append(collect.CollectOutcome(sd, "ok" if not run.errors else "error", run.stored, f"{run.ok}/{pages} pages, {run.stored} stocks"))
    _run_log("collect_market_cap", sd, run)
    return run


# ---------------------------------------------------------------------------------------------------------------
# Rankings and the feed's screener list (daily snapshots, small)
# ---------------------------------------------------------------------------------------------------------------

MV_COLS = ("session_date", "category", "list_name", "rank", "ticker", "last_price", "change", "change_pct", "freq", "lot", "value",
           "market_status", "raw_sha", "source", "source_tier")


def collect_movers(*, categories=ac.MOVER_CATEGORIES, n: int = 20, pause: float | None = None, now: datetime | None = None) -> RunResult:
    """Today's rankings (4 requests). While the market is open the lists are partial, so nothing is stored then (run it after 16:05 WIB)."""
    from .db import connect, upsert_many

    pause = CONFIG.feed_delay_seconds if pause is None else pause
    sd = today_wib(now)
    run = RunResult()
    for i, cat in enumerate(categories):
        if i and pause:
            time.sleep(pause)
        res = ArjumMoversSource().fetch(cat, n)
        run.calls += 1
        if res.status != "ok":
            run.errors += res.status not in ("no_data",)
            run.no_data += res.status == "no_data"
            run.outcomes.append(collect.CollectOutcome(sd, res.status, 0, f"{cat}: {res.detail}"))
            if res.status == "blocked":
                run.stopped = f"blocked: {res.detail}"
                break
            continue
        art = _store(res, sd, cat)
        status = (res.meta or {}).get("market_status")
        if status == "open":
            run.no_data += 1
            run.outcomes.append(collect.CollectOutcome(sd, "no_data", 0, f"{cat}: market still open, not stored (raw kept)"))
            continue
        rows = [(sd, cat, r["list_name"], r["rank"], r["ticker"], r["last_price"], r["change"], r["change_pct"], r["freq"], r["lot"], r["value"],
                 status, art[1] if art else None, res.source, res.source_tier) for r in res.rows]
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, sd, *art)
            n_rows = upsert_many(cur, "feed_movers_daily", MV_COLS, rows, conflict=("session_date", "category", "list_name", "rank"), update=MV_COLS[4:])
        run.ok, run.stored = run.ok + 1, run.stored + n_rows
        run.outcomes.append(collect.CollectOutcome(sd, "ok", n_rows, f"{cat}: {n_rows} rows"))
    _run_log("collect_movers", sd, run)
    return run


SC_COLS = ("session_date", "ticker", "name", "raw_sha", "source", "source_tier")


def collect_screener(*, now: datetime | None = None) -> RunResult:
    """The feed's screener list for today (1 request): codes and names only; the whole response is archived."""
    from .db import connect, upsert_many

    sd = today_wib(now)
    run = RunResult(calls=1)
    res = ArjumScreenerSource().fetch()
    if res.status != "ok":
        run.errors += res.status not in ("no_data",)
        run.no_data += res.status == "no_data"
        run.stopped = f"blocked: {res.detail}" if res.status == "blocked" else None
        run.outcomes.append(collect.CollectOutcome(sd, res.status, 0, res.detail))
        _run_log("collect_screener", sd, run)
        return run
    art = _store(res, sd, "latest")
    rows = [(sd, r["ticker"], r["name"], art[1] if art else None, res.source, res.source_tier) for r in res.rows]
    with connect() as conn, conn.cursor() as cur:
        if art:
            artifacts.record(cur, res.source, sd, *art)
        # the list is the feed's answer for that day: a rerun replaces it whole
        cur.execute("DELETE FROM feed_screener_daily WHERE session_date = %s", (sd,))
        n = upsert_many(cur, "feed_screener_daily", SC_COLS, rows, conflict=("session_date", "ticker"), update=SC_COLS[2:])
    run.ok, run.stored = 1, n
    run.outcomes.append(collect.CollectOutcome(sd, "ok", n, f"{n} codes"))
    _run_log("collect_screener", sd, run)
    return run


# ---------------------------------------------------------------------------------------------------------------
# Financial statements (one request per stock and statement type)
# ---------------------------------------------------------------------------------------------------------------

FS_COLS = ("ticker", "report_type", "period", "year", "quarter", "label", "data", "feed_fetched_at", "raw_sha", "source", "source_tier")


def pending_financials(cur, *, tickers: list[str] | None = None, types=ac.REPORT_TYPES, period: str = "quarterly",
                       refresh_days: int | None = None) -> list[tuple[str, str]]:
    """(ticker, report_type) pairs with nothing stored (or, with refresh_days, nothing newer than that many days), most traded stocks first."""
    names = _universe(cur, tickers)
    cur.execute("SELECT ticker, report_type, max(fetched_at) FROM financial_statements WHERE period = %s GROUP BY 1, 2", (period,))
    have = {(t, r): f for t, r, f in cur.fetchall()}
    cur.execute("SELECT ticker, report_type, checked_at FROM financial_no_data WHERE period = %s", (period,))
    empty = {(t, r): at for t, r, at in cur.fetchall()}
    now = datetime.now(WIB).timestamp()
    out = []
    cutoff = None if refresh_days is None else now - refresh_days * 86400
    for t in names:
        for rt in types:
            f = have.get((t, rt))
            marked = empty.get((t, rt))
            if marked is not None and f is None and marked.timestamp() > now - NO_DATA_RETRY_DAYS * 86400:
                continue                                   # the feed had nothing for it recently: not asked again yet
            if f is None or (cutoff is not None and f.timestamp() < cutoff):
                out.append((t, rt))
    return out


def _financials_one(item: tuple[str, str], period: str, sd: date):
    from .db import connect, upsert_many

    ticker, rtype = item
    res = ArjumFinancialsSource().fetch(ticker, rtype, period)
    if res.status != "ok":
        if res.status == "no_data":                        # remember an empty answer (not an error, not a block) so it is not asked again every run
            with connect() as conn, conn.cursor() as cur:
                cur.execute("INSERT INTO financial_no_data (ticker, report_type, period, detail) VALUES (%s, %s, %s, %s) "
                            "ON CONFLICT (ticker, report_type, period) DO UPDATE SET checked_at = now(), detail = EXCLUDED.detail",
                            (ticker, rtype, period, (res.detail or "empty answer")[:200]))
        return collect.CollectOutcome(sd, res.status, 0, f"{ticker} {rtype}: {res.detail}"), 1
    art = _store(res, sd, f"{ticker}-{rtype}-{period}")
    from psycopg.types.json import Jsonb

    rows = [(ticker, rtype, period, r["year"], r["quarter"], r["label"], Jsonb(r["data"]), r["feed_fetched_at"],
             art[1] if art else None, res.source, res.source_tier) for r in res.rows]
    with connect() as conn, conn.cursor() as cur:
        if art:
            artifacts.record(cur, res.source, sd, *art)
        n = upsert_many(cur, "financial_statements", FS_COLS, rows, conflict=("ticker", "report_type", "period", "year", "quarter"),
                        update=FS_COLS[5:])
    return collect.CollectOutcome(sd, "ok", n, f"{ticker} {rtype}: {n} periods"), 1


def collect_financials(*, tickers: list[str] | None = None, types=ac.REPORT_TYPES, period: str = "quarterly", refresh_days: int | None = None,
                       budget: int | None = None, plan_only: bool = False, pause: float | None = None) -> RunResult:
    """Fill (or refresh) the statements. One request returns up to 40 periods, so a stock needs one request per type for its whole history.
    `--plan` counts what is pending without calling anything."""
    from .db import connect

    sd = today_wib()
    with connect() as conn, conn.cursor() as cur:
        todo = pending_financials(cur, tickers=tickers, types=types, period=period, refresh_days=refresh_days)
    run = RunResult(pending=len(todo))
    if plan_only or not todo:
        return run
    allowed = budget_for(budget, day=sd)
    pause = CONFIG.feed_delay_seconds if pause is None else pause
    r = _loop(todo, lambda it: _financials_one(it, period, sd), budget=allowed, pause=pause)
    r.pending = len(todo)
    _run_log("collect_financials", sd, r, note=f"{period}; {len(todo)} pending before the run")
    return r


# ---------------------------------------------------------------------------------------------------------------
# Insider transactions (pages of 15, newest first)
# ---------------------------------------------------------------------------------------------------------------

IT_COLS = ("ticker", "trade_date", "name", "action_type", "nationality", "previous_value", "previous_percentage", "current_value",
           "current_percentage", "changes_value", "changes_percentage", "price", "broker_code", "badges", "row_hash", "raw_sha", "source", "source_tier")


def pending_insiders(cur, mode: str, *, tickers: list[str] | None = None, since_days: int = 14) -> list[tuple[str, int]]:
    """(ticker, page) to request. first: stocks never read, page 1 (it tells how many pages the stock has). rest: the next unread page of
    stocks not yet complete. updates: page 1 again for complete stocks that filed an ownership report with IDX in the last `since_days`."""
    if mode not in UPDATE_MODES:
        raise ValueError(f"mode must be one of {UPDATE_MODES}")
    names = _universe(cur, tickers)
    cur.execute("SELECT ticker, total_pages, pages_done, complete FROM insider_fetch_state")
    state = {t: (tp, pd, c) for t, tp, pd, c in cur.fetchall()}
    if mode == "first":
        return [(t, 1) for t in names if t not in state]
    if mode == "rest":
        return [(t, state[t][1] + 1) for t in names if t in state and not state[t][2] and (state[t][0] or 0) > state[t][1]]
    cur.execute("SELECT DISTINCT ticker FROM disclosure_filings WHERE filed_date >= current_date - %s", (since_days,))
    filed = {r[0] for r in cur.fetchall()}
    return [(t, 1) for t in names if t in filed and t in state and state[t][2]]


_STATE_UPSERT = ("INSERT INTO insider_fetch_state (ticker, total, total_pages, pages_done, complete) VALUES (%s, %s, %s, %s, %s) "
                 "ON CONFLICT (ticker) DO UPDATE SET total = EXCLUDED.total, total_pages = EXCLUDED.total_pages, "
                 "pages_done = GREATEST(insider_fetch_state.pages_done, EXCLUDED.pages_done), complete = EXCLUDED.complete, updated_at = now()")
_STATE_SKIP = ("UPDATE insider_fetch_state SET pages_done = GREATEST(pages_done, %s), complete = (GREATEST(pages_done, %s) >= total_pages), "
               "updated_at = now() WHERE ticker = %s RETURNING total_pages, complete")


def _insiders_page(item: tuple[str, int], mode: str, sd: date):
    """One page of one stock -> (outcome, requests made, more). `more` = the stock has a next page that a 'rest' visit should read now.

    A page the feed answers with no readable rows (26 Nov 2026: BAYU page 4, asked again on every one of 110 passes and never moving on)
    is SKIPPED: its raw answer is kept, the stock's page counter moves past it and the outcome says so, instead of leaving the page pending forever."""
    from .db import connect, upsert_many

    ticker, page = item
    res = ArjumInsidersSource().fetch(ticker, page)
    meta = res.meta or {}
    dropped = meta.get("dropped") or 0
    if res.status == "no_data" and page == 1:
        if dropped:                                        # items came but none was usable: not 'no insider rows', so nothing is remembered and it shows
            _store(res, sd, f"{ticker}-p{page}")
            return collect.CollectOutcome(sd, "no_data", 0, f"{ticker} p1: {dropped} item(s) without a usable date, not stored"), 1, False
        # a stock with no insider rows: remember it, so it is not asked again as 'never read'
        with connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO insider_fetch_state (ticker, total, total_pages, pages_done, complete) VALUES (%s, 0, 0, 1, true) "
                        "ON CONFLICT (ticker) DO UPDATE SET total = 0, total_pages = 0, pages_done = 1, complete = true, updated_at = now()", (ticker,))
        return collect.CollectOutcome(sd, "no_data", 0, f"{ticker}: no insider rows"), 1, False
    if res.status == "no_data":                            # a later page without readable rows: skip it and go on
        art = _store(res, sd, f"{ticker}-p{page}")
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, sd, *art)
            cur.execute(_STATE_SKIP, (page, page, ticker))
            got = cur.fetchone()
        total_pages, complete = (got[0] or 0, bool(got[1])) if got else (0, True)
        why = f"{dropped} item(s) without a usable date" if dropped else (res.detail or "empty answer")
        return (collect.CollectOutcome(sd, "no_data", 0, f"{ticker} p{page}/{total_pages}: no readable rows ({why}), skipped"), 1,
                mode == "rest" and not complete and page < total_pages)
    if res.status != "ok":
        return collect.CollectOutcome(sd, res.status, 0, f"{ticker} p{page}: {res.detail}"), 1, False
    art = _store(res, sd, f"{ticker}-p{page}")
    total_pages = meta.get("total_pages") or 1
    rows = res.rows
    with connect() as conn, conn.cursor() as cur:
        if art:
            artifacts.record(cur, res.source, sd, *art)
        cur.execute("SELECT row_hash FROM insider_trades WHERE ticker = %s AND row_hash = ANY(%s)", (ticker, [r["row_hash"] for r in rows]))
        known = {x[0] for x in cur.fetchall()}
        new = [r for r in rows if r["row_hash"] not in known]
        upsert_many(cur, "insider_trades", IT_COLS,
                    [tuple(r[c] for c in IT_COLS[:15]) + (art[1] if art else None, res.source, res.source_tier) for r in new],
                    conflict=("ticker", "row_hash"))
        if mode == "updates":
            # a page 1 made only of new rows may have more behind it: hand the stock back to the 'rest' mode from page 2
            more = len(new) == len(rows) and total_pages > 1
            cur.execute("INSERT INTO insider_fetch_state (ticker, total, total_pages, pages_done, complete) VALUES (%s, %s, %s, 1, %s) "
                        "ON CONFLICT (ticker) DO UPDATE SET total = EXCLUDED.total, total_pages = EXCLUDED.total_pages, "
                        "pages_done = CASE WHEN %s THEN 1 ELSE insider_fetch_state.pages_done END, "
                        "complete = CASE WHEN %s THEN false ELSE insider_fetch_state.complete END, updated_at = now()",
                        (ticker, meta.get("total"), total_pages, not more, more, more))
        else:
            cur.execute(_STATE_UPSERT, (ticker, meta.get("total"), total_pages, page, page >= total_pages))
    return collect.CollectOutcome(sd, "ok", len(new), f"{ticker} p{page}/{total_pages}: {len(new)} new of {len(rows)}"), 1, mode == "rest" and page < total_pages


def _insiders_one(item: tuple[str, int], mode: str, sd: date, budget_left: int = 1, pause: float = 0.0):
    """One visit to a stock. In 'rest' mode the visit goes on page after page until the stock is complete, an error or a block, or `budget_left`
    requests are used (before 26 Nov 2026 a pass read ONE page per stock, so CYBR with 170 pages needed 170 passes). Returns (outcome, requests made)."""
    ticker, page = item
    first, made, rows, skipped = page, 0, 0, 0
    while True:
        out, n, more = _insiders_page((ticker, page), mode, sd)
        made, rows = made + n, rows + out.rows
        if out.status == "no_data" and page > 1:
            skipped += 1
        if not more or made >= max(budget_left, 1):
            break
        page += 1
        if pause:
            time.sleep(pause)
    if made == 1:
        return out, 1                                      # a single page reads exactly as before
    detail = f"{ticker} p{first}-p{page}: {made} requests, {rows} new rows" + (f", {skipped} page(s) skipped" if skipped else "")
    if out.status not in ("ok", "no_data"):
        detail += f"; stopped: {out.detail}"
    return collect.CollectOutcome(sd, out.status, rows, detail), made


def collect_insiders(mode: str = "first", *, tickers: list[str] | None = None, since_days: int = 14, budget: int | None = None,
                     plan_only: bool = False, pause: float | None = None) -> RunResult:
    from .db import connect

    sd = today_wib()
    with connect() as conn, conn.cursor() as cur:
        todo = pending_insiders(cur, mode, tickers=tickers, since_days=since_days)
    run = RunResult(pending=len(todo))
    if plan_only or not todo:
        return run
    allowed = budget_for(budget, day=sd)
    pause = CONFIG.feed_delay_seconds if pause is None else pause
    used = [0]                                             # requests spent so far: a long visit to one stock must not run past the budget

    def visit(item):
        out, n = _insiders_one(item, mode, sd, budget_left=allowed - used[0], pause=pause)
        used[0] += n
        return out, n

    r = _loop(todo, visit, budget=allowed, pause=pause)
    if r.stopped is None and used[0] >= allowed:           # the budget ran out inside the last visit: say so, a stock may be half read
        r.stopped = "budget"
    r.pending = len(todo)
    _run_log("collect_insiders", sd, r, note=f"mode {mode}; {len(todo)} pending before the run")
    return r


# ---------------------------------------------------------------------------------------------------------------
# Re-reading the raw archive of insider pages (no feed request)
# ---------------------------------------------------------------------------------------------------------------

_INSIDER_STEM = re.compile(r"^([A-Z0-9]{3,6})-p(\d+)$")


def reparse_insiders(*, apply: bool = False) -> dict:
    """Read every archived insider page again with the CURRENT parser and store the rows the table does not have yet. Makes no request to the feed:
    the raw answers were kept for exactly this (raw-archive rule). Written for 26 Nov 2026, when the first parser dropped rows that came without
    a name (179 rows, 154 of them BAYU's) and the pages were already read. Without `apply` it only counts what it would add. Files whose folder is
    not `<TICKER>-p<page>` (the step 0 probes) are skipped. Stores rows with the sha of the file they came from."""
    from .db import connect, upsert_many

    root = artifacts.on_disk(CONFIG.artifact_dir / ArjumInsidersSource.name)
    files = sorted(root.glob("*/*.json")) if root.exists() else []
    by_ticker: dict[str, list[tuple[dict, str]]] = {}
    out = {"files": len(files), "skipped_files": 0, "pages_with_rows": 0, "rows_seen": 0, "unreadable_files": 0, "new_rows": 0, "stored": 0, "by_ticker": {}}
    for f in files:
        m = _INSIDER_STEM.match(f.parent.name)
        if not m:
            out["skipped_files"] += 1
            continue
        raw = f.read_bytes()
        try:
            rows, _meta = ac.parse_insiders(raw, m.group(1))
        except Exception:  # noqa: BLE001 - counted and reported, never hidden
            out["unreadable_files"] += 1
            continue
        if rows:
            out["pages_with_rows"] += 1
            sha = hashlib.sha256(raw).hexdigest()
            by_ticker.setdefault(m.group(1), []).extend((r, sha) for r in rows)
    with connect() as conn, conn.cursor() as cur:
        for ticker, items in sorted(by_ticker.items()):
            out["rows_seen"] += len(items)
            cur.execute("SELECT row_hash FROM insider_trades WHERE ticker = %s", (ticker,))
            known = {x[0] for x in cur.fetchall()}
            seen, new = set(), []
            for r, sha in items:
                if r["row_hash"] in known or r["row_hash"] in seen:
                    continue
                seen.add(r["row_hash"])
                new.append((r, sha))
            if not new:
                continue
            out["new_rows"] += len(new)
            out["by_ticker"][ticker] = len(new)
            if apply:
                out["stored"] += upsert_many(cur, "insider_trades", IT_COLS,
                                             [tuple(r[col] for col in IT_COLS[:15]) + (sha, ArjumInsidersSource.name, ac.TIER) for r, sha in new],
                                             conflict=("ticker", "row_hash"))
    return out
