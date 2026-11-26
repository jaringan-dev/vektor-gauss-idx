"""Company-level data from the arjum feed (stock.arjum.com, 'IDX Edge PRO'), Tier 3: market cap, financial statements, insider
transactions, daily rankings and the feed's screener list.

Why a file of its own: `sources/vektorgauss.py` holds the broker and price endpoints that feed the frozen signal rules (its code is part
of the ruleset fingerprint, OBSERVATION-CHECKLIST.md), so nothing new goes there. Nothing in this file is read by the engine.

Response shapes below are the ones in the feed's public docs (read 26 Nov 2026, `ANALISIS-ARJUM-API.md`); no endpoint was called to write
this. Every parser is lenient about missing keys and strict about the one thing a row cannot do without (its code, date or period), and
every result carries the raw bytes for the archive (`tests/test_raw_archive_rule.py`).

Quota: every request counts, the code is in the path (market cap: 50 stocks a page). All requests go through `feedcalls.get`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from .. import feedcalls
from ..config import CONFIG
from .base import FetchStatus

TIER = 3
PER_PAGE_MAX = 50                    # /api/market-cap: per_page 1..50
INSIDER_PAGE_MAX = 15                # /api/insiders: limit max 15
FINANCIAL_LIMIT_MAX = 40             # /api/financial-statements: limit max 40 periods
REPORT_TYPES = ("INCOME_STATEMENT", "BALANCE_SHEET", "CASH_FLOW_REPORT")
PERIODS = ("quarterly", "annually")
MOVER_CATEGORIES = ("chg", "value", "lot", "freq")
PARSER_VERSION = 2                    # 2: insider rows without a name are kept as UNNAMED (version 1 dropped them)
UNNAMED = "(no name given)"           # what the feed left blank; the row's other fields (date, action, size, price) are real


@dataclass(slots=True)
class ArjumResult:
    """One response: `rows` = list of dicts already normalised, `meta` = the response's own paging / date fields."""

    status: FetchStatus
    source: str
    source_tier: int
    detail: str = ""
    raw_bytes: bytes | None = None
    rows: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


def _num(v: Any) -> Decimal | None:
    """'+317,892' -> 317892, '0.0061' -> 0.0061, 6982 -> 6982; None, '' and junk -> None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    s = str(v).strip().replace(",", "").replace(" ", "")
    if not s or s in ("-", "+"):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _int(v: Any) -> int | None:
    n = _num(v)
    return None if n is None else int(n)


def _code(v: Any) -> str:
    return (v or "").strip().upper() if isinstance(v, str) else ""


def _date(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------------------------
# Parsers (pure)
# ---------------------------------------------------------------------------------------------------------------

def parse_market_cap(raw: bytes) -> tuple[list[dict], dict]:
    """{date, total, page, per_page, total_pages, data:[{code, name, close, listed_shares, market_cap, turnover_ratio, ...labels}]}"""
    doc = json.loads(raw)
    rows = []
    for r in doc.get("data") or []:
        code = _code(r.get("code"))
        if not code:
            continue
        rows.append({"ticker": code, "name": r.get("name"), "close": _num(r.get("close")), "listed_shares": _num(r.get("listed_shares")),
                     "market_cap": _num(r.get("market_cap")), "turnover_ratio": _num(r.get("turnover_ratio"))})
    meta = {"date": _date(doc.get("date")), "total": _int(doc.get("total")), "page": _int(doc.get("page")),
            "per_page": _int(doc.get("per_page")), "total_pages": _int(doc.get("total_pages"))}
    return rows, meta


def parse_financials(raw: bytes) -> tuple[list[dict], dict]:
    """{stock_code, report_type, period, count, items:[{year, quarter, label, fetched_at, data:{...nested accounts...}}]}.
    An annual item has no quarter: stored as quarter 0, so the key (ticker, type, period, year, quarter) is never NULL."""
    doc = json.loads(raw)
    period = doc.get("period") or ""
    rows = []
    for it in doc.get("items") or []:
        year = _int(it.get("year"))
        if year is None or not isinstance(it.get("data"), dict):
            continue
        q = _int(it.get("quarter"))
        rows.append({"year": year, "quarter": q or 0, "label": it.get("label"), "data": it["data"], "feed_fetched_at": it.get("fetched_at")})
    meta = {"ticker": _code(doc.get("stock_code")), "report_type": doc.get("report_type"), "period": period, "count": _int(doc.get("count"))}
    return rows, meta


def insider_row_hash(ticker: str, r: dict) -> str:
    """One row's identity: the feed gives no id. Same person, day, action, size and price on the same stock = the same row."""
    name = r.get("name")
    if name is None or not str(name).strip():
        name = ""                                           # every blank form (missing, null, spaces) is one identity; a real name is hashed as it came (stored hashes stay valid)
    key = "|".join(str(x) for x in (ticker, r.get("date"), name, r.get("action_type"), r.get("changes_value"),
                                    r.get("current_value"), r.get("price_formatted")))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]  # noqa: S324 - an identity, not a secret


def parse_insiders(raw: bytes, ticker: str) -> tuple[list[dict], dict]:
    """{stock_code, count, total, page, page_size, total_pages, items:[{name, date, action_type, nationality, previous_value, previous_percentage,
    current_value, current_percentage, changes_value, changes_percentage, price_formatted, broker_code, badges}]}. Numbers arrive as
    strings with thousands commas and signs; units of the percentage fields are the feed's (not converted). An item needs a date; a blank
    name is stored as UNNAMED. `meta["dropped"]` counts the items without a usable date."""
    doc = json.loads(raw)
    ticker = _code(doc.get("stock_code")) or ticker.upper()
    rows, dropped = [], 0
    for it in doc.get("items") or []:
        d, name = _date(it.get("date")), (it.get("name") or "").strip()
        if d is None:
            dropped += 1                                    # no usable date: counted, so an unreadable page is not mistaken for an empty one
            continue
        rows.append({                                       # a blank name is kept (26 Nov 2026: 179 real rows, 154 of them BAYU's, came without one)
            "ticker": ticker, "trade_date": d, "name": name or UNNAMED, "action_type": (it.get("action_type") or "").strip().lower() or None,
            "nationality": it.get("nationality"), "previous_value": _num(it.get("previous_value")),
            "previous_percentage": _num(it.get("previous_percentage")), "current_value": _num(it.get("current_value")),
            "current_percentage": _num(it.get("current_percentage")), "changes_value": _num(it.get("changes_value")),
            "changes_percentage": _num(it.get("changes_percentage")), "price": _num(it.get("price_formatted")),
            "broker_code": (it.get("broker_code") or "").strip() or None, "badges": [str(b) for b in (it.get("badges") or [])],
            "row_hash": insider_row_hash(ticker, it)})
    meta = {"ticker": ticker, "total": _int(doc.get("total")), "page": _int(doc.get("page")), "page_size": _int(doc.get("page_size")),
            "total_pages": _int(doc.get("total_pages")), "dropped": dropped}
    return rows, meta


def parse_movers(raw: bytes) -> tuple[list[dict], dict]:
    """{by, gainers:[...], losers:[...]} for by=chg, one list for the other categories (its key is not in the docs: every list of
    objects that carry a `code` is taken, named by its key). Each row: code, last_price, change, change_pct, freq, lot, value."""
    doc = json.loads(raw)
    rows = []
    for key, val in doc.items():
        if not (isinstance(val, list) and val and isinstance(val[0], dict) and "code" in val[0]):
            continue
        for rank, r in enumerate(val, start=1):
            code = _code(r.get("code"))
            if not code:
                continue
            rows.append({"list_name": key, "rank": rank, "ticker": code, "last_price": _num(r.get("last_price")), "change": _num(r.get("change")),
                         "change_pct": _num(r.get("change_pct")), "freq": _num(r.get("freq")), "lot": _num(r.get("lot")), "value": _num(r.get("value"))})
    market = doc.get("market") if isinstance(doc.get("market"), dict) else {}
    meta = {"by": doc.get("by"), "count": _int(doc.get("count")), "market_status": market.get("status"), "market_label": market.get("label")}
    return rows, meta


def parse_screener(raw: bytes) -> tuple[list[dict], dict]:
    """{date: '<text>', source, rows:[{stock_code, stock_name, bucket, summary, ...}], raw: '<text>'}. Only the code and the name are kept
    as rows: the bucket, the summary and any 'potential' are the feed's own claims, untested here and worded as advice, so they stay in
    the raw archive and are not stored as columns or shown."""
    doc = json.loads(raw)
    rows = []
    for r in doc.get("rows") or []:
        code = _code(r.get("stock_code"))
        if code:
            rows.append({"ticker": code, "name": r.get("stock_name")})
    return rows, {"title": doc.get("date"), "source": doc.get("source")}


# ---------------------------------------------------------------------------------------------------------------
# Sources (one request each; the collector decides how many)
# ---------------------------------------------------------------------------------------------------------------

class _ArjumSource:
    name = "arjum"
    tier = TIER

    def _download(self, path: str, params: dict | None = None) -> bytes:
        if not CONFIG.feed_base_url or not CONFIG.feed_api_key:
            raise RuntimeError("VG_FEED_BASE_URL / VG_FEED_API_KEY not set — see .env")
        resp = feedcalls.get(CONFIG.feed_base_url + path, params=params or None,
                             headers={"accept": "application/json", "X-API-Key": CONFIG.feed_api_key}, timeout=CONFIG.http_timeout)
        resp.raise_for_status()
        return resp.content

    def _run(self, path: str, params: dict | None, parse, *args) -> ArjumResult:
        try:
            raw = self._download(path, params)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            status: FetchStatus = "no_data" if code in (404, 422) else "blocked" if code in (401, 403, 429) else "error"
            return ArjumResult(status, self.name, self.tier, detail=f"HTTP {code}")
        except Exception as exc:  # noqa: BLE001
            return ArjumResult("error", self.name, self.tier, detail=f"{type(exc).__name__}: {exc}")
        try:
            rows, meta = parse(raw, *args)
        except Exception as exc:  # noqa: BLE001
            return ArjumResult("error", self.name, self.tier, raw_bytes=raw, detail=f"parse: {type(exc).__name__}: {exc}")
        return ArjumResult("ok" if rows else "no_data", self.name, self.tier, raw_bytes=raw, rows=rows, meta=meta)


class ArjumMarketCapSource(_ArjumSource):
    """`GET /api/market-cap` (page, per_page <= 50, date): the whole market, newest day by default (~20 requests)."""

    name = "arjum_marketcap"

    def fetch(self, page: int = 1, per_page: int = PER_PAGE_MAX, day: date | None = None) -> ArjumResult:
        params = {"page": page, "per_page": min(per_page, PER_PAGE_MAX)}
        if day:
            params["date"] = day.isoformat()
        return self._run("/api/market-cap", params, parse_market_cap)


class ArjumFinancialsSource(_ArjumSource):
    """`GET /api/financial-statements/{code}` (report_type, period quarterly|annually, limit <= 40): one request per stock and type."""

    name = "arjum_financials"

    def fetch(self, ticker: str, report_type: str = "INCOME_STATEMENT", period: str = "quarterly", limit: int = FINANCIAL_LIMIT_MAX) -> ArjumResult:
        if report_type not in REPORT_TYPES or period not in PERIODS:
            return ArjumResult("error", self.name, self.tier, detail=f"unknown report_type/period: {report_type}/{period}")
        return self._run(f"/api/financial-statements/{ticker.upper()}",
                         {"report_type": report_type, "period": period, "limit": min(limit, FINANCIAL_LIMIT_MAX)}, parse_financials)


class ArjumInsidersSource(_ArjumSource):
    """`GET /api/insiders/{code}` (page, limit <= 15): directors' and commissioners' transactions, one stock, newest page first."""

    name = "arjum_insiders"

    def fetch(self, ticker: str, page: int = 1, limit: int = INSIDER_PAGE_MAX) -> ArjumResult:
        return self._run(f"/api/insiders/{ticker.upper()}", {"page": page, "limit": min(limit, INSIDER_PAGE_MAX)}, parse_insiders, ticker)


class ArjumMoversSource(_ArjumSource):
    """`GET /api/movers` (by chg|value|lot|freq, n <= 20): today's ranking from the day's aggregate trades."""

    name = "arjum_movers"

    def fetch(self, by: str = "chg", n: int = 20) -> ArjumResult:
        if by not in MOVER_CATEGORIES:
            return ArjumResult("error", self.name, self.tier, detail=f"unknown category: {by}")
        return self._run("/api/movers", {"by": by, "n": min(n, 20)}, parse_movers)


class ArjumScreenerSource(_ArjumSource):
    """`GET /api/screener/latest`: the feed's own screener list, one request, no parameters."""

    name = "arjum_screener"

    def fetch(self) -> ArjumResult:
        return self._run("/api/screener/latest", None, parse_screener)
