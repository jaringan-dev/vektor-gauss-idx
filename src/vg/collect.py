"""Collection orchestrator. Fetch -> store raw artifact -> upsert DB -> log.

Designed so one bad day never aborts a backfill: fetch/persist errors are
caught and written to run_log with status 'error', then the loop continues.
"""

from __future__ import annotations

import os
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import psycopg
from psycopg.types.json import Jsonb

from . import artifacts, schemas
from .config import CONFIG
from .db import connect, upsert_many
from .db.validated import UpsertReport, validate_batch, validated_upsert
from .sources.base import (
    KSEI_CATEGORIES,
    CaFetchResult,
    CorpAction,
    DisclosureFetchResult,
    DisclosureFiling,
    IndexBar,
    IndexFetchResult,
    OwnershipFetchResult,
    OwnershipSnapshot,
    PriceBar,
    PriceFetchResult,
)
from .sources.disclosure import IdxDisclosureSource
from .sources.disclosure_pdf import ParsedDisclosure, parse_disclosure_pdf
from .sources.vektorgauss import PARSER_VERSION as _BROKER_PARSER_VERSION
from .sources.vektorgauss import (
    STALE_PREFIX,
    VgBrokerInventorySource,
    VgBrokerSummarySource,
    VgDoneDetailsSource,
    VgHistoryPriceSource,
)
from .sources.base import (
    BrokerInventoryResult,
    BrokerSummaryFetchResult,
    DoneByPriceResult,
    PriceBar,
)
from .sources.idx import IdxAccessBlocked, IdxIndexSummarySource, IdxStockSummarySource, relay_down
from .sources.ksei import KseiCaScheduleSource, KseiOwnershipSource
from .sources.trading_halt import IdxTradingHaltSource, TradingHaltEvent, TradingHaltFetchResult

_PRICE_COLS = (
    "session_date", "ticker", "prev", "open", "first_trade", "high", "low", "close",
    "change", "volume", "value", "frequency", "foreign_buy_vol", "foreign_sell_vol",
    "nonreg_volume", "nonreg_value", "nonreg_frequency", "listed_shares",
    "tradable_shares", "weight_for_index", "index_individual", "bid", "bid_volume",
    "offer", "offer_volume", "remarks", "delisting_date", "source", "source_tier",
)
_PRICE_UPDATE = tuple(c for c in _PRICE_COLS if c not in ("session_date", "ticker"))


@dataclass
class CollectOutcome:
    session_date: date
    status: str
    rows: int
    detail: str = ""


def _sane_open(bar: PriceBar):
    """`open` outside [low, high] is a source quirk (128 traded rows on 2026-10-16): store NULL, not a lie.
    Untraded rows (low == 0) are left alone."""
    o, lo, hi = bar.open, bar.low, bar.high
    if o is None or not lo or hi is None:
        return o
    return o if lo <= o <= hi else None


def _price_row(sd: date, bar: PriceBar, source: str, tier: int) -> tuple:
    return (
        sd, bar.ticker, bar.prev, _sane_open(bar), bar.first_trade, bar.high, bar.low, bar.close,
        bar.change, bar.volume, bar.value, bar.frequency, bar.foreign_buy_vol,
        bar.foreign_sell_vol, bar.nonreg_volume, bar.nonreg_value, bar.nonreg_frequency,
        bar.listed_shares, bar.tradable_shares, bar.weight_for_index, bar.index_individual,
        bar.bid, bar.bid_volume, bar.offer, bar.offer_volume, bar.remarks,
        bar.delisting_date, source, tier,
    )


def _note(notes: list[str] | None, report: UpsertReport) -> int:
    """Rows written; when the schema layer rejected some, say so in `notes` (-> run_log.error / outcome detail)
    instead of only in a log nobody reads. `notes=None` for callers that do not report."""
    if notes is not None and report.rejected:
        notes.append(f"schema: {report.summary()}")
    return report.upserted


def _join(detail: str | None, notes: list[str]) -> str:
    return "; ".join(x for x in (detail, *notes) if x)


def _persist(cur: psycopg.Cursor, res: PriceFetchResult, notes: list[str] | None = None) -> int:
    sd = res.session_date

    upsert_many(
        cur, "tickers", ("ticker", "name", "first_seen", "last_seen"),
        [(b.ticker, b.name, sd, sd) for b in res.bars],
        conflict=("ticker",),
    )
    cur.executemany(
        """
        UPDATE tickers SET
            name       = COALESCE(%s, name),
            first_seen = LEAST(first_seen, %s),
            last_seen  = GREATEST(last_seen, %s),
            updated_at = now()
        WHERE ticker = %s
        """,
        [(b.name, sd, sd, b.ticker) for b in res.bars],
    )

    n = _note(notes, validated_upsert(
        cur, schemas.PriceBar, res.bars,
        build=lambda b: schemas.PriceBar.from_source(
            b, session_date=sd, source=res.source, source_tier=res.source_tier),
    ))
    cur.execute(
        "UPDATE price_bars SET fetched_at = now() WHERE session_date = %s AND source = %s",
        (sd, res.source),
    )

    cur.execute(
        "INSERT INTO trading_calendar (session_date, confirmed_by) VALUES (%s, %s) "
        "ON CONFLICT (session_date) DO NOTHING",
        (sd, res.source),
    )
    return n


def _log(
    cur: psycopg.Cursor, sd: date, status: str, rows: int, err: str | None,
    phase: str = "collect_price",
) -> None:
    cur.execute(
        "INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at) "
        "VALUES (%s, %s, %s, %s, %s, now())",
        (phase, sd, status, rows, err),
    )


def _log_error(sd: date, exc: BaseException, phase: str = "collect_price") -> None:
    try:
        with connect() as conn, conn.cursor() as cur:
            _log(cur, sd, "error", 0, f"{type(exc).__name__}: {exc}", phase)
    except Exception:
        pass  # last resort — don't mask the original error


def _collect(res: PriceFetchResult) -> CollectOutcome:
    # Save raw to disk first (no DB dependency).
    art = (artifacts.store(res.source, res.session_date, res.raw_bytes)
           if res.raw_bytes else None)
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, res.session_date, *art)
            notes: list[str] = []
            rows = _persist(cur, res, notes) if res.status == "ok" else 0
            _log(cur, res.session_date, res.status, rows, _join(res.detail, notes) or None)
        return CollectOutcome(res.session_date, res.status, rows, _join(res.detail, notes))
    except Exception as exc:  # persist failed and rolled back
        _log_error(res.session_date, exc)
        return CollectOutcome(res.session_date, "error", 0, f"{type(exc).__name__}: {exc}")


def collect_price_day(session_date: date) -> CollectOutcome:
    try:
        res = IdxStockSummarySource().fetch(session_date)
    except Exception as exc:
        _log_error(session_date, exc)
        return CollectOutcome(session_date, "error", 0, f"{type(exc).__name__}: {exc}")
    return _collect(res)


def collect_price_latest() -> CollectOutcome:
    try:
        res = IdxStockSummarySource().fetch(None)
    except Exception as exc:
        _log_error(date.today(), exc)
        return CollectOutcome(date.today(), "error", 0, f"{type(exc).__name__}: {exc}")
    return _collect(res)


def collect_price_range(start: date, end: date) -> list[CollectOutcome]:
    """Inclusive. Skips weekends locally; IDX gates public holidays server-side
    (those return no_data / date_mismatch and are logged, not raised)."""
    out: list[CollectOutcome] = []
    d = start
    while d <= end:
        if d.weekday() < 5:  # Mon-Fri
            out.append(collect_price_day(d))
            if out[-1].status == "blocked" and relay_down(out[-1].detail):
                break   # the home relay is down: every later day would fail the same way and add a failed run each
            time.sleep(CONFIG.request_delay_seconds)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# KSEI monthly ownership (Tier 0)
# ---------------------------------------------------------------------------

_OWN_COLS = (
    "month_end", "ticker", "local_individual", "local_institution", "foreign_total",
    "detail", "holders_count", "source", "source_tier",
)
_OWN_UPDATE = tuple(c for c in _OWN_COLS if c not in ("month_end", "ticker"))


def _as_int(v: Decimal | None) -> int | None:
    return int(v) if v is not None else None


def _own_detail(s: OwnershipSnapshot) -> dict:
    local = {c: _as_int(s.local.get(c)) for c in KSEI_CATEGORIES}
    foreign = {c: _as_int(s.foreign.get(c)) for c in KSEI_CATEGORIES}
    lt, ft = s.local.get("TOTAL"), s.foreign.get("TOTAL")
    local["TOTAL"], foreign["TOTAL"] = _as_int(lt), _as_int(ft)
    scripless_pct = None
    if lt is not None and ft is not None and s.sec_num:
        scripless_pct = round(float((lt + ft) / s.sec_num), 6)
    return {
        "price": _as_int(s.price),
        "sec_num": _as_int(s.sec_num),
        "local": local,
        "foreign": foreign,
        "scripless_pct": scripless_pct,
    }


def _own_row(month_end: date, s: OwnershipSnapshot, source: str, tier: int) -> tuple:
    lt = s.local.get("TOTAL")
    lid = s.local.get("ID")
    local_institution = (lt - lid) if (lt is not None and lid is not None) else None
    return (
        month_end, s.ticker, lid, local_institution, s.foreign.get("TOTAL"),
        Jsonb(_own_detail(s)), None, source, tier,
    )


def _persist_ownership(cur: psycopg.Cursor, res: OwnershipFetchResult) -> int:
    me = res.month_end
    upsert_many(
        cur, "tickers", ("ticker", "name", "first_seen", "last_seen"),
        [(r.ticker, None, me, me) for r in res.rows],
        conflict=("ticker",),
    )
    n = upsert_many(
        cur, "ownership_monthly", _OWN_COLS,
        [_own_row(me, r, res.source, res.source_tier) for r in res.rows],
        conflict=("month_end", "ticker"), update=_OWN_UPDATE,
    )
    cur.execute(
        "UPDATE ownership_monthly SET fetched_at = now() WHERE month_end = %s AND source = %s",
        (me, res.source),
    )
    return n


def _collect_ownership(res: OwnershipFetchResult) -> CollectOutcome:
    label = res.month_end or date.today()
    art = (
        artifacts.store(res.source, res.month_end, res.raw_bytes, ext=res.raw_ext)
        if res.raw_bytes else None
    )
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, res.month_end, *art)
            rows = _persist_ownership(cur, res) if res.status == "ok" else 0
            cur.execute(
                "INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at) "
                "VALUES ('collect_ownership', %s, %s, %s, %s, now())",
                (label, res.status, rows, res.detail or None),
            )
        return CollectOutcome(label, res.status, rows, res.detail)
    except Exception as exc:
        _log_error(label, exc)
        return CollectOutcome(label, "error", 0, f"{type(exc).__name__}: {exc}")


def collect_ownership_month(month: date) -> CollectOutcome:
    try:
        res = KseiOwnershipSource().fetch(month)
    except Exception as exc:
        _log_error(month, exc)
        return CollectOutcome(month, "error", 0, f"{type(exc).__name__}: {exc}")
    return _collect_ownership(res)


def collect_ownership_range(start_month: date, end_month: date) -> list[CollectOutcome]:
    """`start_month`/`end_month` — any day in the first/last month (inclusive)."""
    out: list[CollectOutcome] = []
    y, m = start_month.year, start_month.month
    while (y, m) <= (end_month.year, end_month.month):
        out.append(collect_ownership_month(date(y, m, 1)))
        time.sleep(CONFIG.request_delay_seconds)
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def ownership_pending(today: date | None = None) -> tuple[bool, date | None]:
    """(is last calendar month's KSEI file still missing, the newest month-end we hold). KSEI publishes a month's file a few days after the
    month ends, on a day we cannot predict, so the EOD asks every day until it is in: pending means the newest stored month-end falls in
    an earlier month than the one that just ended."""
    today = today or date.today()  # noqa: DTZ011 - local date, as elsewhere
    last = today.replace(day=1) - timedelta(days=1)                      # a day in the month that just ended
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(month_end) FROM ownership_monthly")
        newest = cur.fetchone()[0]
    return (newest is None or (newest.year, newest.month) < (last.year, last.month)), newest


def collect_ownership_pending(today: date | None = None) -> list[CollectOutcome]:
    """The daily KSEI check: nothing at all (no download) while last month's file is already stored, otherwise one try for it."""
    today = today or date.today()  # noqa: DTZ011 - local date, as elsewhere
    missing, newest = ownership_pending(today)
    last = today.replace(day=1) - timedelta(days=1)
    if not missing:
        return [CollectOutcome(newest, "ok", 0, f"already have {newest:%Y-%m-%d}: last month's file is in, nothing to fetch")]
    return [collect_ownership_month(last)]


def collect_ownership_latest() -> list[CollectOutcome]:
    """This month + last month (this month's file may not be published yet)."""
    today = date.today()
    prev = (today.replace(day=1) - timedelta(days=1))
    return [collect_ownership_month(prev), collect_ownership_month(today)]


# ---------------------------------------------------------------------------
# IDX Index Summary (Tier 0)  ->  index_bars
# ---------------------------------------------------------------------------

_IDX_COLS = (
    "session_date", "index_code", "prev", "high", "low", "close", "change",
    "num_stock", "volume", "value", "frequency", "market_capital", "source", "source_tier",
)
_IDX_UPDATE = tuple(c for c in _IDX_COLS if c not in ("session_date", "index_code"))


def _index_row(sd: date, b: IndexBar, source: str, tier: int) -> tuple:
    return (
        sd, b.index_code, b.prev, b.high, b.low, b.close, b.change, b.num_stock,
        b.volume, b.value, b.frequency, b.market_capital, source, tier,
    )


def _collect_index(res: IndexFetchResult) -> CollectOutcome:
    art = (artifacts.store(res.source, res.session_date, res.raw_bytes)
           if res.raw_bytes else None)
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, res.session_date, *art)
            rows = 0
            if res.status == "ok":
                rows = upsert_many(
                    cur, "index_bars", _IDX_COLS,
                    [_index_row(res.session_date, b, res.source, res.source_tier) for b in res.bars],
                    conflict=("session_date", "index_code"), update=_IDX_UPDATE,
                )
                cur.execute(
                    "INSERT INTO trading_calendar (session_date, confirmed_by) VALUES (%s, %s) "
                    "ON CONFLICT (session_date) DO NOTHING",
                    (res.session_date, res.source),
                )
            cur.execute(
                "INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at) "
                "VALUES ('collect_index', %s, %s, %s, %s, now())",
                (res.session_date, res.status, rows, res.detail or None),
            )
        return CollectOutcome(res.session_date, res.status, rows, res.detail)
    except Exception as exc:
        _log_error(res.session_date, exc)
        return CollectOutcome(res.session_date, "error", 0, f"{type(exc).__name__}: {exc}")


def collect_index_day(session_date: date) -> CollectOutcome:
    try:
        res = IdxIndexSummarySource().fetch(session_date)
    except Exception as exc:
        _log_error(session_date, exc)
        return CollectOutcome(session_date, "error", 0, f"{type(exc).__name__}: {exc}")
    return _collect_index(res)


def collect_index_latest() -> CollectOutcome:
    try:
        res = IdxIndexSummarySource().fetch(None)
    except Exception as exc:
        _log_error(date.today(), exc)
        return CollectOutcome(date.today(), "error", 0, f"{type(exc).__name__}: {exc}")
    return _collect_index(res)


def collect_index_range(start: date, end: date) -> list[CollectOutcome]:
    out: list[CollectOutcome] = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(collect_index_day(d))
            if out[-1].status == "blocked" and relay_down(out[-1].detail):
                break   # the home relay is down: every later day would fail the same way and add a failed run each
            time.sleep(CONFIG.request_delay_seconds)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# Corporate actions  ->  corp_actions
#   (a) KSEI schedule_ca_keseluruhan  (dividends, rights, stock dividends, mergers)
#   (b) derived_from_price_bars       (splits / bonus / rights — share-count jumps)
# ---------------------------------------------------------------------------

_CA_COLS = (
    "ticker", "ex_date", "type", "ratio", "cum_date", "distribution_date",
    "exercise_ratio", "proceed_ratio", "issuer", "notes", "source", "source_tier",
)
_CA_UPDATE = tuple(c for c in _CA_COLS if c not in ("ticker", "ex_date", "type", "source"))


def _ca_row(a: CorpAction, source: str, tier: int) -> tuple:
    return (
        a.ticker, a.ex_date, a.ca_type, None, a.cum_date, a.distribution_date,
        a.exercise_ratio, a.proceed_ratio, a.issuer, a.notes, source, tier,
    )


def _collect_corpactions(res: CaFetchResult) -> CollectOutcome:
    label = date(res.year, 12, 31)
    art = (
        artifacts.store(res.source, label, res.raw_bytes, ext=res.raw_ext)
        if res.raw_bytes else None
    )
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, label, *art)
            rows = 0
            if res.status == "ok":
                upsert_many(
                    cur, "tickers", ("ticker", "name", "first_seen", "last_seen"),
                    [(a.ticker, None, a.ex_date, a.ex_date) for a in res.rows],
                    conflict=("ticker",),
                )
                rows = upsert_many(
                    cur, "corp_actions", _CA_COLS,
                    [_ca_row(a, res.source, res.source_tier) for a in res.rows],
                    conflict=("ticker", "ex_date", "type", "source"), update=_CA_UPDATE,
                )
            cur.execute(
                "INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at) "
                "VALUES ('collect_corpactions', %s, %s, %s, %s, now())",
                (label, res.status, rows, res.detail or None),
            )
        return CollectOutcome(label, res.status, rows, res.detail)
    except Exception as exc:
        _log_error(label, exc)
        return CollectOutcome(label, "error", 0, f"{type(exc).__name__}: {exc}")


def collect_corpactions_year(year: int) -> CollectOutcome:
    try:
        res = KseiCaScheduleSource().fetch(year)
    except Exception as exc:
        _log_error(date(year, 12, 31), exc)
        return CollectOutcome(date(year, 12, 31), "error", 0, f"{type(exc).__name__}: {exc}")
    return _collect_corpactions(res)


def collect_corpactions_range(start_year: int, end_year: int) -> list[CollectOutcome]:
    out: list[CollectOutcome] = []
    for y in range(start_year, end_year + 1):
        out.append(collect_corpactions_year(y))
        time.sleep(CONFIG.request_delay_seconds)
    return out


# KSEI's schedule omits stock splits. Derive them from a jump in listed_shares
# between consecutive price_bars sessions (Tier-0 data, so source_tier=0).
_SPLIT_MIN_RATIO_DELTA = 0.10   # ignore < 10% changes (buybacks, ESOP, small placements)

_DETECT_SQL = """
WITH seq AS (
  SELECT ticker, session_date, listed_shares, close, prev,
         LAG(listed_shares) OVER w AS prev_listed,
         LAG(close)         OVER w AS prev_close
  FROM price_bars
  WHERE listed_shares IS NOT NULL AND listed_shares > 0
  WINDOW w AS (PARTITION BY ticker ORDER BY session_date)
)
SELECT ticker, session_date, prev_listed, listed_shares, prev_close, close, prev
FROM seq
WHERE prev_listed IS NOT NULL
  AND abs(listed_shares / prev_listed - 1) >= %s
ORDER BY ticker, session_date
"""


def detect_share_count_changes(min_ratio_delta: float = _SPLIT_MIN_RATIO_DELTA) -> int:
    """Scan price_bars for listed_shares jumps -> corp_actions rows
    (type='share_count_change', source='derived_from_price_bars'). Idempotent.
    Returns the number of events written/updated."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(_DETECT_SQL, (min_ratio_delta,))
        events = cur.fetchall()

        rows: list[tuple] = []
        for ticker, sd, prev_listed, listed, prev_close, close, prev in events:
            share_ratio = float(listed) / float(prev_listed)
            # same-session reference-price gap: today's `prev` vs yesterday's close
            price_ratio = (
                float(prev) / float(prev_close) if (prev and prev_close) else None
            )
            # a pure split conserves market cap: price_ratio * share_ratio ~ 1
            looks_like_split = (
                price_ratio is not None and abs(price_ratio * share_ratio - 1) < 0.15
            )
            kind = "split" if looks_like_split else "dilution_or_placement"
            pr = f"{price_ratio:.4f}" if price_ratio is not None else "n/a"
            note = (
                f"{kind}: listed_shares {prev_listed} -> {listed} (x{share_ratio:.4f}); "
                f"ref price {prev_close} -> {prev} (x{pr})"
            )
            rows.append((
                ticker, sd, "share_count_change", round(share_ratio, 6),
                None, None, None, None, None, note,
                "derived_from_price_bars", 0,
            ))

        n = upsert_many(
            cur, "corp_actions", _CA_COLS, rows,
            conflict=("ticker", "ex_date", "type", "source"), update=_CA_UPDATE,
        )
    return n


# ---------------------------------------------------------------------------
# Ownership-disclosure filings (Tier 0)  ->  disclosure_filings
#   >5% substantial + director/commissioner changes, POJK 4/2024 (KSEI AKSes),
#   published on the IDX announcement feed. Phase A: metadata + archive the PDFs.
# ---------------------------------------------------------------------------

_DISC_COLS = (
    "no_pengumuman", "ticker", "filed_at", "filed_date", "title", "subject",
    "party", "jenis", "pdf_url", "pdf_artifact_path", "raw", "source", "source_tier",
)
_DISC_UPDATE = tuple(c for c in _DISC_COLS if c != "no_pengumuman")


def _disc_row(f: DisclosureFiling, pdf_path: str | None, source: str, tier: int) -> tuple:
    return (
        f.no_pengumuman, f.ticker, f.filed_at, f.filed_date, f.title, f.subject,
        f.party, f.jenis,
        (f.attachments[0]["full_save_path"] if f.attachments else None),
        pdf_path, Jsonb(f.raw), source, tier,
    )


def _persist_disclosure(
    cur: psycopg.Cursor, res: DisclosureFetchResult, pdf_paths: dict[str, str]
) -> int:
    upsert_many(
        cur, "tickers", ("ticker", "name", "first_seen", "last_seen"),
        [(f.ticker, None, f.filed_date, f.filed_date) for f in res.rows],
        conflict=("ticker",),
    )
    n = upsert_many(
        cur, "disclosure_filings", _DISC_COLS,
        [_disc_row(f, pdf_paths.get(f.no_pengumuman), res.source, res.source_tier)
         for f in res.rows],
        conflict=("no_pengumuman",), update=_DISC_UPDATE,
    )
    cur.execute(
        "UPDATE disclosure_filings SET fetched_at = now() WHERE filed_date = %s AND source = %s",
        (res.session_date, res.source),
    )
    return n


def _existing_pdf_paths(cur: psycopg.Cursor, nos: list[str]) -> dict[str, str]:
    if not nos:
        return {}
    cur.execute(
        "SELECT no_pengumuman, pdf_artifact_path FROM disclosure_filings "
        "WHERE no_pengumuman = ANY(%s) AND pdf_artifact_path IS NOT NULL",
        (nos,),
    )
    return {no: p for no, p in cur.fetchall() if p and Path(p).exists()}


IDX_REFUSAL = ("HTTP 403", "HTTP 429")     # Cloudflare / IDX turning the request away (403 = blocked or challenge page, 429 = rate limit)
DISCLOSURE_PDF_FAIL_STREAK = 5              # this many PDF downloads failing one after the other count as a refusal too


def idx_refused(exc: BaseException) -> bool:
    """True when IDX/Cloudflare turned a request away: an `IdxAccessBlocked`, or any error that says HTTP 403 or 429 (the announcement-list call
    raises a plain RuntimeError with that text). 27 Nov 2026: a week-by-week backfill of April 2026 was refused with 403 after ~100 PDFs
    and, with no stop, went on asking for the remaining days and PDFs of its chunk (the wrapper script's own check was the only brake)."""
    return isinstance(exc, IdxAccessBlocked) or any(code in str(exc) for code in IDX_REFUSAL)


def _collect_disclosure(res: DisclosureFetchResult) -> CollectOutcome:
    sd = res.session_date
    if res.status not in ("ok", "no_data"):
        _log_error(sd, RuntimeError(res.detail or res.status), "collect_disclosure")
        return CollectOutcome(sd, res.status, 0, res.detail)

    # already-archived PDFs (self-healing re-runs skip the re-fetch)
    with connect() as conn, conn.cursor() as cur:
        have = _existing_pdf_paths(cur, [f.no_pengumuman for f in res.rows])

    pdf_paths: dict[str, str] = dict(have)
    pdf_arts: list[tuple] = []          # (source, logical_date, path, sha, nbytes)
    notes: list[str] = []
    src = IdxDisclosureSource()
    refused, fails, todo = "", 0, [f for f in res.rows if f.no_pengumuman not in have and f.attachments]
    for i, f in enumerate(todo):
        url = f.attachments[0]["full_save_path"]
        stem = Path(f.attachments[0].get("original_filename") or f.no_pengumuman).stem \
            or f.no_pengumuman.replace("/", "-")
        try:
            pdf = src.fetch_pdf(url)
            art = artifacts.store("idx_disclosure_pdf", f.filed_date, pdf, ext="pdf", stem=stem)
            pdf_paths[f.no_pengumuman] = str(art[0])
            pdf_arts.append(("idx_disclosure_pdf", f.filed_date, *art))
            fails = 0
        except Exception as exc:  # noqa: BLE001 — one bad PDF never aborts the day; a REFUSAL by IDX does (below)
            notes.append(f"{f.no_pengumuman}: {type(exc).__name__}")
            fails += 1
            if idx_refused(exc):
                refused = f"IDX refused a PDF ({str(exc)[:90]})"
            elif fails >= DISCLOSURE_PDF_FAIL_STREAK:
                refused = f"{fails} PDF downloads in a row failed"
            if refused:
                notes.append(f"STOPPED: {refused}; {len(todo) - i - 1} PDF(s) of this day not requested")
                break                                          # the filing rows below are still stored; a later run fetches the missing PDFs
        time.sleep(CONFIG.request_delay_seconds)

    list_art = (
        artifacts.store(res.source, sd, res.raw_bytes, ext=res.raw_ext)
        if res.raw_bytes else None
    )
    try:
        with connect() as conn, conn.cursor() as cur:
            if list_art:
                artifacts.record(cur, res.source, sd, *list_art)
            for source, ld, path, sha, nbytes in pdf_arts:
                artifacts.record(cur, source, ld, path, sha, nbytes)
            rows = _persist_disclosure(cur, res, pdf_paths) if res.status == "ok" else 0
            detail = "; ".join(x for x in [res.detail, *notes] if x)
            status = "blocked" if refused else res.status
            _log(cur, sd, status, rows, detail or None, "collect_disclosure")
        return CollectOutcome(sd, status, rows, detail)
    except Exception as exc:
        _log_error(sd, exc, "collect_disclosure")
        return CollectOutcome(sd, "error", 0, f"{type(exc).__name__}: {exc}")


def collect_disclosure_day(session_date: date) -> CollectOutcome:
    try:
        res = IdxDisclosureSource().fetch(session_date)
    except Exception as exc:
        _log_error(session_date, exc, "collect_disclosure")
        return CollectOutcome(session_date, "blocked" if idx_refused(exc) else "error", 0, f"{type(exc).__name__}: {exc}")
    return _collect_disclosure(res)


def collect_disclosure_range(start: date, end: date) -> list[CollectOutcome]:
    """Inclusive. Skips weekends locally; the feed simply returns no_data for days
    with no filings (KSEI occasionally posts on a Saturday — a --date catches those).
    Stops at the first day IDX refuses (403/429, a list call or a PDF): the days after it are not requested, the caller sees status
    'blocked' on the last outcome. Days already stored are cheap to repeat (their PDFs are skipped), so the run can simply be started again later."""
    out: list[CollectOutcome] = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(collect_disclosure_day(d))
            if out[-1].status == "blocked":
                break
            time.sleep(CONFIG.request_delay_seconds)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# Disclosure PDF parse (Phase B, Tier 0) -> disclosure_holdings
#   Reads the PDFs Phase A already archived on disk; adds per-transaction
#   direction (buy/sell) + the header ownership-change numbers. No network.
# ---------------------------------------------------------------------------

_DH_COLS = (
    "no_pengumuman", "row_seq", "ticker", "filed_date",
    "reporter_name", "is_insider", "position", "is_controller",
    "shares_before", "shares_after", "voting_rights_before", "voting_rights_after",
    "transaction_type", "direction", "ownership_status", "direct_investor",
    "shares_qty", "share_class", "price", "transaction_date", "purpose",
    "source", "source_tier",
)
_DH_UPDATE = tuple(c for c in _DH_COLS if c not in ("no_pengumuman", "row_seq"))


def _dh_rows(
    no_pengumuman: str, ticker: str, filed_date: date, parsed: ParsedDisclosure,
    source: str, tier: int,
) -> list[tuple]:
    h = parsed.header
    header_part = (
        h.reporter_name, h.is_insider, h.position, h.is_controller,
        h.shares_before, h.shares_after, h.voting_rights_before, h.voting_rights_after,
    )
    if not parsed.transactions:
        # Header (shares before/after) still regexed independently of the
        # per-row table — enough on its own for the INSIDER-*/SUBSTANTIAL-*
        # direction tags even when the transaction breakdown didn't parse.
        return [(no_pengumuman, 0, ticker, filed_date, *header_part,
                 None, None, None, None, None, None, None, None, None, source, tier)]
    return [
        (no_pengumuman, i, ticker, filed_date, *header_part,
         t.transaction_type, t.direction, t.ownership_status, t.direct_investor,
         t.shares_qty, t.share_class, t.price, t.transaction_date, t.purpose, source, tier)
        for i, t in enumerate(parsed.transactions)
    ]


def _unparsed_filings(
    cur: psycopg.Cursor, start: date | None, end: date | None
) -> list[tuple[str, str, date, str]]:
    """(no_pengumuman, ticker, filed_date, pdf_artifact_path) for archived
    filings that don't have disclosure_holdings rows yet."""
    where = ["f.pdf_artifact_path IS NOT NULL", "h.no_pengumuman IS NULL"]
    params: list = []
    if start:
        where.append("f.filed_date >= %s")
        params.append(start)
    if end:
        where.append("f.filed_date <= %s")
        params.append(end)
    cur.execute(
        f"""
        SELECT f.no_pengumuman, f.ticker, f.filed_date, f.pdf_artifact_path
        FROM disclosure_filings f
        LEFT JOIN disclosure_holdings h ON h.no_pengumuman = f.no_pengumuman
        WHERE {' AND '.join(where)}
        ORDER BY f.filed_date
        """,
        params,
    )
    return cur.fetchall()


def parse_disclosure_pdfs(start: date | None = None, end: date | None = None) -> CollectOutcome:
    """Phase B: parse archived disclosure PDFs (Phase A's metadata + PDF,
    already collected) into disclosure_holdings. Idempotent by construction —
    only filings without an existing holdings row are processed, so re-runs
    only pick up what's new (delete a filing's holdings rows to force a
    re-parse after a parser fix). start/end filter by filed_date; omit both
    to catch up on every unparsed filing."""
    today = date.today()
    with connect() as conn, conn.cursor() as cur:
        pending = _unparsed_filings(cur, start, end)
    if not pending:
        return CollectOutcome(today, "no_data", 0, "nothing to parse")

    rows: list[tuple] = []
    errors: list[str] = []
    for no_peng, ticker, filed_date, pdf_path in pending:
        try:
            parsed = parse_disclosure_pdf(artifacts.on_disk(Path(pdf_path)).read_bytes())   # relative = from the checkout, not the cwd
            rows.extend(_dh_rows(no_peng, ticker, filed_date, parsed, "idx_disclosure_pdf", 0))
        except Exception as exc:  # noqa: BLE001 — one bad PDF never aborts the batch
            errors.append(f"{no_peng}: {type(exc).__name__}: {exc}")

    try:
        with connect() as conn, conn.cursor() as cur:
            n = upsert_many(
                cur, "disclosure_holdings", _DH_COLS, rows,
                conflict=("no_pengumuman", "row_seq"), update=_DH_UPDATE,
            )
            detail = f"{len(pending)} filings, {n} rows" + (
                f"; {len(errors)} errors: {'; '.join(errors[:5])}" if errors else ""
            )
            _log(cur, today, "ok" if not errors else "partial", n, detail, "parse_disclosure")
        return CollectOutcome(today, "ok" if not errors else "partial", n, detail)
    except Exception as exc:
        _log_error(today, exc, "parse_disclosure")
        return CollectOutcome(today, "error", 0, f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# Trading-halt announcements (Tier 0) -> trading_halts
#   Metadata only, no PDF — see sources/trading_halt.py for why this can't
#   reuse IdxDisclosureSource despite it being keyword-parameterized.
# ---------------------------------------------------------------------------

_HALT_COLS = (
    "no_pengumuman", "ticker", "filed_at", "filed_date", "title", "is_halt", "source", "source_tier",
)
_HALT_UPDATE = tuple(c for c in _HALT_COLS if c != "no_pengumuman")


def _halt_row(e: TradingHaltEvent, source: str, tier: int) -> tuple:
    return (e.no_pengumuman, e.ticker, e.filed_at, e.filed_date, e.title, e.is_halt, source, tier)


def _collect_trading_halts(res: TradingHaltFetchResult) -> CollectOutcome:
    sd = res.session_date
    if res.status not in ("ok", "no_data"):
        _log_error(sd, RuntimeError(res.detail or res.status), "collect_trading_halts")
        return CollectOutcome(sd, res.status, 0, res.detail)
    art = _store_raw(res.source, sd, res.raw_bytes, stem=sd.isoformat())
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, sd, *art)
            n = 0
            skipped = 0
            if res.status == "ok":
                # IDX occasionally posts dummy/test announcements (e.g. ticker
                # "TESTSBKD", seen live 2026-09-05) through the same feed —
                # only accept tickers already known from real price data.
                cur.execute(
                    "SELECT ticker FROM tickers WHERE ticker = ANY(%s)",
                    ([e.ticker for e in res.rows],),
                )
                known = {t for (t,) in cur.fetchall()}
                rows = [e for e in res.rows if e.ticker in known]
                skipped = len(res.rows) - len(rows)
                if rows:
                    n = upsert_many(
                        cur, "trading_halts", _HALT_COLS,
                        [_halt_row(e, res.source, res.source_tier) for e in rows],
                        conflict=("no_pengumuman",), update=_HALT_UPDATE,
                    )
            detail = res.detail
            if skipped:
                detail = f"{detail}; {skipped} skipped (unknown/test ticker)".strip("; ")
            _log(cur, sd, res.status, n, detail or None, "collect_trading_halts")
        return CollectOutcome(sd, res.status, n, detail)
    except Exception as exc:
        _log_error(sd, exc, "collect_trading_halts")
        return CollectOutcome(sd, "error", 0, f"{type(exc).__name__}: {exc}")


def _day_already_answered(sd: date, phase: str) -> bool:
    """True when run_log already holds an answer from the source for this job and day (status ok, or no_data = the source answered "nothing that day")."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM run_log WHERE phase = %s AND batch_date = %s AND status IN ('ok', 'no_data') LIMIT 1", (phase, sd))
        return cur.fetchone() is not None


def collect_trading_halts_day(session_date: date) -> CollectOutcome:
    try:
        res = IdxTradingHaltSource().fetch(session_date)
    except Exception as exc:
        # 2 Dec 2026: the EOD window re-asks the last 6 days every evening; IDX/Cloudflare refused 3 of those re-checks (403) although each day
        # already held its answer, and the 3 'error' rows showed as "3 failed runs" in /health (a no_data day is never "recovered" by a later run).
        # A refused re-check of a day that is already stored is returned as 'blocked' (printed, so it is still seen) but writes no run_log error;
        # a day that was never answered still logs 'error'.
        if idx_refused(exc) and _day_already_answered(session_date, "collect_trading_halts"):
            return CollectOutcome(session_date, "blocked", 0,
                                  f"re-check refused by IDX, the day is already stored (no run_log error written): {type(exc).__name__}: {str(exc)[:160]}")
        _log_error(session_date, exc, "collect_trading_halts")
        return CollectOutcome(session_date, "error", 0, f"{type(exc).__name__}: {exc}")
    return _collect_trading_halts(res)


def collect_trading_halts_range(start: date, end: date) -> list[CollectOutcome]:
    """Inclusive. Skips weekends locally; the feed returns no_data for days
    with no halt announcements."""
    out: list[CollectOutcome] = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(collect_trading_halts_day(d))
            time.sleep(CONFIG.request_delay_seconds)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# Broker summary (Phase 1.5, vektorgauss, Tier 3). FORWARD-ONLY: the feed
# ignores any date and always returns the latest published trading day, so rows
# are stamped with the session_date the caller passes (the latest confirmed
# trading day) and there is no backfill. Per-ticker; the default universe is the
# watchlist + holdings, not the full ~950-name market (quota + relevance).
# ---------------------------------------------------------------------------

_BROKER_COLS = (
    "session_date", "ticker", "broker_code", "side_flag", "buy_val", "sell_val",
    "buy_vol", "sell_vol", "buy_avg", "sell_avg", "buy_freq", "sell_freq",
    "net_val", "net_vol", "board", "source", "source_tier", "raw_sha", "parser_version",
)
_BROKER_UPDATE = tuple(
    c for c in _BROKER_COLS
    if c not in ("session_date", "ticker", "broker_code", "board")
)


_LEVEL_COLS = (
    "session_date", "ticker", "side", "rank", "broker_code", "broker_name", "val", "vol",
    "freq", "avg_price", "source", "source_tier", "raw_sha", "parser_version",
)
_LEVEL_UPDATE = tuple(c for c in _LEVEL_COLS if c not in ("session_date", "ticker", "side", "rank"))


def _persist_broker(
    cur: psycopg.Cursor, res: BrokerSummaryFetchResult, raw_sha: str | None = None,
    notes: list[str] | None = None,
) -> int:
    # One snapshot per ticker-day (audit stage 2 #1, 20 Nov 2026). An upsert alone keeps the rows of an EARLIER fetch whose brokers
    # are not in the new top-20: PWON 16-Oct-2026 held 33 rows from two fetches (16 Oct and 2 Nov), and a stale RX "buy Rp5.6B"
    # pushed the "certain" foreign bounds to [6.1, 7.4]B while the full table said 1.1B (137 ticker-days, 24 Sep - 22 Oct 2026).
    # The delete runs in the caller's transaction: a validation abort below rolls it back, so a bad fetch never erases a good one.
    # Only when the new fetch brings rows (an empty answer never wipes a stored day); the ladder only when the fetch has one.
    if res.rows:
        cur.execute("DELETE FROM broker_flows WHERE session_date = %s AND ticker = %s", (res.session_date, res.ticker))
    if res.levels:
        cur.execute("DELETE FROM broker_levels WHERE session_date = %s AND ticker = %s", (res.session_date, res.ticker))
    n = _note(notes, validated_upsert(
        cur, schemas.BrokerFlowRow, res.rows,
        build=lambda r: schemas.BrokerFlowRow.from_source(
            r, session_date=res.session_date, ticker=res.ticker, source=res.source,
            source_tier=res.source_tier, raw_sha=raw_sha, parser_version=_BROKER_PARSER_VERSION),
    ))
    if res.levels:
        upsert_many(
            cur, "broker_levels", _LEVEL_COLS,
            [(res.session_date, res.ticker, lv.side, lv.rank, lv.broker_code, lv.broker_name,
              lv.val, lv.vol, lv.freq, lv.avg, res.source, res.source_tier, raw_sha,
              _BROKER_PARSER_VERSION) for lv in res.levels],
            conflict=("session_date", "ticker", "side", "rank"), update=_LEVEL_UPDATE,
        )
    return n


def _collect_broker(res: BrokerSummaryFetchResult) -> CollectOutcome:
    art = (
        artifacts.store(res.source, res.session_date, res.raw_bytes, stem=res.ticker)
        if res.raw_bytes else None
    )
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, res.session_date, *art)
            notes: list[str] = []
            rows = (
                _persist_broker(cur, res, art[1] if art else None, notes)
                if res.status == "ok" else 0
            )
            _log(cur, res.session_date, res.status, rows,
                 _join(res.detail or f"{res.ticker}", notes), "collect_broker")
        detail = res.ticker if res.status == "ok" or not res.detail else f"{res.ticker}: {res.detail}"
        return CollectOutcome(res.session_date, res.status, rows, _join(detail, notes))
    except Exception as exc:
        _log_error(res.session_date, exc, "collect_broker")
        return CollectOutcome(res.session_date, "error", 0, f"{res.ticker}: {exc}")


def _harvest_universe() -> list[str]:
    """The default 'panen' set: watchlist + holdings + VG_HARVEST_TICKERS, deduped."""
    return list(dict.fromkeys((*CONFIG.watchlist, *CONFIG.holdings, *CONFIG.harvest_tickers)))


def _have_for_date(cur: psycopg.Cursor, table: str, tickers: list[str], d: date) -> set[str]:
    """Tickers that already have >=1 row in `table` on session_date d — used to
    skip API calls for data we already hold (quota saver). Idempotent re-runs cost 0."""
    if not tickers:
        return set()
    cur.execute(
        f"SELECT DISTINCT ticker FROM {table} WHERE session_date = %s AND ticker = ANY(%s)",
        (d, tickers),
    )
    return {r[0] for r in cur.fetchall()}


def collect_broker_summary_ticker(
    session_date: date, ticker: str, *, use_date: bool = False
) -> CollectOutcome:
    """Broker summary for one ticker. use_date=True pins the API to session_date
    (start==end) for HISTORICAL backfill; default False = latest published day."""
    try:
        res = VgBrokerSummarySource().fetch(session_date, ticker, use_date=use_date)
    except Exception as exc:
        _log_error(session_date, exc, "collect_broker")
        return CollectOutcome(session_date, "error", 0, f"{ticker}: {exc}")
    return _collect_broker(res)


def collect_broker_summary_latest(
    tickers: list[str] | None = None, *, skip_existing: bool = True
) -> list[CollectOutcome]:
    """Latest trading day, one call per ticker. `tickers` defaults to the harvest
    universe (watchlist + holdings + VG_HARVEST_TICKERS). With skip_existing (default),
    tickers that already have broker_flows for that day are skipped — no wasted call."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM trading_calendar")
        latest = cur.fetchone()[0]
        if latest is None:
            return [CollectOutcome(date.today(), "error", 0,
                                   "no trading_calendar rows — run collect-price first")]
        tickers = tickers or _harvest_universe()
        have = _have_for_date(cur, "broker_flows", tickers, latest) if skip_existing else set()
    todo = [t for t in tickers if t not in have]
    out: list[CollectOutcome] = []
    for i, t in enumerate(todo):
        out.append(collect_broker_summary_ticker(latest, t))
        if i < len(todo) - 1:
            time.sleep(CONFIG.request_delay_seconds)
    if have:
        out.append(CollectOutcome(latest, "ok", 0, f"skipped {len(have)} already-have"))
    return out


# Cap on how many radar-flagged names to pull broker summary for in one EOD pass,
# so a busy radar day can't blow the free daily quota. Watchlist + holdings are
# always collected; this bounds only the extra radar candidates.
_BROKER_RADAR_CAP = 60


def collect_broker_summary_radar() -> list[CollectOutcome]:
    """Two-pass EOD helper: broker summary for watchlist + holdings + the names
    flagged by today's radar tags (CONFIG.radar_tags), ranked by weekly NFF and
    capped. Run AFTER the first `compute` (which produces the radar tags), then
    run `compute` again so the broker signals + the RADAR broker line land."""
    base = list(dict.fromkeys((*CONFIG.watchlist, *CONFIG.holdings)))
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM trading_calendar")
        latest = cur.fetchone()[0]
        if latest is None:
            return [CollectOutcome(date.today(), "error", 0,
                                   "no trading_calendar rows — run collect-price first")]
        extra = _radar_names(cur, latest)
    tickers = list(dict.fromkeys([*base, *extra]))
    return collect_broker_summary_latest(tickers=tickers)


def _radar_names(cur: psycopg.Cursor, latest: date) -> list[str]:
    """Names flagged by today's radar tags, biggest weekly foreign flow first, capped."""
    if not CONFIG.radar_tags:
        return []
    cur.execute(
        """
        SELECT sl.ticker
        FROM signal_log sl
        JOIN signal_components sc
          ON sc.session_date = sl.session_date AND sc.ticker = sl.ticker
        WHERE sl.session_date = %s AND sl.tag = ANY(%s)
        GROUP BY sl.ticker, sc.nff_w1
        ORDER BY sc.nff_w1 DESC NULLS LAST
        LIMIT %s
        """,
        (latest, list(CONFIG.radar_tags), _BROKER_RADAR_CAP),
    )
    return [r[0] for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# G3 — the DAILY broker pass covers the whole liquid universe, not a 60-name radar.
#
# Why: with the radar cap, daily broker coverage sat at ~60 names (the 16-30 Oct drop)
# even though the feed served ~19k calls at 1s spacing without a throttle and the paid
# quota (21k/day) makes ~190 calls/day trivial. Broker tags are only as good as the
# coverage behind them; a silent drop to ~60 is exactly what the freshness strip flags.
# ---------------------------------------------------------------------------

# "Liquid" = traded more than this on the latest session. Must equal engine.LIQUID_VALUE_IDR
# (a test guards it) — collect cannot import engine without a cycle.
_BROKER_LIQUID_VALUE_IDR = 5_000_000_000
# Consecutive HARD errors (not no_data) after which we assume quota exhaustion / a ban and stop,
# so a dead feed cannot make EOD grind through ~190 doomed calls.
_FEED_ABORT_AFTER_ERRORS = 10

# A feed that answers 5xx or drops the connection is blinking, not banning us (5 Nov 2026: ten 502s in a row ended the night's K7
# backfill, and the same names answered 200 an hour later). The per-call retry in the source rides out a few seconds; this rides out
# minutes: before giving up on a streak of such errors the loop waits, asks the same names again, and waits longer each time.
# 4xx (bad key, quota, ban) and parse/database errors are never waited out.
_FEED_COOLDOWNS_DEFAULT_S = (120.0, 300.0, 600.0)
_TRANSPORT_ERRORS = tuple(sorted(
    n for n, c in vars(httpx).items() if isinstance(c, type) and issubclass(c, httpx.TransportError)))


def _feed_cooldowns() -> tuple[float, ...]:
    """Pauses (seconds) a run waits out when the feed keeps failing with 5xx / network errors. VG_FEED_COOLDOWNS="120,300,600";
    empty or 0 turns the waiting off (the run then aborts after _FEED_ABORT_AFTER_ERRORS errors as before)."""
    raw = os.environ.get("VG_FEED_COOLDOWNS")
    if raw is None:
        return _FEED_COOLDOWNS_DEFAULT_S
    try:
        return tuple(v for v in (float(x) for x in raw.split(",") if x.strip()) if v > 0)
    except ValueError:
        return _FEED_COOLDOWNS_DEFAULT_S


def _is_transient(detail: str | None) -> bool:
    """Does a failure's detail read like the feed or the network blinking (HTTP 5xx, timeout, refused / dropped connection)?"""
    d = detail or ""
    return "Server error '5" in d or any(f"{n}:" in d for n in _TRANSPORT_ERRORS)


def sticky_liquid(rows, threshold: float = _BROKER_LIQUID_VALUE_IDR) -> tuple[list[str], int]:
    """The liquid part of the broker universe, from (ticker, value on the day, max value over the lookback window) rows.

    A name is in when it traded on the day (value > 0) AND cleared `threshold` on ANY session of the window. Why not "liquid on
    the day" alone: the market's traded value swings, so a stock hovering around Rp5B dropped in and out of the daily pass
    (liquid names fell 202 -> 136 between 20 Oct and 6 Nov 2026 with no fetch failing). Every name that drops out leaves a hole
    in its broker history, and any multi-day measure (a 5-day BPI, a top buyer's persistence) is then computed on missing days.
    Order: liquid on the day first, then the sticky extras, each biggest value on the day first. Returns (names, n_liquid_today)."""
    keep = [(t, float(v or 0), float(m or 0)) for t, v, m in rows if (v or 0) > 0 and (m or 0) > threshold]
    keep.sort(key=lambda r: (r[1] <= threshold, -r[1], r[0]))
    return [t for t, _v, _m in keep], sum(v > threshold for _t, v, _m in keep)


def select_broker_universe(base, liquid, radar) -> list[str]:
    """Order-preserving union: watchlist + holdings first, then liquid names (biggest value
    first, as given), then radar extras (illiquid names the radar tags flagged)."""
    return list(dict.fromkeys((*base, *liquid, *radar)))


@dataclass
class _FeedRun:
    ok: int = 0
    no_data: int = 0
    errors: int = 0
    rows: int = 0
    failures: list = field(default_factory=list)
    aborted: bool = False
    transient: bool = False      # the abort was the feed's server / network errors, not a quota or a ban
    cooldowns: int = 0           # how many times the loop waited out a streak of such errors
    cooled_s: float = 0.0        # ...and for how many seconds in all
    requeued: int = 0            # names asked again after a wait


def _feed_workers() -> int:
    """VG_FEED_WORKERS: how many feed calls run at the same time (default 1 = strictly one after another, as always; capped at 8).
    Checked live 6 Nov 2026: the feed answered 1 / 4 / 8 parallel callers with 0.8 / 2.0 / 4.4 calls a second, all 200. The quota is
    per call, so parallel callers change how FAST a budget is spent, never how much is spent."""
    try:
        return max(1, min(8, int(os.environ.get("VG_FEED_WORKERS", "1"))))
    except ValueError:
        return 1


def _feed_loop(items, fetch_one, pause: float) -> _FeedRun:
    """Call fetch_one(item) -> CollectOutcome for each item, `pause` seconds apart.

    `no_data` is benign (a name that simply did not trade). _FEED_ABORT_AFTER_ERRORS consecutive
    hard errors stop the run: a dead feed or an exhausted quota must not make us grind through
    hundreds of doomed calls. Errors that are interleaved with successes never abort.

    Exception: when every error of the streak reads like the feed or the network blinking (_is_transient), the loop does not give
    up at once. It waits (_feed_cooldowns, longer each time), puts the failed names back at the front of the queue and probes with
    them; one failure during a probe starts the next wait. A success ends the outage and restores the full patience. Only when the
    waits are used up does the run abort, and then it says it was the feed, not the quota.

    With VG_FEED_WORKERS > 1 the queue is taken in batches of that size: the batch's calls run at the same time, then their outcomes
    are judged one by one, in order, by exactly the rules above (a batch of 1 is the original one-at-a-time loop). If the run aborts
    in the middle of a batch, the rest of that batch has already been fetched and is still counted."""
    run = _FeedRun()
    queue = deque(items)
    cooldowns = _feed_cooldowns()
    workers = _feed_workers()
    pool = ThreadPoolExecutor(max_workers=workers) if workers > 1 else None
    streak: list = []            # (item, outcome) of the current run of hard errors
    transient = True             # every error of the streak looks like the feed / network blinking
    patience = 0                 # waits already used in the current outage
    probing = False              # just came back from a wait: the first failure counts as the whole streak
    try:
        while queue:
            batch = [queue.popleft() for _ in range(min(workers, len(queue)))]
            outcomes = list(pool.map(fetch_one, batch)) if pool else [fetch_one(batch[0])]
            for item, o in zip(batch, outcomes, strict=True):
                run.rows += o.rows
                if o.status in ("ok", "no_data"):
                    run.ok, run.no_data = run.ok + (o.status == "ok"), run.no_data + (o.status == "no_data")
                    streak, transient, patience, probing = [], True, 0, False
                    continue
                run.errors += 1
                run.failures.append(o)
                if run.aborted:
                    continue                                   # already stopping: only the count of this batch's leftovers
                streak.append((item, o))
                transient = transient and _is_transient(o.detail)
                if len(streak) >= (1 if probing and transient else _FEED_ABORT_AFTER_ERRORS):
                    if transient and patience < len(cooldowns):
                        wait, patience = cooldowns[patience], patience + 1
                        dropped = {id(oc) for _, oc in streak}
                        run.failures = [f for f in run.failures if id(f) not in dropped]     # asked again below, not failed yet
                        run.errors -= len(streak)
                        run.requeued += len(streak)
                        run.cooldowns, run.cooled_s = run.cooldowns + 1, run.cooled_s + wait
                        queue.extendleft(reversed([it for it, _ in streak]))
                        streak, probing = [], True
                        time.sleep(wait)
                        continue
                    run.aborted, run.transient = True, transient
            if run.aborted:
                break
            if queue:
                time.sleep(pause)
    finally:
        if pool:
            pool.shutdown(wait=True)
    return run


def _with_feed_notes(run: _FeedRun, detail: str) -> str:
    """The run's one-line summary plus what the loop did about the feed: the waits it sat out, or why it aborted."""
    if run.cooldowns:
        detail += (f", waited {run.cooled_s / 60:.0f} min out the feed's server errors "
                   f"({run.cooldowns} cool-down(s), {run.requeued} names asked again)")
    if run.aborted and run.transient:
        return ("ABORTED: the feed kept answering with server / network errors (5xx, timeouts) through every wait - not a quota or "
                "a ban; running again resumes where this stopped - " + detail)
    if run.aborted:
        return f"ABORTED after {_FEED_ABORT_AFTER_ERRORS} consecutive errors (quota/ban?) — " + detail
    return detail


_HAVE_TABLES = ("broker_flows", "broker_levels", "broker_flows_full")      # whitelist: the name goes into SQL


def plan_broker_full(
    *, skip_existing: bool = True, session_date: date | None = None, have_table: str = "broker_flows",
    core_only: bool = False,
) -> dict:
    """What the full broker pass WOULD fetch (read-only). `core_only`: watchlist/holdings + liquid-on-the-day only (K7 liquid-first). `session_date` None = the newest trading
    day; a past date plans a historical fill. `latest` is None (with a `reason`) when there is no
    such trading day. `have_table="broker_levels"` counts a name as stored only if it has the gross ladder —
    used to re-fetch history that was collected before the sell side was parsed (K6)."""
    if have_table not in _HAVE_TABLES:
        raise ValueError(f"have_table must be one of {_HAVE_TABLES}")
    base = list(dict.fromkeys((*CONFIG.watchlist, *CONFIG.holdings)))
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM trading_calendar")
        newest = cur.fetchone()[0]
        empty = {"latest": None, "newest": newest, "universe": [], "have": set(), "todo": [], "n_liquid": 0}
        latest = session_date or newest
        if latest is None:
            return empty
        if session_date is not None:
            cur.execute("SELECT 1 FROM trading_calendar WHERE session_date = %s", (session_date,))
            if cur.fetchone() is None:
                return {**empty, "reason": f"{session_date} is not a trading day in trading_calendar"}
        # Liquid on ANY of the last `broker_liquid_lookback` sessions up to `latest` (see sticky_liquid): a stable universe.
        cur.execute(
            """
            SELECT ticker, max(value) FILTER (WHERE session_date = %(d)s), max(value)
            FROM price_bars
            WHERE session_date IN (SELECT session_date FROM trading_calendar WHERE session_date <= %(d)s
                                   ORDER BY session_date DESC LIMIT %(n)s)
            GROUP BY ticker
            """,
            {"d": latest, "n": CONFIG.broker_liquid_lookback},
        )
        liquid, n_today = sticky_liquid(cur.fetchall())
        if core_only:
            # K7 liquid-first: only watchlist/holdings + names liquid ON THE DAY (no sticky extras, no radar) — the names a
            # liquid-scope backtest actually uses, so history gets LONGER before it gets wider.
            liquid = liquid[:n_today]
            universe = select_broker_universe(base, liquid, [])
        else:
            universe = select_broker_universe(base, liquid, _radar_names(cur, latest))
        have = _have_for_date(cur, have_table, universe, latest) if skip_existing else set()
    return {
        "latest": latest, "newest": newest, "universe": universe, "have": have, "n_liquid": n_today,
        "n_sticky": len(liquid) - n_today,
        "todo": [t for t in universe if t not in have],
    }


_FEED_WAIT_STEP_S = 300       # seconds between asks while the feed has not published the day yet


def _feed_wait_max_s() -> float:
    """How long the EOD broker pass waits for the day's table: VG_FEED_WAIT_MINUTES (default 60; 0 = do not wait)."""
    try:
        return max(0.0, float(os.environ.get("VG_FEED_WAIT_MINUTES", "60"))) * 60
    except ValueError:
        return 3600.0


def _feed_day_stale(session_date: date, ticker: str) -> bool:
    """ONE feed call, nothing stored: is the feed still serving an earlier day's table than `session_date`?"""
    res = VgBrokerSummarySource().fetch(session_date, ticker)
    return res.status == "no_data" and (res.detail or "").startswith(STALE_PREFIX)


def collect_broker_summary_full(
    *, delay: float | None = None, session_date: date | None = None, have_table: str = "broker_flows",
    core_only: bool = False,
) -> list[CollectOutcome]:
    """Broker summary for watchlist + holdings + EVERY liquid name + radar extras. Default = the
    newest trading day (the EOD pass); `session_date` fills a PAST day (the feed serves history).
    Idempotent (skips names already stored), paced by CONFIG.feed_delay_seconds, aborts after
    _FEED_ABORT_AFTER_ERRORS consecutive hard errors (a streak of 5xx / network errors is first waited out, see `_feed_loop`). Returns the failures plus one summary line
    (not 190 lines of noise). For the EOD pass run it AFTER the first `compute` so radar names exist."""
    plan = plan_broker_full(session_date=session_date, have_table=have_table, core_only=core_only)
    latest = plan["latest"]
    if latest is None:
        return [CollectOutcome(
            session_date or date.today(), "error", 0,
            plan.get("reason") or "no trading_calendar rows — run collect-price first")]
    pause = CONFIG.feed_delay_seconds if delay is None else delay
    # Only a day OLDER than the newest needs the dated request; the newest day keeps the original
    # no-date call that production has always used.
    dated = latest != plan["newest"]
    waited = 0.0
    if not dated and plan["todo"]:
        # The feed publishes the day's broker table around 19:30 WIB (later on a busy day); EOD starts before that. Ask once
        # for the first name and, while the feed is still on the previous day, wait instead of storing nothing (or, before
        # the stale guard, a copy of yesterday — 3 Nov 2026).
        limit = _feed_wait_max_s()
        while _feed_day_stale(latest, plan["todo"][0]):
            if waited >= limit:
                return [CollectOutcome(
                    latest, "no_data", 0,
                    f"the feed was still serving an earlier day after {waited / 60:.0f} min — nothing stored; "
                    f"run `vg collect-broker-summary --full` again once it has published")]
            time.sleep(_FEED_WAIT_STEP_S)
            waited += _FEED_WAIT_STEP_S
    run = _feed_loop(plan["todo"], lambda t: collect_broker_summary_ticker(latest, t, use_date=dated), pause)
    detail = (
        f"{len(plan['universe'])} names ({plan['n_liquid']} liquid"
        + (f" + {plan['n_sticky']} liquid earlier in the window" if plan.get("n_sticky") else "")
        + f"): fetched {run.ok}, no_data {run.no_data}, "
        f"errors {run.errors}, skipped {len(plan['have'])} already-have"
    )
    if waited:
        detail += f", waited {waited / 60:.0f} min for the feed to publish the day"
    detail = _with_feed_notes(run, detail)
    return [*run.failures, CollectOutcome(latest, "error" if run.aborted else "ok", run.rows, detail)]


def backfill_broker_full(
    start: date, end: date, *, delay: float | None = None, have_table: str = "broker_flows",
) -> list[CollectOutcome]:
    """`collect_broker_summary_full` for every trading day in [start, end], oldest first. Stops the
    whole backfill at the first day that fails outright (feed/quota trouble) instead of hammering on."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT session_date FROM trading_calendar WHERE session_date BETWEEN %s AND %s ORDER BY session_date",
            (start, end),
        )
        days = [r[0] for r in cur.fetchall()]
    if not days:
        return [CollectOutcome(start, "error", 0, f"no trading days between {start} and {end}")]
    out: list[CollectOutcome] = []
    for d in days:
        res = collect_broker_summary_full(delay=delay, session_date=d, have_table=have_table)
        out.extend(res)
        if res[-1].status == "error":
            break
    return out


def backfill_broker_deep(
    start: date, end: date, *, budget: int, delay: float | None = None, have_table: str = "broker_flows",
    plan_only: bool = False, liquid_first: bool = False,
) -> dict:
    """Fill broker history NEWEST -> OLDEST inside a feed-call budget (K7). Resumable: names already stored are skipped, so a nightly
    run just continues where the last one stopped. A day is only started if its whole planned call count fits in what is left of the
    budget, and the run stops at the first day that fails outright (quota/ban). Returns a summary dict; `outcomes` are the failures.

    `liquid_first`: phase 1 fetches only the core names (watchlist/holdings + liquid on the day) for every day, so the history a
    liquid backtest needs gets longer first; once phase 1 has nothing left, the same call falls through to the full universe
    (sticky extras + radar). `summary["phase"]` says which one ran: "liquid" or "full"."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT session_date FROM trading_calendar WHERE session_date BETWEEN %s AND %s ORDER BY session_date DESC",
            (start, end),
        )
        days = [r[0] for r in cur.fetchall()]

    def _pending(core: bool) -> list[tuple[date, int]]:
        out = []
        for d in days:
            n = len(plan_broker_full(session_date=d, have_table=have_table, core_only=core)["todo"])
            if n:
                out.append((d, n))
        return out

    core = liquid_first
    pending = _pending(core)
    if core and not pending:
        core = False
        pending = _pending(False)
    total = sum(n for _d, n in pending)
    summary = {"days_total": len(days), "pending_days": len(pending), "pending_calls": total, "calls": 0,
               "filled": [], "outcomes": [], "error": None, "phase": "liquid" if core else "full"}
    if plan_only or not pending:
        return summary
    for d, n in pending:
        if summary["calls"] + n > budget:
            break
        res = collect_broker_summary_full(delay=delay, session_date=d, have_table=have_table, core_only=core)
        summary["outcomes"].extend(o for o in res if o.status == "error")
        if res[-1].status == "error":
            summary["error"] = res[-1].detail
            break
        summary["calls"] += n
        summary["filled"].append(d)
    left = [(d, n) for d, n in pending if d not in set(summary["filled"])]
    summary["pending_days"], summary["pending_calls"] = len(left), sum(n for _d, n in left)
    return summary


# ---------------------------------------------------------------------------
# Price history fallback (vektorgauss_history, Tier 3). Cloudflare-free per-ticker
# OHLCV + foreign flow (~120 td/call). GAP-FILLS price_bars: insert-only (DO NOTHING),
# so it fills missing days and never rewrites a stored row, neither Tier-0 (IDX-direct)
# nor its own earlier Tier-3 rows; bars whose value / volume falls outside their own
# range are rejected (20 Nov 2026). Also confirms those days in
# trading_calendar so `compute` can run even when the IDX price feed is 403-blocked.
# ---------------------------------------------------------------------------

HISTORY_VWAP_TOLERANCE = 0.02    # same band as outcomes2.VWAP_TOLERANCE


def _history_vwap_ok(bar: PriceBar) -> bool:
    """False when a traded bar's value / volume lies outside [low, high] by more than HISTORY_VWAP_TOLERANCE. A bar without trades,
    value or a range has nothing to check and passes (the schema validates the rest)."""
    vol, val, lo, hi = bar.volume, bar.value, bar.low, bar.high
    if not vol or not val or not lo or not hi or vol <= 0 or val <= 0 or lo <= 0 or hi <= 0:
        return True
    vwap = float(val) / float(vol)
    return float(lo) * (1 - HISTORY_VWAP_TOLERANCE) <= vwap <= float(hi) * (1 + HISTORY_VWAP_TOLERANCE)


def _persist_price_history(
    cur: psycopg.Cursor, ticker: str, bars: list[PriceBar], source: str, tier: int,
    notes: list[str] | None = None,
) -> int:
    # A bar whose own VWAP (value / volume) falls outside its range is internally inconsistent: the feed adjusts some columns of its
    # history for corporate actions that happened LATER and leaves others raw (FORU 14-Sep-2026: close 4,650 and value raw, volume
    # x19.5 for the 22-Sep rights, so value / volume = 234). Such a bar is not stored, and its day is not confirmed from it.
    dated = [b for b in bars if b.bar_date]
    consistent = [b for b in dated if _history_vwap_ok(b)]
    n_vwap = len(dated) - len(consistent)
    if notes is not None and n_vwap:
        notes.append(f"vwap: {n_vwap} rejected (value / volume outside [low, high] +/-{HISTORY_VWAP_TOLERANCE:.0%})")
    # Validate here but keep this module's own INSERT: `upsert_many` cannot express the conflict rule below.
    good, report = validate_batch(
        schemas.PriceBar, consistent,
        build=lambda b: schemas.PriceBar.from_source(b, source=source, source_tier=tier),
    )
    rows = [g.as_row() for g in good]
    if not rows:
        _note(notes, report)
        return 0
    cols = ", ".join(_PRICE_COLS)
    ph = "(" + ", ".join(["%s"] * len(_PRICE_COLS)) + ")"
    # Insert-only (audit stage 2 #3, 20 Nov 2026): a stored row is never rewritten from this feed, whatever its tier. Tier-0 rows
    # were already protected; the feed's OWN earlier rows used to be refreshed, and its history gets re-adjusted after later corporate
    # actions, so stored bars changed weeks after the fact (FORU 14/15-Sep rows rewritten on 31 Oct). IDX (Tier 0) still replaces a
    # fallback row, through `_persist`.
    cur.executemany(
        f"INSERT INTO price_bars ({cols}) VALUES {ph} ON CONFLICT (session_date, ticker) DO NOTHING",
        rows,
    )
    report.upserted = len(rows)
    _note(notes, report)
    # A trading day is confirmed only from rows that passed validation, never from a rejected one.
    dates = sorted({g.session_date for g in good})
    if dates:
        cur.execute(
            "INSERT INTO tickers (ticker, first_seen, last_seen) VALUES (%s, %s, %s) "
            "ON CONFLICT (ticker) DO UPDATE SET "
            "first_seen = LEAST(tickers.first_seen, EXCLUDED.first_seen), "
            "last_seen = GREATEST(tickers.last_seen, EXCLUDED.last_seen), updated_at = now()",
            (ticker, dates[0], dates[-1]),
        )
        cur.executemany(
            "INSERT INTO trading_calendar (session_date, confirmed_by) VALUES (%s, %s) "
            "ON CONFLICT (session_date) DO NOTHING",
            [(d, source) for d in dates],
        )
    return len(rows)


def idx_price_rows(session_date: date) -> int:
    """Price rows of that session from IDX itself (Tier 0). 0 = the IDX price step never succeeded for it (feed rows do not count)."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM price_bars WHERE session_date = %s AND source_tier = 0", (session_date,))
        return cur.fetchone()[0]


def collect_price_history_ticker(ticker: str) -> CollectOutcome:
    try:
        res = VgHistoryPriceSource().fetch(ticker)
    except Exception as exc:
        _log_error(date.today(), exc, "collect_price_history")
        return CollectOutcome(date.today(), "error", 0, f"{ticker}: {exc}")
    latest = max((b.bar_date for b in res.bars if b.bar_date), default=date.today())
    art = (
        artifacts.store(res.source, latest, res.raw_bytes, stem=f"{ticker}-hist")
        if res.raw_bytes else None
    )
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, latest, *art)
            notes: list[str] = []
            rows = (
                _persist_price_history(cur, ticker, res.bars, res.source, res.source_tier, notes)
                if res.status == "ok" else 0
            )
            _log(cur, latest, res.status, rows, _join(res.detail or ticker, notes),
                 "collect_price_history")
        detail = ticker if res.status == "ok" else f"{ticker}: {res.detail}"
        return CollectOutcome(latest, res.status, rows, _join(detail, notes))
    except Exception as exc:
        _log_error(latest, exc, "collect_price_history")
        return CollectOutcome(latest, "error", 0, f"{ticker}: {exc}")


def collect_price_history_universe(
    tickers: list[str] | None = None, *, skip_existing: bool = True
) -> list[CollectOutcome]:
    """Gap-fill OHLCV + foreign flow for the harvest universe from the VG feed
    (~120 td/call). With skip_existing, a ticker that already has the latest
    trading day in price_bars (from ANY source, e.g. IDX Tier-0) is skipped — the
    history call would only duplicate it."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM trading_calendar")
        latest = cur.fetchone()[0]
        tickers = tickers or _harvest_universe()
        have = (
            _have_for_date(cur, "price_bars", tickers, latest)
            if (skip_existing and latest) else set()
        )
    todo = [t for t in tickers if t not in have]
    out: list[CollectOutcome] = []
    for i, t in enumerate(todo):
        out.append(collect_price_history_ticker(t))
        if i < len(todo) - 1:
            time.sleep(CONFIG.request_delay_seconds)
    if have:
        out.append(CollectOutcome(latest, "ok", 0, f"skipped {len(have)} already-have"))
    return out


def collect_price_history_all(*, delay: float | None = None) -> list[CollectOutcome]:
    """Gap-fill OHLCV + foreign flow for EVERY ticker on the newest price session from the VG feed
    (one call per ticker returns ~120 trading days).

    Unlike `collect_price_history_universe` it does NOT skip tickers that already have the newest
    day — that is the point: it repairs OLDER missing days, e.g. the 14/15/25 Sep gap (5 rows
    instead of ~962). Tier-0 (IDX) rows are never overwritten: `_persist_price_history` only
    updates rows whose source_tier is >= the feed's. Idempotent; aborts on consecutive errors."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM price_bars")
        latest = cur.fetchone()[0]
        if latest is None:
            return [CollectOutcome(date.today(), "error", 0, "no price_bars yet — run collect-price first")]
        cur.execute("SELECT DISTINCT ticker FROM price_bars WHERE session_date = %s ORDER BY ticker", (latest,))
        tickers = [r[0] for r in cur.fetchall()]
    pause = CONFIG.feed_delay_seconds if delay is None else delay
    run = _feed_loop(tickers, collect_price_history_ticker, pause)
    detail = _with_feed_notes(run, f"{len(tickers)} tickers: filled {run.ok}, no_data {run.no_data}, errors {run.errors}")
    return [*run.failures, CollectOutcome(latest, "error" if run.aborted else "ok", run.rows, detail)]


# ---------------------------------------------------------------------------
# Broker inventory (vektorgauss_inventory, Tier 3). Historical per-broker daily
# net + running cum_net_val (~80 td, top brokers/ticker) -> broker_inventory.
# Powers the Transaction / Inventory / Compare-Inventory charts. Per-ticker.
# ---------------------------------------------------------------------------

_INV_COLS = (
    "session_date", "ticker", "broker_code", "broker_name", "net_val", "net_vol",
    "cum_net_val", "buy_avg", "sell_avg", "source", "source_tier",
)
_INV_UPDATE = tuple(
    c for c in _INV_COLS if c not in ("session_date", "ticker", "broker_code")
)


def _persist_broker_inventory(
    cur: psycopg.Cursor, res: BrokerInventoryResult, notes: list[str] | None = None
) -> int:
    return _note(notes, validated_upsert(
        cur, schemas.BrokerInventoryRow, res.rows,
        build=lambda r: schemas.BrokerInventoryRow.from_source(
            r, ticker=res.ticker, source=res.source, source_tier=res.source_tier),
    ))


def collect_broker_inventory_ticker(ticker: str) -> CollectOutcome:
    try:
        res = VgBrokerInventorySource().fetch(ticker)
    except Exception as exc:
        _log_error(date.today(), exc, "collect_broker_inventory")
        return CollectOutcome(date.today(), "error", 0, f"{ticker}: {exc}")
    latest = max((r.bar_date for r in res.rows), default=date.today())
    art = (
        artifacts.store(res.source, latest, res.raw_bytes, stem=ticker)
        if res.raw_bytes else None
    )
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, latest, *art)
            notes: list[str] = []
            rows = _persist_broker_inventory(cur, res, notes) if res.status == "ok" else 0
            _log(cur, latest, res.status, rows, _join(res.detail or ticker, notes),
                 "collect_broker_inventory")
        detail = ticker if res.status == "ok" else f"{ticker}: {res.detail}"
        return CollectOutcome(latest, res.status, rows, _join(detail, notes))
    except Exception as exc:
        _log_error(latest, exc, "collect_broker_inventory")
        return CollectOutcome(latest, "error", 0, f"{ticker}: {exc}")


def collect_broker_inventory_universe(
    tickers: list[str] | None = None, *, skip_existing: bool = True
) -> list[CollectOutcome]:
    """~80 td per-broker inventory for the harvest universe. With skip_existing, a
    ticker that already has broker_inventory for the latest trading day is skipped
    (the ~80 td window barely moves day-to-day — re-pull only when stale)."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM trading_calendar")
        latest = cur.fetchone()[0]
        tickers = tickers or _harvest_universe()
        have = (
            _have_for_date(cur, "broker_inventory", tickers, latest)
            if (skip_existing and latest) else set()
        )
    todo = [t for t in tickers if t not in have]
    out: list[CollectOutcome] = []
    for i, t in enumerate(todo):
        out.append(collect_broker_inventory_ticker(t))
        if i < len(todo) - 1:
            time.sleep(CONFIG.request_delay_seconds)
    if have:
        out.append(CollectOutcome(latest, "ok", 0, f"skipped {len(have)} already-have"))
    return out


# ---------------------------------------------------------------------------
# Done-by-price (vektorgauss_done, Tier 3). Done-details is paginated & expensive
# (~130 pages for a liquid stock/day), so we fetch ONCE, aggregate LOCALLY into
# price-level buckets, and never re-fetch (freshness guard). On-demand, not EOD.
# ---------------------------------------------------------------------------

_DONE_COLS = (
    "session_date", "ticker", "board", "price_num", "qty", "value", "trades",
    "buy_aggressor_qty", "sell_aggressor_qty", "foreign_buy_qty", "foreign_sell_qty",
    "source", "source_tier",
)
_DONE_UPDATE = tuple(
    c for c in _DONE_COLS if c not in ("session_date", "ticker", "board", "price_num")
)


def _store_raw(source: str, logical_date: date | None, raw: bytes | None, *, ext: str = "json",
               stem: str | None = None) -> tuple | None:
    """Archive raw response bytes (immutable, deduped by sha256) -> (path, sha256, bytes), or None when there is nothing to keep.
    A disk error is logged and swallowed: losing the archive copy must never also lose the parsed rows."""
    if not raw:
        return None
    try:
        return artifacts.store(source, logical_date, raw, ext=ext, stem=stem)
    except Exception as exc:  # noqa: BLE001
        _log_error(logical_date or date.today(), exc, f"archive_{source}")  # noqa: DTZ011
        return None


def _persist_done_by_price(
    cur: psycopg.Cursor, res: DoneByPriceResult, notes: list[str] | None = None
) -> int:
    sd = res.session_date
    return _note(notes, validated_upsert(
        cur, schemas.DoneByPriceRow, res.rows,
        build=lambda r: schemas.DoneByPriceRow.from_source(
            r, session_date=sd, ticker=res.ticker, source=res.source, source_tier=res.source_tier),
    ))


def collect_done_details_ticker(
    ticker: str, session_date: date | None = None, *, max_pages: int = 200, force: bool = False
) -> CollectOutcome:
    """Fetch + aggregate one ticker's done-details for one day into done_by_price.
    Skips (0 API calls) if that day is already stored, unless force=True."""
    ticker = ticker.upper()
    # Freshness guard — resolve the target day and skip if we already have it.
    with connect() as conn, conn.cursor() as cur:
        target = session_date
        if target is None:
            cur.execute("SELECT max(session_date) FROM trading_calendar")
            target = cur.fetchone()[0]
        if target is not None and not force:
            cur.execute(
                "SELECT 1 FROM done_by_price WHERE ticker = %s AND session_date = %s LIMIT 1",
                (ticker, target),
            )
            if cur.fetchone():
                return CollectOutcome(target, "ok", 0, f"{ticker}: already have (skipped)")
    try:
        res = VgDoneDetailsSource().fetch(ticker, target, max_pages=max_pages)
    except Exception as exc:
        _log_error(target or date.today(), exc, "collect_done_details")
        return CollectOutcome(target or date.today(), "error", 0, f"{ticker}: {exc}")
    sd = res.session_date or target or date.today()
    res.session_date = sd
    art = _store_raw(res.source, sd, res.raw_bytes, ext=res.raw_ext, stem=ticker)
    try:
        with connect() as conn, conn.cursor() as cur:
            if art:
                artifacts.record(cur, res.source, sd, *art)
            notes: list[str] = []
            rows = _persist_done_by_price(cur, res, notes) if res.status == "ok" else 0
            _log(cur, sd, res.status, rows, _join(res.detail or ticker, notes), "collect_done_details")
        detail = f"{ticker} ({res.pages_fetched}/{res.total_pages} pg)"
        if res.detail:
            detail += f" — {res.detail}"
        return CollectOutcome(sd, res.status, rows, _join(detail, notes))
    except Exception as exc:
        _log_error(sd, exc, "collect_done_details")
        return CollectOutcome(sd, "error", 0, f"{ticker}: {exc}")


def done_targets() -> list[str]:
    """Tickers whose done-details are harvested at EOD: the WATCHLIST first (plus what you hold), then the LQ45 list
    the operator supplied in `VG_LQ45_TICKERS`. Deliberately never the whole market: one liquid stock-day is ~130
    pages, so 900 names would be ~117k calls against a ~21k/day quota. Order matters - the budget cuts from the end."""
    return list(dict.fromkeys((*CONFIG.watchlist, *CONFIG.holdings, *CONFIG.lq45_tickers)))


def collect_done_details_universe(
    tickers: list[str] | None = None,
    session_date: date | None = None,
    *,
    budget_seconds: float | None = None,
    max_pages: int = 200,
    force: bool = False,
    clock=time.monotonic,
) -> list[CollectOutcome]:
    """Done-details for `done_targets()` (or `tickers`), highest priority first. Stops STARTING new tickers once
    `budget_seconds` (default `VG_DONE_BUDGET_MINUTES`, 0 = no cap) is spent, so a slow feed can never hold the EOD
    (and its digest) hostage; the rest come back as status "skipped". A ticker already stored for the day costs
    zero calls (freshness guard in `collect_done_details_ticker`)."""
    targets = list(tickers) if tickers is not None else done_targets()
    budget = CONFIG.done_budget_minutes * 60 if budget_seconds is None else budget_seconds
    started = clock()
    out: list[CollectOutcome] = []
    for i, t in enumerate(targets):
        if budget and clock() - started >= budget:
            when = session_date or date.today()  # noqa: DTZ011 - same local-date convention as the rest of this module
            out.extend(
                CollectOutcome(when, "skipped", 0, f"{rest}: {budget / 60:.0f}-min budget spent")
                for rest in targets[i:]
            )
            break
        out.append(collect_done_details_ticker(t, session_date, max_pages=max_pages, force=force))
    return out
