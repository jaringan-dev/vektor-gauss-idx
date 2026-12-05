"""Insider filings page (/insider, 5 Dec 2026): every ownership change reported by directors, commissioners and 5%+ holders, from the
IDX forms already stored. Checks the computed values and the rendered page; the database is stubbed."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from vg.web import app as webapp
from vg.web import freshness, insider

TODAY = date(2026, 12, 5)
P = insider.clean({}, TODAY)


def _r(tk="AAAA", who="BUDI SANTOSO", direction="buy", qty=1_000_000, price=500, tdate=date(2026, 12, 1), purpose="Investasi",
       insider_=True, position="Direksi", controller=False, filed=date(2026, 12, 3), no="LK/1", seq=0, vr=(0.01, 0.012), ttype="Pembelian"):
    """One disclosure_holdings row as load() returns it (17 columns, see insider._ROWS_SQL)."""
    return (no, seq, tk, filed, who, insider_, position, controller, D(str(vr[0])), D(str(vr[1])), ttype, direction,
            None if qty is None else D(qty), None if price is None else D(price), tdate, purpose, "https://idx.example/x.pdf")


def _raw(rows=None, closes=None, unparsed=0):
    return {"rows": rows if rows is not None else [], "closes": closes or {}, "unparsed": unparsed}


# ---- clean ------------------------------------------------------------------------------------------------------------------------

def test_the_default_range_is_the_last_30_days_and_bad_values_fall_back():
    assert (P["from"], P["to"]) == (TODAY - timedelta(days=30), TODAY) and P["market"] == 1 and P["sort"] == "date"
    p = insider.clean({"from": "2026-12-04", "to": "2026-11-01", "ticker": "bbca", "action": "steal", "role": "x", "sort": "?",
                       "page": "-3", "name": "  budi   santoso ", "market": "0"}, TODAY)
    assert (p["from"], p["to"]) == (date(2026, 11, 1), date(2026, 12, 4))              # an inverted range is put in order
    assert p["ticker"] == "BBCA" and p["action"] == "" and p["role"] == "" and p["sort"] == "date" and p["page"] == 1
    assert p["name"] == "BUDI SANTOSO" and p["market"] == 0
    assert insider.clean({"ticker": "BB'; --"}, TODAY)["ticker"] == "" and insider.clean({"to": "2030-01-01"}, TODAY)["to"] == TODAY
    wide = insider.clean({"from": "2019-01-01"}, TODAY)
    assert (wide["to"] - wide["from"]).days == insider.MAX_DAYS


def test_page_links_keep_the_filters_and_leave_the_defaults_out():
    assert insider.query(P) == "?"
    p = insider.clean({"ticker": "BBCA", "sort": "value", "page": "2"}, TODAY)
    assert insider.query(p, page=3) == "?ticker=BBCA&sort=value&page=3"
    assert insider.query(p, market=0) == "?ticker=BBCA&market=0&sort=value"           # changing a filter returns to page 1


# ---- the numbers ------------------------------------------------------------------------------------------------------------------

def test_the_value_is_shares_times_the_form_price_else_the_close_marked_as_an_estimate_else_nothing():
    form = insider.row_view(_r(qty=1_000_000, price=500), {})
    assert form["value"] == 500_000_000 and not form["estimated"] and form["value_t"] == "Rp500 million"
    est = insider.row_view(_r(price=None), {("AAAA", date(2026, 12, 1)): D(480)})
    assert est["value"] == 480_000_000 and est["estimated"]
    assert insider.row_view(_r(price=None), {})["value"] is None and insider.row_view(_r(price=None), {})["value_t"] == "—"   # never guessed
    unread = insider.row_view(_r(qty=None, direction=None), {})
    assert unread["unread"] and unread["value"] is None and unread["action_word"] == "Not read"
    r = insider.row_view(_r(vr=(0.01, 0.012)), {})
    assert r["holding"] == "1.00% → 1.20%" and r["change_t"] == "+0.20 pts" and r["role"] == "Director"


def test_repo_rows_are_hidden_by_default_counted_and_listed_when_asked():
    rows = [_r(tk="REPO", purpose="PENEMPATAN REPO", qty=300_000_000, price=650), _r(tk="BUYS", qty=1_000_000, price=500)]
    v = insider.build_view(_raw(rows), P)
    assert [r["ticker"] for r in v["rows"]] == ["BUYS"] and v["n_hidden"] == 1 and v["reasons"] == [("repo / financing", 1)]
    allv = insider.build_view(_raw(rows), {**P, "market": 0})
    assert {r["ticker"] for r in allv["rows"]} == {"REPO", "BUYS"}


def test_ranking_by_value_never_puts_a_non_market_row_first_and_rows_without_value_go_last():
    rows = [_r(tk="REPO", purpose="Pencairan repo", qty=300_000_000, price=650), _r(tk="NOVL", price=None),
            _r(tk="SMAL", qty=1_000, price=500), _r(tk="BIGG", qty=10_000_000, price=500)]
    v = insider.build_view(_raw(rows), {**P, "market": 0, "sort": "value"})
    assert [r["ticker"] for r in v["rows"]] == ["BIGG", "SMAL", "NOVL", "REPO"]


def test_the_stock_summary_counts_market_rows_only():
    rows = [_r(tk="AAAA", qty=1_000_000, price=500), _r(tk="AAAA", direction="sell", qty=2_000_000, price=500),
            _r(tk="AAAA", purpose="hibah", qty=9_000_000_000, price=500), _r(tk="AAAA", qty=None, direction=None), _r(tk="BBBB", price=None)]
    s = {x["ticker"]: x for x in insider.build_view(_raw(rows), P)["stocks"]}
    assert (s["AAAA"]["buy_n"], s["AAAA"]["sell_n"], s["AAAA"]["buy_v"], s["AAAA"]["sell_v"]) == (1, 1, 500_000_000, 1_000_000_000)
    assert s["BBBB"]["buy_n"] == 1 and s["BBBB"]["no_value"] == 1 and s["BBBB"]["buy_v"] == 0       # counted, adds no value


def test_filters_by_action_and_reporter():
    rows = [_r(tk="DIRK"), _r(tk="HOLD", insider_=False, position="Alamat Identitas : Tidak ditampilkan"),
            _r(tk="CTRL", insider_=False, controller=True, direction="sell")]
    pick = lambda **k: [r["ticker"] for r in insider.build_view(_raw(rows), {**P, **k})["rows"]]   # noqa: E731
    assert pick(role="insider") == ["DIRK"] and pick(role="holder") == ["HOLD", "CTRL"] and pick(role="controller") == ["CTRL"]
    assert pick(action="sell") == ["CTRL"]


def test_a_range_before_full_collection_says_it_undercounts():
    assert insider.build_view(_raw(), P)["partial"] is False
    assert insider.build_view(_raw(), insider.clean({"from": "2026-03-01"}, TODAY))["partial"] is True


class _Cur:
    def __init__(self):
        self.sql = []

    def execute(self, sql, args=None):
        self.sql.append((sql, args))

    def fetchall(self):
        return [_r(price=None)] if "FROM disclosure_holdings h JOIN" in self.sql[-1][0] else [("AAAA", date(2026, 12, 1), D(480))]

    def fetchone(self):
        return (2,)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Conn:
    def __init__(self, cur):
        self.cur = cur

    def cursor(self):
        return self.cur

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_load_reads_the_stored_forms_only_and_narrows_by_stock_and_exact_name(monkeypatch):
    import vg.db

    cur = _Cur()
    monkeypatch.setattr(vg.db, "connect", lambda: _Conn(cur))
    raw = insider.load(insider.clean({"ticker": "AAAA", "name": "budi santoso"}, TODAY))
    assert all(q.lstrip().upper().startswith("SELECT") for q, _ in cur.sql)
    main, args = cur.sql[0]
    assert "h.ticker = %s" in main and "upper(btrim(h.reporter_name)) = %s" in main and args[2:] == ["AAAA", "BUDI SANTOSO"]
    assert "insider_trades" not in " ".join(q for q, _ in cur.sql)                     # the feed's list is not a source here
    assert raw["closes"] == {("AAAA", date(2026, 12, 1)): D(480)} and raw["unparsed"] == 0   # a name search has no filing count


# ---- the page ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(monkeypatch):
    days = [TODAY - timedelta(days=i) for i in range(30) if (TODAY - timedelta(days=i)).weekday() < 5]
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=TODAY, eod_date=days[0], price_counts={d: 962 for d in days}, broker_counts={d: 190 for d in days}, ksei_month_end=date(2026, 10, 31)))
    webapp._STRIP_CACHE.clear()
    webapp._INSIDER_CACHE.clear()
    return TestClient(webapp.app)


def test_the_page_lists_the_forms_hides_repo_and_links_each_name_and_form(client, monkeypatch):
    rows = [_r(tk="REPO", who="SAMUEL SEKURITAS INDONESIA", purpose="PENEMPATAN REPO", qty=300_000_000, price=650, insider_=False),
            _r(tk="BUYS", who="Budi  Santoso")]
    monkeypatch.setattr(insider, "load", lambda p: _raw(rows, unparsed=1))
    t = client.get("/insider").text
    main = t.split('<main id="main"', 1)[1].split("</main>", 1)[0]
    assert "1 of them are not market trades (repo / financing: 1)" in main and "show them" in main
    table = main.split('aria-label="Reported insider and 5%+ holder transactions"', 1)[1]
    assert "/stock/BUYS" in table and "/stock/REPO" not in table and "https://idx.example/x.pdf" in table
    assert 'href="/insider?name=BUDI%20SANTOSO' in table and "1 filing in this range has no rows read" in main
    assert 'aria-current="page"' in t.split('href="/insider"', 1)[1][:200] or 'href="/insider" aria-current="page"' in t
    for word in ("you should", "buy now", "recommended", "will rise"):
        assert word not in main.lower(), word
    shown = client.get("/insider?market=0").text
    assert "not a market trade: repo / financing" in shown and "hide them" in shown


def test_the_page_survives_a_dead_database(client, monkeypatch):
    def boom(p):
        raise RuntimeError("db down")

    monkeypatch.setattr(insider, "load", boom)
    r = client.get("/insider")
    assert r.status_code == 200 and "Cannot read the data" in r.text and "db down" in r.text

