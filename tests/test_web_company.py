"""The company panels of /stock/{ticker}: profile lines, financial statements, insider transactions (src/vg/web/company.py).

Views are pure and tested with rows as the loader returns them; the page is rendered through the app with the loader stubbed, so what is asserted is
the HTML a visitor gets (panels present or absent, no advice wording), not the source text of the template."""

from __future__ import annotations

from datetime import date, datetime

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import company  # noqa: E402
from vg.web.narrative import FORBIDDEN  # noqa: E402

from .test_web_stock import _raw, _with_zones, client  # noqa: E402,F401  (the page tests' own minimal stock and app client)

STMT_Q1 = {"pendapatan_dan_beban_operasional": {"pendapatan_bunga": 24592248000000, "beban_bunga": -7829473000000}, "laba_rugi": 12100000000000, "note": "x"}
STMT_Q4 = {"pendapatan_dan_beban_operasional": {"pendapatan_bunga": 23000000000000}, "laba_rugi": -5000000}
BAL_Q1 = {"aset": {"aset": 1_500_000_000_000_000}, "liabilitas_dan_ekuitas": {"ekuitas": {"ekuitas": 350_000_000_000_000}}}
STAMP = datetime(2026, 11, 20, 9, 0)


def fin_rows():
    return [("INCOME_STATEMENT", 2026, 1, "Q1 2026", STMT_Q1, STAMP), ("INCOME_STATEMENT", 2025, 4, "Q4 2025", STMT_Q4, STAMP),
            ("BALANCE_SHEET", 2026, 1, "Q1 2026", BAL_Q1, STAMP)]


def test_rupiah_uses_the_unit_a_reader_expects():
    assert company.rupiah(24_592_248_000_000) == "24.59T" and company.rupiah(7_800_000_000) == "7.8B" and company.rupiah(340_000_000) == "340M"
    assert company.rupiah(-1_200) == "-1,200" and company.rupiah(None) == "—" and company.rupiah(-5_000_000) == "-5M"


def test_accounts_are_flattened_in_order_and_non_numbers_are_dropped():
    flat = company.flatten(STMT_Q1)
    assert [(p, n) for p, n, _v in flat] == [("pendapatan_dan_beban_operasional / pendapatan_bunga", "pendapatan_bunga"),
                                              ("pendapatan_dan_beban_operasional / beban_bunga", "beban_bunga"), ("laba_rugi", "laba_rugi")]
    assert company.pretty("pendapatan_dan_beban_operasional / beban_bunga") == "Pendapatan dan beban operasional / beban bunga"


def test_the_short_table_picks_an_account_only_when_its_own_name_matches_whole():
    v = company.financials_view(fin_rows())
    assert v["periods"] == ["Q1 2026", "Q4 2025"]
    by = {r["label"]: r for r in v["short"]}
    assert by["Profit for the period"]["cells"] == ["12.10T", "-5M"] and by["Profit for the period"]["negative"] == [False, True]
    assert by["Total assets"]["cells"] == ["1,500.00T", "—"] and by["Total equity"]["cells"] == ["350.00T", "—"]
    assert "Revenue" not in by and "Operating cash flow" not in by                      # not in the data: no row, never a guess
    # the account names read from real statements (BBCA, TLKM, BFIN, Q3 2026) and the one that must NOT be taken for them
    pats = {label: pat for label, _st, pat in company.HEADLINE}
    assert pats["Operating cash flow"].match("arus_kas_bersih_yang_diperoleh_dari_digunakan_untuk_aktivitas_operasi")
    assert pats["Revenue"].match("penjualan_dan_pendapatan_usaha") and not pats["Revenue"].match("pendapatan_lainnya")
    assert not pats["Profit for the period"].match("laba_rugi_per_saham_dasar_dari_operasi_yang_dilanjutkan")
    assert not pats["Profit for the period"].match("laba_rugi_komprehensif") and not pats["Total assets"].match("aset_lancar")


def test_the_full_statements_show_the_newest_period_of_each_type_with_every_numeric_account():
    v = company.financials_view(fin_rows())
    assert [s["title"] for s in v["full"]] == ["Income statement", "Balance sheet"]
    inc = v["full"][0]
    assert inc["period"] == "Q1 2026" and inc["n"] == 3 and inc["accounts"][1] == {"name": "Pendapatan dan beban operasional / beban bunga", "value": "-7.83T", "negative": True}
    assert v["stored"] == "2026-11-20" and v["types"] == ["Income statement", "Balance sheet"]
    assert company.financials_view([]) is None and company.financials_view(None) is None


def test_the_profile_lines_and_market_cap():
    v = company.profile_view((date(2026, 10, 3), "Financials", "Banks", "Commercial Banks", None, "Main", "Listed"),
                             (date(2026, 9, 25), 6250, 122042299500, 762764371875000, 0.000733))
    assert v["classification"] == ["Financials", "Banks", "Commercial Banks"] and v["board"] == "Main" and v["profile_on"] == "2026-10-03"
    assert v["mcap"] == {"day": "2026-09-25", "market_cap": "762.76T", "shares": "122,042,299,500", "turnover": "0.073%", "close": "6,250"}
    assert company.profile_view(None, None) is None and company.profile_view(None, (date(2026, 9, 25), None, None, None, None))["mcap"]["market_cap"] == "—"


def insider_rows():
    return [(date(2026, 3, 25), "TONNY KUSNADI", "buy", "local", 317892, 7819950, 0.0063, 6982, None, ["KOMISARIS"]),
            (date(2026, 3, 20), "A DIRECTOR", "sell", None, -1000, 5000, None, 7000, "YP", [])]


def test_insider_rows_use_plain_words_and_keep_the_feeds_units():
    v = company.insiders_view(insider_rows(), 2, (85, 6, 1, False))
    assert v["shown"] == 2 and v["loaded"] == 2 and v["feed_total"] == 85
    a, b = v["rows"]
    assert (a["action"], a["role"], a["nationality"], a["change"], a["change_c"], a["after"], a["after_pct"], a["price"], a["broker"]) == \
        ("Bought", "Komisaris", "Local", "+317,892", "pos", "7,819,950", "0.0063", "6,982", "—")
    assert (b["action"], b["role"], b["change"], b["change_c"], b["after_pct"], b["broker"]) == ("Sold", "—", "-1,000", "neg", "—", "YP")
    assert company.insiders_view([], 0) is None


def test_the_headline_says_how_much_of_the_feeds_list_is_loaded():
    rows = insider_rows()
    v = company.insiders_view(rows, 2, (85, 6, 1, False))                         # page 1 of 6 read: the page is not the history
    assert v["partial"] is True and v["headline"] == "showing the 2 newest · 2 of 85 rows in the feed loaded"
    v = company.insiders_view(rows, 2, (2, 1, 1, True))                           # everything the feed has is stored
    assert v["partial"] is False and v["headline"] == "2 rows"
    v = company.insiders_view(rows, 40, (40, 3, 3, True))                         # more stored than shown
    assert v["partial"] is False and v["headline"] == "showing the 2 newest of 40"
    v = company.insiders_view(rows, 2, None)                                      # no read state (a stock loaded some other way): nothing is claimed
    assert v["partial"] is False and v["feed_total"] is None and v["headline"] == "2 rows"


def test_every_action_type_the_feed_uses_has_words_and_only_market_trades_are_called_trades():
    for key, word in (("buy", "Bought"), ("sell", "Sold"), ("cross", "Cross"), ("right_issue", "Rights issue"), ("warrant_exercise", "Warrant exercise"),
                      ("stock_split", "Stock split"), ("mesop_option", "MESOP option"), ("bond_conversion", "Bond conversion")):
        assert company.action_word(key) == word
    assert company.action_word("some_new_kind") == "Some new kind" and company.action_word(None) == "—" and company.action_word(" BUY ") == "Bought"
    rows = [(date(2026, 3, 25), "A", "right_issue", "local", 100, 1100, 0.1, 500, None, []), (date(2026, 3, 24), "B", "buy", "local", 5, 55, 0.1, 500, None, [])]
    v = company.insiders_view(rows, 2, (2, 1, 1, True))
    assert [(r["action"], r["market"]) for r in v["rows"]] == [("Rights issue", False), ("Bought", True)] and v["any_other"] is True
    assert company.insiders_view(insider_rows(), 2, (2, 1, 1, True))["any_other"] is False


class _Cur:
    def __init__(self, fail_on=()):
        self.fail_on, self.sql, self._rows = fail_on, [], []

    def execute(self, sql, params=None):
        self.sql.append(sql)
        if any(k in sql for k in self.fail_on):
            raise RuntimeError('relation "x" does not exist')

    def fetchone(self):
        return None

    def fetchall(self):
        return []


def test_a_table_that_does_not_exist_yet_hides_its_panel_and_rolls_back_to_its_savepoint():
    cur = _Cur(fail_on=("FROM financial_statements", "FROM insider_trades", "FROM insider_fetch_state"))
    raw = company.load(cur, "BBCA")
    assert raw["fin"] == [] and raw["insiders"] == [] and raw["insider_total"] == 0 and raw["insider_state"] is None
    assert any(s.startswith("ROLLBACK TO SAVEPOINT co_fin") for s in cur.sql) and any(s.startswith("ROLLBACK TO SAVEPOINT co_ins") for s in cur.sql)
    assert company.build(raw) == {"profile": None, "financials": None, "insiders": None}


# ---- the rendered page ----------------------------------------------------------------------------------------------------------

def _render(client, monkeypatch, raw_company):
    from vg.web import stock as stockmod

    base = _with_zones(_raw())
    base["company"] = raw_company
    monkeypatch.setattr(stockmod, "load", lambda t: base if t == "BBCA" else None)
    return client.get("/stock/bbca?capital=100&risk_pct=1")


def test_the_page_shows_the_company_panels_when_the_tables_have_rows(client, monkeypatch):
    raw = {"profile": (date(2026, 10, 3), "Financials", "Banks", None, None, "Main", "Listed"),
           "market_cap": (date(2026, 9, 25), 6250, 122042299500, 762764371875000, 0.000733),
           "fin": fin_rows(), "insiders": insider_rows() + [(date(2026, 3, 1), "A COMPANY", "right_issue", None, 10, 20, None, None, None, [])],
           "insider_total": 3, "insider_state": (85, 6, 1, False)}
    r = _render(client, monkeypatch, raw)
    assert r.status_code == 200
    html = r.text
    assert 'id="financials"' in html and 'id="insider-feed"' in html
    assert "Financials › Banks" in html and "762.76T" in html and "Q1 2026" in html and "Not tested" in html
    assert "TONNY KUSNADI" in html and "Bought" in html and "showing the 3 newest · 3 of 85 rows in the feed loaded" in html
    assert "not loaded yet" in html and "Rights issue" in html and "not a market trade" in html and "depositary bank" in html
    panels = html[html.index('id="financials"'):html.index('id="holders1pct"')] if 'id="holders1pct"' in html else html[html.index('id="financials"'):]
    assert not [w for w in FORBIDDEN if w in panels.lower()]


def test_the_page_has_no_company_panels_without_rows(client, monkeypatch):
    r = _render(client, monkeypatch, {"profile": None, "market_cap": None, "fin": [], "insiders": [], "insider_total": 0})
    assert r.status_code == 200 and 'id="financials"' not in r.text and 'id="insider-feed"' not in r.text


def test_unnamed_insider_rows_are_flagged_so_the_page_can_say_so():
    rows = [(date(2023, 8, 10), "(no name given)", "sell", None, -35100, 1000, None, 250, None, []),
            (date(2023, 8, 9), "A PERSON", "buy", None, 5, 55, None, 250, None, [])]
    v = company.insiders_view(rows, 2, (2, 1, 1, True))
    assert v["any_unnamed"] is True and v["rows"][0]["name"] == "(no name given)"
    assert company.insiders_view(insider_rows(), 2, (2, 1, 1, True))["any_unnamed"] is False


def test_the_page_says_some_rows_come_without_a_name(client, monkeypatch):  # noqa: F811
    raw = {"profile": None, "market_cap": None, "fin": [], "insider_total": 2, "insider_state": (2, 1, 1, True),
           "insiders": [(date(2023, 8, 10), "(no name given)", "sell", None, -35100, 1000, None, 250, None, []),
                        (date(2023, 8, 9), "A PERSON", "buy", None, 5, 55, None, 250, None, [])]}
    r = _render(client, monkeypatch, raw)
    assert r.status_code == 200 and 'id="insider-feed"' in r.text
    assert "(no name given)" in r.text and "Some rows come from the feed without a name" in r.text
    raw["insiders"] = raw["insiders"][1:]
    assert "Some rows come from the feed without a name" not in _render(client, monkeypatch, raw).text
