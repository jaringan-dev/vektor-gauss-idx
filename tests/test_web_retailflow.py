"""Retail flow (retailflow.py, `/retail-flow`, the two retail boxes on `/`). No database: the loader is fed a fake cursor."""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from vg.sources.vektorgauss import RETAIL_BROKERS
from vg.web import narrative
from vg.web import retailflow as rf

DAYS = [date(2026, 10, 27) + timedelta(days=i) for i in range(21) if (date(2026, 10, 27) + timedelta(days=i)).weekday() < 5][:15]
END = DAYS[-1]
B = 1e9


def raw_row(ticker, rb, rs, val, n=15, sold=8, last=None, last_day=END, bought=None, rbv=None, rsv=None,
            px_before=None, px_now=None, chg=None, px_prev=None):
    return {"ticker": ticker, "n": n, "rb": rb, "rs": rs, "val": val, "sold_days": sold,
            "bought_days": n - sold if bought is None else bought,
            "last_net": (rb - rs) / n if last is None else last, "last_day": last_day,
            "rbv": rbv, "rsv": rsv, "px_before": px_before, "px_now": px_now, "chg": chg, "px_prev": px_prev}


def raw(*rows):
    return {"days": DAYS, "rows": list(rows)}


def test_a_stock_is_listed_by_its_retail_net_as_a_share_of_traded_value_on_the_right_side():
    v = rf.build(raw(raw_row("SELL", 10 * B, 40 * B, 300 * B),     # -30B of 300B = -10%
                     raw_row("BUYS", 60 * B, 20 * B, 400 * B),     # +40B of 400B = +10%
                     raw_row("FLAT", 50 * B, 45 * B, 500 * B)))    # +1%: below 5%, listed nowhere
    assert [r["ticker"] for r in v["sell"]] == ["SELL"] and [r["ticker"] for r in v["buy"]] == ["BUYS"]
    s = v["sell"][0]
    assert s["share"] == pytest.approx(-0.10) and s["share_t"] == "-10.0%" and s["net_t"] == "-30.0B" and s["cls"] == "neg"
    assert (s["rb_t"], s["rs_t"], s["val_t"]) == ("Rp10.0B", "Rp40.0B", "Rp300.0B")
    assert (v["n_sell"], v["n_buy"], v["n_stocks"], v["start"], v["end"], v["n_sessions"]) == (1, 1, 3, DAYS[0], END, 15)


def test_the_lists_are_sorted_strongest_first_by_share_or_by_rupiah_and_never_cut():
    rows = [raw_row("BIGC", 100 * B, 250 * B, 3000 * B),      # -150B, -5%
            raw_row("SMAL", 1 * B, 9 * B, 20 * B),            # -8B, -40%
            *[raw_row(f"T{i:03d}", 0, (6 + i) * B, 100 * B) for i in range(20)]]
    by_share = rf.build(raw(*rows), "share")
    assert by_share["sell"][0]["ticker"] == "SMAL" and by_share["n_sell"] == 22 == len(by_share["sell"])   # the full list, not 8
    by_rp = rf.build(raw(*rows))                                                      # rupiah is the default order
    assert by_rp["sell"][0]["ticker"] == "BIGC" and by_rp["sort"] == "rp"
    assert rf.build(raw(*rows), "nonsense")["sort"] == "rp"
    box = rf.boxes(by_share)
    assert len(box["sell"]) == rf.BOX_MAX and box["n_sell"] == 22                                         # the box says how many exist


def test_the_box_has_a_rupiah_view_and_a_share_view_with_a_rupiah_floor_whatever_order_the_list_was_built_in():
    """18 Nov 2026: by share alone the top of the list was Rp3-20B names; the "%" view keeps only |net| >= SHARE_BOX_FLOOR_IDR."""
    rows = [raw_row("BIGC", 100 * B, 250 * B, 3000 * B),      # -150B, -5%
            raw_row("MIDL", 0, 60 * B, 300 * B),               # -60B, -20%
            raw_row("TINY", 1 * B, 9 * B, 20 * B),             # -8B, -40%: under the floor
            raw_row("EDGE", 0, rf.SHARE_BOX_FLOOR_IDR, 10 * rf.SHARE_BOX_FLOOR_IDR)]    # exactly the floor, -10%
    for order in ("rp", "share"):
        box = rf.boxes(rf.build(raw(*rows), order))
        assert [r["ticker"] for r in box["sell"]] == ["BIGC", "MIDL", "EDGE", "TINY"]                  # the default view: rupiah, always
        assert [r["ticker"] for r in box["pct"]["sell"]] == ["MIDL", "EDGE", "BIGC"]                   # share order, TINY under the floor
        assert box["pct"]["n_sell"] == 3 and box["n_sell"] == 4 and box["pct"]["floor_t"] == "Rp20.0B"
    assert rf.boxes(rf.build(raw(raw_row("TINY", 1 * B, 9 * B, 20 * B))))["pct"] == {"sell": [], "buy": [], "n_sell": 0, "n_buy": 0, "floor_t": "Rp20.0B"}


def test_a_big_rupiah_net_is_listed_even_when_its_share_is_small_and_is_marked_so():
    """17 Nov 2026: BBCA's retail net was -Rp817B over 15 sessions but only -4.6% of its value, so the share rule alone hid it."""
    v = rf.build(raw(raw_row("BANK", 1000 * B, 1800 * B, 17000 * B),      # -800B, -4.7%: the rupiah rule
                     raw_row("BOTH", 0, 60 * B, 300 * B),                  # -60B, -20%: both rules
                     raw_row("MIDL", 100 * B, 140 * B, 2000 * B),          # -40B, -2%: neither
                     raw_row("TELK", 300 * B, 160 * B, 6500 * B)))         # +140B, +2.2%: the rupiah rule, buying side
    assert [r["ticker"] for r in v["sell"]] == ["BANK", "BOTH"] and [r["ticker"] for r in v["buy"]] == ["TELK"]
    assert [r["by"] for r in v["sell"]] == ["rupiah", "both"] and v["buy"][0]["by"] == "rupiah"
    assert rf.build(raw(raw_row("BOTH", 0, 60 * B, 300 * B), raw_row("SHRE", 0, 10 * B, 50 * B)))["sell"][1]["by"] == "share"
    assert "(Rp rule)" in "\n".join(rf.text_lines(v))


def test_thin_and_small_stocks_are_counted_but_not_listed():
    v = rf.build(raw(raw_row("THIN", 0, 50 * B, 100 * B, n=9),                 # data on 9 of 15 sessions
                     raw_row("TINY", 0, 5 * B, 10 * B),                        # Rp0.67B a session on average
                     raw_row("NONE", 0, 0, 0)))
    assert (v["sell"], v["buy"], v["thin"], v["small"]) == ([], [], 1, 2)


def test_a_short_history_lowers_the_session_requirement_and_an_empty_table_shows_nothing():
    short = {"days": DAYS[:4], "rows": [raw_row("NEWS", 0, 50 * B, 100 * B, n=4, last_day=DAYS[3])]}
    assert [r["ticker"] for r in rf.build(short)["sell"]] == ["NEWS"]
    empty = rf.build({"days": [], "rows": []})
    assert empty["end"] is None and empty["sell"] == [] and rf.text_lines(empty) == ["No broker table stored yet."]


def test_last_session_is_marked_when_the_stock_has_no_table_on_the_newest_day():
    v = rf.build(raw(raw_row("GAPS", 0, 50 * B, 100 * B, n=12, last=-2 * B, last_day=DAYS[-3])))
    r = v["sell"][0]
    assert r["last_stale"] and r["last_t"] == "-2.0B" and r["last_day"] == DAYS[-3]


class _Cur:
    def __init__(self, sessions, rows):
        self.sessions, self.rows, self.log = sessions, rows, []

    def execute(self, sql, params=None):
        self.log.append((sql, params))
        self._out = self.sessions if "SELECT DISTINCT session_date" in sql else self.rows

    def fetchall(self):
        return self._out


def test_load_takes_exchange_sessions_sums_per_stock_and_only_selects():
    from decimal import Decimal

    cur = _Cur([(d,) for d in reversed(DAYS)], [("AAAA", 15, Decimal(1), Decimal(2), Decimal(30), 9, 6, Decimal(-1), END,
                                                  Decimal(10), Decimal(20), Decimal(100), Decimal(90), Decimal("-0.1"), Decimal(95))])
    out = rf.load(cur, END)
    assert out["days"] == DAYS and out["rows"][0] == {"ticker": "AAAA", "n": 15, "rb": 1.0, "rs": 2.0, "val": 30.0, "sold_days": 9, "bought_days": 6,
                                                      "last_net": -1.0, "last_day": END, "rbv": 10.0, "rsv": 20.0,
                                                      "px_before": 100.0, "px_now": 90.0, "chg": -0.1, "px_prev": 95.0}
    (s1, p1), (s2, p2) = cur.log
    assert p1 == {"d": END, "w": rf.WINDOW} and "LIMIT %(w)s" in s1                         # sessions, not calendar days
    assert set(p2["ret"]) == set(RETAIL_BROKERS) and p2["days"] == DAYS and (p2["start"], p2["end"]) == (DAYS[0], DAYS[-1])
    assert "ln(close / prev)" in s2                                                         # chained change: a split is not a jump
    assert "raw_sha" not in s2                                                              # lineage is not a completeness flag
    assert all(s.lstrip().upper().startswith("SELECT") for s, _p in cur.log)
    assert rf.load(_Cur([], []), None) == {"days": [], "rows": []}


def test_prices_around_the_window_and_the_retail_average_prices():
    v = rf.build(raw(raw_row("SELL", 10 * B, 40 * B, 300 * B, rbv=2e6, rsv=8e6, px_before=5600, px_now=5500, chg=-0.0179, px_prev=5600),
                     raw_row("BUYS", 60 * B, 20 * B, 400 * B, rbv=30e6, rsv=10e6, px_before=1800, px_now=2100, chg=0.1667),
                     raw_row("NOPX", 0, 60 * B, 600 * B)))
    s, b = {r["ticker"]: r for r in v["sell"]}, v["buy"][0]
    assert (s["SELL"]["px_before_t"], s["SELL"]["px_now_t"]) == ("5,600", "5,500")
    assert s["SELL"]["chg_t"] == "-1.8%" and s["SELL"]["chg_cls"] == "neg"
    assert (s["SELL"]["day_t"], s["SELL"]["day_cls"]) == ("-1.8%", "neg") and s["NOPX"]["day_t"] == "n/a"   # today: 5,500 vs 5,600
    assert (s["SELL"]["avg_buy_t"], s["SELL"]["avg_sell_t"]) == ("5,000", "5,000")       # 10B / 2M shares, 40B / 8M shares
    assert s["SELL"]["vs_avg_t"] == "+10.0%" and s["SELL"]["vs_cls"] == "pos"             # selling list: now vs the retail SELL average
    assert (b["avg_buy_t"], b["avg_sell_t"], b["vs_avg_t"]) == ("2,000", "2,000", "+5.0%")  # buying list: now vs the retail BUY average
    assert (s["NOPX"]["px_before_t"], s["NOPX"]["chg_t"], s["NOPX"]["avg_sell_t"], s["NOPX"]["vs_avg_t"]) == ("n/a", "n/a", "n/a", "n/a")
    assert "BEFORE" in "\n".join(rf.text_lines(v)) and "5,600" in "\n".join(rf.text_lines(v))


def test_text_lines_print_both_sides_without_advice_words():
    v = rf.build(raw(raw_row("SELL", 10 * B, 40 * B, 300 * B), raw_row("BUYS", 60 * B, 20 * B, 400 * B)))
    text = "\n".join(rf.text_lines(v)).lower()
    assert "retail net selling (1)" in text and "retail net buying (1)" in text and "no edge after sector and momentum" in text
    assert not any(w in text for w in narrative.FORBIDDEN) and "avoid" not in text


# ---- pages -------------------------------------------------------------------------------------------------------

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from .test_web_home import _raw, client  # noqa: F401 — the screener page fixture (stubs every other database read)


def _page_raw():
    return raw(raw_row("SELL", 10 * B, 40 * B, 300 * B), raw_row("BUYS", 60 * B, 20 * B, 400 * B))


def test_retail_flow_page_lists_both_sides_with_anchors_and_states_the_test_result(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp

    webapp._ANALYSIS_CACHE.clear()
    monkeypatch.setattr(rf, "load_latest", _page_raw)
    t = client.get("/retail-flow").text
    for needle in ('id="sell"', 'id="buy"', 'href="/stock/SELL"', 'href="/stock/BUYS"', "-10.0%", "+10.0%", "Tested, no edge.", "not as a signal", "Rp300.0B",
                   'data-label="Share of value"', "Not investment advice"):
        assert needle in t, needle
    low = t.lower()
    assert not any(w in low for w in narrative.FORBIDDEN) and "avoid" not in low and "watchlist (buy" not in low
    assert 'href="?sort=share"' in t and client.get("/retail-flow?sort=share").status_code == 200


def test_retail_flow_page_shows_a_failing_database_and_an_empty_table(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp

    def boom():
        raise RuntimeError("db down")

    webapp._ANALYSIS_CACHE.clear()
    monkeypatch.setattr(rf, "load_latest", boom)
    assert "Cannot read the data" in client.get("/retail-flow").text
    webapp._ANALYSIS_CACHE.clear()
    monkeypatch.setattr(rf, "load_latest", lambda: {"days": [], "rows": []})
    assert "No broker data" in client.get("/retail-flow").text


def test_home_draws_the_two_retail_boxes_after_the_four_and_links_see_all_to_the_full_page(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp
    from vg.web import home

    webapp._HOME_CACHE.clear()
    monkeypatch.setattr(home, "load", lambda sd: {**_raw(), "retail": _page_raw(), "retail_error": None})
    t = client.get("/").text
    assert t.index("cluster-net") < t.index("cluster-foreign-buy") < t.index("cluster-foreign-sell") < t.index("cluster-retail-sell") < t.index("cluster-retail-buy")
    assert 'href="/retail-flow#sell"' in t and 'href="/retail-flow#buy"' in t and 'href="?view=agree#stocks"' not in t.split("cluster-retail")[1]
    assert "-10.0% of value" in t and "Non-retail flow" in t and "Retail net selling" in t and ">Retail flow <" in t
    assert t.count('class="foot"') == 4 and "institutions and foreign houses took the other side" in t   # the "how to read" lines
    assert "sold on 8 of 15 sessions" in t and "bought on 7 of 15 sessions" in t        # each box counts its own side
    assert "tested: no edge" in t and "Who traded, not a signal." in t                   # the 17 Nov test result, on the box too


def test_home_says_when_the_retail_boxes_could_not_be_read(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp
    from vg.web import home

    webapp._HOME_CACHE.clear()
    monkeypatch.setattr(home, "load", lambda sd: {**_raw(), "retail": None, "retail_error": "UndefinedTable"})
    t = client.get("/").text
    assert "Retail flow could not be read (UndefinedTable)" in t and "Stocks — session" in t


# ---- foreign flow boxes (foreignflow.py) ---------------------------------------------------------------------------------------

def test_foreign_boxes_use_the_same_rules_and_order_as_the_retail_boxes():
    from vg.web import foreignflow as ff

    rows = [{"ticker": "BIGB", "net": 120 * B, "val": 5000 * B, "n": 5, "chg5": 0.021, "close": 3100, "prev": 3000},  # Rp50B rule
            {"ticker": "SHRB", "net": 8 * B, "val": 100 * B, "n": 5, "chg5": -0.01},         # +8%: share rule
            {"ticker": "MIDB", "net": 3 * B, "val": 300 * B, "n": 5, "chg5": None},          # +1%, Rp3B: neither
            {"ticker": "SELL", "net": -70 * B, "val": 900 * B, "n": 5, "chg5": -0.05},
            {"ticker": "TINY", "net": -2 * B, "val": 4 * B, "n": 5, "chg5": 0.0}]           # Rp0.8B a session: too small
    v = ff.build({"days": DAYS[:5], "rows": rows})
    assert [r["ticker"] for r in v["buy"]] == ["BIGB", "SHRB"] and [r["ticker"] for r in v["sell"]] == ["SELL"]
    assert (v["n_buy"], v["n_sell"], v["n_sessions"]) == (2, 1, 5)
    assert v["buy"][0]["net_t"] == "+120.0B" and v["buy"][0]["share_t"] == "+2.4%" and v["buy"][0]["chg5_t"] == "+2.1%"
    assert (v["buy"][0]["px_t"], v["buy"][0]["day_t"], v["buy"][0]["day_cls"]) == ("3,100", "+3.3%", "pos")
    assert (v["buy"][1]["px_t"], v["buy"][1]["day_t"]) == ("n/a", "n/a")                  # no price row: shown as n/a, never a crash
    assert ff.build({"days": [], "rows": []})["buy"] == []


def test_foreign_load_reads_five_price_sessions_and_only_selects():
    from decimal import Decimal

    from vg.web import foreignflow as ff

    # the database returns the 6 latest sessions up to the session (newest first); the value is summed over the 5 BEFORE it, the days of nff_w1
    cur = _Cur([(d,) for d in reversed(DAYS[:6])], [("AAAA", Decimal(5), Decimal(100), 5, Decimal("0.01"), Decimal(110), Decimal(100), "AKUMULASI")])
    out = ff.load(cur, DAYS[5])
    assert out == {"days": DAYS[:5], "rows": [{"ticker": "AAAA", "net": 5.0, "val": 100.0, "n": 5, "chg5": 0.01, "close": 110.0, "prev": 100.0,
                                                    "quadrant": "AKUMULASI"}]}
    assert cur.log[1][1]["days"] == DAYS[:5] and DAYS[5] not in cur.log[1][1]["days"]      # the session's own value is not in the share
    assert all(s.lstrip().upper().startswith("SELECT") for s, _p in cur.log) and "nff_w1" in cur.log[1][0]


def test_the_value_window_is_the_five_sessions_before_the_session_like_nff_w1():
    """5 Dec 2026: the value was summed over the 5 latest sessions INCLUDING the session while nff_w1 covers the 5 before it, so the
    share compared two different windows (ADMF -107.7% of value on 4 Dec). Both now cover days 1-5 back."""
    from vg import engine
    from vg.web import foreignflow as ff

    src = (Path(engine.__file__)).read_text(encoding="utf-8")
    assert "c.nff_w1, c.nff_w2, c.nff_w3, c.nff_w4 = wsum(1, 5)," in src                 # if nff_w1's window moves, this must move too
    assert ff.value_days(DAYS[:6], DAYS[5]) == DAYS[:5]                                    # the session's own day is left out
    assert ff.value_days(DAYS[:5], DAYS[5]) == DAYS[:5]                                    # session not stored yet: still the 5 before
    assert ff.value_days(DAYS[:3], DAYS[3]) == DAYS[:3]                                    # short history: what there is, no padding


def test_home_shows_the_foreign_boxes_and_says_when_they_could_not_be_read(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp
    from vg.web import home

    webapp._HOME_CACHE.clear()
    fr = {"days": DAYS[:5], "rows": [{"ticker": "BIGB", "net": 120 * B, "val": 5000 * B, "n": 5, "chg5": 0.021, "close": 3100, "prev": 3000}]}
    monkeypatch.setattr(home, "load", lambda sd: {**_raw(), "retail": _page_raw(), "retail_error": None, "foreign": fr, "foreign_error": None})
    t = client.get("/").text
    assert "Foreign net buy" in t and "BIGB" in t and "+120.0B net" in t and 'href="/screener?sort=foreign_1w&amp;dir=desc"' in t
    assert '<span class="px">3,100 <span class="pos">+3.3%</span></span>' in t                 # last close + today's change on the card
    assert "No stock where the foreign net reached" in t                                   # the selling side is empty
    # 5 Dec 2026: the net is nff_w1 = the 5 sessions BEFORE the latest one (engine wsum(1, 5)); the text said "over the last 5 sessions"
    box = t.split("cluster-foreign-buy", 1)[1].split("</div>", 1)[0]
    assert "Foreign net bought in the 5 sessions before the latest one" in box
    assert "in the 5 sessions before the latest one; the flow on the latest session itself is not counted here" in t
    assert "over the last 5 sessions. A large share" not in t and "sold over the last 5 sessions" not in t
    webapp._HOME_CACHE.clear()
    monkeypatch.setattr(home, "load", lambda sd: {**_raw(), "retail": None, "retail_error": None, "foreign": None, "foreign_error": "UndefinedColumn"})
    assert "Foreign flow could not be read (UndefinedColumn)" in client.get("/").text


# ---- one stock (the stock page panel) ------------------------------------------------------------------------------------------

def test_one_stock_is_judged_by_the_same_rules_as_the_lists():
    r = raw(raw_row("BBCA", 2300 * B, 3117 * B, 17700 * B, sold=10, rbv=448e6, rsv=602e6, px_before=4900, px_now=5500, chg=0.122, px_prev=5450),
            raw_row("MIDL", 100 * B, 140 * B, 2000 * B), raw_row("THIN", 0, 50 * B, 100 * B, n=9), raw_row("TINY", 0, 5 * B, 10 * B))
    o = rf.one(r, "BBCA")
    assert o["side"] == "sell" and o["why"] is None and o["title"].startswith("Non-retail flow")
    assert o["row"]["net_t"] == "-817.0B" and o["row"]["by"] == "rupiah" and o["row"]["px_now_t"] == "5,500" and o["row"]["day_t"] == "+0.9%"
    assert rf.one(r, "MIDL")["side"] is None and "below 5% of traded value" in rf.one(r, "MIDL")["why"]
    assert "only 9 of the 15 sessions" in rf.one(r, "THIN")["why"] and "traded less than Rp1.0B" in rf.one(r, "TINY")["why"]
    assert rf.one(r, "NONE") is None and rf.one({"days": [], "rows": []}, "BBCA") is None
    assert [x["ticker"] for x in rf.build(r)["sell"]] == ["BBCA"]                       # the lists agree with the panel


def test_load_one_filters_the_query_to_one_stock():
    cur = _Cur([(d,) for d in reversed(DAYS)], [])
    rf.load(cur, None, "BBCA")
    assert cur.log[1][1]["tk"] == "BBCA" and "%(tk)s::text IS NULL OR f.ticker = %(tk)s::text" in cur.log[1][0]
    rf.load(cur, None)
    assert cur.log[3][1]["tk"] is None                                                   # the lists: no filter


def test_home_retail_boxes_carry_both_views_and_the_switch_starts_hidden_so_the_page_works_without_scripts(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp
    from vg.web import home

    webapp._HOME_CACHE.clear()
    monkeypatch.setattr(home, "load", lambda sd: {**_raw(), "retail": _page_raw(), "retail_error": None})
    t = client.get("/").text
    sell = t.split("cluster-retail-sell")[1].split("cluster-retail-buy")[0]
    assert re.search(r'<span class="rf-toggle"[^>]*\shidden>', sell)                      # the switch is hidden until home.js runs
    assert 'data-rf-view="rp"' in sell and 'data-rf-view="pct"' in sell and 'data-rf-set="pct"' in sell
    assert 'href="/retail-flow#sell"' in sell and 'href="/retail-flow?sort=share#sell"' in sell
    assert "largest share of value first (net Rp20.0B or more)" in sell and "largest rupiah first" in sell
    pct_div = sell.split('<div data-rf-view="pct" hidden>')[1]
    assert "<li" in pct_div.split("</div>")[0] or "No stock with a net of Rp20.0B or more." in pct_div.split("</div>")[0]
    assert "see all" in sell and t.count("data-rf-box") == 2


def test_the_home_script_switches_both_retail_boxes_and_survives_blocked_storage():
    js = Path("src/vg/web/static/js/home.js").read_text(encoding="utf-8")
    assert 'data-rf-box' in js and 'data-rf-set' in js and "try { localStorage" in js and "catch (e) {}" in js


def test_the_rp_percent_switch_has_a_44px_tap_target_on_touch_screens():
    css = Path("src/vg/web/static/css/home.css").read_text(encoding="utf-8")
    assert re.search(r"@media \(pointer:coarse\)\s*\{\s*\.rf-toggle button \{[^}]*min-width:44px;[^}]*min-height:44px", css)


def test_the_light_theme_has_no_pure_white_surfaces():
    """18 Nov 2026: the owner found the light theme too bright; panels and the side bar were #ffffff over a #f4f6fb page."""
    base = Path("src/vg/web/static/css/base.css").read_text(encoding="utf-8")
    light = re.search(r":root \{(.*?)\}", base, re.DOTALL).group(1)
    assert not re.search(r"--(?:panel|side|bg):\s*#fff(?:fff)?\b", light) and "rgba(255,255,255" not in light
