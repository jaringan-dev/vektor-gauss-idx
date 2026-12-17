"""The arjum company-data sources and collectors (src/vg/sources/arjum_company.py, src/vg/arjum_collect.py).

No network and no database: the feed's answers are the shapes printed in its public docs (read 26 Nov 2026), `feedcalls.get` is stubbed and the
cursor is a recording fake. What is pinned: how responses are parsed, what a request looks like (and that its size is capped), that a blocked
answer stops a run, that the daily cap and the EOD window hold, that pending work is computed from what is stored, and that nothing is requested
when the answer is already on file."""

from __future__ import annotations

import json
import types
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from vg import arjum_collect as ajc
from vg import collect
from vg.sources import arjum_company as ac

WIB = ZoneInfo("Asia/Jakarta")


def _j(doc) -> bytes:
    return json.dumps(doc).encode()


MARKET_CAP = {"date": "2026-09-25", "total": 963, "page": 1, "per_page": 50, "total_pages": 20, "data": [
    {"code": "BBCA", "name": "Bank Central Asia Tbk.", "close": 6250, "listed_shares": 122042299500, "listed_shares_label": "122.04M",
     "market_cap": 762764371875000, "market_cap_label": "762.76T", "turnover_ratio": 0.000733, "turnover_ratio_label": "0.073%"},
    {"code": "", "name": "no code"}]}
FINANCIALS = {"stock_code": "BBCA", "report_type": "INCOME_STATEMENT", "period": "quarterly", "count": 2, "items": [
    {"year": "2026", "quarter": "1", "label": "Q1 2026", "fetched_at": "2026-09-13 18:06:34",
     "data": {"pendapatan_dan_beban_operasional": {"pendapatan_bunga": 24592248000000, "beban_bunga": -7829473000000}}},
    {"year": "2025", "label": "FY 2025", "data": {"laba": {"laba_bersih": 1}}},          # annual: no quarter
    {"year": "2024", "quarter": "4", "label": "Q4 2024", "data": "not a dict"}]}
INSIDERS = {"stock_code": "BBCA", "count": 2, "total": 85, "page": 1, "page_size": 10, "total_pages": 9, "items": [
    {"name": "TONNY KUSNADI", "date": "2026-03-25", "action_type": "BUY", "nationality": "local", "previous_value": "7,502,058",
     "previous_percentage": "0.0061", "current_value": "7,819,950", "current_percentage": "0.0063", "changes_value": "+317,892",
     "changes_percentage": "+0.0002", "price_formatted": "6,982", "broker_code": "", "badges": ["KOMISARIS"]},
    {"name": "", "date": "2026-03-24"}, {"name": "NO DATE", "date": "soon"}]}
MOVERS = {"by": "chg", "gainers": [{"code": "ENAK", "last_price": 240, "change": 47, "change_pct": 24.35, "freq": 5, "lot": 265, "value": 6360000}],
          "losers": [{"code": "VKTR", "last_price": 665, "change": -170, "change_pct": -20.36, "freq": 1, "lot": 35, "value": 2327500}],
          "count": 846, "market": {"status": "closed", "label": "Pasar tutup"}}
SCREENER = {"date": "SCREENER V5.2 - Jumat, 25 September 2026", "source": "screener_v5.py", "rows": [
    {"stock_code": "PEGE", "stock_name": "Panca Global Kapital Tbk.", "bucket": "SINYAL BERSIH", "summary": "asing beli kuat potensi +11%",
     "potential": 11, "note": "x"}], "raw": "long text"}


# ---- parsers --------------------------------------------------------------------------------------------------------------------

def test_market_cap_rows_keep_the_numbers_and_skip_rows_without_a_code():
    rows, meta = ac.parse_market_cap(_j(MARKET_CAP))
    assert len(rows) == 1 and rows[0]["ticker"] == "BBCA" and rows[0]["market_cap"] == Decimal("762764371875000")
    assert rows[0]["turnover_ratio"] == Decimal("0.000733")
    assert meta == {"date": date(2026, 9, 25), "total": 963, "page": 1, "per_page": 50, "total_pages": 20}


def test_financial_periods_need_a_year_and_a_dict_and_an_annual_one_is_quarter_zero():
    rows, meta = ac.parse_financials(_j(FINANCIALS))
    assert [(r["year"], r["quarter"], r["label"]) for r in rows] == [(2026, 1, "Q1 2026"), (2025, 0, "FY 2025")]
    assert rows[0]["data"]["pendapatan_dan_beban_operasional"]["pendapatan_bunga"] == 24592248000000
    assert meta["ticker"] == "BBCA" and meta["report_type"] == "INCOME_STATEMENT" and meta["period"] == "quarterly"


def test_insider_numbers_are_read_from_the_feeds_strings_and_only_a_row_without_a_date_is_dropped():
    rows, meta = ac.parse_insiders(_j(INSIDERS), "bbca")
    assert len(rows) == 2 and rows[1]["name"] == ac.UNNAMED and rows[1]["trade_date"] == date(2026, 3, 24)        # a blank name is kept, only a bad date drops a row
    r = rows[0]
    assert (r["ticker"], r["trade_date"], r["action_type"]) == ("BBCA", date(2026, 3, 25), "buy")
    assert r["changes_value"] == Decimal("317892") and r["previous_value"] == Decimal("7502058") and r["price"] == Decimal("6982")
    assert r["changes_percentage"] == Decimal("0.0002") and r["broker_code"] is None and r["badges"] == ["KOMISARIS"]
    assert meta["total"] == 85 and meta["total_pages"] == 9


def test_the_insider_row_identity_changes_with_the_trade_not_with_the_page():
    one = {"name": "A", "date": "2026-01-01", "action_type": "buy", "changes_value": "+1", "current_value": "5", "price_formatted": "10"}
    assert ac.insider_row_hash("BBCA", one) == ac.insider_row_hash("BBCA", dict(one))
    assert ac.insider_row_hash("BBCA", one) != ac.insider_row_hash("BBCA", {**one, "changes_value": "+2"})
    assert ac.insider_row_hash("BBCA", one) != ac.insider_row_hash("BBRI", one)


def test_movers_are_ranked_per_list_and_carry_the_market_state():
    rows, meta = ac.parse_movers(_j(MOVERS))
    assert [(r["list_name"], r["rank"], r["ticker"]) for r in rows] == [("gainers", 1, "ENAK"), ("losers", 1, "VKTR")]
    assert rows[1]["change_pct"] == Decimal("-20.36") and meta["market_status"] == "closed" and meta["by"] == "chg"
    other, _ = ac.parse_movers(_j({"by": "value", "top": [{"code": "BBCA", "value": 1}, {"code": "BBRI", "value": 2}], "count": 3}))
    assert [(r["list_name"], r["rank"]) for r in other] == [("top", 1), ("top", 2)]


def test_the_screener_keeps_only_codes_and_names_never_the_feeds_buckets_or_summaries():
    rows, _ = ac.parse_screener(_j(SCREENER))
    assert rows == [{"ticker": "PEGE", "name": "Panca Global Kapital Tbk."}]


# ---- requests -------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def feed(monkeypatch):
    """Stub the HTTP layer: records (url, params, headers) and answers from `answers[path-prefix]`."""
    monkeypatch.setattr(ac, "CONFIG", types.SimpleNamespace(feed_base_url="https://feed.test", feed_api_key="k-test", http_timeout=5))
    seen, answers = [], {}

    def get(url, **kw):
        seen.append((url, kw.get("params"), kw.get("headers")))
        for prefix, ans in answers.items():
            if url.endswith(prefix) or prefix in url:
                if isinstance(ans, int):
                    req = httpx.Request("GET", url)
                    return httpx.Response(ans, request=req, content=b"{}")
                return httpx.Response(200, request=httpx.Request("GET", url), content=_j(ans))
        raise AssertionError(f"unexpected request {url}")

    monkeypatch.setattr(ac.feedcalls, "get", get)
    return types.SimpleNamespace(seen=seen, answers=answers)


def test_requests_carry_the_key_and_are_capped_to_what_the_feed_allows(feed):
    feed.answers.update({"/api/market-cap": MARKET_CAP, "/api/insiders/BBCA": INSIDERS, "/api/financial-statements/BBCA": FINANCIALS,
                         "/api/movers": MOVERS, "/api/screener/latest": SCREENER})
    ac.ArjumMarketCapSource().fetch(2, 500)
    ac.ArjumInsidersSource().fetch("bbca", 3, 100)
    ac.ArjumFinancialsSource().fetch("bbca", "BALANCE_SHEET", "annually", 999)
    ac.ArjumMoversSource().fetch("value", 99)
    ac.ArjumScreenerSource().fetch()
    by_url = {u.split("feed.test")[1]: (p, h) for u, p, h in feed.seen}
    assert by_url["/api/market-cap"][0] == {"page": 2, "per_page": 50}
    assert by_url["/api/insiders/BBCA"][0] == {"page": 3, "limit": 15}
    assert by_url["/api/financial-statements/BBCA"][0] == {"report_type": "BALANCE_SHEET", "period": "annually", "limit": 40}
    assert by_url["/api/movers"][0] == {"by": "value", "n": 20} and by_url["/api/screener/latest"][0] is None
    assert all(h["X-API-Key"] == "k-test" for _p, h in by_url.values())


def test_an_unknown_statement_type_or_category_is_refused_before_any_request(feed):
    assert ac.ArjumFinancialsSource().fetch("BBCA", "PROFIT").status == "error"
    assert ac.ArjumMoversSource().fetch("price").status == "error"
    assert feed.seen == []


def test_http_answers_map_to_run_statuses(feed):
    feed.answers["/api/insiders/AAAA"] = 404
    feed.answers["/api/insiders/BBBB"] = 429
    feed.answers["/api/insiders/CCCC"] = 500
    assert ac.ArjumInsidersSource().fetch("AAAA").status == "no_data"
    blocked = ac.ArjumInsidersSource().fetch("BBBB")
    assert blocked.status == "blocked" and "429" in blocked.detail
    assert ac.ArjumInsidersSource().fetch("CCCC").status == "error"


def test_a_response_that_cannot_be_parsed_is_an_error_that_still_hands_over_its_bytes(feed):
    feed.answers["/api/market-cap"] = {"data": "nope"}
    res = ac.ArjumMarketCapSource().fetch()
    assert res.status == "error" and res.raw_bytes is not None and "parse" in res.detail


def test_without_a_key_nothing_is_requested(monkeypatch):
    monkeypatch.setattr(ac, "CONFIG", types.SimpleNamespace(feed_base_url="", feed_api_key="", http_timeout=5))
    res = ac.ArjumMarketCapSource().fetch()
    assert res.status == "error" and "VG_FEED_API_KEY" in res.detail


# ---- limits ---------------------------------------------------------------------------------------------------------------------

def _at(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=WIB)


def test_the_eod_window_is_closed_to_backfills_on_weekdays_only():
    assert ajc.in_eod_window(_at(2026, 11, 25, 19, 0))                 # Wednesday
    assert ajc.in_eod_window(_at(2026, 11, 25, 18, 45)) and ajc.in_eod_window(_at(2026, 11, 25, 21, 29))
    assert not ajc.in_eod_window(_at(2026, 11, 25, 18, 44)) and not ajc.in_eod_window(_at(2026, 11, 25, 21, 30))
    assert not ajc.in_eod_window(_at(2026, 11, 28, 19, 0))             # Saturday


def test_the_daily_cap_drops_with_the_plan_and_an_env_value_wins(monkeypatch):
    monkeypatch.delenv("VG_COMPANY_DAILY_CAP", raising=False)
    assert ajc.daily_cap(date(2026, 12, 16)) == 1000 and ajc.daily_cap(date(2026, 12, 17)) == 100
    monkeypatch.setenv("VG_COMPANY_DAILY_CAP", "250")
    assert ajc.daily_cap(date(2026, 11, 26)) == 250


class Cur:
    """Recording fake cursor: `answers` = [(substring of the SQL, rows)], first match wins."""

    def __init__(self, answers=()):
        self.answers, self.sql, self._rows = list(answers), [], []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.sql.append((sql, params))
        self._rows = next((rows for key, rows in self.answers if key in sql), [])

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def cursor(self):
        return self


def _db(monkeypatch, answers=()):
    import vg.db

    cur = Cur(answers)
    stored = []
    monkeypatch.setattr(vg.db, "connect", lambda: cur)
    monkeypatch.setattr(vg.db, "upsert_many", lambda c, table, cols, rows, **k: (stored.append((table, cols, rows, k)), len(rows))[1])
    return cur, stored


def test_a_run_may_only_spend_what_the_daily_cap_leaves_and_a_request_can_only_lower_it(monkeypatch):
    monkeypatch.delenv("VG_COMPANY_DAILY_CAP", raising=False)
    _db(monkeypatch, [("feed_call_log", [(950,)])])
    assert ajc.budget_for(None, day=date(2026, 11, 26)) == 50
    assert ajc.budget_for(20, day=date(2026, 11, 26)) == 20
    assert ajc.budget_for(500, day=date(2026, 11, 26)) == 50
    _db(monkeypatch, [("feed_call_log", [(1200,)])])
    assert ajc.budget_for(None, day=date(2026, 11, 26)) == 0


def _out(status, rows=0, detail=""):
    return collect.CollectOutcome(date(2026, 11, 26), status, rows, detail)


def test_the_loop_stops_at_the_budget_at_the_first_blocked_answer_and_after_ten_errors_in_a_row():
    seen = []

    def ok(item):
        seen.append(item)
        return _out("ok", 1), 1

    r = ajc._loop(range(10), ok, budget=3)
    assert (r.calls, r.ok, r.stopped, seen) == (3, 3, "budget", [0, 1, 2])
    r = ajc._loop(range(10), lambda i: (_out("blocked", 0, "HTTP 429"), 1) if i == 2 else (_out("ok", 1), 1), budget=100)
    assert r.calls == 3 and r.stopped.startswith("blocked") and r.errors == 1
    r = ajc._loop(range(30), lambda i: (_out("error", 0, "HTTP 500"), 1), budget=100)
    assert r.calls == ajc.MAX_ERROR_STREAK and "errors in a row" in r.stopped
    r = ajc._loop(range(30), lambda i: (_out("error"), 1) if i % 2 else (_out("ok", 1), 1), budget=100)        # interleaved errors never stop it
    assert r.calls == 30 and r.stopped is None


# ---- what is pending ------------------------------------------------------------------------------------------------------------

def test_financials_are_pending_only_for_what_is_not_stored_yet_and_the_most_traded_come_first(monkeypatch):
    cur, _ = _db(monkeypatch, [("FROM price_bars", [("BBCA",), ("TLKM",)]),
                               ("FROM financial_statements", [("BBCA", "INCOME_STATEMENT", datetime(2026, 11, 20, tzinfo=WIB)),
                                                             ("BBCA", "BALANCE_SHEET", datetime(2026, 11, 20, tzinfo=WIB))])])
    got = ajc.pending_financials(cur)
    assert got == [("BBCA", "CASH_FLOW_REPORT"), ("TLKM", "INCOME_STATEMENT"), ("TLKM", "BALANCE_SHEET"), ("TLKM", "CASH_FLOW_REPORT")]
    assert ajc.pending_financials(cur, tickers=["bbca"], types=("INCOME_STATEMENT",)) == []
    assert ajc.pending_financials(cur, tickers=["bbca"], types=("INCOME_STATEMENT",), refresh_days=1) == [("BBCA", "INCOME_STATEMENT")]


def test_insider_pages_follow_what_has_been_read(monkeypatch):
    cur, _ = _db(monkeypatch, [("FROM price_bars", [("AAAA",), ("BBBB",), ("CCCC",), ("DDDD",)]),
                               ("FROM insider_fetch_state", [("BBBB", 3, 1, False), ("CCCC", 2, 2, True), ("DDDD", 0, 1, True)]),
                               ("FROM disclosure_filings", [("CCCC",), ("AAAA",)])])
    assert ajc.pending_insiders(cur, "first") == [("AAAA", 1)]                    # never read
    assert ajc.pending_insiders(cur, "rest") == [("BBBB", 2)]                      # the next unread page, only for an incomplete stock
    assert ajc.pending_insiders(cur, "updates") == [("CCCC", 1)]                   # complete AND a recent filing (AAAA was never read)
    with pytest.raises(ValueError):
        ajc.pending_insiders(cur, "everything")


# ---- the collectors -------------------------------------------------------------------------------------------------------------

@pytest.fixture
def archive(monkeypatch):
    kept = []

    def store(source, logical, raw, ext="json", stem=None):
        kept.append((source, logical, stem, raw))
        return ("p", f"sha{len(kept)}", len(raw))

    monkeypatch.setattr(collect.artifacts, "store", store)
    monkeypatch.setattr(ajc.artifacts, "record", lambda *a, **k: None)
    monkeypatch.setattr(ajc, "_run_log", lambda *a, **k: None)
    return kept


def test_plan_mode_counts_what_is_pending_and_requests_nothing(monkeypatch):
    _db(monkeypatch, [("FROM price_bars", [("BBCA",)]), ("FROM financial_statements", [])])

    def boom(self, *a, **k):
        raise AssertionError("a plan must not request anything")

    monkeypatch.setattr(ac.ArjumFinancialsSource, "fetch", boom)
    run = ajc.collect_financials(plan_only=True)
    assert run.pending == 3 and run.calls == 0


def test_financials_are_archived_before_they_are_stored_and_rows_point_at_the_archive(monkeypatch, archive):
    _db_cur, stored = _db(monkeypatch, [("FROM price_bars", [("BBCA",)]), ("FROM financial_statements", []), ("feed_call_log", [(0,)])])
    monkeypatch.setattr(ajc.CONFIG, "feed_delay_seconds", 0, raising=False)
    res = ac.ArjumResult("ok", "arjum_financials", 3, raw_bytes=b"RAW", rows=ac.parse_financials(_j(FINANCIALS))[0], meta={})
    calls = []
    monkeypatch.setattr(ac.ArjumFinancialsSource, "fetch", lambda self, t, rt, period, **k: (calls.append((t, rt, period)), res)[1])
    run = ajc.collect_financials(tickers=["BBCA"], types=("INCOME_STATEMENT",), pause=0)
    assert calls == [("BBCA", "INCOME_STATEMENT", "quarterly")] and run.calls == 1 and run.ok == 1 and run.stored == 2
    assert archive[0][0] == "arjum_financials" and archive[0][2] == "BBCA-INCOME_STATEMENT-quarterly" and archive[0][3] == b"RAW"
    table, cols, rows, kw = stored[0]
    assert table == "financial_statements" and kw["conflict"] == ("ticker", "report_type", "period", "year", "quarter")
    assert rows[0][cols.index("raw_sha")] == "sha1" and rows[0][cols.index("quarter")] == 1 and rows[1][cols.index("quarter")] == 0


def test_a_blocked_financials_run_stops_at_once_and_keeps_what_it_got(monkeypatch, archive):
    _db(monkeypatch, [("FROM price_bars", [("AAAA",), ("BBBB",), ("CCCC",)]), ("FROM financial_statements", []), ("feed_call_log", [(0,)])])
    n = []

    def fetch(self, t, rt, period, **k):
        n.append(t)
        return ac.ArjumResult("blocked", "arjum_financials", 3, detail="HTTP 429")

    monkeypatch.setattr(ac.ArjumFinancialsSource, "fetch", fetch)
    run = ajc.collect_financials(types=("INCOME_STATEMENT",), pause=0)
    assert n == ["AAAA"] and run.stopped.startswith("blocked") and run.calls == 1


def test_the_daily_cap_limits_how_many_requests_a_run_makes(monkeypatch, archive):
    monkeypatch.setenv("VG_COMPANY_DAILY_CAP", "1000")   # pinned: the default cap itself changes on CAP_UNTIL (17 Dec 2026), the test is about the budget arithmetic
    _db(monkeypatch, [("FROM price_bars", [(t,) for t in "ABCDEFGH"]), ("FROM financial_statements", []), ("feed_call_log", [(997,)])])
    n = []
    monkeypatch.setattr(ac.ArjumFinancialsSource, "fetch",
                        lambda self, t, rt, period, **k: (n.append(t), ac.ArjumResult("no_data", "arjum_financials", 3))[1])
    run = ajc.collect_financials(types=("INCOME_STATEMENT",), pause=0)
    assert len(n) == 3 and run.stopped == "budget"                                  # 1,000 - 997 left today


def test_the_first_market_cap_page_decides_whether_the_rest_is_needed(monkeypatch, archive):
    rows, meta = ac.parse_market_cap(_j(MARKET_CAP))
    first = ac.ArjumResult("ok", "arjum_marketcap", 3, raw_bytes=b"P1", rows=rows, meta=meta)
    pages = []
    monkeypatch.setattr(ac.ArjumMarketCapSource, "fetch", lambda self, page=1, per_page=50, day=None: (pages.append(page), first)[1])
    _db(monkeypatch, [("FROM market_cap_daily", [(960,)])])                           # 960 of 963 already stored for 2026-09-25
    run = ajc.collect_market_cap(pause=0)
    assert pages == [1] and run.calls == 1 and run.stored == 0

    pages.clear()
    _cur, stored = _db(monkeypatch, [("FROM market_cap_daily", [(0,)])])
    run = ajc.collect_market_cap(pause=0)
    assert pages == list(range(1, 21)) and run.calls == 20                           # every page of the 20
    assert stored[0][0] == "market_cap_daily" and stored[0][2][0][0] == date(2026, 9, 25)


def test_rankings_are_not_stored_while_the_market_is_open_but_the_raw_answer_is_kept(monkeypatch, archive):
    rows, meta = ac.parse_movers(_j({**MOVERS, "market": {"status": "open"}}))
    res = ac.ArjumResult("ok", "arjum_movers", 3, raw_bytes=b"M", rows=rows, meta=meta)
    monkeypatch.setattr(ac.ArjumMoversSource, "fetch", lambda self, by="chg", n=20: res)
    _cur, stored = _db(monkeypatch)
    run = ajc.collect_movers(categories=("chg",), pause=0)
    assert stored == [] and run.stored == 0 and run.no_data == 1 and archive and archive[0][3] == b"M"
    res.meta = {**meta, "market_status": "closed"}
    run = ajc.collect_movers(categories=("chg",), pause=0)
    assert stored[0][0] == "feed_movers_daily" and run.stored == 2 and stored[0][2][0][1] == "chg"


def test_the_screener_list_is_stored_as_codes_and_names_only(monkeypatch, archive):
    rows, meta = ac.parse_screener(_j(SCREENER))
    monkeypatch.setattr(ac.ArjumScreenerSource, "fetch", lambda self: ac.ArjumResult("ok", "arjum_screener", 3, raw_bytes=b"S", rows=rows, meta=meta))
    cur, stored = _db(monkeypatch)
    run = ajc.collect_screener()
    assert run.stored == 1 and stored[0][1] == ajc.SC_COLS and stored[0][2][0][1:3] == ("PEGE", "Panca Global Kapital Tbk.")
    assert any("DELETE FROM feed_screener_daily" in s for s, _p in cur.sql) and archive[0][3] == b"S"


def test_insider_pages_record_how_far_a_stock_has_been_read(monkeypatch, archive):
    rows, meta = ac.parse_insiders(_j(INSIDERS), "BBCA")
    res = ac.ArjumResult("ok", "arjum_insiders", 3, raw_bytes=b"I", rows=rows, meta=meta)
    monkeypatch.setattr(ac.ArjumInsidersSource, "fetch", lambda self, t, page=1, limit=15: res)
    cur, stored = _db(monkeypatch, [("FROM insider_trades", [])])
    out, n = ajc._insiders_one(("BBCA", 1), "first", date(2026, 11, 26))
    assert n == 1 and out.status == "ok" and out.rows == 2 and stored[0][0] == "insider_trades"        # the sample page's unnamed row is kept now (3 items, 1 without a date)
    state = [p for s, p in cur.sql if "INSERT INTO insider_fetch_state" in s][0]
    assert state == ("BBCA", 85, 9, 1, False)                                       # 9 pages, 1 read, not complete
    out, _ = ajc._insiders_one(("BBCA", 9), "rest", date(2026, 11, 26))
    assert [p for s, p in cur.sql if "INSERT INTO insider_fetch_state" in s][-1][3:] == (9, True)


def test_a_stock_without_insider_rows_is_remembered_so_it_is_not_asked_again(monkeypatch, archive):
    monkeypatch.setattr(ac.ArjumInsidersSource, "fetch", lambda self, t, page=1, limit=15: ac.ArjumResult("no_data", "arjum_insiders", 3, detail="HTTP 404"))
    cur, _ = _db(monkeypatch)
    out, n = ajc._insiders_one(("ZZZZ", 1), "first", date(2026, 11, 26))
    assert out.status == "no_data" and n == 1 and any("INSERT INTO insider_fetch_state" in s and "true" in s for s, _p in cur.sql)


# ---- the command line and the guards around the engine ---------------------------------------------------------------------------

def test_the_backfills_refuse_to_start_inside_the_eod_window_and_plan_mode_still_works(monkeypatch, capsys):
    import vg.__main__ as cli

    monkeypatch.setattr(ajc, "in_eod_window", lambda now=None: True)
    assert cli.main(["collect-financials"]) == 3 and "EOD window" in capsys.readouterr().out
    assert cli.main(["collect-insiders", "--mode", "rest"]) == 3
    monkeypatch.setattr(ajc, "collect_financials", lambda **k: ajc.RunResult(pending=7))
    assert cli.main(["collect-financials", "--plan"]) == 0 and "pending: 7" in capsys.readouterr().out


def test_unknown_statement_types_are_refused(monkeypatch, capsys):
    import vg.__main__ as cli

    monkeypatch.setattr(ajc, "in_eod_window", lambda now=None: False)
    monkeypatch.setattr("vg.runlock.acquire", lambda *a, **k: object())
    assert cli.main(["collect-financials", "--types", "INCOME_STATEMENT,PROFIT"]) == 2 and "unknown statement" in capsys.readouterr().out


def test_nothing_the_engine_or_the_frozen_rules_use_reads_the_new_tables():
    root = Path(__file__).resolve().parents[1] / "src" / "vg"
    tables = ("market_cap_daily", "financial_statements", "insider_trades", "insider_fetch_state", "feed_movers_daily", "feed_screener_daily")
    frozen = [*root.joinpath("engine").rglob("*.py"), root / "ruleset.py", root / "outcomes2.py", root / "disclosure_rules.py",
              root / "sources" / "vektorgauss.py"]
    offenders = [f"{p.name}: {t}" for p in frozen for t in tables if t in p.read_text(encoding="utf-8")]
    assert not offenders, offenders


# ---- stocks the feed has no statements for are remembered -------------------------------------------------------------------------

def test_an_empty_answer_is_remembered_but_an_error_or_a_block_is_not(monkeypatch, archive):
    cur, _ = _db(monkeypatch)
    for status, detail in (("no_data", "HTTP 404"), ("error", "HTTP 500"), ("blocked", "HTTP 429")):
        monkeypatch.setattr(ac.ArjumFinancialsSource, "fetch",
                            lambda self, t, rt, period, _s=status, _d=detail, **k: ac.ArjumResult(_s, "arjum_financials", 3, detail=_d))
        out, n = ajc._financials_one(("WSKT", "BALANCE_SHEET"), "quarterly", date(2026, 11, 26))
        assert out.status == status and n == 1
    marks = [p for s, p in cur.sql if "INSERT INTO financial_no_data" in s]
    assert marks == [("WSKT", "BALANCE_SHEET", "quarterly", "HTTP 404")]            # only the empty answer, with the feed's own words


def test_a_remembered_empty_answer_is_not_asked_again_until_it_is_old(monkeypatch):
    now = datetime.now(WIB)
    fresh, stale = now.replace(year=now.year) - (now - now) , now
    from datetime import timedelta

    fresh = now - timedelta(days=ajc.NO_DATA_RETRY_DAYS - 1)
    stale = now - timedelta(days=ajc.NO_DATA_RETRY_DAYS + 1)
    cur, _ = _db(monkeypatch, [("FROM price_bars", [("AAAA",), ("BBBB",), ("CCCC",)]),
                               ("FROM financial_statements", [("CCCC", "INCOME_STATEMENT", now)]),
                               ("FROM financial_no_data", [("AAAA", "INCOME_STATEMENT", fresh), ("BBBB", "INCOME_STATEMENT", stale),
                                                           ("CCCC", "INCOME_STATEMENT", fresh)])])
    got = ajc.pending_financials(cur, types=("INCOME_STATEMENT",))
    assert got == [("BBBB", "INCOME_STATEMENT")]                                     # AAAA: fresh marker; CCCC: already stored; BBBB: marker too old
    assert ajc.pending_financials(cur, types=("INCOME_STATEMENT",), tickers=["AAAA"]) == []       # also when the stock is asked for by name


def test_the_new_table_is_in_the_schema_and_not_read_by_the_engine():
    root = Path(__file__).resolve().parents[1]
    assert "CREATE TABLE IF NOT EXISTS financial_no_data" in (root / "db" / "schema.sql").read_text(encoding="utf-8")
    frozen = [*root.joinpath("src", "vg", "engine").rglob("*.py"), root / "src" / "vg" / "ruleset.py", root / "src" / "vg" / "outcomes2.py"]
    assert not [p.name for p in frozen if "financial_no_data" in p.read_text(encoding="utf-8")]


# ---- insider visits: a page without readable rows is skipped, and one visit reads a stock page after page ----------------------------

def _page_result(ticker, page, total_pages, *, items=2, unreadable=False, status=None):
    """What the feed would answer for one page, parsed by the real parser (so `dropped` and the row hashes are the real ones)."""
    if status:
        return ac.ArjumResult(status, "arjum_insiders", 3, detail="HTTP 500" if status == "error" else "")
    its = [{"name": f"P{page}-{i}", "date": "soon" if unreadable else f"2026-01-{i + 1:02d}", "action_type": "buy", "changes_value": f"+{page}{i}",
            "current_value": "10", "price_formatted": "100"} for i in range(items)]
    raw = _j({"stock_code": ticker, "total": total_pages * items, "page": page, "page_size": items, "total_pages": total_pages, "items": its})
    rows, meta = ac.parse_insiders(raw, ticker)
    return ac.ArjumResult("ok" if rows else "no_data", "arjum_insiders", 3, raw_bytes=raw, rows=rows, meta=meta)


class _StateCur:
    """A cursor that keeps insider_fetch_state like the database does, so what a visit leaves behind can be asserted."""

    def __init__(self, state=None):
        self.state, self.inserted, self._rows = state if state is not None else {}, [], []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self._rows = []
        if sql.startswith("UPDATE insider_fetch_state"):
            page, _p, ticker = params
            st = self.state[ticker]
            st["pages_done"] = max(st["pages_done"], page)
            st["complete"] = st["pages_done"] >= st["total_pages"]
            self._rows = [(st["total_pages"], st["complete"])]
        elif sql.startswith("INSERT INTO insider_fetch_state") and "VALUES (%s, %s, %s, %s, %s)" in sql:
            ticker, total, total_pages, page, complete = params
            st = self.state.setdefault(ticker, {"total_pages": total_pages, "pages_done": 0, "complete": False})
            st.update(total_pages=total_pages, complete=complete, pages_done=max(st["pages_done"], page))

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return []


def _visit_env(monkeypatch, pages, *, state=None):
    """pages: {(ticker, page): ArjumResult}. Returns (the recording cursor, the list of pages requested, the rows stored)."""
    import vg.db

    cur = _StateCur(state)
    stored, asked = [], []
    monkeypatch.setattr(vg.db, "connect", lambda: cur)
    monkeypatch.setattr(vg.db, "upsert_many", lambda c, table, cols, rows, **k: (stored.extend(rows), len(rows))[1])
    monkeypatch.setattr(ac.ArjumInsidersSource, "fetch", lambda self, t, page=1, limit=15: (asked.append((t, page)), pages[(t, page)])[1])
    return cur, asked, stored


def test_the_parser_counts_the_items_without_a_usable_date():
    rows, meta = ac.parse_insiders(_j({"stock_code": "BAYU", "total": 3, "page": 4, "total_pages": 14,
                                       "items": [{"name": "", "date": "2026-01-01"}, {"name": "X", "date": "soon"}, {"name": "OK", "date": "2026-01-02"}]}), "BAYU")
    assert [r["name"] for r in rows] == [ac.UNNAMED, "OK"] and meta["dropped"] == 1 and meta["total_pages"] == 14


def test_one_visit_reads_a_stock_page_after_page_until_it_is_complete(monkeypatch, archive):
    pages = {("AAAA", p): _page_result("AAAA", p, 5) for p in range(1, 6)}
    cur, asked, stored = _visit_env(monkeypatch, pages, state={"AAAA": {"total_pages": 5, "pages_done": 1, "complete": False}})
    out, n = ajc._insiders_one(("AAAA", 2), "rest", date(2026, 11, 26), budget_left=100)
    assert asked == [("AAAA", 2), ("AAAA", 3), ("AAAA", 4), ("AAAA", 5)] and n == 4
    assert out.status == "ok" and out.rows == 8 and len(stored) == 8 and "4 requests" in out.detail
    assert cur.state["AAAA"] == {"total_pages": 5, "pages_done": 5, "complete": True}


def test_a_visit_stops_at_the_budget_and_leaves_the_counter_where_it_got_to(monkeypatch, archive):
    pages = {("AAAA", p): _page_result("AAAA", p, 9) for p in range(1, 10)}
    cur, asked, _ = _visit_env(monkeypatch, pages, state={"AAAA": {"total_pages": 9, "pages_done": 1, "complete": False}})
    out, n = ajc._insiders_one(("AAAA", 2), "rest", date(2026, 11, 26), budget_left=3)
    assert asked == [("AAAA", 2), ("AAAA", 3), ("AAAA", 4)] and n == 3
    assert cur.state["AAAA"]["pages_done"] == 4 and cur.state["AAAA"]["complete"] is False          # the next run starts at page 5


def test_a_page_without_readable_rows_is_skipped_and_the_visit_goes_on(monkeypatch, archive):
    # BAYU, 26 Nov 2026: page 4 of 14 had no usable rows; the old code asked for it again on every pass and never moved to page 5.
    pages = {("BAYU", p): _page_result("BAYU", p, 6, unreadable=(p == 4)) for p in range(1, 7)}
    cur, asked, stored = _visit_env(monkeypatch, pages, state={"BAYU": {"total_pages": 6, "pages_done": 3, "complete": False}})
    out, n = ajc._insiders_one(("BAYU", 4), "rest", date(2026, 11, 26), budget_left=100)
    assert asked == [("BAYU", 4), ("BAYU", 5), ("BAYU", 6)] and n == 3
    assert cur.state["BAYU"] == {"total_pages": 6, "pages_done": 6, "complete": True}                # it moved past page 4
    assert out.rows == 4 and "1 page(s) skipped" in out.detail                                       # pages 5 and 6 stored, page 4 only reported
    assert archive and any(stem.endswith("BAYU-p4") for _s, _d, stem, _r in archive)                 # its raw answer is kept


def test_a_skipped_single_page_reports_why_and_advances_the_counter(monkeypatch, archive):
    pages = {("BAYU", 4): _page_result("BAYU", 4, 14, unreadable=True)}
    cur, asked, _ = _visit_env(monkeypatch, pages, state={"BAYU": {"total_pages": 14, "pages_done": 3, "complete": False}})
    out, n = ajc._insiders_one(("BAYU", 4), "first", date(2026, 11, 26))              # not a 'rest' visit: one page, no continuation
    assert n == 1 and asked == [("BAYU", 4)] and out.status == "no_data"
    assert "2 item(s) without a usable date" in out.detail and "skipped" in out.detail
    assert cur.state["BAYU"]["pages_done"] == 4


def test_an_error_inside_a_visit_stops_it_and_keeps_the_pages_already_read(monkeypatch, archive):
    pages = {("AAAA", 2): _page_result("AAAA", 2, 5), ("AAAA", 3): _page_result("AAAA", 3, 5, status="error")}
    cur, asked, _ = _visit_env(monkeypatch, pages, state={"AAAA": {"total_pages": 5, "pages_done": 1, "complete": False}})
    out, n = ajc._insiders_one(("AAAA", 2), "rest", date(2026, 11, 26), budget_left=100)
    assert asked == [("AAAA", 2), ("AAAA", 3)] and n == 2 and out.status == "error" and out.rows == 2 and "stopped" in out.detail
    assert cur.state["AAAA"]["pages_done"] == 2                                                      # page 3 is asked again next time


def test_a_first_page_with_only_unreadable_items_is_not_remembered_as_empty(monkeypatch, archive):
    pages = {("ZZZZ", 1): _page_result("ZZZZ", 1, 1, unreadable=True)}
    cur, _a, _s = _visit_env(monkeypatch, pages)
    out, n = ajc._insiders_one(("ZZZZ", 1), "first", date(2026, 11, 26))
    assert out.status == "no_data" and "without a usable date" in out.detail and n == 1
    assert "ZZZZ" not in cur.state                                                                   # no 'complete, 0 rows' marker: it stays visible as never read


def test_the_first_and_updates_modes_still_read_exactly_one_page(monkeypatch, archive):
    pages = {("AAAA", 1): _page_result("AAAA", 1, 5)}
    for mode in ("first", "updates"):
        cur, asked, _ = _visit_env(monkeypatch, pages)
        out, n = ajc._insiders_one(("AAAA", 1), mode, date(2026, 11, 26), budget_left=100)
        assert asked == [("AAAA", 1)] and n == 1


def test_a_whole_rest_run_never_spends_more_than_its_budget_across_stocks(monkeypatch, archive):
    monkeypatch.delenv("VG_COMPANY_DAILY_CAP", raising=False)
    pages = {(t, p): _page_result(t, p, 6) for t in ("AAAA", "BBBB") for p in range(1, 7)}
    state = {"AAAA": {"total_pages": 6, "pages_done": 1, "complete": False}, "BBBB": {"total_pages": 6, "pages_done": 1, "complete": False}}
    cur, asked, _ = _visit_env(monkeypatch, pages, state=state)
    monkeypatch.setattr(ajc, "pending_insiders", lambda c, mode, **k: [("AAAA", 2), ("BBBB", 2)])
    monkeypatch.setattr(ajc, "budget_for", lambda requested, day=None: requested)
    monkeypatch.setattr(ajc, "_run_log", lambda *a, **k: None)
    run = ajc.collect_insiders("rest", budget=7, pause=0)
    assert run.calls == 7 and len(asked) == 7                                                        # 5 pages of AAAA, then 2 of BBBB: cut at the budget
    assert state["AAAA"]["complete"] is True and state["BBBB"]["pages_done"] == 3 and run.stopped == "budget"


# ---- rows the feed sends without a name (BAYU, 26 Nov 2026) and re-reading the raw archive -------------------------------------------

def test_a_row_without_a_name_is_kept_with_its_real_fields_and_its_own_identity():
    raw = _j({"stock_code": "BAYU", "total": 2, "page": 4, "total_pages": 14, "items": [
        {"name": "", "date": "2023-08-10", "action_type": "sell", "changes_value": "-35,100", "current_value": "1,000", "price_formatted": "250"},
        {"name": "  ", "date": "2023-08-10", "action_type": "sell", "changes_value": "-58,200", "current_value": "900", "price_formatted": "250"},
        {"name": None, "date": "2023-08-10", "action_type": "sell", "changes_value": "-35,100", "current_value": "1,000", "price_formatted": "250"}]})
    rows, meta = ac.parse_insiders(raw, "BAYU")
    assert [r["name"] for r in rows] == [ac.UNNAMED] * 3 and meta["dropped"] == 0
    assert rows[0]["changes_value"] == Decimal("-35100") and rows[0]["price"] == Decimal("250") and rows[0]["action_type"] == "sell"
    assert rows[0]["row_hash"] != rows[1]["row_hash"] and rows[0]["row_hash"] == rows[2]["row_hash"]       # different size = different row; the same row twice = one


def _archive_dir(tmp_path, monkeypatch):
    root = tmp_path / "arjum_insiders"
    monkeypatch.setattr(ajc, "CONFIG", types.SimpleNamespace(artifact_dir=tmp_path, feed_delay_seconds=0))
    return root


def _put(root, stem, doc):
    (root / stem).mkdir(parents=True, exist_ok=True)
    (root / stem / "aaaaaaaaaaaaaaaa.json").write_bytes(_j(doc))


def _bayu_page(page, names):
    return {"stock_code": "BAYU", "total": 4, "page": page, "page_size": 15, "total_pages": 2,
            "items": [{"name": n, "date": f"2023-08-{page}{i}", "action_type": "sell", "changes_value": f"-{page}{i}00", "current_value": "10", "price_formatted": "250"}
                      for i, n in enumerate(names)]}


def test_the_archive_is_re_read_and_only_the_rows_the_table_lacks_are_added(monkeypatch, tmp_path):
    root = _archive_dir(tmp_path, monkeypatch)
    _put(root, "BAYU-p1", _bayu_page(1, ["A NAMED PERSON", "B NAMED PERSON"]))                 # already stored below
    _put(root, "BAYU-p2", _bayu_page(2, ["", ""]))                                              # the unnamed ones the first parser dropped
    _put(root, "step0-BBCA-p1", _bayu_page(1, ["X"]))                                           # a step 0 probe: not a page of a stock
    stored_hashes = [r["row_hash"] for r in ac.parse_insiders(_j(_bayu_page(1, ["A NAMED PERSON", "B NAMED PERSON"])), "BAYU")[0]]
    cur, stored = _db(monkeypatch, [("FROM insider_trades", [(h,) for h in stored_hashes])])
    plan = ajc.reparse_insiders()
    assert plan["files"] == 3 and plan["skipped_files"] == 1 and plan["pages_with_rows"] == 2 and plan["rows_seen"] == 4
    assert plan["new_rows"] == 2 and plan["by_ticker"] == {"BAYU": 2} and plan["stored"] == 0 and stored == []       # counting only
    done = ajc.reparse_insiders(apply=True)
    assert done["stored"] == 2 and len(stored) == 1 and stored[0][0] == "insider_trades"
    rows = stored[0][2]
    assert len(rows) == 2 and all(r[2] == ac.UNNAMED for r in rows)                             # (ticker, trade_date, name, ...)
    import hashlib
    assert rows[0][-3] == hashlib.sha256((root / "BAYU-p2" / "aaaaaaaaaaaaaaaa.json").read_bytes()).hexdigest()   # points at the file it came from


def test_re_reading_twice_adds_nothing_the_second_time(monkeypatch, tmp_path):
    root = _archive_dir(tmp_path, monkeypatch)
    _put(root, "BAYU-p2", _bayu_page(2, ["", ""]))
    hashes = [r["row_hash"] for r in ac.parse_insiders(_j(_bayu_page(2, ["", ""])), "BAYU")[0]]
    _db(monkeypatch, [("FROM insider_trades", [(h,) for h in hashes])])
    assert ajc.reparse_insiders(apply=True)["new_rows"] == 0


def test_the_reparse_command_counts_by_default_and_never_touches_the_feed(monkeypatch, capsys):
    import vg.__main__ as cli

    calls = []
    monkeypatch.setattr(ajc, "reparse_insiders", lambda apply=False: (calls.append(apply), {"files": 9, "skipped_files": 1, "unreadable_files": 0, "pages_with_rows": 8,
                        "rows_seen": 100, "new_rows": 12, "stored": 12 if apply else 0, "by_ticker": {"BAYU": 10, "DSNG": 2}})[1])
    monkeypatch.setattr("vg.feedcalls.get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request to the feed")))
    assert cli.main(["reparse-insiders"]) == 0 and "12 rows not in the table yet (BAYU 10, DSNG 2)" in capsys.readouterr().out and calls == [False]
    assert cli.main(["reparse-insiders", "--apply"]) == 0 and "12 stored" in capsys.readouterr().out and calls == [False, True]


def test_the_identity_of_a_named_row_is_what_it_was_when_the_rows_already_stored_were_made():
    # 85,000 stored rows carry a hash made by the first version; if it changed, re-reading the archive would add every one of them a second time.
    import hashlib

    row = {"name": "TONNY KUSNADI", "date": "2026-03-25", "action_type": "buy", "changes_value": "+317,892", "current_value": "7,819,950", "price_formatted": "6,982"}
    old = hashlib.sha1("BBCA|2026-03-25|TONNY KUSNADI|buy|+317,892|7,819,950|6,982".encode()).hexdigest()[:20]  # noqa: S324
    assert ac.insider_row_hash("BBCA", row) == old
    assert ac.insider_row_hash("BBCA", {**row, "name": ""}) == ac.insider_row_hash("BBCA", {**row, "name": None}) == ac.insider_row_hash("BBCA", {**row, "name": "   "})
