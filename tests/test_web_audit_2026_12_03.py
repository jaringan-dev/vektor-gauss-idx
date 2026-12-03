"""Fixes from the page-by-page audit of 3 Dec 2026: values on the live site that were wrong or misleading. Each test checks the computed
value or the rendered text and fails on the code before the fix."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from vg.web import charts, company, fmt, market, movers, runlog, upcoming


# ---- negative zero: "-0.00%" on /indices, /seasonality, /retail-flow, /research, and "certain: between -0.0% and -0.0%" ----------------

def test_a_value_that_rounds_to_zero_carries_no_sign():
    assert fmt.pct(-0.00001) == "0.00%" and fmt.pct(0.0) == "0.00%" and fmt.pct(0.00001) == "0.00%"
    assert fmt.pct(-0.0123) == "-1.23%" and fmt.pct(0.0123) == "+1.23%"
    assert fmt.signed(-0.004, 2) == "0.00" and fmt.signed(-0.006, 2) == "-0.01"
    assert fmt.idr(0) == "0" and fmt.idr(-1e3) == "-1000" and fmt.idr(-20e9) == "-20.0B" and fmt.idr(-0.4) == "0"


def test_a_tiny_certain_day_is_written_with_enough_decimals_to_be_true():
    y = lambda v: 100 - v * 1000                                                    # noqa: E731  any monotone scale will do
    _svg, _cut = charts._day_marks(10, 4, y, -0.0004, -0.0001, 0.05, "3 Dec")
    assert "-0.0%" not in _svg and "at least 0.0%" not in _svg
    assert "between -0.040% and -0.010%" in _svg and "at least 0.010% sold" in _svg
    big, _ = charts._day_marks(10, 4, y, 0.02, 0.05, 0.05, "3 Dec")
    assert "between +2.0% and +5.0%" in big                                         # ordinary days keep one decimal


# ---- /market: the Composite close of 2 Dec was shown as the close of 3 Dec ------------------------------------------------------------

def _market_raw(composite):
    return {"session": date(2026, 12, 3), "rows": [], "composite": composite, "filings": [], "halts": [], "upcoming": [], "recent": [], "hsc": []}


def test_the_market_view_marks_an_index_close_from_an_earlier_day():
    stale = market.build_view(_market_raw([(date(2026, 12, 2), 5434.58), (date(2026, 12, 1), 5476.0)]))
    assert stale["comp"]["stale"] is True and stale["comp"]["date"] == date(2026, 12, 2)
    fresh = market.build_view(_market_raw([(date(2026, 12, 3), 5400.0), (date(2026, 12, 2), 5434.58)]))
    assert fresh["comp"]["stale"] is False


# ---- dividends listed with 0 rupiah (AADI, ADRO) ---------------------------------------------------------------------------------

def test_a_cash_dividend_of_zero_is_not_shown_as_rp_0_per_share():
    assert fmt.corp_detail("cash_dividend", None, "0") == "No rupiah amount in the schedule"
    assert fmt.corp_detail("cash_dividend", None, "55") == "Rp 55 per share"


def test_the_front_page_names_the_dividends_without_an_amount_instead_of_miscounting_them():
    raw = {"actions": [("BBCA", date(2026, 12, 3), None, "cash_dividend", None, "55"),
                       ("AADI", date(2026, 12, 7), None, "cash_dividend", None, "0"),
                       ("ADRO", date(2026, 12, 10), None, "cash_dividend", None, None)],
           "closes": {"BBCA": 6000.0, "AADI": 10675.0, "ADRO": 2000.0}}
    v = upcoming.build(raw, date(2026, 12, 1))
    assert [r["ticker"] for r in v["dividends"]] == ["BBCA"] and v["no_amount"] == ["AADI", "ADRO"]


# ---- /movers feed block -----------------------------------------------------------------------------------------------------------

def test_the_feed_block_writes_a_unit_on_small_values_and_says_what_the_figure_is():
    feed = {"movers_day": date(2026, 12, 3), "mcap": [], "screener": [],
            "movers": [("value", "top", 1, "BBCA", 5950, -3.24, 1.5e12), ("freq", "top", 1, "SMCB", 900, 0.0, 300_000),
                       ("lot", "top", 1, "BUMI", 150, 1.0, 76.7e9)]}
    v = movers.feed_view(feed)
    by = {x["title"]: x for x in v["lists"]}
    assert by["Top frequency"]["rows"][0]["value"] == "Rp300,000"                   # was a bare "300000"
    assert by["Top value"]["rows"][0]["value"] == "Rp1.5T" and by["Top volume (lots)"]["rows"][0]["value"] == "Rp76.7B"
    assert by["Top frequency"]["ranked_by"] == "number of trades" and by["Top volume (lots)"]["ranked_by"] == "lots"
    assert by["Top value"]["ranked_by"] is None


# ---- /health run log ---------------------------------------------------------------------------------------------------------------

def test_a_run_without_a_recorded_start_has_no_run_time_rather_than_zero_seconds():
    t = datetime(2026, 12, 3, 11, 46, tzinfo=UTC)
    v = runlog.view([("collect_index", date(2026, 12, 3), "blocked", 0, "source refused x4", t, t),
                     ("collect_price", date(2026, 12, 3), "ok", 945, None, t, t + timedelta(seconds=75))])
    took = {r["phase"]: r["took"] for r in v["rows"]}
    assert took == {"collect_index": "—", "collect_price": "1 min 15 s"} and v["problems"] == 1


def test_the_run_log_query_keeps_older_problem_runs_of_the_last_day(monkeypatch):
    seen = {}

    class Cur:
        def execute(self, sql, params):
            seen["sql"], seen["params"] = sql, params

        def fetchall(self):
            return []

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Conn(Cur):
        def cursor(self):
            return Cur()

    import vg.db
    monkeypatch.setattr(vg.db, "connect", lambda: Conn())
    runlog.load(80)
    assert "status <> ALL" in seen["sql"] and seen["params"] == (80, list(runlog.OK_STATUSES), runlog.PROBLEM_HOURS)


# ---- stock page --------------------------------------------------------------------------------------------------------------------

def test_a_classification_level_the_feed_repeats_is_shown_once():
    p = company.profile_view((date(2026, 11, 1), "Keuangan", "Bank", "Bank", "Bank", "Utama", "Normal"), None)
    assert p["classification"] == ["Keuangan", "Bank"]
    q = company.profile_view((date(2026, 11, 1), "Energi", "Minyak", "Batu Bara", "", "Utama", None), None)
    assert q["classification"] == ["Energi", "Minyak", "Batu Bara"]


def test_insider_columns_the_feed_never_fills_are_named_and_left_out():
    rows = [(date(2026, 11, 20), "A", "buy", "indonesia", 1000, 5000, 1.2, None, None, None),
            (date(2026, 11, 19), "B", "sell", "indonesia", -500, 4000, 1.0, 3500, None, None)]
    v = company.insiders_view(rows)
    assert v["cols"] == {"role": False, "price": True, "broker": False} and v["missing"] == ["role", "broker"]


# ---- /health LBRE ------------------------------------------------------------------------------------------------------------------

def test_an_end_of_day_pause_that_was_never_resumed_is_called_a_stop():
    from vg.web import lbreprogress as lp
    wib = __import__("datetime").timezone(timedelta(hours=7))
    log = ("2026-11-27T18:40:00+07:00 LBRE backfill start: 2023-07-01 .. 2026-03-31, delay 1.5s, daily cap 7000, log x\n"
           "2026-11-27T18:44:00+07:00 STOP: the EOD window starts at 19:00; stopping before it\n")
    db = {"months": [(date(2026, 4, 1), 888, 883)], "recent": 0, "hour": 0, "last_fetch": datetime(2026, 11, 27, 18, 43, tzinfo=wib)}
    late = lp.view(db, {"done": None, "count": None, "log": log}, datetime(2026, 12, 3, 21, 0, tzinfo=wib))
    assert late["state"] == "stopped" and "not started again since" in late["why"] and "paused" not in late["why"]
    soon = lp.view(db, {"done": None, "count": None, "log": log}, datetime(2026, 11, 27, 20, 0, tzinfo=wib))
    assert soon["why"].startswith("paused for the end-of-day window")


@pytest.mark.parametrize("code", ["IDXLQ45LCL", "MBX", "DBX", "ABX", "IDXESGL"])
def test_index_codes_found_without_a_name_now_have_one(code):
    from vg.web import indices
    assert indices.NAMES.get(code)
    assert "IDXCMDTY20" not in indices.NAMES                                        # left as a bare code until its meaning is confirmed


def test_the_monthly_edge_chart_on_track_record_writes_a_near_zero_month_without_a_sign():
    # Found after the deploy of 3 Dec 2026: /track-record still said "Feb 2026: -0.00% (n 3,225)" (charts.sparkline had its own format).
    pts = [(date(2026, 1, 1), 3821, -0.0059), (date(2026, 2, 1), 3225, -0.00001), (date(2026, 3, 1), 2892, 0.004)]
    svg = charts.sparkline(pts, y_max=0.02, small_n=30, uid="t")
    assert "-0.00%" not in svg and "Feb 2026: 0.00% (n 3,225)" in svg and "Jan 2026 -0.59% (n 3,821)" in svg and "Mar 2026 +0.40%" in svg


# ---- 4 Dec 2026: crowdfunding codes, folded filings, labels ------------------------------------------------------------------------

class _SqlCur:
    def __init__(self, seen):
        self.seen = seen

    def execute(self, sql, params=None):
        self.seen.append(sql)

    def fetchall(self):
        return []

    def fetchone(self):
        return (None,)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _SqlConn(_SqlCur):
    def cursor(self):
        return _SqlCur(self.seen)


def test_schedule_queries_keep_only_codes_the_exchange_has_priced(monkeypatch):
    # GGSGECF (PT Generasi Sejahtera Gizi, equity crowdfunding) was shown on /market as a 3 Dec dividend: KSEI's schedule also lists
    # crowdfunding issuers and funds that never trade on the exchange.
    import vg.db
    from vg.web import tradingcal
    seen: list[str] = []
    monkeypatch.setattr(vg.db, "connect", lambda: _SqlConn(seen))
    monkeypatch.setattr(movers, "load", lambda want=None: {"session_date": date(2026, 12, 3), "rows": []})
    market.load()
    upcoming.load(date(2026, 12, 3))
    tradingcal.load(date(2026, 12, 1))
    ca = [s for s in seen if "FROM corp_actions" in s]
    assert len(ca) == 4 and all(tradingcal.listed_only() in s for s in ca)
    assert tradingcal.listed_only() == "EXISTS (SELECT 1 FROM price_bars pb_l WHERE pb_l.ticker = corp_actions.ticker)"   # a bare "ticker" binds to pb_l


def test_filings_from_one_party_on_one_day_are_folded_into_one_line_with_a_count():
    d = date(2026, 12, 3)
    rows = [("INPS", d, "LAPORAN KEPEMILIKAN", "GRAHA INTI GUNA PERSADA")] * 10 + [("BBCA", d, "LAPORAN", "FUND X"), ("INPS", date(2026, 12, 2), "LAPORAN", "GRAHA INTI GUNA PERSADA")]
    g = market.group_filings(rows)
    assert [(r["ticker"], r["date"], r["n"]) for r in g] == [("INPS", d, 10), ("BBCA", d, 1), ("INPS", date(2026, 12, 2), 1)]


def test_the_old_one_sided_domicile_tags_say_so_in_their_name():
    from vg.web import glossary
    assert glossary.TAGS["BROKER-DOMISILI-KONFIRM"].name.endswith("(old one-sided measure)")
    assert glossary.TAGS["BROKER-DOMISILI-DIVERGEN"].name.endswith("(old one-sided measure)")
    assert glossary.TAGS["BROKER2-DOMISILI-KONFIRM"].name == "Two foreign measures agree (certain)"


def test_the_folded_filing_line_uses_the_count_from_the_whole_table_not_from_the_short_list():
    # 4 Dec 2026: /market said "GRAHA INTI GUNA PERSADA (7 filings that day)": 7 of INPS's 10 filings fell inside the newest-20 list.
    d = date(2026, 12, 3)
    rows = [("INPS", d, "LAPORAN KEPEMILIKAN", "GRAHA INTI GUNA PERSADA", 10)] * 7 + [("BBCA", d, "LAPORAN", " ", 1)]
    g = market.group_filings(rows)
    assert [(r["ticker"], r["n"]) for r in g] == [("INPS", 10), ("BBCA", 1)]
    assert market._party("LAPORAN", " ") == "LAPORAN" and market._party("x", "Fund Y ") == "FUND Y"     # blank party: the title, as in the SQL


def test_the_market_filings_query_counts_over_the_whole_table(monkeypatch):
    import vg.db
    seen: list[str] = []
    monkeypatch.setattr(vg.db, "connect", lambda: _SqlConn(seen))
    monkeypatch.setattr(movers, "load", lambda want=None: {"session_date": date(2026, 12, 3), "rows": []})
    market.load()
    q = next(s for s in seen if "FROM disclosure_filings f" in s)
    assert "SELECT count(*) FROM disclosure_filings g WHERE g.ticker = f.ticker AND g.filed_date = f.filed_date" in q
    assert market._PARTY_SQL.format(t="g") in q and market._PARTY_SQL.format(t="f") in q


def test_an_old_domicile_tag_is_hidden_whenever_a_v2_domicile_tag_fires_whatever_its_answer():
    from vg.web import glossary
    # TLKM, 3 Dec 2026: "disagree (old)" and "agree (certain)" side by side
    assert glossary.collapse_tags(["BROKER-DOMISILI-DIVERGEN", "BROKER2-DOMISILI-KONFIRM", "MARKUP"]) == ["BROKER2-DOMISILI-KONFIRM", "MARKUP"]
    assert glossary.collapse_tags(["BROKER-DOMISILI-KONFIRM", "BROKER2-DOMISILI-DIVERGEN"]) == ["BROKER2-DOMISILI-DIVERGEN"]
    assert glossary.collapse_tags(["BROKER-DOMISILI-KONFIRM", "FOREIGN-INST"]) == ["BROKER-DOMISILI-KONFIRM", "FOREIGN-INST"]   # no v2: kept
    assert glossary.collapse_tags(["BROKER-ASING-AKUM", "BROKER2-DOMISILI-KONFIRM"]) == ["BROKER-ASING-AKUM", "BROKER2-DOMISILI-KONFIRM"]

