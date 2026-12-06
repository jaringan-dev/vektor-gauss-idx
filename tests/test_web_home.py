"""Home screener (`/`) and the top navigation bar. Pure functions are tested directly; the routes run with the database stubbed."""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from vg.web import app as webapp
from vg.web import freshness, glossary, home
from ._assets import inline_assets  # noqa: E402

SD = date(2026, 11, 5)


def _raw_row(ticker, tags="", bpi=None, overlap=None, ratio=None, cov=None, value=10_000_000_000, close=1000.0, prev=990.0, haka=None):
    return {"ticker": ticker, "close": close, "prev": prev, "value": value, "quadrant": "AKUMULASI", "bpi3": bpi,
            "bpi_overlap3": overlap, "aggr_ratio": ratio, "aggr_coverage": cov, "aggr_haka_share": haka, "tags": tags}


def _raw(rows=None, columns_present=True, last_scored=None):
    rows = rows if rows is not None else [
        _raw_row("BBCA", "AKUM-ASING", bpi=0.30, overlap=0, ratio=1.42, cov=0.9, haka=0.59),
        _raw_row("RAJA", "AKUM-NETRAL-WASH, KSEI-INST-AKUM", bpi=0.22, overlap=2),
        _raw_row("PRDA", "MARKDOWN", bpi=-0.18, overlap=1),
        _raw_row("ZZZZ", "DISTRIBUSI-ASING"),                                     # tagged but never scored
    ]
    return {"session_date": SD, "rows": rows, "columns_present": columns_present, "last_scored": last_scored}


# ---- definitions -------------------------------------------------------------------------------------------

def test_accumulation_tags_come_from_the_glossary_and_exclude_the_wash_flag():
    assert home.WASH_TAG in glossary.TAGS                                         # the badge names a documented pattern
    assert home.WASH_TAG not in home.ACCUMULATION_TAGS
    assert {"AKUM-ASING", "BROKER2-ASING-AKUM", "KSEI-INST-AKUM", "INSIDER-AKUM"} <= home.ACCUMULATION_TAGS
    assert not {"MARKUP", "DISTRIBUSI-ASING", "TIKET-KECIL-MARKUP", "FOREIGN-INST"} & home.ACCUMULATION_TAGS
    assert home.ACCUMULATION_TAGS <= set(glossary.TAGS)


# ---- view --------------------------------------------------------------------------------------------------

def test_the_four_header_cards_are_gone_and_the_market_line_reads_the_stored_numbers():
    v = home.build_view({**_raw(), "market": {"ihsg": (Decimal(7100), Decimal(7150)), "breadth": (280, 310, 150, Decimal(9e12)),
                                              "foreign": (Decimal(-1.2e12), Decimal(-1.0e12))}})
    assert "cards" not in v
    assert v["market"][0].startswith("The Jakarta Composite closed at 7,100, down 0.70%") and "280 stocks rose, 310 fell" in v["market"][1]
    assert "net sellers" in v["market"][2]
    assert home.build_view(_raw())["market"] == []                                # no market numbers: no line, no error


def test_bpi_cell_is_signed_and_coloured_and_na_when_null():
    rows = {r["ticker"]: r for r in home.build_view(_raw())["rows"]}
    assert rows["BBCA"]["bpi"] == {"t": "+30.0 pts", "c": "pos"}
    assert rows["PRDA"]["bpi"] == {"t": "-18.0 pts", "c": "neg"}
    assert rows["ZZZZ"]["bpi"] == {"t": "N/A", "c": ""} and rows["ZZZZ"]["bpi_bar"] == 0
    assert rows["BBCA"]["bpi_bar"] == 60 and rows["RAJA"]["bpi_bar"] == 44        # |bpi| / 0.5, rounded


def test_aggressor_ratio_is_na_when_null_and_a_number_otherwise():
    rows = {r["ticker"]: r for r in home.build_view(_raw())["rows"]}
    assert rows["BBCA"]["aggr"] == "1.42" and "90%" in rows["BBCA"]["aggr_note"]
    assert rows["RAJA"]["aggr"] == "N/A" and rows["RAJA"]["aggr_note"] == ""


def test_the_wash_flag_is_a_separate_badge_not_one_of_the_chips():
    rows = {r["ticker"]: r for r in home.build_view(_raw())["rows"]}
    assert rows["RAJA"]["wash"] is True and rows["RAJA"]["tag_list"] == [] and rows["RAJA"]["acc_tags"] == ["KSEI-INST-AKUM"]   # accumulation tags get their own green badge
    assert rows["BBCA"]["wash"] is False


def test_notice_states_whether_scores_are_missing_and_where_they_stop():
    assert home.build_view(_raw())["notice"] is None
    unscored = [_raw_row("AAAA", "MARKUP"), _raw_row("BBBB", "AKUM-ASING")]
    n = home.build_view(_raw(unscored, last_scored=date(2026, 9, 3)))["notice"]
    assert "2026-11-05" in n and "2026-09-03" in n
    assert "no session has a score yet" in home.build_view(_raw(unscored))["notice"]
    absent = home.build_view(_raw(unscored, columns_present=False))["notice"]
    assert "vg init-db" in absent


def test_malformed_market_numbers_name_the_error_on_the_line_and_keep_the_page():
    v = home.build_view({**_raw(), "market": {"ihsg": (date(2026, 9, 3),), "breadth": (date(2026, 9, 3),), "foreign": (None,)}})
    assert v["market"] == [] and v["market_error"] in ("IndexError", "TypeError", "ValueError") and v["rows"]


def test_quadrant_map_reads_the_stored_quadrant_foreign_rows_first_and_skips_unknown_codes():
    raw_rows = [{"ticker": "AAA", "quadrant": "MARKUP"}, {"ticker": "BBB", "quadrant": None}, {"ticker": "CCC", "quadrant": "NETRAL"}]
    ff = {"rows": [{"ticker": "AAA", "quadrant": "AKUMULASI"}, {"ticker": "DDD", "quadrant": "DISTRIBUSI"},
                   {"ticker": "EEE", "quadrant": "SOMETHING"}]}
    q = home.quadrant_map(raw_rows, ff)
    assert q["AAA"] == {"key": "q_accumulation", "word": "Accumulation", "code": "AKUMULASI"}   # same session; the foreign row wins
    assert q["CCC"]["word"] == "Neutral" and q["DDD"]["word"] == "Distribution"
    assert "BBB" not in q and "EEE" not in q
    assert home.quadrant_map([], None) == {}


def test_home_filter_chips_mark_the_current_view_with_aria_current(client):
    from .chip_a11y import assert_chip_rows_are_accessible
    assert assert_chip_rows_are_accessible(client.get("/?fresh=1").text, rows=1, labels=("Filters",)) >= 1


def test_home_labels_the_shown_stocks_with_their_quadrant(client):
    t = client.get("/?fresh=1").text
    boxes = re.search(r'<section class="clusters".*?</section>', t, re.DOTALL).group(0)
    assert 'class="qtag" href="/guide#q_accumulation"' in boxes or 'class="qtag none"' in boxes   # every card line starts with it
    assert 'class="qtag" href="/guide#q_accumulation" data-term="q_accumulation"' in t and ">Accumulation</a>" in t   # BBCA: AKUMULASI


def test_popular_is_the_watchlist_first_then_the_most_traded_without_repeats():
    rows = [{"ticker": "SMALL", "value_raw": 1e9}, {"ticker": "BIG", "value_raw": 9e11}, {"ticker": "MID", "value_raw": 5e10},
            {"ticker": "WL1", "value_raw": 2e11}, {"ticker": "NOVAL", "value_raw": None}]
    assert home.popular(rows, ["WL1", "WL2"]) == ["WL1", "WL2", "BIG", "MID", "SMALL", "NOVAL"]
    assert home.popular(rows, [], n=2) == ["BIG", "WL1"] and home.popular([], []) == []
    assert len(home.popular(rows, [f"W{i}" for i in range(10)])) == home.POPULAR_MAX


def test_market_cells_read_the_stored_numbers_and_skip_what_is_missing():
    from vg.web import today
    raw = {"ihsg": (Decimal(5146), Decimal(5194)), "breadth": (220, 464, 149, Decimal(7.5e12)), "foreign": (Decimal(-855e9), Decimal(-835e9))}
    cells = today.market_cells(raw)
    assert [c["label"] for c in cells] == ["Jakarta Composite", "Stocks up / down / flat", "Foreign net, market"]   # no history stored: no longer view
    assert cells[0]["value"] == "5,146" and cells[0]["chip"] == "-0.92%" and cells[0]["c"] == "neg" and cells[0]["subs"] == []
    assert cells[1]["value"] == "220 / 464 / 149" and cells[1]["chip"] == "Rp7.5 trillion traded"           # labelled since 3 Dec 2026: a bare amount read as nothing
    assert cells[2]["value"] == "−Rp855.0 billion" and cells[2]["chip"] == "net sellers" and cells[2]["subs"] == []
    assert today.market_cells({"ihsg": None, "breadth": (None,), "foreign": (None, None)}) == []


def _closes(n, last=6000.0, step=-10.0):
    """`n` Composite closes, newest first, ending today; each session back is `step` lower (so a rise by -step a session)."""
    return [(SD - timedelta(days=i), Decimal(last + step * i)) for i in range(n)]


def test_the_composite_cell_adds_the_five_session_and_one_month_change_from_the_stored_closes():
    from vg.web import today
    hist = _closes(22)                                                              # 6000 today, 5950 five sessions back, 5790 twenty-one back
    raw = {"ihsg": (Decimal(6000), Decimal(5990)), "breadth": (None,), "foreign": (None, None), "ihsg_hist": hist}
    subs = today.market_cells(raw)[0]["subs"]
    assert [s["t"] for s in subs] == ["5 sessions +0.8%", "1 month +3.6%"]          # 6000/5950 and 6000/5790
    assert all(s["c"] == "pos" for s in subs) and hist[5][0].isoformat() in subs[0]["title"] and hist[21][0].isoformat() in subs[1]["title"]
    short = today.market_cells({**raw, "ihsg_hist": _closes(8)})[0]["subs"]
    assert [s["t"] for s in short] == ["5 sessions +0.8%"]                         # 8 closes: the month base is missing, so it is left out, not estimated
    assert today.market_cells({**raw, "ihsg_hist": _closes(3)})[0]["subs"] == []
    down = today.market_cells({**raw, "ihsg_hist": _closes(8, step=10.0)})[0]["subs"]
    assert down[0]["t"].startswith("5 sessions -") and down[0]["c"] == "neg"        # a fall prints its minus sign


def test_the_breadth_cell_has_a_bar_with_the_shares_and_a_text_label():
    from vg.web import today
    raw = {"ihsg": None, "breadth": (280, 570, 150, Decimal(7.5e12)), "foreign": (None, None)}
    bar = today.market_cells(raw)[0]["bar"]
    assert (bar["up"], bar["down"], bar["flat"]) == (28.0, 57.0, 15.0)
    assert bar["label"] == "280 up (28%), 570 down (57%), 150 unchanged (15%)"
    assert today.market_cells({**raw, "breadth": (0, 0, 0, None)})[0]["bar"] is None   # nothing traded: no bar


def test_the_foreign_cell_adds_five_sessions_only_when_all_five_have_data():
    from vg.web import today
    raw = {"ihsg": None, "breadth": (None,), "foreign": (Decimal(-855e9), Decimal(-835e9)), "foreign_5d": (5, Decimal(2.1e12))}
    c = today.market_cells(raw)[0]
    assert c["subs"] == [{"t": "5 sessions +Rp2.1 trillion", "c": "pos", "title": c["subs"][0]["title"]}]
    assert c["value"] == "−Rp855.0 billion"                                          # the day keeps its own sign
    assert today.market_cells({**raw, "foreign_5d": (4, Decimal(2.1e12))})[0]["subs"] == []      # one session without data: no sum is shown
    assert today.market_cells({**raw, "foreign_5d": None})[0]["subs"] == []


def test_the_value_cell_compares_today_with_the_average_of_the_sessions_before_it():
    from vg.web import today
    hist = [(SD, Decimal(9e12))] + [(SD - timedelta(days=i), Decimal(6e12)) for i in range(1, 21)]
    c = today.market_cells({"ihsg": None, "breadth": (None,), "foreign": (None, None), "value_hist": hist})[0]
    assert c["label"] == "Traded value vs usual" and c["value"] == "1.50x" and c["chip"] == "average of 20 sessions: Rp6.0 trillion"
    few = today.market_cells({"ihsg": None, "breadth": (None,), "foreign": (None, None), "value_hist": hist[:9]})
    assert few == []                                                                 # 8 earlier sessions: under the 10 needed, no cell
    assert today.market_cells({"ihsg": None, "breadth": (None,), "foreign": (None, None), "value_hist": []}) == []


class _MktCur:
    """Answers the Market summary's queries (today.market_raw) in the order they are asked; remembers the SQL."""

    def __init__(self, newest):
        self.sql, self.newest = [], newest

    def execute(self, sql, params=None):
        self.sql.append((sql, params))
        self._sql = sql

    def fetchone(self):
        if "FROM index_bars" in self._sql and "LIMIT" not in self._sql:
            return (Decimal(6000), Decimal(5990))
        if "count(DISTINCT session_date)" in self._sql:
            return (5, Decimal(1e12))
        return (200, 300, 100, Decimal(7e12)) if "count(*) FILTER" in self._sql else (Decimal(-1e9), Decimal(-2e9))

    def fetchall(self):
        if "FROM index_bars" in self._sql:
            return [(self.newest - timedelta(days=i), Decimal(6000 - 10 * i)) for i in range(22)]
        return [(self.newest - timedelta(days=i), Decimal(6e12)) for i in range(21)]


def test_market_raw_reads_stored_rows_only_and_keeps_the_history_only_when_it_ends_today():
    from vg.web import today
    cur = _MktCur(SD)
    raw = today.market_raw(cur, SD)
    assert all(q.lstrip().upper().startswith("SELECT") for q, _ in cur.sql)
    assert len(raw["ihsg_hist"]) == 22 and len(raw["value_hist"]) == 21 and raw["foreign_5d"] == (5, Decimal(1e12))
    five = next(p for q, p in cur.sql if "count(DISTINCT session_date)" in q)[0]
    assert five == [SD - timedelta(days=i) for i in range(5)]                        # the Composite's own newest 5 sessions
    assert "nff_w1" not in " ".join(q for q, _ in cur.sql)                           # that column is the 5 sessions BEFORE the day
    old = today.market_raw(_MktCur(SD - timedelta(days=3)), SD)                      # newest stored row is an older day: nothing is compared
    assert old["ihsg_hist"] == [] and old["value_hist"] == [] and old["foreign_5d"] is None


def test_the_market_summary_draws_the_longer_changes_the_bar_and_the_value_cell(client, monkeypatch):
    market = {"ihsg": (Decimal(6000), Decimal(5990)), "breadth": (280, 570, 150, Decimal(7.5e12)),
              "foreign": (Decimal(-855e9), Decimal(-835e9)), "ihsg_hist": _closes(22), "foreign_5d": (5, Decimal(2.1e12)),
              "value_hist": [(SD, Decimal(9e12))] + [(SD - timedelta(days=i), Decimal(6e12)) for i in range(1, 21)]}
    monkeypatch.setattr(home, "load", lambda sd: {**_raw(), "market": market})
    t = client.get("/?fresh=1").text
    line = re.search(r'<section class="panel market-sum".*?</section>', t, re.DOTALL).group(0)
    assert line.count("<li>") == 4                                                    # Composite, breadth, foreign, traded value
    assert '<span class="ms-sub pos" title=' in line and ">5 sessions +0.8%</span>" in line and ">1 month +3.6%</span>" in line
    assert '<span class="ms-sub pos" title="The day&#39;s market-wide foreign net added over the last 5 sessions.">5 sessions +Rp2.1 trillion</span>' in line
    assert 'role="img" aria-label="280 up (28%), 570 down (57%), 150 unchanged (15%)"' in line and 'class="up" style="width:28.0%"' in line
    assert "Traded value vs usual" in line and "<b>1.50x</b>" in line and "average of 20 sessions: Rp6.0 trillion" in line


def test_the_hub_has_a_labelled_search_box_the_market_summary_and_no_tool_grid(client):
    from vg.web import app as webapp
    from vg.web.narrative import FORBIDDEN
    t = client.get("/?fresh=1").text
    hero = re.search(r'<section class="hero".*?</section>', t, re.DOTALL).group(0)
    assert 'action="/search"' in hero and '<label for="q-hero" class="sr-only">' in hero and 'id="q-hero" name="q"' in hero
    assert 'href="/stock/BBCA"' in hero                                           # the watchlist comes first under Popular
    for it in (it for g in webapp._NAV for it in g["items"]):
        assert it.get("desc"), it["key"]
        assert not any(w in it["desc"].lower() for w in FORBIDDEN), it["key"]
    # "Explore tools" taken off 5 Dec 2026 (owner's request): it repeated the sidebar, which every page already has.
    assert 'class="panel tools"' not in t and "Explore tools" not in t and "tool-grid" not in t
    assert t.index('class="hero"') < t.index('class="panel market-sum"') < t.index('class="clusters"') < t.index('id="stocks"')   # the panel, not the css link
    assert 'class="panel overlap"' not in t and "In several lists" not in t       # taken off 6 Dec 2026: tested, not supported


def _weekdays(d):
    return d.weekday() < 5


def test_forward_status_counts_exchange_sessions_and_the_earliest_evaluation_date():
    s = home.forward_status(date(2026, 11, 20), since=date(2026, 11, 9), restarts=(), is_open=_weekdays)
    (c,) = s["clocks"]
    assert c["label"] == "Patterns" and c["since_t"] == "9 Nov 2026" and c["done"] == 10 and c["need"] == 60 and c["pct"] == 17
    assert c["earliest"] == home.nth_session(date(2026, 11, 9), 65, _weekdays) == date(2027, 2, 5)   # 13 weeks of weekdays
    assert home.forward_status(date(2026, 11, 6), since=date(2026, 11, 9), restarts=(), is_open=_weekdays)["clocks"][0]["done"] == 0
    full = home.forward_status(date(2027, 6, 1), since=date(2026, 11, 9), restarts=(), is_open=_weekdays)["clocks"][0]
    assert full["done"] == 60 and full["pct"] == 100                                 # capped at the sample the evaluation needs


def test_forward_status_on_the_real_calendar_skips_exchange_holidays():
    # 9 Nov - 4 Dec 2026: four full weeks = 20 sessions; 65 sessions end on 15 Feb 2027 once the closed days of
    # 24, 25, 31 Dec 2026 and 1, 5 Jan and 5 Feb 2027 (tradeflow.NON_TRADING_DAYS) are skipped.
    s = home.forward_status(date(2026, 12, 4))
    main, amended = s["clocks"]
    assert main["label"] == "Other patterns" and main["since"] == date(2026, 11, 9) and main["done"] == 20
    assert main["earliest"] == date(2027, 2, 15) and not main["rough"]
    assert amended["label"] == "15 patterns amended on 21 Nov 2026"                  # 17 restarted, minus the 2 retired KSEI-* tags
    assert amended["done"] == 10 and amended["earliest"] == date(2027, 3, 1)


def test_forward_status_says_about_when_the_year_has_no_holiday_list():
    c = home.forward_status(date(2028, 11, 20), since=date(2028, 11, 6), restarts=(), is_open=_weekdays)["clocks"][0]
    assert c["rough"] is True


def test_forward_status_leaves_out_an_amendment_of_retired_tags_only():
    s = home.forward_status(date(2026, 12, 4), restarts=(("2026-11-21.1", ("KSEI-KONFIRM",)),), is_open=_weekdays)
    assert [c["label"] for c in s["clocks"]] == ["Patterns"]


def _rotation_raw(n_sectors=7, n=80):
    """Sectors whose relative line bends up (k > 0) or down (k < 0) against a flat Composite: the RS-Ratio orders them by k."""
    import math
    days = []
    d = SD
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    days.sort()
    names = list(webapp.rotmod.SECTOR_INDEX)[:n_sectors]
    ks = [0.0006 * (i - n_sectors // 2) for i in range(n_sectors)]      # Energi bends down the most, the last name up the most
    series = {nm: [(dd, 1000.0 * math.exp(k * i * i)) for i, dd in enumerate(days)] for nm, k in zip(names, ks, strict=True)}
    return {"latest": SD, "bench": [(dd, 7000.0) for dd in days], "series": series, "avg_value": {}}


def test_the_forward_status_sits_above_the_boxes_and_links_the_track_record(client):
    t = client.get("/?fresh=1").text
    fwd = re.search(r'<section class="panel fwd".*?</section>', t, re.DOTALL).group(0)
    assert "Observation mode" in fwd and 'href="/track-record"' in fwd and "of 60 sessions" in fwd
    assert "clock from 9 Nov 2026" in fwd and "patterns amended on 21 Nov 2026" in fwd
    assert 'role="img" aria-label="0 of 60 sessions"' in fwd                       # SD = 5 Nov 2026 is before the clock started
    assert "none of the boxes below is green" in fwd
    assert t.index('class="panel fwd"') < t.index('class="clusters"')


def test_the_sector_rotation_short_list_shows_both_ends_and_links_each_sector(client, monkeypatch):
    monkeypatch.setattr(webapp.rotmod, "load", lambda sector: _rotation_raw())
    t = client.get("/?fresh=1").text
    rot = re.search(r'<section class="panel rot-mini".*?</section>', t, re.DOTALL).group(0)
    strong, weak = re.findall(r'<ol class="rot-list".*?</ol>', rot, re.DOTALL)
    names = [webapp.rotmod.sector_label(nm) for nm in list(webapp.rotmod.SECTOR_INDEX)[:7]]
    assert re.findall(r'href="/rotation\?sector=[^"]+">([^<]+)</a>', strong) == names[::-1][:3]   # highest RS-Ratio first
    assert re.findall(r'href="/rotation\?sector=[^"]+">([^<]+)</a>', weak) == names[:3]          # lowest first
    assert 'href="/rotation?sector=Energy"' in weak and "Underperform" in weak and "Outperform" in strong
    assert "7 sectors with enough history" in rot and "has not been tested as a signal" in rot
    assert t.index("market-sum") < t.index('class="panel rot-mini"') < t.index('class="clusters"')


def test_a_rotation_failure_is_one_line_and_the_page_still_renders(client):
    t = client.get("/?fresh=1").text                                               # the fixture's loader raises
    assert 'class="panel rot-mini"' not in t and "Sector rotation could not be loaded (RuntimeError)" in t
    assert 'id="stocks"' in t


def test_the_boxes_show_five_cards():
    rows = [_raw_row(f"S{i:02d}", "AKUM-ASING") for i in range(9)]
    v = home.build_view(_raw(rows))
    assert home.CLUSTER_MAX == 5 and all(len(v["clusters"][k]) <= 5 for k, _ in home.CLUSTERS)


def test_an_empty_session_still_builds():
    v = home.build_view(_raw([]))
    assert v["rows"] == [] and "overlap" not in v


# ---- filter / sort / paging --------------------------------------------------------------------------------

def test_clean_replaces_unknown_values_with_defaults():
    p = home.clean({"q": "x" * 99, "view": "nope", "liquid": "yes", "wl": "1", "sort": "evil", "dir": "up", "page": "-4"})
    assert len(p["q"]) == 40 and p["view"] == "" and p["liquid"] == 0 and p["wl"] == 1
    assert p["sort"] == "bpi" and p["dir"] == "desc" and p["page"] == 1
    assert home.clean({"page": "abc"})["page"] == 1
    assert home.clean({"sort": "ticker"})["dir"] == "asc"                         # the column's natural direction


def test_default_order_is_bpi_high_to_low_with_unscored_stocks_last():
    rows = home.build_view(_raw())["rows"]
    assert [r["ticker"] for r in home.apply(rows, home.clean({}))] == ["BBCA", "RAJA", "PRDA", "ZZZZ"]
    asc = home.apply(rows, home.clean({"sort": "bpi", "dir": "asc"}))
    assert [r["ticker"] for r in asc] == ["PRDA", "RAJA", "BBCA", "ZZZZ"]         # N/A stays last in both directions


def test_filters_views_search_watchlist_and_liquidity():
    raw = _raw()
    raw["rows"][2]["value"] = 1_000_000_000                                       # PRDA is thin
    v = home.build_view(raw, watchlist=("PRDA",), holdings=("BBCA",))
    tickers = lambda **p: [r["ticker"] for r in home.apply(v["rows"], home.clean(p))]
    assert tickers(view="acc") == ["BBCA", "RAJA"]
    assert tickers(view="wash") == ["RAJA"]
    assert tickers(liquid="1") == ["BBCA", "RAJA", "ZZZZ"]
    assert tickers(wl="1") == ["BBCA", "PRDA"]                                    # watchlist or held
    assert tickers(q="accumulation") != [] and tickers(q="raja") == ["RAJA"]
    assert tickers(q="nothing-like-this") == []


def test_query_strings_keep_state_and_drop_defaults():
    p = home.clean({})
    assert home.query(p) == "?"
    assert home.query(p, view="wash") == "?view=wash"
    assert home.query(home.clean({"view": "acc", "page": "3"}), liquid=1) == "?view=acc&liquid=1"     # a filter change returns to page 1
    link = home.sort_link(p, "bpi")                                                # active column: next click reverses
    assert link["active"] and link["arrow"] == "▼" and "dir=asc" in link["href"]
    other = home.sort_link(p, "ticker")
    assert not other["active"] and "sort=ticker" in other["href"]


def test_chips_toggle_and_views_are_a_single_choice_group():
    pills = home.chips(home.clean({"view": "wash"}))
    assert [c["label"] for c in pills] == ["All", "Liquid Only", "Accumulation signs agree", "Uptrend with accumulation signs",
                                          "Foreign net buy (certain)", "Warnings", "Top Accumulation", "Haka Dominant", "Wash Alert", "My Watchlist"]
    assert {c["label"]: c for c in pills}["Accumulation signs agree"]["href"] == "?view=agree"
    chips = {c["label"]: c for c in pills}
    assert chips["Wash Alert"]["on"] and chips["Wash Alert"]["href"] == "?" and not chips["All"]["on"]
    assert not chips["Top Accumulation"]["on"] and chips["Top Accumulation"]["href"] == "?view=top"
    assert chips["Haka Dominant"]["href"] == "?view=haka"                           # picking another view replaces the current one
    assert all(c["title"] for c in pills)                                         # every pill says what it filters on


def test_the_all_pill_is_lit_only_when_nothing_is_filtered_and_clears_the_filters_but_keeps_the_search():
    assert next(c for c in home.chips(home.clean({})) if c["label"] == "All")["on"]
    p = home.clean({"q": "bb", "view": "haka", "liquid": "1", "wl": "1"})
    allp = next(c for c in home.chips(p) if c["label"] == "All")
    assert not allp["on"] and allp["href"] == "?q=bb"
    assert next(c for c in home.chips(p) if c["label"] == "Liquid Only")["href"] == "?q=bb&view=haka&wl=1"


def test_top_accumulation_keeps_accumulation_stocks_that_are_not_negative_and_haka_dominant_needs_order_flow():
    rows = home.build_view(_raw([
        _raw_row("UP", "AKUM-ASING", bpi=0.4, haka=0.70), _raw_row("DOWN", "AKUM-ASING", bpi=-0.1, haka=0.30),
        _raw_row("NOSC", "AKUM-ASING"), _raw_row("PLAIN", "MARKUP", bpi=0.5, haka=0.55), _raw_row("EDGE", "MARKUP", bpi=0.1, haka=0.549)]))["rows"]
    top = [r["ticker"] for r in home.apply(rows, home.clean({"view": "top"}))]
    assert top == ["UP", "NOSC"]                                                  # DOWN is negative, PLAIN has no accumulation tag; unscored goes last
    assert [r["ticker"] for r in home.apply(rows, home.clean({"view": "haka"}))] == ["PLAIN", "UP"]   # 55% counts, 54.9% and N/A do not; the default order is BPI, highest first


def test_the_uptrend_view_keeps_uptrend_stocks_with_two_signs_and_no_warning():
    from vg.web import bpi_window, patterns

    def row(t, up, bpi5, tags="", bpi=None, overlap=None):
        r = _raw_row(t, tags, bpi=bpi, overlap=overlap)
        r.update(up=up, win=bpi_window.WindowScore(5, 5, bpi5, 0, 0, "AA", 3), pat={"net": patterns.NetBuyer("AA", 1, 5, 1.0, 5, 0.2)})
        return r

    rows = home.build_view(_raw([row("YES", True, 0.3), row("FLAT", False, 0.3), row("ONE", True, 0.05),
                                 row("WASH", True, 0.3, bpi=0.2, overlap=2), row("NA", None, 0.3)]))["rows"]
    assert [r["ticker"] for r in home.apply(rows, home.clean({"view": "uptrend"}))] == ["YES"]
    assert home.build_view(_raw())["rows"][0]["up_acc"] is False               # no uptrend flag (e.g. the read failed): never listed


def test_the_haka_bar_adds_up_to_one_hundred_and_is_none_without_order_flow():
    assert home.split_bar(0.625) == {"haka": 62, "haki": 38, "dominant": True}
    assert home.split_bar(0.2) == {"haka": 20, "haki": 80, "dominant": False}
    assert home.split_bar(None) is None and home.split_bar(7)["haka"] == 100       # out-of-range data is clipped, never an overflow


def test_the_eod_card_has_three_honest_states():
    scored = home.build_view(_raw())["eod"]
    assert (scored["state"], scored["word"], scored["t"]) == ("scored", "Scored", "2026-11-05")
    unscored = [_raw_row("AAAA", "MARKUP")]
    behind = home.build_view(_raw(unscored, last_scored=date(2026, 9, 3)))["eod"]
    assert behind["state"] == "behind" and behind["t"] == "2026-09-03" and "63 days" in behind["sub"]
    assert home.build_view(_raw(unscored))["eod"]["state"] == "none"
    assert home.build_view(_raw(unscored, columns_present=False))["eod"]["word"] == "Not set up"


# ---- load(): scoring columns not in the database yet --------------------------------------------------------

class _Cur:
    def __init__(self, have, log):
        self.have, self.log, self.description, self._rows = have, log, [], []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append(sql)
        if "information_schema" in sql:
            self._rows = [(c,) for c in self.have]
        elif "FROM broker_levels" in sql or "FROM broker_flows" in sql or "SELECT ticker, session_date, prev" in sql:
            self._rows = []                                    # no ladders / flows / bar history: the multi-day cells show why
        elif "FROM price_bars" in sql:
            cols = ["ticker", "close", "prev", "value", "quadrant", *home.SCORE_COLS, "tags"]
            self.description = [(c,) for c in cols]
            self._rows = [("AAAA", Decimal(100), Decimal(99), Decimal(5_000_000_000), None,
                           *[(Decimal("0.2") if c in self.have else None) for c in home.SCORE_COLS], "MARKUP")]
        else:
            self._rows = [(date(2026, 9, 3),)]

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0]


class _Conn(_Cur):
    def cursor(self):
        return self


def _patch_db(monkeypatch, have):
    import vg.db

    log = []
    monkeypatch.setattr(vg.db, "connect", lambda: _Conn(have, log))
    return log


def test_load_selects_null_for_columns_that_do_not_exist_yet(monkeypatch):
    log = _patch_db(monkeypatch, have=[])
    raw = home.load(SD)
    sql = next(s for s in log if "FROM price_bars" in s)
    assert "sc.bpi3" not in sql and "NULL AS bpi3" in sql and "NULL AS aggr_ratio" in sql
    assert raw["columns_present"] is False and raw["rows"][0]["bpi3"] is None
    assert home.build_view(raw)["rows"][0]["bpi"]["t"] == "N/A"                   # renders, as N/A


def test_load_reads_the_columns_when_they_exist_and_looks_up_the_last_scored_session_only_if_needed(monkeypatch):
    log = _patch_db(monkeypatch, have=list(home.SCORE_COLS))
    raw = home.load(SD)
    sql = next(s for s in log if "FROM price_bars" in s)
    assert "sc.bpi3" in sql and "OR sc.bpi3 IS NOT NULL" in sql and "NULL AS" not in sql
    assert raw["columns_present"] is True and raw["rows"][0]["bpi3"] == pytest.approx(0.2) and raw["last_scored"] is None
    assert not any("max(session_date)" in s for s in log)                          # this session has scores: no extra query
    assert isinstance(raw["rows"][0]["close"], float)                              # Decimal -> float


def test_load_only_ever_runs_select_statements(monkeypatch):
    log = _patch_db(monkeypatch, have=[])
    home.load(SD)
    log2 = _patch_db(monkeypatch, have=list(home.SCORE_COLS))
    home.load(SD)
    assert log and log2 and all(s.lstrip().upper().startswith("SELECT") for s in (*log, *log2))


# ---- routes ------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(monkeypatch):
    eod = date(2026, 10, 30)
    days = [eod - timedelta(days=i) for i in range(30) if (eod - timedelta(days=i)).weekday() < 5]
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=date(2026, 10, 31), eod_date=eod, price_counts={d: 962 for d in days},
        broker_counts={d: 190 for d in days}, ksei_month_end=date(2026, 9, 30)))
    monkeypatch.setattr(webapp, "_eval_version", lambda: ("ts", 1))
    monkeypatch.setattr(webapp.engine, "eval_tags", lambda since=None: [])
    monkeypatch.setattr(webapp.engine, "tag_monthly_edge", lambda since=None: {})
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: SD)
    monkeypatch.setattr(home, "load", lambda sd: _raw())
    monkeypatch.setattr(webapp, "_watchlist", lambda: ["BBCA", "PRDA"])          # the user's own list (a table), not VG_WATCHLIST
    monkeypatch.setattr(webapp.CONFIG, "holdings", (), raising=False)

    def unavailable(*a, **k):
        raise RuntimeError("stubbed: no database in this test")

    monkeypatch.setattr(webapp.sysstatus, "gather", unavailable)                  # /health, /system -> error panel inside the shell
    monkeypatch.setattr(webapp.cov, "load_counts", unavailable)                   # /coverage
    monkeypatch.setattr(webapp.upcomingmod, "load", unavailable)                 # "Coming up": no database in a page test
    monkeypatch.setattr(webapp.rotmod, "load", unavailable)                      # sector rotation short list: no database either
    monkeypatch.setattr(webapp.moversmod, "load", unavailable)                   # Top movers cards: the one loader this list missed (6 Dec 2026)
    monkeypatch.setattr(webapp.marketmod, "load", lambda watch=(): {"session": None, "rows": []})   # /market (and /today): no database
    monkeypatch.setattr(webapp.watchlistmod, "load", lambda: ["BBCA", "PRDA"])
    webapp._ROTATION_CACHE.clear()
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (None, None))
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (None, None))
    # The weekly retail-flow test snapshot lives in the database: no snapshot unless a test supplies one (on the VPS the real table has one,
    # and a page test must never read it: 17 Nov 2026, two tests passed on the PC and failed on the VPS).
    monkeypatch.setattr(webapp.retail_research, "load_snapshot", lambda: None)
    for cache in (webapp._UPCOMING_CACHE, webapp._STRIP_CACHE, webapp._EVAL_CACHE, webapp._HOME_CACHE, webapp._HEALTH_CACHE, webapp._COVERAGE_CACHE,
                  webapp._RETAIL_TEST_CACHE):
        cache.clear()
    return TestClient(webapp.app)


def test_home_is_the_screener_with_three_header_cards_and_the_scored_table(client):
    r = client.get("/")
    assert r.status_code == 200
    t = r.text
    for needle in ("session 2026-11-05", 'aria-label="Stock screener"', "+30.0 pts", "-18.0 pts", 'href="/stock/BBCA"',
                   "Not investment advice"):
        assert needle in t, needle
    for gone in ("In several lists", 'class="panel overlap"', "Watchlist today", "Total accumulation", "Wash trading alert", "Average BPI, watchlist", '<section class="grid kpis"'):
        assert gone not in t, gone
    line = re.search(r'<section class="panel market-sum".*?</section>', t, re.DOTALL).group(0)
    assert ">Scored<" in line and "No market numbers for this session." in line          # the EOD state sits in the Market summary


def test_home_colours_bpi_badges_the_wash_stock_and_shows_na(client):
    t = inline_assets(client.get("/").text)
    assert re.search(r'class="bpi pos heat" style="--i:0\.6">\+30\.0 pts', t) and re.search(r'class="bpi neg heat" style="--i:0\.36">-18\.0 pts', t)   # heat = |BPI| / 50
    assert t.count('class="badge wash"') == 1 and 'href="/pattern/AKUM-NETRAL-WASH"' in t
    assert re.search(r'<tr role="row" class="is-wash">\s*<td[^>]*>.*?RAJA', t, re.DOTALL)
    assert re.search(r'data-label="Aggressor ratio" class="aggr na">N/A<', t)         # null -> N/A
    assert 'title="90% of the volume was classified; HAKA/HAKI = 1.42"' in t
    assert 'aria-label="HAKA 59 percent, HAKI 41 percent"' in t and "59% / 41%" in t   # the split bar, with its numbers beside it
    body = re.search(r"<tbody.*?</tbody>", t, re.DOTALL).group(0)
    # Patterns are plain-word chips with the code in the tooltip, never the green "ready" badge (that colour means "passed the forward test").
    assert 'class="chip tg" href="/pattern/AKUM-ASING"' in body and 'title="AKUM-ASING"' in body and 'class="badge ready"' not in body
    assert "None" not in body
    raja = re.search(r'<tr role="row" class="is-wash">.*?</tr>', body, re.DOTALL).group(0)
    assert raja.count('class="chip tg"') == 1 and 'class="badge wash"' in raja      # wash badge always shows; then one pattern chip


def test_home_shows_one_pattern_chip_and_counts_the_rest(client, monkeypatch):
    monkeypatch.setattr(home, "load", lambda sd: _raw([_raw_row("MANY", "AKUM-ASING, MARKDOWN, DISTRIBUSI-ASING")]))
    row = re.search(r"<tbody.*?</tbody>", client.get("/?fresh=1").text, re.DOTALL).group(0)
    assert row.count('class="chip tg"') == 1 and 'href="/pattern/AKUM-ASING"' in row   # accumulation first
    assert '<a class="chip more" href="/stock/MANY">+2 more</a>' in row


def test_home_hides_the_aggressor_column_when_almost_no_stock_has_order_flow(client, monkeypatch):
    rows = [_raw_row(f"T{i:03d}", "MARKUP") for i in range(20)]                     # 20 stocks, none with order-flow data
    monkeypatch.setattr(home, "load", lambda sd: _raw(rows))
    t = client.get("/?fresh=1").text
    assert 'data-label="Aggressor ratio"' not in t and "Sort by aggressor ratio" not in t
    assert "column is hidden: only 0 of 20 stocks have order-flow data" in t and 'href="/market#watchlist"' in t


def test_the_column_notes_are_a_grid_of_terms_not_paragraphs_held_to_the_reading_width(client, monkeypatch):
    # As <p> under the panel they took base.css's 72ch reading width and left the right side of the wide table empty.
    monkeypatch.setattr(home, "load", lambda sd: _raw([_raw_row("BBCA", "MARKUP")]))
    t = client.get("/?fresh=1").text
    key = re.search(r'<dl class="tbl-key".*?</dl>', t, re.DOTALL)
    assert key, "the column notes are not in the grid"
    dts = [re.sub(r"<[^>]+>", "", d).strip() for d in re.findall(r"<dt>(.*?)</dt>", key.group(0), re.DOTALL)]
    assert dts == ["Foreign net (bounds)", "Est. cost", "BPI", "Aggressor ratio"]
    assert "Only the top 25 houses on each side are stored" in key.group(0) and "not an order-book quote" in key.group(0)
    assert not re.search(r'<p class="wide-note">\s*<b>Foreign net', t)        # no longer a paragraph


def test_home_filters_and_sorting_work_through_the_address(client):
    wash = client.get("/?view=wash").text
    body = re.search(r"<tbody.*?</tbody>", wash, re.DOTALL).group(0)
    assert "RAJA" in body and "BBCA" not in body and "(filtered from 4)" in wash and "Clear filters" in wash
    asc = re.search(r"<tbody.*?</tbody>", client.get("/?sort=ticker&dir=asc").text, re.DOTALL).group(0)
    assert asc.index("BBCA") < asc.index("PRDA") < asc.index("RAJA")
    assert client.get("/?view=bogus&sort=evil&page=zzz").status_code == 200       # junk in the address never breaks the page


def test_home_says_so_when_the_session_is_not_scored(client, monkeypatch):
    monkeypatch.setattr(home, "load", lambda sd: _raw([_raw_row("AAAA", "MARKUP")], last_scored=date(2026, 9, 3)))
    t = inline_assets(client.get("/").text)
    assert "newest scored session is 2026-09-03" in t and 'class="answer notice"' in t
    assert "N/A" in t


def test_home_handles_no_signals_and_database_failure(client, monkeypatch):
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: None)
    assert "No signals yet" in inline_assets(client.get("/").text)

    def boom(sd):
        raise RuntimeError("db down")

    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: SD)
    monkeypatch.setattr(home, "load", boom)
    r = client.get("/")
    assert r.status_code == 200 and "Cannot read the data" in r.text and "db down" in r.text and "Not investment advice" in r.text


def test_home_view_is_cached_per_signal_date_and_fresh_rebuilds_it(client, monkeypatch):
    calls = []
    monkeypatch.setattr(home, "load", lambda sd: (calls.append(sd), _raw())[1])
    client.get("/")
    second = client.get("/?sort=price")                                           # other sort, same data: no reload
    assert len(calls) == 1 and "kept for up to 5 minutes" in second.text
    client.get("/?fresh=1")
    assert len(calls) == 2
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: SD + timedelta(days=1))
    client.get("/")
    assert len(calls) == 3


# ---- top navigation bar -----------------------------------------------------------------------------------

def _top_links(html):
    nav = re.search(r'<nav aria-label="Primary sections">(.*?)</nav>', html, re.DOTALL).group(1)
    return re.findall(r'<a href="([^"]+)"( aria-current="true")?>([^<]+)</a>', nav)


def test_top_bar_lists_the_four_sections_in_order(client):
    links = _top_links(inline_assets(client.get("/").text))
    assert [(h, label) for h, _c, label in links] == [("/", "Screener"), ("/stock/BBCA", "Stock Detail"),
                                                     ("/track-record", "Signal Evaluator"), ("/health", "System Monitor")]


@pytest.mark.parametrize("path,section", [("/", "/"), ("/market", "/"), ("/today", "/"), ("/screener", "/"), ("/ranking", "/"),
                                          ("/stock/BBCA", "/stock/BBCA"), ("/track-record", "/track-record"), ("/eval", "/track-record"),
                                          ("/risk-test", "/track-record"), ("/research", "/track-record"),
                                          ("/health", "/health"), ("/system", "/health"), ("/coverage", "/health")])
def test_top_bar_highlights_exactly_the_current_section(client, monkeypatch, path, section):
    from vg.web import stock as stockmod

    monkeypatch.setattr(stockmod, "load", lambda t: None)                         # /stock/BBCA -> 404 page; still inside the shell
    r = client.get(path)
    assert r.status_code in (200, 404)
    current = [h for h, c, _l in _top_links(r.text) if c]
    assert current == [section], (path, current)


def test_top_bar_does_not_add_a_second_aria_current_page(client):
    assert len(re.findall(r'<a [^>]*aria-current="page"[^>]*>', inline_assets(client.get("/").text))) == 1     # still only the sidebar's


@pytest.mark.parametrize("alias,canonical", [("/eval", "/track-record"), ("/system", "/health")])
def test_aliases_serve_the_same_screen_as_their_canonical_address(client, alias, canonical):
    a, c = client.get(alias), client.get(canonical)
    assert a.status_code == c.status_code == 200
    title = lambda h: re.search(r"<h1>(.*?)</h1>", h, re.DOTALL).group(1).strip()
    assert title(a.text) == title(c.text)
    assert 'aria-current="page"' in a.text and f'href="{canonical}"' in a.text      # the sidebar still marks the canonical screen


def test_the_pages_without_a_top_bar_context_still_render():
    from pathlib import Path

    import jinja2

    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(Path(webapp.__file__).parent / "templates")),
                             autoescape=jinja2.select_autoescape(["html"]))
    glossary.install(env)
    env.globals.update(is_admin=lambda: False, login_enabled=lambda: False)
    out = env.get_template("screener.html").render(active_page="screener", error=None, session_date=None, rows=[])
    assert "<header class=\"topnav\">" not in out and "<body>" in out


def test_tag_chips_are_separated_by_a_space_so_a_table_cell_can_wrap_between_them():
    out = webapp._TEMPLATES.env.from_string('{% from "_macros.html" import tag_chips %}{{ tag_chips(codes, 2) }}').render(
        codes=["AKUM-ASING", "MARKUP", "FLOAT-ASING-PADAT"])
    assert out.count('class="chip tg"') == 2 and 'class="chip more"' in out
    assert re.search(r"</a>\s+<a", out)          # without it the chips are one unbreakable run and the Signals column cannot shrink


def test_every_page_carries_the_wide_table_script(client):
    t = inline_assets(client.get("/").text)
    assert "xscroll" in t and ".xhint" in t         # sticky first column, edge shadows and the hint for tables wider than their box



def test_session_breadth_counts_only_stocks_that_traded_like_market():
    import inspect
    from vg.web import market, today
    assert "AND value > 0" in inspect.getsource(today.market_raw)   # same population as market.breadth, so / and /market agree
    assert "today.market_raw(cur, session)" in inspect.getsource(market.load)


def test_narrow_screen_css_keeps_mover_cards_swipeable_and_badges_wrappable():
    from pathlib import Path
    root = Path(webapp.__file__).parent / "static" / "css"
    assert "@media (max-width:1100px)" in (root / "home.css").read_text()
    assert ".ccard .ev { white-space:normal" in (root / "base.css").read_text()


def test_stock_section_bar_background_is_opaque():
    from pathlib import Path
    css = (Path(webapp.__file__).parent / "static" / "css" / "stock.css").read_text()
    assert "nav.toc { position:sticky; z-index:4; margin:0 0 14px; padding:6px 8px; background:var(--panel);" in css


def test_older_tag_is_hidden_when_its_certain_version_is_on_the_same_stock():
    from vg.web import glossary
    got = glossary.collapse_tags(["BROKER-DOMISILI-DIVERGEN", "BROKER2-DOMISILI-DIVERGEN", "FOREIGN-INST", "MARKUP"])
    assert got == ["BROKER2-DOMISILI-DIVERGEN", "FOREIGN-INST", "MARKUP"]      # FOREIGN-INST2 is absent, so the old one stays
    assert glossary.collapse_tags(["FOREIGN-INST", "FOREIGN-INST2"]) == ["FOREIGN-INST2"]
    assert glossary.collapse_tags(["BROKER-DOMISILI-DIVERGEN"]) == ["BROKER-DOMISILI-DIVERGEN"]


def test_heat_cells_use_darker_ink_in_the_light_theme_and_phones_fold_long_card_lists(client):
    t = inline_assets(client.get("/").text)
    assert "--pos-ink:#0a5526" in t and "td.bpi.heat.pos, td.hm.pos { color:var(--pos-ink); }" in t
    assert t.count("--pos-ink:var(--pos)") == 8                       # every dark set (4 palettes x system/picked) keeps the bright ink
    assert "Show all" in t and "table.cut tbody tr.m-more" in t


def test_every_page_title_follows_the_page_heading(client):
    import re as _re
    for path, heading in (("/health", "System health"), ("/market", "Market"), ("/today", "Market"), ("/ranking", "Top rankings")):
        t = client.get(path).text
        assert _re.search(rf"<title>{heading} — Vektor Gauss</title>", t), path
    assert 'rel="icon"' in client.get("/health").text          # no /favicon.ico request, so no 404 in the logs


def test_seasonality_opens_on_a_span_the_database_covers():
    from vg.web import seasonal
    assert seasonal.DEFAULT_YEARS == 5 and seasonal.clean_years(None) == 5


def test_snapshot_age_uses_singular_for_one_day():
    import inspect
    from vg import status
    assert "day{'' if round(age) == 1 else 's'} ago" in inspect.getsource(status)


def test_phone_filter_forms_pair_each_label_with_its_control(client):
    t = inline_assets(client.get("/").text)
    assert "form.filterbar:not(:has(.filter)) { display:grid; grid-template-columns:max-content minmax(0,1fr);" in t
    assert "label:has(input[type=checkbox]) { grid-column:1 / -1; }" in t


def test_phone_sticky_tables_leave_room_for_the_numbers(client):
    t = inline_assets(client.get("/").text)
    assert "width:104px; max-width:104px; min-width:88px" in t and "table.sticky th, table.sticky td { padding-left:6px; padding-right:6px; }" in t


def test_inventory_says_when_the_period_holds_fewer_sessions_than_its_name():
    from datetime import date, timedelta
    from vg.web import inventory
    days = [date(2026, 10, 13) + timedelta(days=i) for i in range(24)]
    rows = [(d, "AK", "F", 100 + i, 50, 1000, 500) for i, d in enumerate(days)] + [(d, "YP", "D", 10, 80, 100, 800) for d in days]
    raw = {"days": days, "rows": rows, "closes": {d: 6000.0 for d in days}, "n_all": 24}
    v = inventory.build_view(raw, "BBCA", "3M", "value", "all")
    assert v["partial"] and v["requested"] == 63 and v["n_days"] == 24
    assert not inventory.build_view(raw, "BBCA", "1M", "value", "all")["partial"]       # 21 sessions asked, 24 held


def test_phone_touch_targets_for_table_card_and_strip_links(client):
    t = inline_assets(client.get("/").text)
    assert "td a, th a, a.tk, a.sortlink, a.kpi-link, .ccard > a, .mv-card li a" in t and ".tape-pause" not in t and ".tape-run" not in t


def test_long_track_record_tables_fold_on_a_phone_without_splitting_a_pattern(client):
    from pathlib import Path
    src = (Path(webapp.__file__).parent / "templates" / "forward_test.html").read_text()
    assert src.count('class="sticky cards') == 5 and src.count("data-keep=") == 5   # results, expectancy, distribution, inference, portfolio fold as cards
    t = inline_assets(client.get("/").text)
    assert "table[data-fold]" in t and "table.cut tbody tr.m-more { display:none; }" in t
    assert "the start of the next group" in t                                        # the fold moves to a row whose first cell has content


def test_the_search_hub_is_the_first_thing_on_the_page_and_carries_the_only_title(client):
    t = client.get("/?fresh=1").text
    main = t[t.index('<main id="main"'):]
    assert main.index('class="hero"') < main.index("market-sum")
    assert 'class="tape' not in main                                              # the moving tape is gone (6 Dec 2026)
    assert main.count("<h1") == 1 and '<h1 class="hero-title">What are you researching today?</h1>' in main
    assert '<header class="pagehead">' not in main


def test_small_words_beside_codes_and_badges_sit_on_the_same_line():
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static" / "css" / "home.css").read_text(encoding="utf-8")
    assert ".hero-pop .note, .ms-head .note, .ms-head .eyebrow { margin:0; line-height:1.4; }" in css
    assert ".hero-pop, .ms-head { align-items:center;" in css


# ---- one search box per page (24 Nov 2026) --------------------------------------------------------------------------------------------
# The home page carried three: the top bar's box, the hub's big box (both open a stock or a term) and the table filter, also labelled
# "Search". The top bar's box now gives way to the hub; the filter says what it does.

def test_the_home_page_has_one_box_that_opens_a_stock_and_a_filter_for_the_table(client):
    t = client.get("/?fresh=1").text
    assert 'id="q-hero"' in t and 'id="q-global"' not in t                         # the hub's box only
    assert t.count('action="/search"') == 1
    assert '<label class="sr-only" for="q">Filter the stock table</label>' in t and 'placeholder="Filter this table…' in t
    assert '<button type="submit" class="menu-btn">Filter</button>' in t
    assert 'id="palette-btn"' in t and 'id="theme-btn"' in t                       # the palette and theme buttons stay in the top bar


def test_without_the_hub_the_home_page_keeps_the_top_search_box(client, monkeypatch):
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: None)        # no scored session yet: no hub on the page
    t = client.get("/?fresh=1").text
    assert 'id="q-hero"' not in t and 'id="q-global"' in t


def test_other_pages_keep_the_top_search_box(client):
    t = client.get("/movers").text
    assert 'id="q-global"' in t and '<form action="/search" method="get" role="search">' in t


def test_ctrl_k_falls_back_to_the_hub_box_when_the_page_has_no_top_box():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static" / "js" / "base.js").read_text(encoding="utf-8")
    assert 'document.getElementById("q-global") || document.getElementById("q-hero")' in js
