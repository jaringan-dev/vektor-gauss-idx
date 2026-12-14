"""CLI:  python -m vg <command>   (or `vg <command>` after `pip install -e .`)"""

from __future__ import annotations

import argparse
import html
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from . import calc, collect, digest, engine, paper
from .config import CONFIG
from .db import connect, run_sql_file
from .telegram import TelegramSender

_SCHEMA = Path(__file__).resolve().parents[2] / "db" / "schema.sql"
_CONCURRENT_INDEXES = _SCHEMA.with_name("indexes_concurrent.sql")      # built after the schema, outside a transaction


def _run_logged(phase: str, fn, rows=lambda _r: 0):
    """Run `fn()` and write one run_log row for it ('ok' or 'error' with the exception), so a nightly step that has no collector of its own
    still shows up in `vg status` / watch (audit stage 3 #3, 21 Nov 2026: paper-update and edge-inference left no trace). The step's own
    error is re-raised; a failed run_log write is printed, never allowed to hide the step's result."""
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo as _Zi

    from . import collect as _collect

    day = _dt.now(_Zi("Asia/Jakarta")).date()
    try:
        result = fn()
    except Exception as exc:
        _collect._log_error(day, exc, phase)
        raise
    try:
        with connect() as conn, conn.cursor() as cur:
            _collect._log(cur, day, "ok", int(rows(result) or 0), None, phase)
    except Exception as exc:  # noqa: BLE001
        print(f"(run_log write failed: {type(exc).__name__}: {exc})")
    return result


def _d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def _m(s: str) -> date:
    return datetime.strptime(s, "%Y-%m").date()  # day defaults to 1


def _print(o: collect.CollectOutcome) -> None:
    line = f"  {o.session_date}  {o.status:<13} rows={o.rows}"
    if o.detail:
        line += f"  ({o.detail})"
    print(line)


def build_parser() -> argparse.ArgumentParser:
    """The CLI definition, separate from `main` so tests can check that a command the UI
    recommends (e.g. the coverage page's repair hints) really parses."""
    p = argparse.ArgumentParser(prog="vg", description="Vektor Gauss — Phase 1 collectors")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-db", help="apply db/schema.sql (idempotent)")

    cp = sub.add_parser("collect-price", help="IDX Stock Summary -> price_bars")
    g = cp.add_mutually_exclusive_group(required=True)
    g.add_argument("--date", metavar="YYYY-MM-DD", help="one trading day")
    g.add_argument("--latest", action="store_true", help="most recent published day")
    g.add_argument("--backfill", nargs=2, metavar=("START", "END"), help="inclusive range")

    cph = sub.add_parser(
        "collect-price-history",
        help="VG feed daily OHLCV+flow (Tier 3, Cloudflare-free) -> price_bars (gap-fill only)",
    )
    gph = cph.add_mutually_exclusive_group(required=True)
    gph.add_argument("--universe", action="store_true", help="watchlist + holdings")
    gph.add_argument("--ticker", metavar="CODE", help="one ticker (~120 td window)")
    gph.add_argument("--all", action="store_true",
                     help="EVERY ticker on the newest session — repairs older price gaps (1 feed call each)")

    co = sub.add_parser("collect-ownership", help="KSEI month-end balance -> ownership_monthly")
    go = co.add_mutually_exclusive_group(required=True)
    go.add_argument("--month", metavar="YYYY-MM", help="one month-end snapshot")
    go.add_argument("--latest", action="store_true", help="this month + last month")
    go.add_argument("--pending", action="store_true",
                    help="the daily check: try last month's file only while it is not stored yet (no download once it is)")
    go.add_argument("--backfill", nargs=2, metavar=("START", "END"), help="inclusive YYYY-MM range")

    ci = sub.add_parser("collect-index", help="IDX Index Summary -> index_bars (COMPOSITE = IHSG)")
    gi = ci.add_mutually_exclusive_group(required=True)
    gi.add_argument("--date", metavar="YYYY-MM-DD", help="one trading day")
    gi.add_argument("--latest", action="store_true", help="most recent published day")
    gi.add_argument("--backfill", nargs=2, metavar=("START", "END"), help="inclusive range")

    cd_ = sub.add_parser("collect-disclosure",
                         help="IDX ownership-disclosure filings (>5%% + insider) -> disclosure_filings")
    gd = cd_.add_mutually_exclusive_group(required=True)
    gd.add_argument("--date", metavar="YYYY-MM-DD", help="one filing day")
    gd.add_argument("--latest", action="store_true", help="the latest confirmed trading day")
    gd.add_argument("--backfill", nargs=2, metavar=("START", "END"), help="inclusive range")

    sub.add_parser("collect-hsc",
                   help="official HSC list (high shareholding concentration, IDX page, whole history) -> hsc_events; dashboard risk badge only")

    ce = sub.add_parser("collect-corpevents",
                        help="IDX announcements of buy-backs, public expose, stock splits, RUPS and capital increases -> corp_events; stock page only")
    ce.add_argument("--days", type=int, default=7, help="the last N days up to today (default 7)")
    ce.add_argument("--backfill", nargs=2, metavar=("START", "END"), help="inclusive range (cut into 31-day requests)")

    h1 = sub.add_parser("collect-holders1pct",
                        help="shareholders above 1%% (KSEI data, monthly IDX workbooks) -> holders_1pct; stock page only, not read by the engine")
    h1.add_argument("--pending", action="store_true", help="only months not stored yet (the default; kept for the EOD script's wording)")
    h1.add_argument("--refetch", action="store_true", help="download and replace every listed month again")

    bf = sub.add_parser(
        "collect-broker-full",
        help="COMPLETE broker tables (every broker that traded, feed all_data=true) -> broker_flows_full; feeds the stalker / inventory pages only",
    )
    bf.add_argument("--sessions", type=int, default=1, metavar="N", help="the newest N trading days, newest first (default 1 = today's pass)")
    bf.add_argument("--budget", type=int, default=None, metavar="CALLS", help="stop after about this many feed calls (a rerun carries on)")
    bf.add_argument("--plan", action="store_true", help="show what would be fetched, fetch nothing")
    bf.add_argument("--liquid-first", action="store_true", dest="liquid_first",
                    help="only the watchlist, holdings and names liquid on each day (no sticky/radar extras): for history backfills; a later run without it widens")

    cb = sub.add_parser(
        "collect-broker-summary",
        help="broker summary (vektorgauss, Tier 3, forward-only) -> broker_flows",
    )
    gb = cb.add_mutually_exclusive_group(required=True)
    gb.add_argument("--latest", action="store_true",
                    help="watchlist + holdings, stamped to the latest trading day")
    gb.add_argument("--radar", action="store_true",
                    help="watchlist + holdings + today's radar-tagged names (two-pass EOD)")
    gb.add_argument("--ticker", metavar="CODE", help="one ticker (e.g. BBCA)")
    gb.add_argument("--full", action="store_true",
                    help="watchlist + holdings + EVERY liquid name + radar extras (the EOD default)")
    cb.add_argument("--plan", action="store_true",
                    help="with --full: show what would be fetched, fetch nothing")
    cb.add_argument("--date", metavar="YYYY-MM-DD",
                    help="with --full: fill that PAST trading day instead of the newest (feed serves history)")
    cb.add_argument("--backfill", nargs=2, metavar=("START", "END"),
                    help="with --full: fill every trading day in the inclusive range, oldest first")
    cb.add_argument("--levels-only", action="store_true",
                    help="with --full: treat a name as stored only if broker_levels has it (re-fetch the gross sell side)")

    cbi = sub.add_parser(
        "collect-broker-inventory",
        help="VG feed broker-accumulation (~80 td cum net, Tier 3) -> broker_inventory",
    )
    gbi = cbi.add_mutually_exclusive_group(required=True)
    gbi.add_argument("--universe", action="store_true", help="watchlist + holdings")
    gbi.add_argument("--ticker", metavar="CODE", help="one ticker (~80 td history)")

    cdd = sub.add_parser(
        "collect-done-details",
        help="VG feed done-details -> done_by_price aggregate (Tier 3, on-demand, expensive)",
    )
    grp = cdd.add_mutually_exclusive_group(required=True)
    grp.add_argument("--ticker", metavar="CODE", help="one ticker")
    grp.add_argument(
        "--watchlist-only", action="store_true",
        help="WATCHLIST + holdings, then VG_LQ45_TICKERS (what the EOD uses); capped by VG_DONE_BUDGET_MINUTES. "
             "There is intentionally no whole-market mode.")
    cdd.add_argument("--date", metavar="YYYY-MM-DD", help="one day (default: latest trading day)")
    cdd.add_argument("--max-pages", type=int, default=200, help="page cap (100 ticks/page)")
    cdd.add_argument("--force", action="store_true", help="re-fetch even if already stored")

    cmc = sub.add_parser("collect-market-cap",
                         help="arjum feed market cap, listed shares and turnover for the whole market (~20 requests) -> market_cap_daily; web pages only")
    cmc.add_argument("--date", metavar="YYYY-MM-DD", help="a past day instead of the newest")
    cmc.add_argument("--force", action="store_true", help="request every page even when that day is stored")

    sub.add_parser("collect-movers", help="arjum feed daily rankings (gain/loss, value, lots, frequency; 4 requests, after the close) -> feed_movers_daily")
    sub.add_parser("collect-screener", help="arjum feed screener list (1 request; codes and names only) -> feed_screener_daily")

    cfs = sub.add_parser("collect-financials",
                         help="arjum feed financial statements (1 request per stock and statement type, up to 40 periods) -> financial_statements; "
                              "a backfill: one at a time, never 18:45-21:30 WIB, capped per day")
    cfs.add_argument("--ticker", action="append", metavar="CODE", help="only this stock (repeat for several); default: every stock of the newest session")
    cfs.add_argument("--period", choices=("quarterly", "annually"), default="quarterly")
    cfs.add_argument("--types", metavar="LIST", help="comma list of INCOME_STATEMENT,BALANCE_SHEET,CASH_FLOW_REPORT (default all three)")
    cfs.add_argument("--refresh-days", type=int, default=None, metavar="N", help="also request what was stored more than N days ago")
    cfs.add_argument("--budget", type=int, default=None, metavar="CALLS", help="stop after about this many requests (can only lower the daily cap)")
    cfs.add_argument("--plan", action="store_true", help="count what is pending, request nothing")

    rph = sub.add_parser("reparse-holders",
                         help="re-read the archived LBRE PDFs of reports whose holder count is 0 and rewrite their holder columns (no IDX request; counts only without --apply)")
    rph.add_argument("--apply", action="store_true", help="write the corrected holder columns (the default only counts)")

    rpf = sub.add_parser("reparse-free-float",
                         help="store the LBRE announcements missing from free_float_monthly, read from the archived lists and PDFs with today's parser "
                              "(no IDX request; reports only without --apply)")
    rpf.add_argument("start", type=date.fromisoformat, help="first announcement day")
    rpf.add_argument("end", type=date.fromisoformat, help="last announcement day (inclusive)")
    rpf.add_argument("--apply", action="store_true", help="write (the default runs inside a transaction that is rolled back)")

    fxd = sub.add_parser("fix-free-float-dates",
                         help="free_float_monthly rows that look public before their own report: a first time borrowed from another month becomes the "
                              "row's own time; a row announced before its month end is re-read from its archived PDFs and moved (no IDX request; "
                              "reports only without --apply)")
    fxd.add_argument("--apply", action="store_true", help="write (the default runs inside a transaction that is rolled back)")
    fxd.add_argument("--recheck", type=Path, default=None, metavar="FILE",
                     help="only re-check these rows (lines 'TICKER YYYY-MM-DD'): move first_announced_at earlier to the earliest archived report "
                          "of that month after its end, when there is one")

    rpi = sub.add_parser("reparse-insiders",
                         help="read the archived insider pages again with the current parser and add the rows insider_trades lacks (no feed request; "
                              "counts only without --apply)")
    rpi.add_argument("--apply", action="store_true", help="store the missing rows (the default only counts them)")

    cin = sub.add_parser("collect-insiders",
                         help="arjum feed insider transactions (pages of 15) -> insider_trades; a backfill like collect-financials")
    cin.add_argument("--mode", choices=("first", "rest", "updates"), default="first",
                     help="first: page 1 of stocks never read; rest: the next unread pages; updates: page 1 again for stocks with a recent IDX ownership filing")
    cin.add_argument("--ticker", action="append", metavar="CODE", help="only this stock (repeat for several)")
    cin.add_argument("--since-days", type=int, default=14, metavar="N", help="updates: filings of the last N days")
    cin.add_argument("--budget", type=int, default=None, metavar="CALLS", help="stop after about this many requests (can only lower the daily cap)")
    cin.add_argument("--plan", action="store_true", help="count what is pending, request nothing")

    ch = sub.add_parser("collect-halts",
                        help="IDX trading-halt announcements -> trading_halts")
    gh_ = ch.add_mutually_exclusive_group(required=True)
    gh_.add_argument("--date", metavar="YYYY-MM-DD", help="one announcement day")
    gh_.add_argument("--latest", action="store_true", help="the latest confirmed trading day")
    gh_.add_argument("--backfill", nargs=2, metavar=("START", "END"), help="inclusive range")

    pd_ = sub.add_parser(
        "parse-disclosure",
        help="Phase B: parse archived disclosure PDFs -> disclosure_holdings (direction)",
    )
    pd_.add_argument("--backfill", nargs=2, metavar=("START", "END"),
                      help="inclusive filed_date range; omit to catch up on everything unparsed")

    cc = sub.add_parser("collect-corpactions", help="KSEI CA schedule -> corp_actions")
    gc = cc.add_mutually_exclusive_group(required=True)
    gc.add_argument("--year", type=int, metavar="YYYY", help="one calendar year")
    gc.add_argument("--backfill", nargs=2, type=int, metavar=("START", "END"), help="inclusive years")

    sub.add_parser(
        "detect-ca",
        help="derive share_count_change events from price_bars.listed_shares jumps",
    )

    rp = sub.add_parser("repair-prices", help="fix known-bad price rows (adjusted fallback prices, bad open); dry-run unless --apply")
    rp.add_argument("--apply", action="store_true", help="write the repairs (default: only print the plan)")

    qg = sub.add_parser("quality-gate", help="check the day's inputs before compute; exit 1 on a BLOCK finding")
    qg.add_argument("--date", metavar="YYYY-MM-DD", help="default: the latest confirmed trading day")
    qg.add_argument("--no-alert", action="store_true", help="do not send the Telegram alert")
    qg.add_argument("--broker", action="store_true",
                    help="the post-collection broker check instead (run AFTER collect-broker-summary --full): stored names vs tonight's "
                         "universe; WARN only, never exits 1")

    sub.add_parser("compute-adj", help="rebuild adj_factor + price_adj (split/bonus/dividend) from corp_actions")
    sub.add_parser("adj-report", help="validate adjustment factors vs realised ex-date moves + effect on 5d returns")

    cm = sub.add_parser("compute", help="engine v0: components + probation tags -> signal_*")
    gm = cm.add_mutually_exclusive_group(required=True)
    gm.add_argument("--date", metavar="YYYY-MM-DD", help="one trading day")
    gm.add_argument("--latest", action="store_true", help="the latest confirmed trading day")
    gm.add_argument("--backfill", nargs=2, metavar=("START", "END"), help="inclusive range")

    sub.add_parser("backfill-outcomes", help="fill forward returns on resolved signal_log rows")
    b2 = sub.add_parser("backfill-outcomes2",
                        help="outcome v2: VWAP(t+1) entry, IDX-reference-price + dividend adjusted returns -> signal_log.ret2_*, market_breadth2")
    b2.add_argument("--all", action="store_true", help="recompute every resolved row (default: only rows not done yet)")
    b2.add_argument("--lock-report", action="store_true",
                    help="READ-ONLY: how many entries the locked limit-up rule removes at 5%% and 18%% (universe and tags); writes nothing")
    sub.add_parser("flag-signals", help="rebuild signal_flags: signals whose input was known broken at the time (KSEI scripless jump, "
                                        "unpublished KSEI month, corporate-action window, broker-table copy, fallback price bar, broker snapshot mismatch)")
    ec = sub.add_parser("eval-compare", help="per tag, v1 vs v2 edge at 5 sessions (same signals in both columns)")
    ec.add_argument("--since", type=date.fromisoformat, default=None, help="only signals on/after this date (e.g. VG_FORWARD_SINCE)")
    bw = sub.add_parser(
        "backfill-wash",
        help="IN-SAMPLE history of AKUM-NETRAL-WASH from the stored broker scores; only sessions before VG_FORWARD_SINCE",
    )
    bw.add_argument("--from", dest="start", metavar="YYYY-MM-DD", help="first session (default: the first one with a broker score)")
    bw.add_argument("--to", dest="end", metavar="YYYY-MM-DD", help="last session (default and maximum: the day before VG_FORWARD_SINCE)")
    bw.add_argument("--dry-run", action="store_true", help="count what would be written, write nothing")
    bv2 = sub.add_parser(
        "backfill-tags-v2",
        help="IN-SAMPLE history of the v2 tags (KSEI2-*, FOREIGN-INST2, DOM-RETAIL2, BROKER2-DOMISILI-*, FLOAT2) from the stored "
             "components; only sessions before VG_FORWARD_SINCE; inserts only (never updates a row)",
    )
    bv2.add_argument("--from", dest="start", metavar="YYYY-MM-DD", help="first session (default: the first stored one)")
    bv2.add_argument("--to", dest="end", metavar="YYYY-MM-DD", help="last session (default and maximum: the day before VG_FORWARD_SINCE)")
    bv2.add_argument("--dry-run", action="store_true", help="count what would be written, write nothing")
    sub.add_parser(
        "paper-update",
        help="open new paper trades for FLOAT-ASING-PADAT/TIKET-BESAR-AKUM, resolve open ones",
    )
    pr = sub.add_parser("paper-report", help="paper-trading win/loss/timeout stats per tag")
    pr.add_argument("--since", metavar="YYYY-MM-DD", help="only trades signalled on/after this date")

    ev = sub.add_parser("eval", help="per-tag forward-return stats (the Phase 1 payoff)")
    ev.add_argument("--since", metavar="YYYY-MM-DD",
                    help="only signals on/after this date (forward-test window); "
                         "without it, prints in-sample + a forward block if VG_FORWARD_SINCE is set")

    fe = sub.add_parser("forward-eval", help="the first forward evaluation as FORWARD-REGISTER.md §2-§6 fixed it (read-only; before "
                        "the first evaluation date it prints sample sizes only)")
    fe.add_argument("--until", metavar="YYYY-MM-DD", help="last signal day to include (default: the last one with a 5-session return)")
    fe.add_argument("--out", metavar="DIR", help="also write report.md and report.json to this folder")

    dg = sub.add_parser("digest", help="build the Telegram EOD digest (or --weekly eval)")
    dg.add_argument("--date", metavar="YYYY-MM-DD", help="digest for a specific trading day")
    dg.add_argument("--weekly", action="store_true", help="the weekly eval message instead")
    dg.add_argument("--dry-run", action="store_true", help="print, don't send")

    cl = sub.add_parser("calc", help="position-sizing / trade-plan calculator")
    cl.add_argument("--entry", type=float, action="append", required=True,
                    metavar="PRICE", help="entry price (repeat for averaging)")
    cl.add_argument("--sl", type=float, required=True, help="stop-loss price")
    cl.add_argument("--target", type=float, help="target price")
    cl.add_argument("--target-r", type=float, help="target as R-multiple (default from env)")
    cl.add_argument("--balance", type=float, help="account balance IDR (default from env)")
    cl.add_argument("--risk", type=float, metavar="PCT", help="risk %% per trade (default from env)")
    cl.add_argument("--fee", type=float, metavar="PCT", help="round-trip fee %% (default from env)")

    se = sub.add_parser("season", help="day-of-week + monthly seasonality from price history")
    se.add_argument("ticker", help="ticker, or COMPOSITE / IHSG")
    se.add_argument("--years", type=int, default=12, help="lookback (our data starts ~2023)")

    ow = sub.add_parser("ownership", help="KSEI monthly ownership history for one ticker")
    ow.add_argument("ticker")
    ow.add_argument("--months", type=int, default=12)

    f20 = sub.add_parser("research-foreign20", help="forward test of the foreign-houses entry area at 20 sessions (signal days from 2026-11-20; rules frozen in PRAREGISTRASI-UJI-ASING-20HARI-DRAF.md)")
    f20.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    f20.add_argument("--save", action="store_true", help="store the report in analysis_snapshot (foreign20_forward_v1)")
    f20.add_argument("--json", action="store_true", help="print the full result as JSON after the text")

    gr = sub.add_parser("research-groups", help="pre-registered test of broker-group entry areas: price vs the cost basis of the main buyer group (rules frozen in PRAREGISTRASI-UJI-KELOMPOK-BROKER-DRAF.md)")
    gr.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    gr.add_argument("--sensitivity", action="store_true", help="also report the pre-registered sensitivity variants")
    gr.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (group_edge_research_v1)")
    gr.add_argument("--json", action="store_true", help="print the full result as JSON after the text")

    ur = sub.add_parser("research-uptrend", help="pre-registered test: among stocks in an uptrend, do the screener's accumulation signs add anything? "
                                                 "(rules frozen in PRAREGISTRASI-UJI-AKUMULASI-UPTREND-DRAF.md; stored rows only, no feed call)")
    ur.add_argument("--counts", action="store_true", help="only rebuild the tag rows and print the rows per arm (reads no return)")
    ur.add_argument("--no-rebuild", action="store_true", help="measure the tag rows already in uptrend_events")
    ur.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    ur.add_argument("--sensitivity", action="store_true", help="also report the pre-registered sensitivity variants")
    ur.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (uptrend_edge_research_v1)")
    ur.add_argument("--json", action="store_true", help="print the full result as JSON after the text")

    zr = sub.add_parser("research-zones", help="pre-registered test of the price zones: does the cost band separate outcomes, do the trades pay? (rules frozen in PRAREGISTRASI-UJI-ZONA-DRAF.md)")
    zr.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    zr.add_argument("--max-tickers", type=int, default=None, help="only the first N stocks by ticker (a quick look, NOT the frozen test)")
    zr.add_argument("--sensitivity", action="store_true", help="also report the pre-registered sensitivity variants")
    zr.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (zones_edge_research_v1) and print the JSON path-free summary")
    zr.add_argument("--json", action="store_true", help="print the full result as JSON after the text")

    zc = sub.add_parser("zones-check", help="walk-forward calibration of the stock page's price zones (read-only, no feed calls)")
    zc.add_argument("--horizon", type=int, nargs="+", default=None, help="sessions (default: 5 and 10)")
    zc.add_argument("--max-tickers", type=int, default=None, help="only the first N stocks by ticker (a quick look)")
    zc.add_argument("--reps", type=int, default=2000, help="bootstrap replicates for the intervals")

    rv = sub.add_parser("risk-eval", help="backtest the mechanical stop/target rule per pattern (retrospective)")
    rv.add_argument("--since", type=date.fromisoformat, default=None, help="first signal day (default: all signal_log history)")
    rv.add_argument("--scope", choices=("all", "liquid"), default="all", help="liquid = signals on stocks trading > Rp5B that day")
    rv.add_argument("--min-n", type=int, default=30)
    rv.add_argument("--save", action="store_true", help="store both scopes in analysis_snapshot for the dashboard (/risk-test)")
    rv.add_argument("--cost", choices=("flat", "model"), default="flat",
                    help="flat = 1.7%% round trip for every trade; model = each signal's own cost (commission + tick + sqrt impact, research.py)")
    rv.add_argument("--reps", type=int, default=1000, help="bootstrap replicates for the inference block (0 = skip it)")
    rv.add_argument("--grid", action="store_true", help="also run the stop / target / holding-period sensitivity grid on every stock (a few minutes; implied by --save)")
    rv.add_argument("--no-grid", action="store_true", help="with --save, skip the sensitivity grid")
    rv.add_argument("--entry", choices=("close", "vwap"), default="close",
                    help="close = the signal day's close (default, the price the UI shows); vwap = the next session's VWAP, which an end-of-day signal allows")

    rt = sub.add_parser(
        "record-trades",
        help="record the feed's running-trade WebSocket into trade_flow_1m (one row per stock per minute) until the market closes")
    rt.add_argument("--max-seconds", type=float, default=None, help="stop after this many seconds (a smoke test); default: until 16:05 WIB")
    rt.add_argument("--flush-seconds", type=float, default=10.0, help="how often the minute buckets are written to the database")
    rt.add_argument("--dry-run", action="store_true", help="connect and count, write nothing (no database rows, no run_log)")

    rfl = sub.add_parser("retail-flow", help="retail brokers' net per stock over the last 15 sessions, in rupiah and as a share of traded value (stored rows only; same as /retail-flow)")
    rfl.add_argument("--sort", choices=("rp", "share"), default="rp", help="largest first by rupiah net (default) or by share of value")
    rfl.add_argument("--side", choices=("both", "sell", "buy"), default="both", help="print one side only")

    itd = sub.add_parser("is-trading-day", help="exit 0 if the date is an exchange session day (weekday, not a holiday), 1 if not; used by scripts/eod.sh")
    itd.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="default: today in Jakarta")

    ips = sub.add_parser("idx-price-stored", help="exit 0 if that session has IDX price rows, 3 if not; used by scripts/eod_retry.sh")
    ips.add_argument("--date", required=True, metavar="YYYY-MM-DD")

    ffc = sub.add_parser("collect-free-float",
                         help="real free float per issuer from the monthly registry reports (LBRE) announced on IDX -> free_float_monthly")
    ffw = ffc.add_mutually_exclusive_group()
    ffw.add_argument("--backfill", nargs=2, metavar=("START", "END"), help="announcement days, inclusive")
    ffw.add_argument("--recent", type=int, default=None, metavar="DAYS", help="the last N calendar days (default 10)")
    ffc.add_argument("--refetch", action="store_true", help="re-read announcements already stored")
    ffc.add_argument("--delay", type=float, default=None, metavar="SECONDS",
                     help="pause between PDF downloads (default 0.3; the backfill script uses a slower one). An HTTP 429 from IDX stops the run (exit 2)")

    st = sub.add_parser("status", help="is the system running? checks + Telegram status message (daily); the dashboard shows the same at /health")
    st.add_argument("--telegram", action="store_true", help="send the report to Telegram (OK reports from evening/backfill are silent)")
    st.add_argument("--kind", choices=("morning", "evening", "backfill"), default="morning")
    st.add_argument("--no-save", action="store_true", help="do not store the report for the dashboard")

    au = sub.add_parser("audit-data", help="data-integrity audit (read-only): corporate actions, splits, float, KSEI base, broker copies; exit 1 if any check is BAD")
    au.add_argument("--since", type=date.fromisoformat, default=None, help="first session for the corporate-action checks (default 2025-01-01)")

    rm = sub.add_parser(
        "remind-verify",
        help="send the post-EOD verification checklist to Telegram, ONCE, after a healthy EOD (called at the end of eod.sh)")
    rm.add_argument("--force", action="store_true", help="send now regardless of readiness; does not count as the one-off send")
    rm.add_argument("--dry-run", action="store_true", help="print the message, send nothing, touch no database")

    rc2 = sub.add_parser(
        "remind-checkpoint",
        help="send tonight's automatic checks + the open CHECKPOINT.md items to Telegram, once per session (end of eod.sh)")
    rc2.add_argument("--force", action="store_true", help="send again even if already sent for this session")
    rc2.add_argument("--dry-run", action="store_true", help="print the message, send nothing, write nothing")

    bi = sub.add_parser("broker-illiquid",
                        help="complete broker tables (all_data) for traded stock-days K7 never fetched (> Rp0.1B), newest first, inside a budget")
    bi.add_argument("--start", type=date.fromisoformat, default=date(2023, 1, 2))
    bi.add_argument("--end", type=date.fromisoformat, default=None)
    bi.add_argument("--budget", type=int, default=15000, help="max feed calls this run")
    bi.add_argument("--min-value", type=float, default=100_000_000, help="only stock-days that traded more than this (rupiah)")
    bi.add_argument("--plan", action="store_true", help="only say what is left (no feed calls)")

    bd = sub.add_parser("broker-deep", help="K7: fill broker history newest->oldest inside a feed-call budget (resumable; run nightly)")
    bd.add_argument("--start", type=date.fromisoformat, default=date(2023, 1, 2))
    bd.add_argument("--end", type=date.fromisoformat, default=date(2026, 6, 2))
    bd.add_argument("--budget", type=int, default=15000, help="max feed calls this run (the API allows ~21k/day, EOD needs ~1k)")
    bd.add_argument("--plan", action="store_true", help="show what is left, fetch nothing")
    bd.add_argument("--compute", action="store_true", help="after fetching, compute signals for the filled days and refresh outcomes")
    bd.add_argument("--liquid-first", action="store_true",
                    help="fill watchlist/holdings + liquid-on-the-day names for every day first; then the sticky/radar extras")

    rc = sub.add_parser("research", help="is a pattern's edge real? dependence-aware CIs, FDR, size/liquidity-neutral edge, walk-forward, cost model")
    rc.add_argument("--scope", choices=("all", "liquid"), default="all")
    rc.add_argument("--sample", choices=("full", "forward"), default="full")
    rc.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    rc.add_argument("--save", action="store_true", help="store the result in analysis_snapshot for the dashboard (/research)")
    rc.add_argument("--data-since", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD",
                    help="DIAGNOSTIC: use only stock-days from this date on (a quick, small run to check the query); refused together with --save")
    rc.add_argument("--sensitivity", action="store_true",
                    help="READ-ONLY: rerun the measurement without untraded 5-day exits, without broker_snapshot_mismatch signals, and with "
                         "a 2 x horizon bootstrap/cluster block, and list the verdicts that change (4 full runs, ~20 min); refused with --save")

    ei = sub.add_parser("edge-inference",
                        help="per pattern and horizon (H+1/3/5/10): is the market-adjusted edge of first-flag episodes more than luck? block-bootstrap CI + BH q over all tests")
    ei.add_argument("--reps", type=int, default=1000, help="bootstrap replicates")
    ei.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (edge_inference_v1)")

    rp = sub.add_parser("research-patterns",
                        help="retrospective test of the home-screen badges (compression, volume surge) with the research machinery")
    rp.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    rp.add_argument("--no-rebuild", action="store_true", help="reuse pattern_events from the last run")

    rr = sub.add_parser("reparse",
                        help="read the raw archive back (sha256 + today's parser) and compare with the stored rows; read-only, 0 feed calls")
    rr.add_argument("source", nargs="?", default="all", help="vektorgauss | vektorgauss_full | all (default)")
    rr.add_argument("--since", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD")
    rr.add_argument("--until", type=date.fromisoformat, default=None, metavar="YYYY-MM-DD")
    rr.add_argument("--limit", type=int, default=None, help="check at most this many files per source")

    rb = sub.add_parser("research-broker",
                        help="the pre-registered broker test (net-buyer badge, 5-session BPI quintiles, BROKER-* tags) from 2023")
    rb.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    rb.add_argument("--no-rebuild", action="store_true", help="reuse broker_test_events from the last run")

    rhd = sub.add_parser("research-holders",
                         help="number-of-shareholders test (pre-registered): --coverage counts reports and flags (no returns, allowed any time); "
                              "the measuring itself refuses until the rules are frozen in CHECKPOINT.md (stored rows only, no feed call)")
    rhd.add_argument("--coverage", action="store_true", help="only count the reports and flags: reads no returns")
    rhd.add_argument("--backfill-complete", action="store_true",
                     help="confirm the LBRE backfill is finished (or its failed months written down) and coverage was reported; required to measure")
    rhd.add_argument("--reps", type=int, default=2000, help="bootstrap repetitions (default 2000)")
    rhd.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (holders_research_v1)")

    rtr = sub.add_parser("research-retail",
                         help="weekly test of the /retail-flow lists (RF-SELL / RF-BUY) with the research machinery; stored rows only")
    rtr.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    rtr.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (shown on /retail-flow)")

    rsm = sub.add_parser("research-smc",
                         help="does foreign flow add information over SMC-style price patterns? (rules frozen in PRAREGISTRASI-UJI-SMC-DRAF.md); stored rows only")
    rsm.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    rsm.add_argument("--sensitivity", action="store_true", help="also run the frozen sensitivity variants (window, gap, flow bucket); slower")
    rsm.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (smc_flow_research_v1)")

    rtf = sub.add_parser("research-ta-flow",
                         help="does buyer concentration (BPI) add information on RSI 14 <= 30 days? (rules frozen in PRAREGISTRASI-UJI-TEKNIKAL-FLOW-DRAF.md); stored rows only, in-sample")
    rtf.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    rtf.add_argument("--sensitivity", action="store_true", help="also run the frozen sensitivity variants (RSI 25/35, BPI quintile, squeeze 0.10); slower")
    rtf.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (ta_flow_research_v1)")

    rbf = sub.add_parser("research-breakout-flow",
                         help="does buyer concentration (BPI) tell volume breakouts that follow through from those that fail? (rules frozen in PRAREGISTRASI-UJI-BREAKOUT-FLOW-DRAF.md); stored rows only, in-sample")
    rbf.add_argument("--reps", type=int, default=2000, help="bootstrap replicates")
    rbf.add_argument("--sensitivity", action="store_true", help="also run the frozen sensitivity variants (volume 1.2/2.0, no first-breakout rule, BPI quintile); slower")
    rbf.add_argument("--save", action="store_true", help="store the result in analysis_snapshot (breakout_flow_research_v1)")

    cf = sub.add_parser("compare-flow",
                        help="can the running-trade recorder replace done-details? buy share per stock-day, complete days only (read-only)")
    cf.add_argument("--since", type=date.fromisoformat, default=None, help="first session (default: 30 days back)")

    fcl = sub.add_parser("feed-calls", help="feed REST calls actually sent per day, command and endpoint (read-only; counted since this was deployed)")
    fcl.add_argument("--days", type=int, default=14, help="how many days back (default 14)")

    sub.add_parser("ops-mcp",
                   help="MCP server (stdio) for the chat agent: read-only reports from stored data + a fixed list of actions, each "
                        "confirmed by a one-time code sent to the owner (needs .[ops]; deploy/hermes/)")

    sv = sub.add_parser("serve", help="local superadmin dashboard — forward-test tracker (needs .[web])")
    sv.add_argument("--host", default="127.0.0.1",
                    help="bind host (default: local-only). Any other address REQUIRES VG_WEB_PASSWORD (>= 12 chars) in .env")
    sv.add_argument("--port", type=int, default=8787)
    sv.add_argument("--reload", action="store_true", help="auto-reload on code change (dev)")

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd not in ("feed-calls", "serve", "ops-mcp"):
        from . import feedcalls
        feedcalls.start(args.cmd)       # counts the feed requests of this run; one summary line + a feed_call_log row at the end

    if args.cmd == "feed-calls":
        from . import feedcalls
        print("\n".join(feedcalls.report(args.days)))
        return 0

    if args.cmd == "init-db":
        run_sql_file(_SCHEMA)
        print(f"schema applied from {_SCHEMA}")
        from .db import run_concurrent_indexes
        for line in run_concurrent_indexes(_CONCURRENT_INDEXES):
            print(f"index {line}")
        return 0

    if args.cmd == "collect-price":
        if args.latest:
            _print(collect.collect_price_latest())
        elif args.date:
            _print(collect.collect_price_day(_d(args.date)))
        else:
            start, end = _d(args.backfill[0]), _d(args.backfill[1])
            print(f"backfill {start} .. {end}")
            outs = collect.collect_price_range(start, end)
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            print(f"done: {ok}/{len(outs)} days with data")
        return 0

    if args.cmd == "collect-price-history":
        if args.ticker:
            _print(collect.collect_price_history_ticker(args.ticker))
        elif args.all:
            outs = collect.collect_price_history_all()
            for o in outs:
                _print(o)
            return 0 if outs and outs[-1].status == "ok" else 1
        else:
            outs = collect.collect_price_history_universe()
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            print(f"done: {ok}/{len(outs)} tickers with data")
        return 0

    if args.cmd == "collect-ownership":
        if args.pending:
            for o in collect.collect_ownership_pending():
                _print(o)
        elif args.latest:
            for o in collect.collect_ownership_latest():
                _print(o)
        elif args.month:
            _print(collect.collect_ownership_month(_m(args.month)))
        else:
            start, end = _m(args.backfill[0]), _m(args.backfill[1])
            print(f"backfill {start:%Y-%m} .. {end:%Y-%m}")
            outs = collect.collect_ownership_range(start, end)
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            print(f"done: {ok}/{len(outs)} months with data")
        return 0

    if args.cmd == "collect-index":
        if args.latest:
            _print(collect.collect_index_latest())
        elif args.date:
            _print(collect.collect_index_day(_d(args.date)))
        else:
            start, end = _d(args.backfill[0]), _d(args.backfill[1])
            print(f"backfill {start} .. {end}")
            outs = collect.collect_index_range(start, end)
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            print(f"done: {ok}/{len(outs)} days with data")
        return 0

    if args.cmd == "collect-disclosure":
        if args.latest:
            with connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT max(session_date) FROM trading_calendar")
                latest = cur.fetchone()[0]
            if latest is None:
                print("no trading_calendar rows — run collect-price first")
                return 1
            outs = [collect.collect_disclosure_day(latest)]
            _print(outs[0])
        elif args.date:
            outs = [collect.collect_disclosure_day(_d(args.date))]
            _print(outs[0])
        else:
            start, end = _d(args.backfill[0]), _d(args.backfill[1])
            print(f"backfill {start} .. {end}")
            outs = collect.collect_disclosure_range(start, end)
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            print(f"done: {ok}/{len(outs)} days with filings")
        if outs and outs[-1].status == "blocked":      # exit code 2 so a wrapper (eod.sh run_or_alert, a backfill script) can stop and alert
            print(f"STOPPED: IDX refused the request on {outs[-1].session_date} ({outs[-1].detail[:150]}). "
                  "The days after it were not requested. Wait, then run the same command again: stored days are skipped.")
            return 2
        return 0

    if args.cmd == "collect-corpevents":
        from . import corpevents as _ce

        if args.backfill:
            start, end = _d(args.backfill[0]), _d(args.backfill[1])
        else:
            end = date.today()
            start = end - timedelta(days=max(args.days, 1) - 1)
        status, n, detail = _ce.collect(start, end)
        print(f"collect-corpevents: {status} - {n} announcements stored; {detail}")
        return 0 if status in ("ok", "no_data") else 2 if status == "blocked" else 1

    if args.cmd == "collect-holders1pct":
        from . import holders1pct as _h1

        status, n, detail = _h1.collect(refetch=args.refetch)
        print(f"collect-holders1pct: {status} - {n} rows stored; {detail}")
        return 0 if status in ("ok", "no_data") else 1

    if args.cmd == "collect-hsc":
        from . import hsc as _hsc

        status, n, detail = _hsc.collect()
        print(f"collect-hsc: {status} - {n} events stored; {detail}")
        return 0 if status in ("ok", "no_data") else 1

    if args.cmd == "collect-broker-full":
        from . import brokerfull

        if args.plan:
            for d in brokerfull.recent_sessions(args.sessions):
                plan = collect.plan_broker_full(session_date=d, have_table=brokerfull.TABLE, core_only=args.liquid_first)
                print(f"session {plan['latest']}: universe {len(plan['universe'])} · already stored {len(plan['have'])} · would fetch {len(plan['todo'])}")
            return 0
        outs = brokerfull.collect_recent(args.sessions, budget=args.budget, **({"core_only": True} if args.liquid_first else {}))
        for o in outs:
            _print(o)
        return 0 if outs and outs[-1].status == "ok" else 1

    if args.cmd == "collect-broker-summary":
        if (args.plan or args.date or args.backfill or args.levels_only) and not args.full:
            print("--plan / --date / --backfill / --levels-only only apply together with --full")
            return 2
        if args.backfill and (args.date or args.plan):
            print("--backfill cannot be combined with --date or --plan")
            return 2
        if args.ticker:
            with connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT max(session_date) FROM trading_calendar")
                latest = cur.fetchone()[0]
            if latest is None:
                print("no trading_calendar rows — run collect-price first")
                return 1
            _print(collect.collect_broker_summary_ticker(latest, args.ticker))
        elif args.full:
            day = _d(args.date) if args.date else None
            have = "broker_levels" if args.levels_only else "broker_flows"
            if args.plan:
                plan = collect.plan_broker_full(session_date=day, have_table=have)
                if plan["latest"] is None:
                    print(plan.get("reason") or "no trading_calendar rows — run collect-price first")
                    return 1
                print(f"session {plan['latest']}: universe {len(plan['universe'])} "
                      f"({plan['n_liquid']} liquid) · already stored {len(plan['have'])} · "
                      f"would fetch {len(plan['todo'])}")
                if plan["todo"]:
                    print("  e.g. " + ", ".join(plan["todo"][:15]) + (" …" if len(plan["todo"]) > 15 else ""))
                return 0
            if args.backfill:
                outs = collect.backfill_broker_full(_d(args.backfill[0]), _d(args.backfill[1]), have_table=have)
            else:
                outs = collect.collect_broker_summary_full(session_date=day, have_table=have)
            for o in outs:
                _print(o)
            return 0 if outs and outs[-1].status == "ok" else 1
        else:
            outs = (
                collect.collect_broker_summary_radar() if args.radar
                else collect.collect_broker_summary_latest()
            )
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            print(f"done: {ok}/{len(outs)} tickers with data")
        return 0

    if args.cmd == "collect-broker-inventory":
        if args.ticker:
            _print(collect.collect_broker_inventory_ticker(args.ticker))
        else:
            outs = collect.collect_broker_inventory_universe()
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            print(f"done: {ok}/{len(outs)} tickers with data")
        return 0

    if args.cmd == "reparse-holders":
        from . import freefloat as _ff

        res = _ff.reparse_holders(apply=args.apply)
        print(f"reparse-holders: {res['candidates']} reports with a 0 holder count; {len(res['changed'])} would change, {res['unchanged']} unchanged, "
              f"{len(res['no_pdf'])} without an archived PDF, {len(res['unreadable'])} unreadable, {len(res['ambiguous'])} ambiguous; "
              + (f"{res['updated']} updated" if args.apply else "nothing written (use --apply)"))
        for t, mo, old, new in res["changed"][:30]:
            print(f"  {t} {mo}: (sid, holders, prev) {old} -> {new}")
        for key in ("no_pdf", "unreadable", "ambiguous"):
            if res[key]:
                print(f"  {key}: {', '.join(f'{t} {mo}' for t, mo in res[key])}")
        return 0

    if args.cmd == "reparse-free-float":
        from . import freefloat as _ff

        res = _ff.reparse_archive(args.start, args.end, apply=args.apply)
        print(f"reparse-free-float {args.start}..{args.end}: {res['days']} archived days, {res['announcements']} announcements, {res['already']} already stored; "
              f"{len(res['inserted'])} new months, {len(res['replaced'])} replace an earlier report ({res['replaced_same']} with the same figures), {len(res['kept_newer'])} not later than what is stored; "
              f"{res['no_table']} no table, {res['no_pdf']} no archived PDF, {res['unreadable']} unreadable files, {res['errors']} errors; "
              + ("written" if args.apply else "nothing written (use --apply)"))
        for key in ("inserted", "replaced", "kept_newer", "no_table_list", "no_pdf_list"):
            for line in res[key]:
                print(f"  {key}: {line}")
        note = _ff.run_status(res)[1]
        if note:
            print(f"  note: {note}")
        return 0 if not res["errors"] else 1

    if args.cmd == "fix-free-float-dates":
        from . import freefloat as _ff

        keys = None
        if args.recheck is not None:
            keys = []
            for line in args.recheck.read_text().split("\n"):
                if line.strip():
                    t, m = line.split()[:2]
                    keys.append((t, date.fromisoformat(m)))
        res = _ff.fix_dates(apply=args.apply, recheck=keys)
        if keys is not None:
            print(f"fix-free-float-dates --recheck: {res['rechecked']} rows checked, {len(res['recheck_moved'])} first times moved earlier to an "
                  f"archived report of that month, {len(res['recheck_missing'])} not in the table; {res['unreadable']} unreadable files, "
                  f"{res['errors']} errors; rows looking public on or before their month end: {res['remaining']}; "
                  + ("written" if args.apply else "nothing written (use --apply)"))
            for key in ("recheck_moved", "recheck_missing"):
                for line in res[key]:
                    print(f"  {key}: {line}")
            return 0 if not res["errors"] else 1
        print(f"fix-free-float-dates: {len(res['borrowed'])} borrowed + {len(res['unmatched'])} unmatched first times moved after the month end ({res['from_earlier']} to an earlier archived report of that month, the rest to the stored report), {len(res['moved'])} misfiled rows moved, "
              f"{len(res['same_month'])} still the same month, {len(res['left'])} left; {res['unreadable']} unreadable files, {res['errors']} errors; "
              f"rows still looking public on or before their month end: {res['remaining']}; " + ("written" if args.apply else "nothing written (use --apply)"))
        for key in ("borrowed", "unmatched", "moved", "same_month", "left"):
            for line in res[key]:
                print(f"  {key}: {line}")
        return 0 if not res["errors"] else 1

    if args.cmd == "reparse-insiders":
        from . import arjum_collect as ajc

        res = ajc.reparse_insiders(apply=args.apply)
        top = ", ".join(f"{t} {n}" for t, n in sorted(res["by_ticker"].items(), key=lambda kv: -kv[1])[:8])
        print(f"reparse-insiders: {res['files']} archived files ({res['skipped_files']} skipped, {res['unreadable_files']} unreadable), {res['pages_with_rows']} pages with rows, "
              f"{res['rows_seen']} rows seen; {res['new_rows']} rows not in the table yet" + (f" ({top})" if top else "") + "; "
              + (f"{res['stored']} stored" if args.apply else "nothing stored (use --apply)"))
        return 0

    if args.cmd in ("collect-market-cap", "collect-movers", "collect-screener", "collect-financials", "collect-insiders"):
        from . import arjum_collect as ajc

        def _show(run, label):
            print(f"{label}: {run.calls} requests, {run.stored} rows stored, {run.ok} ok / {run.no_data} no data / {run.errors} errors"
                  + (f"; stopped: {run.stopped}" if run.stopped else ""))
            for o in run.outcomes[:5] + (run.outcomes[-3:] if len(run.outcomes) > 8 else []):
                print(f"  {o.session_date} {o.status}: {o.detail}")
            return 1 if run.errors and not run.ok else 0

        if args.cmd == "collect-market-cap":
            return _show(ajc.collect_market_cap(_d(args.date) if args.date else None, force=args.force), args.cmd)
        if args.cmd == "collect-movers":
            return _show(ajc.collect_movers(), args.cmd)
        if args.cmd == "collect-screener":
            return _show(ajc.collect_screener(), args.cmd)

        # the two backfills: not in the EOD window, one feed backfill at a time, capped per day
        if not args.plan:
            if ajc.in_eod_window():
                print("NOT STARTED: it is inside the EOD window (18:45-21:30 WIB on weekdays); the EOD owns the feed quota then. Run it outside that time.")
                return 3
            from . import runlock as _runlock

            _lock = _runlock.acquire(_runlock.FEED_BACKFILL, " ".join(["vg", args.cmd, *(argv or sys.argv[1:])[1:]]))
            if _lock is None:
                print(f"NOT STARTED: another feed backfill is running ({_runlock.acquire.last_holder}). "
                      "Wait for it to finish; two at once spend the shared feed quota twice as fast.")
                return 3
        if args.cmd == "collect-financials":
            types = tuple(t.strip().upper() for t in args.types.split(",")) if args.types else ajc.ac.REPORT_TYPES
            bad = [t for t in types if t not in ajc.ac.REPORT_TYPES]
            if bad:
                print(f"unknown statement type(s): {bad}; use {', '.join(ajc.ac.REPORT_TYPES)}")
                return 2
            run = ajc.collect_financials(tickers=args.ticker, types=types, period=args.period, refresh_days=args.refresh_days,
                                         budget=args.budget, plan_only=args.plan)
            label = "collect-financials"
        else:
            run = ajc.collect_insiders(args.mode, tickers=args.ticker, since_days=args.since_days, budget=args.budget, plan_only=args.plan)
            label = f"collect-insiders ({args.mode})"
        cap = ajc.daily_cap()
        print(f"pending: {run.pending} requests; daily cap {cap} (this command, all runs today)")
        if args.plan:
            return 0
        return _show(run, label)

    if args.cmd == "collect-done-details":
        day = _d(args.date) if args.date else None
        if args.watchlist_only:
            targets = collect.done_targets()
            if not targets:
                print("no targets: set VG_WATCHLIST (and optionally VG_LQ45_TICKERS) in .env")
                return 0
            outs = collect.collect_done_details_universe(
                targets, day, max_pages=args.max_pages, force=args.force)
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            skipped = sum(1 for o in outs if o.status == "skipped")
            print(f"done: {ok}/{len(outs)} tickers with data" + (f", {skipped} skipped (budget)" if skipped else ""))
        else:
            _print(collect.collect_done_details_ticker(
                args.ticker, day, max_pages=args.max_pages, force=args.force,
            ))
        return 0

    if args.cmd == "collect-halts":
        if args.latest:
            with connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT max(session_date) FROM trading_calendar")
                latest = cur.fetchone()[0]
            if latest is None:
                print("no trading_calendar rows — run collect-price first")
                return 1
            _print(collect.collect_trading_halts_day(latest))
        elif args.date:
            _print(collect.collect_trading_halts_day(_d(args.date)))
        else:
            start, end = _d(args.backfill[0]), _d(args.backfill[1])
            print(f"backfill {start} .. {end}")
            outs = collect.collect_trading_halts_range(start, end)
            for o in outs:
                _print(o)
            ok = sum(1 for o in outs if o.status == "ok")
            print(f"done: {ok}/{len(outs)} days with halt announcements")
        return 0

    if args.cmd == "parse-disclosure":
        if args.backfill:
            start, end = _d(args.backfill[0]), _d(args.backfill[1])
            _print(collect.parse_disclosure_pdfs(start, end))
        else:
            _print(collect.parse_disclosure_pdfs())
        return 0

    if args.cmd == "collect-corpactions":
        if args.year:
            _print(collect.collect_corpactions_year(args.year))
        else:
            outs = collect.collect_corpactions_range(args.backfill[0], args.backfill[1])
            for o in outs:
                _print(o)
        return 0

    if args.cmd == "detect-ca":
        n = collect.detect_share_count_changes()
        print(f"share_count_change events written/updated: {n}")
        return 0

    if args.cmd == "repair-prices":
        from . import repair
        r = repair.run(apply=args.apply)
        print(f"{'APPLIED' if args.apply else 'DRY-RUN'}: fallback rows checked {r['fallback_candidates']}, "
              f"repaired {r['repaired']}, flagged {r['flagged']}, open to NULL {r['open_nulled']}")
        for d, tk, old, new, what in r["plan"]:
            print(f"  {d} {tk:<6} close {old:>10.2f} -> {new:>10.2f}  ({what})")
        return 0

    if args.cmd == "quality-gate" and args.broker:
        from . import quality
        day, universe, stored = quality.load_broker_facts(date.fromisoformat(args.date) if args.date else None)
        if day is None:
            print("broker check: no trading day in trading_calendar - nothing to check")
            return 0
        findings = quality.evaluate_broker(day, universe, stored)
        try:      # ladder vs complete table (needs collect-broker-full to have run; eod.sh calls this check after it)
            findings += quality.evaluate_snapshot(day, quality.load_snapshot_mismatch(day))
        except Exception as exc:  # noqa: BLE001 — a failed comparison is reported, never a crash of the WARN-only check
            findings.append(quality.Finding(quality.WARN, "broker_snapshot", f"cek ladder vs tabel lengkap gagal: {type(exc).__name__}: {exc}"))
        report = quality.format_report(day, findings, title="Cek broker")
        print(report if findings else f"Cek broker {day}: lolos ({stored} dari {universe} saham universe tersimpan)")
        try:
            with connect() as conn, conn.cursor() as cur:
                collect._log(cur, day, "ok", len(findings), report if findings else None, "quality_gate_broker")
        except Exception as exc:  # the verdict must survive a logging failure
            print(f"(run_log write failed: {type(exc).__name__}: {exc})")
        if findings and not args.no_alert:
            sender = TelegramSender()
            if sender.configured:
                try:
                    sender.send("⚠️ Vektor Gauss — " + html.escape(report))
                except Exception as exc:  # noqa: BLE001 — an alert failure must not turn a WARN into a crash
                    print(f"(telegram alert failed: {type(exc).__name__}: {exc})")
        return 0

    if args.cmd == "quality-gate":
        from . import quality
        facts = quality.load_facts(date.fromisoformat(args.date) if args.date else None)
        findings = quality.evaluate(facts)
        report = quality.format_report(facts.day, findings)
        print(report)
        stop = quality.blocked(findings)
        try:
            with connect() as conn, conn.cursor() as cur:
                collect._log(cur, facts.day, "blocked" if stop else "ok", len(findings),
                             report if findings else None, "quality_gate")
        except Exception as exc:  # the gate's verdict must survive a logging failure
            print(f"(run_log write failed: {type(exc).__name__}: {exc})")
        if stop and not args.no_alert:
            sender = TelegramSender()
            if sender.configured:
                try:
                    sender.send("⚠️ Vektor Gauss — " + html.escape(report))
                except Exception as exc:  # noqa: BLE001 — alert failure must not mask the BLOCK exit code
                    print(f"(telegram alert failed: {type(exc).__name__}: {exc})")
        return 1 if stop else 0

    if args.cmd == "compute-adj":
        from . import adjust
        r = adjust.rebuild()
        print(f"adj_factor events: {r['events']}  {r['by_kind']}  price_adj rows: {r['price_adj_rows']}")
        print(f"skipped (not adjusted): {r['skipped']}")
        return 0

    if args.cmd == "adj-report":
        from . import adjust
        v = adjust.validate()
        for kind in ("split", "bonus", "dividend"):
            d = v[kind]
            print(f"{kind:<9}", "no events" if d is None else
                  f"n={d['n']} within5%={d['within_5pct']:.0%} median|rel err|={d['median_abs_rel_err']:.3f} "
                  f"mean(realised-expected)={d['mean_gap']:+.4f}")
        print("sample cases (kind ticker ex_date expected realised):")
        for kind, tk, ex, f, real in v["cases"]:
            print(f"  {kind:<9} {tk:<6} {ex}  expected {f:.4f}  realised {real:.4f}")
        print("effect on 5-bar returns by year (bp avg; % rows moved >50bp):")
        for y, n, sp, dv, ps, pd in adjust.h5_effect():
            print(f"  {y}  n={n:>8}  split {sp:>7}bp  dividend {dv:>7}bp  rows moved: split {ps}% dividend {pd}%")
        return 0

    if args.cmd == "compute":
        def _cs(s: engine.ComputeSummary) -> None:
            line = f"  {s.session_date}  {s.status:<8} tickers={s.tickers} tags={s.signal_rows}"
            print(line + (f"  ({s.detail})" if s.detail else ""))

        if args.latest:
            with connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT max(session_date) FROM trading_calendar")
                latest = cur.fetchone()[0]
            if latest is None:
                print("no trading_calendar rows — run collect-price first")
                return 1
            _cs(engine.compute_day(latest))
        elif args.date:
            _cs(engine.compute_day(_d(args.date)))
        else:
            start, end = _d(args.backfill[0]), _d(args.backfill[1])
            with connect() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT session_date FROM trading_calendar "
                    "WHERE session_date BETWEEN %s AND %s ORDER BY session_date",
                    (start, end),
                )
                days = [r[0] for r in cur.fetchall()]
            for d in days:
                _cs(engine.compute_day(d))
            print(f"computed {len(days)} trading days")
        return 0

    if args.cmd == "backfill-wash":
        try:
            res = engine.backfill_wash(_d(args.start) if args.start else None, _d(args.end) if args.end else None, dry_run=args.dry_run)
        except engine.WashBackfillRefused as exc:
            print(f"refused: {exc}")
            return 2
        if res["start"] is None:
            print("no stored broker scores (signal_components.bpi3), nothing to do")
            return 0
        verb = "would write" if args.dry_run else "wrote"
        print(f"{engine.WASH_TAG}: {verb} {res['rows']} rows on {res['days']} sessions, {res['start']} .. {res['end']}")
        for month, n in res["by_month"].items():
            print(f"  {month}: {n}")
        print("IN-SAMPLE: the threshold was chosen looking at 5 Nov 2026 data, so this is what the tag WOULD have said, not proof it works.")
        if not args.dry_run:
            print(f"signal_log rows updated with forward returns: {engine.backfill_outcomes()}")
        return 0

    if args.cmd == "backfill-tags-v2":
        try:
            res = engine.backfill_tags_v2(_d(args.start) if args.start else None, _d(args.end) if args.end else None,
                                          dry_run=args.dry_run)
        except engine.WashBackfillRefused as exc:
            print(f"refused: {exc}")
            return 2
        verb = "would write" if args.dry_run else "wrote"
        print(f"v2 tags: {verb} {res['rows'] if args.dry_run else res['written']} rows on {res['days']} sessions, "
              f"{res['start']} .. {res['end']}")
        for tag, n in sorted(res["by_tag"].items()):
            print(f"  {tag}: {n}")
        print("IN-SAMPLE: what the v2 tags WOULD have said; not forward-test evidence. Run backfill-outcomes2 to fill their returns.")
        return 0

    if args.cmd == "backfill-outcomes":
        print(f"signal_log rows updated: {engine.backfill_outcomes()}")
        return 0

    if args.cmd == "backfill-outcomes2":
        from . import outcomes2

        if args.lock_report:
            for rep in outcomes2.lock_report():
                pct = lambda v: "n/a" if v is None else f"{v * 100:+.2f}%"
                print(f"lock >= {rep['lock']:.0%}: {rep['removed']:,} of {rep['universe']:,} universe entries removed; 5-day mean "
                      f"{pct(rep['mean_r5_all'])} -> {pct(rep['mean_r5_kept'])} (removed ones: {pct(rep['mean_r5_removed'])})")
                for t in rep["tags"][:15]:
                    if t["removed"]:
                        print(f"    {t['tag']:28} {t['removed']:>6,} of {t['n']:>8,}")
            return 0
        r = outcomes2.backfill(full=args.all)
        print(f"ret2 rows written: {r['updated']}  benchmark days: {r['breadth_days']}  "
              f"resolved: {r['done']} (with an entry: {r['with_entry']})")
        return 0

    if args.cmd == "flag-signals":
        from . import flags as _flags

        r = _flags.rebuild()
        print(f"flagged signals: {r['flagged_rows']}  {r['by_flag']}")
        return 0

    if args.cmd == "eval-compare":
        from . import outcomes2

        def pct(x):
            return "     n/a" if x is None else f"{x * 100:+7.2f}%"

        rows = outcomes2.compare(args.since)
        print(f"{'tag':<26}{'n':>8}  {'edge v1':>8}  {'edge v2':>8}  {'v2 close':>8}  {'v2 liq':>8}  {'hit v1':>6} {'hit v2':>6}  moved>5pp")
        for r in rows:
            print(f"{r['tag']:<26}{r['n']:>8}  {pct(r['edge1_h5'])}  {pct(r['edge2_h5'])}  {pct(r['edge2c_h5'])}  "
                  f"{pct(r['edge2_h5_liquid'])}  {r['hit1'] * 100:5.1f}% {r['hit2'] * 100:5.1f}%  {r['n_moved']:>8}")
        print("\nedge = avg(tag return - equal-weight universe return, same day) at 5 sessions. v1: entry at the signal-day close, "
              "split-only adjustment. v2: entry at the VWAP of t+1, total return (IDX reference-price resets + cash dividends). "
              "v2 close: v2 basis entered at the signal-day close. moved>5pp: rows whose v1 and v2-close 5-day returns differ by "
              "more than 5 points (adjustment errors).")
        return 0

    if args.cmd == "digest":
        text = (
            digest.build_weekly_eval() if args.weekly
            else digest.build_daily(_d(args.date) if args.date else None)
        )
        if args.dry_run:
            print(text)
            return 0
        sender = TelegramSender()
        if not sender.configured:
            print("VG_TELEGRAM_BOT_TOKEN / VG_TELEGRAM_CHAT_ID not set. Preview:\n")
            print(text)
            return 1
        n = sender.send(text, buttons=None if args.weekly else digest.daily_buttons(CONFIG.site_url))
        print(f"sent ({n} message{'s' if n > 1 else ''})")
        return 0

    if args.cmd == "calc":
        tr = None if args.target else (args.target_r or CONFIG.target_r)
        pl = calc.plan(
            args.entry, args.sl,
            target=args.target, target_r=tr,
            balance=args.balance if args.balance is not None else CONFIG.account_balance,
            risk_pct=(args.risk / 100.0) if args.risk is not None else CONFIG.risk_pct,
            fee_pct=(args.fee / 100.0) if args.fee is not None else CONFIG.fee_pct,
        )
        print(f"  avg entry   : {pl.avg_entry:,.2f}")
        print(f"  stop-loss   : {pl.stop_loss:,.2f}  ({pl.stop_loss / pl.avg_entry - 1:+.2%})")
        if pl.target:
            print(f"  target      : {pl.target:,.2f}  ({pl.target / pl.avg_entry - 1:+.2%})")
        if pl.rr:
            print(f"  R : R       : {pl.rr:.2f}")
        print(f"  risk/share  : {pl.risk_per_share:,.2f}  (incl. fee)")
        if pl.lots is not None:
            print(f"  size        : {pl.lots:,} lots ({pl.shares:,} shares)")
            print(f"  position    : Rp {pl.position_idr:,.0f}")
            print(f"  risk        : Rp {pl.risk_idr:,.0f} target, "
                  f"Rp {pl.shares * pl.risk_per_share:,.0f} actual "
                  f"({pl.risk_pct_of_balance:+.2%} of balance)")
        return 0

    if args.cmd == "paper-update":
        s = _run_logged("paper_update", paper.update_paper_trades, lambda r: r.opened + r.resolved_win + r.resolved_loss + r.resolved_timeout)
        print(
            f"opened={s.opened}  win={s.resolved_win}  loss={s.resolved_loss}  "
            f"timeout={s.resolved_timeout}  still_open={s.still_open}"
        )
        return 0

    if args.cmd == "paper-report":
        def pr_table(rows: list[dict], label: str) -> None:
            print(f"\n{label}")
            print(
                f"{'tag':<19} {'open':>7} {'win':>7} {'loss':>7} {'timeout':>7} "
                f"{'winrate':>7} {'avgR':>6} {'avgR(timeout)':>13}"
            )
            for r in rows:
                wr = f"{r['win_rate'] * 100:.0f}%" if r["win_rate"] is not None else "  -"
                avg_r = f"{r['avg_r_resolved']:+.2f}" if r["avg_r_resolved"] is not None else "  -"
                avg_rt = f"{r['avg_r_timeout']:+.2f}" if r["avg_r_timeout"] is not None else "  -"
                print(
                    f"{r['tag']:<19} {r['n_open']:>7} {r['n_win']:>7} {r['n_loss']:>7} "
                    f"{r['n_timeout']:>7} {wr:>7} {avg_r:>6} {avg_rt:>13}"
                )

        intro = (
            "winrate = win / (win+loss), timeouts excluded. avgR = realized R-multiple "
            f"on resolved trades. Mechanical ATR entry/SL/target, {paper.MAX_HOLD_DAYS}td max hold — "
            "see src/vg/paper.py. Probation: informational, not the forward-test gate itself."
        )
        if args.since:
            since = _d(args.since)
            rows = paper.report(since)
            if not any(r["n_open"] + r["n_win"] + r["n_loss"] + r["n_timeout"] for r in rows):
                print(f"no paper trades signalled on/after {since} yet")
                return 0
            print(intro)
            pr_table(rows, f"signals on/after {since}")
            return 0

        allrows = paper.report()
        if not any(r["n_open"] + r["n_win"] + r["n_loss"] + r["n_timeout"] for r in allrows):
            print("no paper trades yet — run `vg paper-update` first")
            return 0
        print(intro)
        pr_table(allrows, "in-sample — full history")
        if CONFIG.forward_since:
            fwd = paper.report(CONFIG.forward_since)
            if any(r["n_open"] + r["n_win"] + r["n_loss"] + r["n_timeout"] for r in fwd):
                pr_table(fwd, f"forward — signals on/after {CONFIG.forward_since} (VG_FORWARD_SINCE)")
            else:
                print(f"\nforward (on/after {CONFIG.forward_since}): no paper trades yet")
        return 0

    if args.cmd == "forward-eval":
        import json
        from pathlib import Path

        from . import forward_eval as fe

        today = datetime.now(fe.WIB).date()
        until = _d(args.until) if args.until else None
        data = fe.load(until)
        results = fe.evaluate(data)
        head = fe.header(data, until, today)
        early = today < fe.first_eval_date()
        text = fe.sample_markdown(head, results) if early else fe.markdown(head, results)
        print(text)
        if args.out:
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            keep = ("tag", "family", "clock_start", "n", "signal_days", "dropped_few_peers", "n_raw")
            payload = {"header": head, "sample_only": early,
                       "results": [{k: r[k] for k in keep} for r in results] if early else results}
            (out / "report.md").write_text(text + "\n", encoding="utf-8")
            (out / "report.json").write_text(json.dumps(payload, indent=1, default=str) + "\n", encoding="utf-8")
            print(f"\nwritten: {out / 'report.md'}, {out / 'report.json'}")
        return 0

    if args.cmd == "eval":
        def pc(x: float | None) -> str:
            return f"{x * 100:+.2f}%" if x is not None else "   -  "

        def _table(stats: list[dict], label: str) -> None:
            print(f"\n{label}")
            print(
                f"{'tag':<17}{'n':>7} {'avgH5':>8} {'edgeH1':>8} {'edgeH5':>8} {'edgeH10':>8} "
                f"{'hit':>5} {'uHit':>5}  | {'nLiq':>6} {'edgeH5L':>8} {'hitL':>5}"
            )
            for s in stats:
                print(
                    f"{s['tag']:<17}{s['n']:>7} {pc(s['avg_h5']):>8} {pc(s['edge_h1']):>8} "
                    f"{pc(s['edge_h5']):>8} {pc(s['edge_h10']):>8} "
                    f"{(s['hit_rate'] or 0) * 100:>4.0f}% {(s['univ_hit_rate'] or 0) * 100:>4.0f}%  | "
                    f"{s['n_liquid'] or 0:>6} {pc(s['edge_h5_liquid']):>8} "
                    f"{(s['hit_rate_liquid'] or 0) * 100:>4.0f}%"
                )

        intro = (
            "edge = tag return minus equal-weight universe on the same day. "
            "hit/uHit = % positive for tag vs universe. "
            f"liquid = signals on names > Rp{engine.LIQUID_VALUE_IDR/1e9:g}B traded that day."
        )

        if args.since:
            since = _d(args.since)
            stats = engine.eval_tags(since)
            if not stats:
                print(f"no resolved signal_log rows on/after {since} yet")
                return 0
            print(intro)
            _table(stats, f"forward — signals on/after {since}")
            return 0

        allstats = engine.eval_tags()
        if not allstats:
            print("no resolved signal_log rows yet (need ~2 weeks of data + backfill-outcomes)")
            return 0
        print(intro)
        _table(allstats, "in-sample — full history")
        if CONFIG.forward_since:
            fwd = engine.eval_tags(CONFIG.forward_since)
            if fwd:
                _table(fwd, f"forward — signals on/after {CONFIG.forward_since} (VG_FORWARD_SINCE)")
            else:
                print(f"\nforward (on/after {CONFIG.forward_since}): no resolved rows yet")
        return 0

    if args.cmd == "season":
        from . import season

        s = season.seasonality(args.ticker, args.years)
        if not s["n_days"]:
            print(f"no price history for {s['ticker']}")
            return 1

        def _row(r: dict) -> str:
            up = f"{r['pct_up'] * 100:.0f}%" if r["pct_up"] is not None else "-"
            mr = f"{r['mean_ret'] * 100:+.2f}%" if r["mean_ret"] is not None else "-"
            return f"  {r['label']:<5}{r['n']:>5}{up:>7}{mr:>10}"

        print(f"{s['ticker']} seasonality  {s['span'][0]}..{s['span'][1]}  ({s['n_days']} days)\n")
        print("day-of-week (close-to-close):")
        print(f"  {'day':<5}{'n':>5}{'up%':>7}{'meanRet':>10}")
        for r in s["day_of_week"]:
            print(_row(r))
        print("\nmonth  (n = years observed — thin, read with care):")
        print(f"  {'mon':<5}{'n':>5}{'up%':>7}{'meanRet':>10}")
        for r in s["month"]:
            print(_row(r))
        return 0

    if args.cmd == "ownership":
        rows = engine.ownership_history(args.ticker.upper(), args.months)
        if not rows:
            print(f"no KSEI ownership rows for {args.ticker.upper()}")
            return 1

        def _p(x: float | None) -> str:
            return f"{x * 100:.2f}%" if x is not None else "  -  "

        print(f"{args.ticker.upper()} — KSEI monthly ownership (% of the scripless base)\n")
        print(f"  {'month':<10}{'%foreign':>10}{'%locInst':>10}{'%locIndiv':>11}"
              f"{'scripless':>11}{'holders':>10}")
        for r in rows:
            hc = f"{int(r['holders']):,}" if r["holders"] else "-"
            print(f"  {r['month'].isoformat():<10}{_p(r['foreign_pct']):>10}"
                  f"{_p(r['inst_pct']):>10}{_p(r['indiv_pct']):>11}"
                  f"{_p(r['scripless_pct']):>11}{hc:>10}")
        return 0

    if args.cmd == "research-foreign20":
        import json as _json

        from . import foreign20_research

        res = foreign20_research.run(args.reps)
        print(foreign20_research.format_text(res))
        if args.json:
            print(_json.dumps(res, default=str))
        if args.save:
            foreign20_research.save_snapshot(res)
            print("saved: analysis_snapshot foreign20_forward_v1")
        return 0

    if args.cmd == "research-groups":
        import json as _json

        from . import group_research

        res = group_research.run(args.reps, sensitivity=args.sensitivity)
        print(group_research.format_text(res))
        if args.json:
            print(_json.dumps(res, default=str))
        if args.save:
            group_research.save_snapshot(res)
            print("saved: analysis_snapshot group_edge_research_v1")
        return 0

    if args.cmd == "research-uptrend":
        import json as _json

        from . import uptrend_research as _ur

        if args.counts:
            print(_ur.format_counts(_ur.build()))
            return 0
        res = _ur.run(args.reps, sensitivity=args.sensitivity, rebuild=not args.no_rebuild)
        print(_ur.format_text(res))
        if args.json:
            print(_json.dumps(res, default=str))
        if args.save:
            _ur.save_snapshot(res)
            print(f"saved: analysis_snapshot {_ur.SNAPSHOT_NAME}")
        return 0

    if args.cmd == "research-zones":
        import json as _json

        from . import zones_research

        res = zones_research.run(args.reps, sensitivity=args.sensitivity, max_tickers=args.max_tickers)
        print(zones_research.format_text(res))
        if args.json:
            print(_json.dumps(res, default=str))
        if args.save:
            zones_research.save_snapshot(res)
            print("saved: analysis_snapshot zones_edge_research_v1")
        return 0

    if args.cmd == "zones-check":
        from . import zones, zones_check

        print(zones_check.format_text(zones_check.run(tuple(args.horizon or zones.HORIZONS), args.max_tickers, args.reps)))
        return 0

    if args.cmd == "risk-eval":
        from . import risk_eval

        groups, window = risk_eval.run(args.since, args.cost, args.entry)
        shown = risk_eval.table(groups, args.scope, args.min_n)
        print(risk_eval.format_text(shown, window, args.entry))
        print()
        print(risk_eval.format_detail(shown))
        want = args.save or bool(args.reps)
        grid = (risk_eval.grid_run(args.since, args.cost, args.entry) if (args.grid or args.save) and not args.no_grid else None)
        if grid:
            print()
            print(risk_eval.format_grid(grid, args.scope))
        payload = (risk_eval.snapshot_payload(groups, window, min_n=args.min_n, cost_mode=args.cost, reps=args.reps or None,
                                              entry_mode=args.entry, grid=grid) if want else None)
        if payload and payload["inference"]:
            for sc in (args.scope, *(s for s in ("all", "liquid") if s != args.scope)):
                print()
                print(risk_eval.format_inference(payload["inference"][sc], sc))
        if args.save:
            risk_eval.save_snapshot(payload)
            print("saved to analysis_snapshot (dashboard: /risk-test)")
        return 0

    if args.cmd == "record-trades":
        from . import tradeflow as _tradeflow

        return _tradeflow.record(max_seconds=args.max_seconds, flush_seconds=args.flush_seconds, dry_run=args.dry_run)

    if args.cmd == "retail-flow":
        from .web import retailflow as _rf

        v = _rf.build(_rf.load_latest(), args.sort)
        print("\n".join(_rf.text_lines(v, ("sell", "buy") if args.side == "both" else (args.side,))))
        return 0

    if args.cmd == "is-trading-day":
        from datetime import date as _date, datetime as _dt

        from . import tradeflow as _tradeflow

        day = _date.fromisoformat(args.date) if args.date else _dt.now(_tradeflow.WIB).date()
        yes = _tradeflow.is_trading_day(day)
        print(f"{day} {'is a trading day' if yes else 'is not a trading day (weekend or exchange holiday)'}")
        return 0 if yes else 1

    if args.cmd == "idx-price-stored":
        from datetime import date as _date

        n = collect.idx_price_rows(_date.fromisoformat(args.date))
        print(f"{args.date}: {n} IDX price rows")
        return 0 if n else 3

    if args.cmd == "remind-verify":
        from . import reminder as _reminder

        return _reminder.run(force=args.force, dry_run=args.dry_run)

    if args.cmd == "remind-checkpoint":
        from . import checkpoint_reminder as _cpr

        return _cpr.run(force=args.force, dry_run=args.dry_run)

    if args.cmd == "collect-free-float":
        from datetime import timedelta as _td

        from . import freefloat as _ff

        if args.backfill:
            start, end = date.fromisoformat(args.backfill[0]), date.fromisoformat(args.backfill[1])
        else:
            end = date.today()
            start = end - _td(days=args.recent or 10)
        s = _ff.collect(start, end, refetch=args.refetch, delay=args.delay)
        print(f"free float {start}..{end}: {s}")
        if s["blocked"]:
            return 2                                # IDX answered 429: the caller must not retry
        return 0 if not s["errors"] or s["stored"] else 1

    if args.cmd == "audit-data":
        from . import audit as _audit

        level, findings = _audit.report(args.since or _audit.SINCE)
        for c in findings:
            print(f"{c.as_dict()['mark']} {c.name:<28} {c.text}")
        print(f"\noverall: {level}")
        return 1 if level == "bad" else 0

    if args.cmd == "status":
        import re as _re

        from . import status as _status

        level, text, facts, checks = _status.report(args.kind)
        print(_re.sub(r"</?b>", "", text))
        if not args.no_save:
            try:
                _status.save_snapshot(facts, checks)
            except Exception as exc:  # noqa: BLE001
                print(f"(could not store the report: {type(exc).__name__}: {exc})")
        if args.telegram:
            sender = TelegramSender()
            if not sender.configured:
                print("Telegram is not configured (VG_TELEGRAM_BOT_TOKEN / VG_TELEGRAM_CHAT_ID): nothing sent")
                return 2
            try:
                sender.send(text, silent=_status.should_be_silent(level, args.kind))
            except Exception as exc:  # noqa: BLE001 — surface it: an unsent status report is itself a problem
                print(f"TELEGRAM SEND FAILED: {type(exc).__name__}: {exc}")
                return 2
        return 1 if level == _status.BAD else 0

    if args.cmd == "broker-illiquid":
        from . import brokerfull as _bf

        if not args.plan:          # one feed backfill at a time (runlock.py): a second run would spend the same quota in parallel
            from . import runlock as _runlock

            _lock = _runlock.acquire(_runlock.FEED_BACKFILL, " ".join(["vg", args.cmd, *(argv or sys.argv[1:])[1:]]))
            if _lock is None:
                print(f"NOT STARTED: another feed backfill is running ({_runlock.acquire.last_holder}). "
                      "Wait for it to finish; two at once spend the shared feed quota twice as fast.")
                return 3

        res = _bf.backfill_illiquid(args.start, args.end, budget=args.budget, min_value=args.min_value, plan_only=args.plan)
        free = _bf.host_free_gb()
        print(f"illiquid broker history (> Rp{args.min_value / 1e9:g}B): {res['pending_days']} days, ~{res['pending_calls']:,} calls left"
              + (f"; host drive {free:.1f} GB free" if free is not None else ""))
        if args.plan:
            return 0
        print(f"this run: {res['calls']:,} calls, {res['stored']:,} complete tables stored, {len(res['filled'])} days"
              + (f"; stopped: {res['stopped']}" if res["stopped"] else ""))
        for o in res["outcomes"][:20]:
            print(f"  {o.session_date} {o.status}: {o.detail}")
        return 1 if res["stopped"] not in (None, "budget") else 0

    if args.cmd == "broker-deep":
        if not args.plan:          # one feed backfill at a time (runlock.py): a second run would spend the same quota in parallel
            from . import runlock as _runlock

            _lock = _runlock.acquire(_runlock.FEED_BACKFILL, " ".join(["vg", args.cmd, *(argv or sys.argv[1:])[1:]]))
            if _lock is None:
                print(f"NOT STARTED: another feed backfill is running ({_runlock.acquire.last_holder}). "
                      "Wait for it to finish; two at once spend the shared feed quota twice as fast.")
                return 3
        res = collect.backfill_broker_deep(args.start, args.end, budget=args.budget, plan_only=args.plan,
                                           liquid_first=args.liquid_first)
        print(f"range {args.start}..{args.end} [{res['phase']} names]: {res['days_total']} trading days; "
              f"left to fetch: {res['pending_days']} days, "
              f"~{res['pending_calls']:,} calls (~{res['pending_calls'] / max(args.budget, 1):.1f} nights at {args.budget:,}/night)")
        if args.plan:
            return 0
        print(f"this run: {res['calls']:,} calls over {len(res['filled'])} days"
              + (f" ({res['filled'][-1]}..{res['filled'][0]})" if res["filled"] else ""))
        for o in res["outcomes"][:20]:
            print(f"  {o.session_date} {o.status}: {o.detail}")
        try:
            from . import status as _status

            _status.log_deep_run(res["calls"], res["error"])
        except Exception as exc:  # noqa: BLE001 — logging must never hide the run's own result
            print(f"(run_log write failed: {type(exc).__name__}: {exc})")
        if res["filled"] and args.compute:
            for d in sorted(res["filled"]):
                engine.compute_day(d)
            print(f"computed {len(res['filled'])} days; refreshing outcomes")
            engine.backfill_outcomes()
        return 1 if res["error"] else 0

    if args.cmd == "compare-flow":
        from datetime import timedelta as _td

        from . import flow_check as _fc
        from .db import connect as _connect

        with _connect() as conn, conn.cursor() as cur:
            rows = _fc.load(cur, args.since or (date.today() - _td(days=30)))  # noqa: DTZ011 - local date, as elsewhere
        print(_fc.format_text(rows))
        return 0

    if args.cmd == "research-patterns":
        from . import pattern_research as _pr
        from . import research as _research

        result, counts = _pr.run(reps=args.reps, rebuild=not args.no_rebuild)
        if counts:
            print("events: " + ", ".join(f"{k} {v:,}" for k, v in counts.items()))
        for scope in ("all", "liquid"):
            print()
            print(_research.format_text(result, scope, "full"))
        return 0

    if args.cmd == "reparse":
        from . import reparse as _rp

        names = list(_rp.SOURCES) if args.source == "all" else [args.source]
        ok = True
        for name in names:
            rep = _rp.verify(name, since=args.since, until=args.until, limit=args.limit)
            print(rep.text())
            ok = ok and rep.ok
        return 0 if ok else 1

    if args.cmd == "research-broker":
        from . import broker_research as _br
        from . import research as _research

        result, counts = _br.run(reps=args.reps, rebuild=not args.no_rebuild)
        if counts:
            print("events: " + ", ".join(f"{k} {v:,}" for k, v in counts.items()))
        for scope in ("liquid", "all"):
            print()
            print(_research.format_text(result, scope, "full"))
        print()
        print(_br.format_diagnostic(_br.diagnostic()))
        return 0

    if args.cmd == "research-holders":
        from . import holders_research as _hr, research as _rs

        if args.coverage:
            for k, v in _hr.coverage().items():
                print(f"{k:<28} {v}")
            return 0
        result = _hr.run(backfill_complete=args.backfill_complete, reps=args.reps)
        for h, payload in result["horizons"].items():
            print(f"===== horizon {h} sessions =====")
            print(_rs.format_text(payload, "liquid"))
            for tag in _hr.TAGS:
                r = ((payload["results"].get("liquid") or {}).get("full") or {}).get(tag)
                if r is None:
                    print(f"pre-registered pass [{tag}, liquid, h{h}]: no signals")
                    continue
                note = _hr.data_verdict(r, h)
                print(f"pre-registered pass [{tag}, liquid, h{h}]: {_hr.passes(r, h)}  (blocks with a signal: {r.get('signal_blocks')}"
                      f"{'; ' + note if note else ''})")
        if args.save:
            _hr.save_snapshot(result)
            print(f"saved to analysis_snapshot ({_hr.SNAPSHOT_NAME})")
        return 0

    if args.cmd == "research-retail":
        from . import retail_research as _rr

        result = _rr.run(_rr.FORWARD_SINCE, reps=args.reps)       # the retail rule's own forward date, not VG_FORWARD_SINCE
        print(_rr.format_text(result))
        if args.save:
            _rr.save_snapshot(result)
            print(f"saved to analysis_snapshot ({_rr.SNAPSHOT_NAME}; dashboard: /retail-flow)")
        return 0

    if args.cmd == "research-smc":
        from . import smc_research as _sm

        result = _sm.run(reps=args.reps, sensitivity=args.sensitivity)
        print(_sm.format_text(result))
        if args.save:
            _sm.save_snapshot(result)
            print(f"saved to analysis_snapshot ({_sm.SNAPSHOT_NAME})")
        return 0

    if args.cmd == "research-ta-flow":
        from . import ta_flow_research as _tf

        result = _tf.run(reps=args.reps, sensitivity=args.sensitivity)
        print(_tf.format_text(result))
        if args.save:
            _tf.save_snapshot(result)
            print(f"saved to analysis_snapshot ({_tf.SNAPSHOT_NAME})")
        return 0

    if args.cmd == "research-breakout-flow":
        from . import breakout_flow_research as _bf

        result = _bf.run(reps=args.reps, sensitivity=args.sensitivity)
        print(_bf.format_text(result))
        if args.save:
            _bf.save_snapshot(result)
            print(f"saved to analysis_snapshot ({_bf.SNAPSHOT_NAME})")
        return 0

    if args.cmd == "research":
        from . import research

        if args.data_since and args.save:
            print("--data-since is a diagnostic slice of the history: it is never saved to the dashboard snapshot")
            return 2
        if args.sensitivity:
            if args.save:
                print("--sensitivity is a read-only check: it is never saved to the dashboard snapshot")
                return 2
            print(research.format_sensitivity(research.sensitivity(CONFIG.forward_since, reps=args.reps), args.scope, args.sample))
            return 0
        result = research.run(CONFIG.forward_since, reps=args.reps, data_since=args.data_since)
        print(research.format_text(result, args.scope, args.sample))
        if args.save:
            research.save_snapshot(result)
            print("saved to analysis_snapshot (dashboard: /research)")
        return 0

    if args.cmd == "edge-inference":
        from . import edge_inference

        def _run_and_save():
            out = edge_inference.run(reps=args.reps)
            edge_inference.save_snapshot(out)            # inside the logged step: a failed save is a failed run
            return out

        # --save is the nightly EOD run (scripts/eod.sh): it leaves a run_log row; a plain look at the numbers does not
        payload = _run_logged("edge_inference", _run_and_save) if args.save else edge_inference.run(reps=args.reps)
        for scope in edge_inference.SCOPES:
            print(edge_inference.format_text(payload, scope))
            print()
            print(edge_inference.format_portfolio(payload, scope))
            print()
        if args.save:
            print("saved to analysis_snapshot (name edge_inference_v1)")
        return 0

    if args.cmd == "ops-mcp":
        from . import opsmcp

        return opsmcp.serve()

    if args.cmd == "serve":
        try:
            import uvicorn
        except ModuleNotFoundError:
            print('web extra not installed. Run:  pip install -e ".[web]"')
            return 1
        from .web.auth import startup_error

        problem = startup_error(args.host, CONFIG.web_password)
        if problem:
            print(problem)
            return 2
        gate = "password required" if CONFIG.web_password else "no password (local only)"
        print(f"superadmin dashboard → http://{args.host}:{args.port}  [{gate}]  (Ctrl-C to stop)")
        uvicorn.run("vg.web.app:app", host=args.host, port=args.port, reload=args.reload, server_header=False)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
