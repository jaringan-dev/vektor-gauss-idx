"""Stock detail page: pure view-building, the plain-language summary, and the routes (DB stubbed)."""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from vg.web import app as webapp  # noqa: E402
from vg.web import freshness, narrative  # noqa: E402
from vg.web import stock as stockmod  # noqa: E402

from ._assets import inline_assets  # noqa: E402

LATEST = date(2026, 11, 3)


def _raw(atr=120, tags=("BROKER2-ASING-AKUM",), sector="Financials"):
    D = Decimal
    days = [LATEST - timedelta(days=i) for i in range(12)]
    bars = [(d, D(4840), D(4980), D(5000), D(4800), D(1000000), D(250_000_000_000)) for d in days]
    comp = (LATEST, D(-24_400_000_000), D(486_600_000_000), "AKUMULASI", 2, None if atr is None else D(atr), D("0.62"),
            D(154_700_000_000), D(-15_000_000_000), D(-1_000_000_000), "up", D("-0.028"))
    comps = [comp] + [(d, D(1), D(2), "AKUMULASI", 5, D(100), None, None, None, None, "up", D(0)) for d in days[1:]]
    return {
        "ticker": "BBCA", "meta": ("Bank Central Asia", sector), "bars": bars, "comps": comps,
        "tags": [(LATEST, t, None, None) for t in tags] + [(LATEST - timedelta(days=3), "AKUM-ASING", D("0.01"), None)],
        "levels": [("B", 1, "YP", "Mirae", D(90_000_000_000)), ("S", 1, "CC", "Mandiri", D(80_000_000_000))],
        "levels_day": LATEST, "ownership": [(date(2026, 9, 30), D("0.31"), D("0.12"), D("0.49"))],
        "corp": [(date(2026, 8, 1), "cash_dividend", None, "Rp 125")], "latest": LATEST,
    }


def _with_zones(raw, n=400):
    """A stock whose every 5/10-session window had low 2% under and high 2% over the close (hand-checkable zones)."""
    D = Decimal
    days = [LATEST - timedelta(days=i) for i in range(n)][::-1]
    raw["zone_bars"] = [(d, D(5000), D(5100), D(4900), D(5000), D(1)) for d in days]
    raw["zone_days"] = [(d, D(5_000_000_000), D(1_000_000), D(0), D(0), D(1)) for d in days[-10:]]
    raw["zone_ladder"] = [(d, "AA", D(990), D(1), D(4950)) for d in days[-10:]]
    raw["bpi5"] = D("0.12")
    return raw


TRACK = {"BROKER2-ASING-AKUM": {"code": "failing", "label": "FAIL — no edge", "n": 1105, "small_n": False,
                                "edge_h5": {"t": "+0.15%", "c": "pos"}, "edge_after_cost": {"t": "-1.55%", "c": "neg"}}}


def test_view_formats_the_page_numbers():
    v = stockmod.build_view(_raw(), TRACK)
    assert v["close"] == "4,840" and v["chg"]["t"] == "-2.8%" and v["chg"]["c"] == "neg"
    assert v["comp"]["nff_d0"] == "-24.4B" and v["comp"]["nff_w1"] == "+486.6B" and v["comp"]["cons"] == "2/10"
    assert v["comp"]["quad_word"] == "Accumulation" and v["comp"]["quad_key"] == "q_accumulation"
    assert v["comp"]["bounds"] == "-6.0% and -0.4% of traded value"
    assert v["levels_day"] == "2026-11-03" and v["buyers"][0]["code"] == "YP" and v["sellers"][0]["code"] == "CC"


def test_summary_describes_and_never_advises():
    v = stockmod.build_view(_raw(), TRACK)
    text = " ".join(v["summary"])
    assert "BBCA closed at 4,840, down 2.8%" in text
    assert "net sellers of Rp24.4 billion" in text and "net buyers of Rp486.6 billion" in text
    assert "classed as Accumulation" in text
    assert "1 pattern apply to it today; none of them has a forward-test result above costs yet" in text
    assert text.endswith("It is not a recommendation.")
    for phrase in narrative.FORBIDDEN:
        assert phrase not in text.lower()


def test_passed_patterns_are_counted_in_the_summary():
    track = {"BROKER2-ASING-AKUM": dict(TRACK["BROKER2-ASING-AKUM"], code="ready", label="PASS")}
    assert "1 of them is above costs on the site's forward screen (not the register's verdict)" in " ".join(stockmod.build_view(_raw(), track)["summary"])


def test_tags_today_join_the_forward_test_verdict_and_unknown_tags_survive():
    v = stockmod.build_view(_raw(tags=("BROKER2-ASING-AKUM", "BRAND-NEW-TAG")), TRACK)
    by = {t["code"]: t for t in v["tags_today"]}
    assert by["BROKER2-ASING-AKUM"]["track"]["code"] == "failing"
    assert by["BRAND-NEW-TAG"]["track"] is None and by["BRAND-NEW-TAG"]["name"] == "BRAND-NEW-TAG"
    assert [h["date"] for h in v["history"]] == ["2026-11-03", "2026-10-31"]


def test_pattern_history_names_the_sample_of_each_day_and_reads_outcome_v2():
    raw = _raw()
    raw["tags"] = [(date(2026, 11, 12), "MARKUP", None, True), (date(2026, 11, 3), "MARKUP", None, False)]
    v = stockmod.build_view(raw, TRACK)
    assert [(h["date"], h["sample"]) for h in v["history"]] == [("2026-11-12", stockmod.SAMPLE_FORWARD), ("2026-11-03", stockmod.SAMPLE_IN)]
    src = __import__("inspect").getsource(stockmod)
    assert "SELECT session_date, tag, ret2_h5, session_date >= %s FROM signal_log" in src
    assert "SELECT session_date, tag, ret_h5" not in src


def test_price_zones_and_lot_size_come_from_the_stocks_own_history_and_the_chosen_capital():
    v = stockmod.build_view(_with_zones(_raw()), TRACK, balance=100_000_000, risk_pct=0.01)
    z = v["zones"]
    assert z["ref"] == "5,000" and not z["thin"]
    h10 = [h for h in z["horizons"] if h and h["h"] == 10][0]
    assert [x["price"] for x in h10["lows"]] == ["4,900", "4,900"] and [x["price"] for x in h10["highs"]] == ["5,100", "5,100"]
    assert [x["touched"] for x in h10["lows"]] == ["10%", "20%"] and [x["touched"] for x in h10["highs"]] == ["50%", "25%"]
    assert z["cost"][1]["price"] == "4,950" and z["vwap"][1]["price"] == "5,000"
    assert z["band"]["lo"] == "4,950" and z["band"]["hi"] == "5,000" and z["band"]["where"] == "inside"
    assert z["bpi5"] == "+12.0%"
    assert z["lots"]["lots"] == 77 and z["lots"]["stop"] == "4,900"              # 1% of 100 M / (100 + 0.3% x 9,900) per share
    assert stockmod.build_view(_with_zones(_raw()), TRACK)["zones"]["lots"] is None      # no capital typed yet


def test_a_thin_or_missing_history_means_no_zones_instead_of_made_up_ones():
    assert stockmod.build_view(_raw(), TRACK, balance=1e8)["zones"] is None                # no history rows at all
    thin = _with_zones(_raw(), n=60)
    z = stockmod.build_view(thin, TRACK, balance=1e8)["zones"]
    assert z["thin"] is True and z["lots"] is None and z["levels"] == []


def test_narrative_handles_sparse_input():
    out = narrative.stock_summary({"ticker": "ZZZZ"})
    assert out == ["This describes data. It is not a recommendation."]
    flat = narrative.stock_summary({"ticker": "ZZZZ", "close": 100, "chg": 0.0, "nff_d0": 0, "quadrant": "NETRAL"})
    assert "unchanged" in flat[0] and "flat (zero net flow)" in flat[1]


# ---- routes ------------------------------------------------------------------------------------

@pytest.fixture()
def client(monkeypatch):
    eod = date(2026, 10, 30)
    days = [eod - timedelta(days=i) for i in range(30) if (eod - timedelta(days=i)).weekday() < 5]
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=date(2026, 10, 31), eod_date=eod, price_counts={d: 962 for d in days},
        broker_counts={d: 190 for d in days}, ksei_month_end=date(2026, 9, 30)))
    monkeypatch.setattr(webapp, "_eval_version", lambda: ("ts", 1))
    monkeypatch.setattr(webapp, "_track_by_tag", lambda: TRACK)
    # The retail-flow panel and its weekly test read the database: nothing unless a test supplies it (never the real tables).
    monkeypatch.setattr(webapp.retailflowmod, "load_one", lambda t: {"days": [], "rows": []})
    monkeypatch.setattr(webapp.retail_research, "load_snapshot", lambda: None)
    monkeypatch.setattr(webapp, "_watchlist", lambda: ["TLKM"])                 # the user's list is a table: never the real one in a test
    webapp._STRIP_CACHE.clear()
    webapp._EVAL_CACHE.clear()
    webapp._ANALYSIS_CACHE.clear()
    webapp._RETAIL_TEST_CACHE.clear()
    webapp._STOCK_CACHE.clear()
    return TestClient(webapp.app)


def test_stock_page_renders_the_explanations_the_plan_calls_for(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()) if t == "BBCA" else None)
    r = client.get("/stock/bbca?capital=100&risk_pct=1")
    assert r.status_code == 200
    for needle in ("What happened to BBCA?", "Bank Central Asia", "classed as Accumulation", "Price zones",
                   "Not tested", "history, not a forecast", "4,900", "77 lots", "certain bounds", "Pattern history",
                   'href="/pattern/BROKER2-ASING-AKUM"', "Not investment advice"):
        assert needle in r.text, needle
    assert "buy now" not in r.text.lower()
    assert 'id="gl-data"' in r.text                          # popover data shipped with the page
    zones = r.text[r.text.index('aria-label="Price levels this stock reached'):]
    zones = zones[:zones.index("</thead>")]
    assert len(re.findall(r"<th[ >]", zones)) == 4 and zones.count('<th scope="col">') == 4          # a11y audit 3 Dec: the four column headers had no scope


def test_zone_bpi_note_names_the_one_session_top5_figure_and_what_was_tested(client, monkeypatch):
    # Audit 6 Dec 2026: the note printed the ONE-session top-5 BPI next to "the 5-session BPI test", as if the number were the tested one.
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()))
    t = re.sub(r"<[^>]+>", "", client.get("/stock/BBCA").text)
    assert "BPI of the top 5 houses, this session only: +12.0%" in t
    assert "test of its 5-session average" in t and "BPI today:" not in t


def test_unknown_or_malformed_tickers_are_404_not_500(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: None)
    for path in ("/stock/ZZZZ", "/stock/not-a-ticker", "/stock/AB"):
        r = client.get(path)
        assert r.status_code == 404 and "No data for" in r.text


def test_stock_page_database_failure_is_an_error_panel(client, monkeypatch):
    def boom(t):
        raise RuntimeError("db down")

    monkeypatch.setattr(stockmod, "load", boom)
    r = client.get("/stock/BBCA")
    assert r.status_code == 200 and "Cannot read the data" in r.text and "db down" in r.text


def test_risk_pct_is_clamped(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()))
    assert 'value="5.0"' in client.get("/stock/BBCA?capital=100&risk_pct=99").text
    assert 'value="0.1"' in client.get("/stock/BBCA?capital=100&risk_pct=0").text


def test_guide_lists_every_term_and_every_pattern_with_anchors(client):
    from vg.web import glossary

    r = client.get("/guide")
    assert r.status_code == 200
    for key in glossary.TERMS:
        assert f'id="{key}"' in r.text, key
    for tag in glossary.TAGS:
        assert f'id="tag-{tag}"' in r.text, tag
    assert "What this tool cannot do" in r.text and "Not investment advice" in r.text


def test_search_redirects_a_known_ticker_and_lists_terms_otherwise(client, monkeypatch):
    monkeypatch.setattr(webapp, "_ticker_exists", lambda t: t == "BBCA")

    class _Cur:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, *a, **k): pass
        def fetchall(self): return [("BBRI", "Bank Rakyat Indonesia")]

    class _Conn(_Cur):
        def cursor(self): return _Cur()

    monkeypatch.setattr(webapp, "connect", lambda: _Conn())
    r = client.get("/search?q=bbca", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/stock/BBCA"
    r = client.get("/search?q=edge")
    assert r.status_code == 200 and 'href="/guide#edge"' in r.text
    assert "Type a stock code" in client.get("/search").text


def test_every_page_has_the_search_box_and_the_disclaimer(client):
    for path in ("/", "/screener", "/ranking", "/coverage", "/guide"):
        r = client.get(path)
        assert r.status_code == 200
        assert 'action="/search"' in r.text, path
        assert re.search(r"[Nn]ot investment advice", r.text), path


# ---- stop & target test page -------------------------------------------------------------------

def _snapshot():
    from vg import risk_eval
    from vg.risk_eval import Bar, Sig

    flat = [Bar(100.0, 101.0, 99.0, 100.0)] * 10
    sigs = [(Sig(date(2026, 10, 1), "AAAA", tag, True), 100.0, 5.0, flat)
            for tag in (risk_eval.BASELINE, "BROKER2-ASING-AKUM") for _ in range(3)]
    return risk_eval.snapshot_payload(risk_eval.evaluate(sigs), (date(2026, 6, 3), date(2026, 10, 20)), min_n=1)


def test_snapshot_payload_is_json_safe_and_self_describing():
    import json

    p = _snapshot()
    json.dumps(p)
    assert p["targets"] == ["1", "2", "3"] and p["baseline"] == "ALL STOCKS" and p["window"] == ["2026-06-03", "2026-10-20"]
    assert p["scopes"]["all"][0]["tag"] == "ALL STOCKS" and set(p["scopes"]["all"][0]["r"]) == {"1", "2", "3"}


def test_risk_test_page_states_the_result_and_the_limits(client, monkeypatch):
    import datetime as dt

    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (_snapshot(), dt.datetime(2026, 11, 3, 9, 0)))
    r = client.get("/risk-test")
    assert r.status_code == 200
    for needle in ("Does the stop-and-target rule make the patterns pay?", "-1.70%", "simply", "Results by pattern",
                   "not a forward test", "All stocks (same rule)", 'href="/pattern/BROKER2-ASING-AKUM"',
                   'href="/risk-test?scope=liquid"'):
        assert needle in r.text, needle
    assert client.get("/risk-test?scope=liquid").status_code == 200
    assert client.get("/risk-test?scope=bogus").status_code == 200          # unknown scope falls back to all


def test_risk_test_page_without_a_saved_snapshot_says_how_to_create_it(client, monkeypatch):
    monkeypatch.setattr(webapp.risk_eval, "load_snapshot", lambda: None)      # the table answers: nothing saved
    webapp._RISK_CACHE.clear()
    r = client.get("/risk-test")
    assert r.status_code == 200 and "vg risk-eval --save" in r.text


def test_risk_and_research_pages_say_the_snapshot_could_not_be_read_when_the_database_fails(client, monkeypatch):
    # Audit 6 Dec 2026: a DB failure read as "No analysis saved yet", sending the owner to re-run a test that was saved fine.
    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(webapp.risk_eval, "load_snapshot", boom)
    monkeypatch.setattr(webapp.research, "load_snapshot", boom)
    webapp._RISK_CACHE.clear()
    webapp._RESEARCH_CACHE.clear()
    for path in ("/risk-test", "/research"):
        t = client.get(path).text
        assert "db down" in t and "No analysis saved yet" not in t, path


def test_stock_page_shows_the_evidence_next_to_the_levels(client, monkeypatch):
    import datetime as dt

    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()))
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (_snapshot(), dt.datetime(2026, 11, 3, 9, 0)))
    r = client.get("/stock/BBCA")
    assert "Has a rule like this paid off?" in r.text and "See the full test" in r.text
    assert "On " in r.text and "signals (3)" in r.text                      # the stock's own flagged pattern is listed
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (None, None))
    assert "Has a rule like this paid off?" not in inline_assets(client.get("/stock/BBCA").text)


def _with_charts(raw, n=30):
    D = Decimal
    days = [LATEST - timedelta(days=i) for i in range(n)][::-1]
    raw["chart_bars"] = [(d, D(4800 + i), D(4850 + i), D(4780 + i), D(4820 + i), D(1_000_000), D(1)) for i, d in enumerate(days)]
    raw["chart_flow"] = [(d, D(1_000_000_000 * (-1) ** i), D(-15_000_000_000), D(-1_000_000_000), D(250_000_000_000))
                         for i, d in enumerate(days)]
    return raw


PASSED = {"known": True, "passed": True, "verdict": "supported", "tested_on": "2026-11-19", "commit": "f029b5a", "d_dev": "+0.60%", "in_dev": "+1.10%"}
FAILED = {"known": True, "passed": False, "verdict": "not supported", "tested_on": "2026-11-19", "commit": "f029b5a", "d_dev": "-0.46%", "in_dev": "-1.96%"}


def test_view_builds_the_three_charts_and_draws_the_price_zone_levels_on_the_price_chart():
    v = stockmod.build_view(_with_zones(_with_charts(_raw())), TRACK, zone_evidence=PASSED)
    assert v["charts"]["price"].startswith("<svg") and "Low 10%" in v["charts"]["price"] and "High 50%" in v["charts"]["price"]
    assert [lv["kind"] for lv in v["lwc"]["price_levels"]] == ["stop", "stop", "target", "target"]
    assert v["charts"]["flow"].startswith("<svg") and v["charts"]["band"].startswith("<svg")


def test_no_zone_lines_are_drawn_unless_a_saved_test_passed():
    base = _with_zones(_with_charts(_raw()))
    for ev in (None, FAILED, {"known": False, "passed": False}):
        v = stockmod.build_view(base, TRACK, zone_evidence=ev)
        assert v["lwc"]["price_levels"] == [] and "Low 10%" not in v["charts"]["price"] and v["zone_note"]["drawn"] is False
        assert v["zones"]["horizons"][1] is not None                       # the descriptive table is still built
    assert stockmod.build_view(base, TRACK, zone_evidence=PASSED)["zone_note"]["drawn"] is True


def test_the_page_says_under_the_chart_why_no_area_is_drawn(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_with_charts(_raw())))
    monkeypatch.setattr(webapp, "_zone_evidence", lambda: FAILED)
    raw_html = client.get("/stock/BBCA").text
    t = inline_assets(raw_html)
    assert 'id="zone-note"' in t and "No entry, target or stop area is drawn" in t and "-0.46%" in t and "2026-11-19" in t and "f029b5a" in t
    assert "Dashed lines are the past 10-session" not in t and "data-levels='" not in raw_html        # no lines handed to the interactive chart either
    monkeypatch.setattr(webapp, "_zone_evidence", lambda: {"known": False, "passed": False})
    t = inline_assets(client.get("/stock/BBCA").text)
    assert "No test of such an area has passed yet" in t and "broker groups (foreign, local institutions, retail)" in t
    groups = {"known": True, "passed": False, "groups": [], "tested_on": "2026-11-19", "commit": "8139ff3",
              "detail": {"F": {"entry_area": "partial", "d_dev": "+0.66%"}, "R": {"entry_area": "not supported", "d_dev": "-1.36%"},
                         "L": {"entry_area": "not supported", "d_dev": "-0.83%"}}}
    forward = {"since": "2026-11-20", "commit": "b3be7c0", "needed_blocks": 30, "known": True, "eff_blocks": 4.5, "passed": False}
    monkeypatch.setattr(webapp, "_zone_evidence", lambda: {**FAILED, "groups": groups, "forward": forward})
    t = inline_assets(client.get("/stock/BBCA").text)
    assert "of broker groups were tested on 2026-11-19" in t and "none passed" in t and "8139ff3" in t
    assert "forward test of the foreign-houses version at 20 sessions has run since 2026-11-20" in t and "b3be7c0" in t and "(4.5 so far)" in t
    assert "no verdict before 30 effective blocks" in t
    assert "foreign houses: partial (+0.66% in development)" in t and "domestic retail houses: not supported (-1.36% in development)" in t
    assert "have not been tested yet" not in t
    monkeypatch.setattr(webapp, "_zone_evidence", lambda: PASSED)
    t = inline_assets(client.get("/stock/BBCA").text)
    assert 'id="zone-note"' not in t and "Dashed lines are the past 10-session" in t


def test_view_without_chart_data_has_no_charts_instead_of_empty_frames():
    v = stockmod.build_view(_raw(), TRACK)
    assert set(v["charts"]) == {"price", "price_m", "bpi", "bpi_m", "flow", "flow_m", "band", "band_m", "groups", "groups_m"} \
        and not any(v["charts"].values())


def test_stock_page_embeds_the_charts_with_their_explanations(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    r = client.get("/stock/BBCA")
    for needle in ("Price, last 90 sessions", "hollow = closed above the open", "per day", "certain range</a>",
                   'aria-labelledby="price-t price-d"', "<polyline"):
        assert needle in r.text, needle


# ---- pattern detail page ------------------------------------------------------------------------

def _pattern_raw():
    D = Decimal
    cal = [LATEST - timedelta(days=i) for i in range(30)][::-1]
    return {"tag": "BROKER2-ASING-AKUM",
            "monthly": [(date(2026, 10, 1), 400, D("0.0021"), 0.34, D("0.31")), (date(2026, 9, 1), 12, D("-0.0300"), 0.2, D("0.3"))],
            "last_day": LATEST, "n_latest": 77,
            "latest": [("BBCA", D(4840), D(4980), D(250_000_000_000)), ("TLKM", D(3000), D(3000), D(90_000_000_000))],
            "calendar": cal, "counts": {cal[-1]: 77, cal[-2]: 10}}


def _fwd_row(code="probation"):
    from vg.web import status as gate

    # the real verdict object for a sample below the minimum, so the page shows the label the gate really gives
    status = gate.classify({"n": 0}) if code == "probation" else type("S", (), {"code": code, "label": code.upper()})()
    cell = lambda t, c="": {"t": t, "c": c}  # noqa: E731
    return {"tag": "BROKER2-ASING-AKUM", "n": 1105, "span_days": 59, "edge_h1": cell("-0.07%", "neg"), "edge_h5": cell("+0.15%", "pos"),
            "edge_h10": cell("-0.24%", "neg"), "hit": "34%", "univ_hit": "31%", "n_liquid": 887, "edge_h5_liquid": cell("+0.79%", "pos"),
            "edge_after_cost": cell("-1.55%", "neg"), "status": status, "small_n": False}


def test_pattern_view_formats_months_and_latest_signals():
    from vg.web import pattern as patternmod

    v = patternmod.build_view(_pattern_raw(), _fwd_row(), None, None)
    assert v["name"] == "Foreign brokers certainly net buying into weakness" and v["family"] == "broker"
    assert v["monthly"][0] == {"month": "Oct 2026", "n": 400, "small": False, "edge": {"t": "+0.21%", "c": "pos"}, "hit": "34%", "uhit": "31%"}
    assert v["monthly"][1]["small"] is True
    assert v["latest"][0]["ticker"] == "BBCA" and v["latest"][0]["chg"]["t"] == "-2.8%" and v["latest"][0]["value"] == "250.0B"
    assert v["n_latest"] == 77 and v["chart"].startswith("<svg")
    assert {s["tag"] for s in v["siblings"]} >= {"BROKER2-ASING-DIST", "BROKER-ASING-AKUM"} and v["tag"] not in {s["tag"] for s in v["siblings"]}


def test_pattern_page_states_the_verdict_the_rule_and_the_evidence(client, monkeypatch):
    import datetime as dt

    from vg.web import pattern as patternmod

    monkeypatch.setattr(patternmod, "load", lambda t: _pattern_raw())
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: date(2026, 11, 5))    # the cache key; no database needed
    monkeypatch.setattr(webapp, "_cached_view_rows", lambda since, fresh=False: ([_fwd_row()], 0.0, True))
    monkeypatch.setattr(webapp.CONFIG, "forward_since", date(2026, 9, 4), raising=False)
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (_snapshot(), dt.datetime(2026, 11, 3, 9, 0)))
    r = client.get("/pattern/broker2-asing-akum")
    assert r.status_code == 200
    for needle in ("What does this pattern say?", "The exact rule", "Lower bound of foreign broker net buying", "Track record",
                   "Forward test since 2026-09-04", "Inconclusive", "Month by month", "small n", "Flagged on the latest session",
                   "77 stocks flagged", 'href="/stock/BBCA"', "How often it fires", "Related patterns", "Not investment advice"):
        assert needle in r.text, needle
    assert "BROKER2-ASING-AKUM" in r.text and "It is not a trade instruction" in r.text
    assert r.text.count(">Inconclusive<") == 2 and "context only" in r.text
    # the screen is told apart from the register's verdict, with the date counted from the exchange calendar (home.forward_status)
    assert "The screen is not a verdict" in r.text and "(at the earliest 15 Feb 2027)" in r.text     # the full history never gets a verdict


def test_unknown_pattern_is_404(client):
    r = client.get("/pattern/NOT-A-PATTERN")
    assert r.status_code == 404 and "Unknown pattern" in r.text


def test_pattern_chips_everywhere_link_to_the_pattern_page(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    assert 'href="/pattern/BROKER2-ASING-AKUM"' in inline_assets(client.get("/stock/BBCA").text)
    assert 'href="/pattern/AKUM-ASING"' in inline_assets(client.get("/guide").text)
    assert "Open the pattern page" in inline_assets(client.get("/guide").text)


# ---- phones ---------------------------------------------------------------------------------------

def test_stock_page_ships_both_chart_variants_and_css_swaps_them(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    t = inline_assets(client.get("/stock/BBCA").text)
    assert t.count('class="chart-wide"') == 3 and t.count('class="chart-narrow"') == 3
    assert 'aria-labelledby="price-t price-d"' in t and 'aria-labelledby="price-m-t price-m-d"' in t
    assert ".chart-wide { display:none; }" in t and "grid kpis" in t


def test_screener_and_ranking_lists_become_cards_with_a_label_on_every_value(client, monkeypatch):
    row = {"ticker": "BBCA", "in_wl": False, "held": False, "quad": "AKUMULASI", "price": "4,840", "chg": {"t": "-2.8%", "c": "neg"},
           "nff_d0": "-24B", "nff_d0_c": "neg", "nff_w1": "+486B", "nff_w1_c": "pos", "bkr_net": "+1B", "bkr_net_c": "pos", "cr3": "62%",
           "cons": "2/10", "ksei": "↓", "tags": "AKUM-ASING", "tag_list": ["AKUM-ASING"]}
    monkeypatch.setattr(webapp, "_screener_view", lambda: (date(2026, 11, 3), [row]))
    t = client.get("/screener").text
    assert 'class="cards"' in t and 'role="cell"' in t
    for label in ("Quadrant", "Price", "Change", "Foreign today", "Foreign 1 week", "Foreign brokers", "Top-3 share",
                  "Days in a row", "KSEI trend", "Why it appears"):
        assert f'data-label="{label}"' in t, label
    panel = {"title": "Biggest foreign buying", "note": "n", "total": 5,
             "rows": [{"rank": 1, "ticker": "BBCA", "quad": "AKUMULASI", "val": "+1B", "val_c": "pos", "price": "4,840",
                       "chg": {"t": "-2.8%", "c": "neg"}, "tags": "AKUM-ASING", "tag_list": ["AKUM-ASING"]}]}
    monkeypatch.setattr(webapp, "_ranking_view", lambda h: (date(2026, 11, 3), "5d", [panel], []))
    r = client.get("/ranking").text
    assert 'class="cards"' in r and 'class="rk">#1<' in r and 'data-label="Net flow"' in r


def test_wide_analysis_tables_become_cards_on_a_phone_and_keep_a_sticky_first_column_on_a_desktop(client, monkeypatch):
    import datetime as dt

    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (_snapshot(), dt.datetime(2026, 11, 3, 9, 0)))
    t = inline_assets(client.get("/risk-test").text)
    assert 'class="sticky cards' in t and 'data-label="1R stop"' in t       # phone: one card per pattern, every value labelled
    assert "table.sticky th:first-child" in t and "table.cards.sticky th:first-child" in t


def test_price_zone_defaults_come_from_env_the_same_settings_the_digest_uses(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()))
    cfg = webapp.CONFIG
    monkeypatch.setattr(cfg, "fee_pct", 0.005, raising=False)
    monkeypatch.setattr(cfg, "account_balance", 50_000_000.0, raising=False)
    monkeypatch.setattr(cfg, "risk_pct", 0.02, raising=False)
    t = inline_assets(client.get("/stock/BBCA").text)
    assert "0.5% round-trip fee" in t
    assert 'name="capital"' in t and 'value="50.0"' in t and 'value="2.0"' in t
    assert "lots" in t                                                      # a lot count appears without typing anything


# ---- "Is the edge real?" (K10-K13) -----------------------------------------------------------------

def _research_payload(with_forward=False):
    import random

    from vg import research as rs

    rng = random.Random(4)
    days = [date(2023, 1, 2) + timedelta(days=i) for i in range(900) if (date(2023, 1, 2) + timedelta(days=i)).weekday() < 5][:600]

    def tag(mean, cost):
        n = [6.0] * len(days)
        raw = [6 * (mean + rng.gauss(0, 0.007)) for _ in days]
        return {"n": n, "raw": raw, "neut": list(raw), "cost": [6 * cost] * len(days)}

    res = rs.analyze(days, {"BROKER2-ASING-AKUM": tag(0.03, 0.005), "AKUM-ASING": tag(0.0, 0.005)}, {}, reps=200)
    out = {"window": ["2023-01-02", "2025-04-30"], "forward_since": "2026-09-04",
           "params": {"block": 5, "reps": 200, "embargo": 10, "fee": 0.003, "qty_idr": 100_000_000, "kappa": 0.5, "alpha": 0.05},
           "results": {"all": {"full": res}, "liquid": {"full": res}}}
    if with_forward:
        out["results"]["all"]["forward"] = res
    return out


def test_research_page_reports_survivors_and_labels_everything_else(client, monkeypatch):
    import datetime as dt

    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_research_payload(), dt.datetime(2026, 11, 3, 23, 0)))
    r = client.get("/research")
    assert r.status_code == 200
    for needle in ("Do any of the patterns have an edge that survives scrutiny?", "1 of 2</b> patterns survive all of it",
                   "Candidate: survives costs, factors and time", "No evidence of an edge", "Matched edge", "After costs",
                   'href="/pattern/BROKER2-ASING-AKUM"', "not a forward test", "Not removed yet: beta, the median and worst case",
                   "q matched", "Folds + matched", "do <i>not</i> carry the same pattern"):
        assert needle in r.text, needle
    assert 'href="/research?scope=liquid&amp;sample=full"' in r.text
    assert "Forward window" not in r.text                                    # no forward results saved -> no dead link
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_research_payload(True), dt.datetime(2026, 11, 3, 23, 0)))
    assert "Forward window (since 2026-09-04)" in client.get("/research").text
    assert client.get("/research?scope=liquid&sample=forward").status_code == 200
    assert client.get("/research?scope=bogus&sample=bogus").status_code == 200


def test_research_page_without_a_snapshot_says_how_to_create_it(client, monkeypatch):
    monkeypatch.setattr(webapp.research, "load_snapshot", lambda: None)
    webapp._RESEARCH_CACHE.clear()
    r = client.get("/research")
    assert r.status_code == 200 and "vg research --save" in r.text


def test_pattern_page_shows_the_research_evidence_when_available(client, monkeypatch):
    import datetime as dt

    from vg.web import pattern as patternmod

    monkeypatch.setattr(patternmod, "load", lambda t: _pattern_raw())
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: date(2026, 11, 5))    # the cache key; no database needed
    monkeypatch.setattr(webapp, "_cached_view_rows", lambda since, fresh=False: ([_fwd_row()], 0.0, True))
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (None, None))
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_research_payload(), dt.datetime(2026, 11, 3, 23, 0)))
    t = client.get("/pattern/BROKER2-ASING-AKUM").text
    for needle in ("Edge [interval]", "Candidate: survives costs, factors and time", "After modelled costs", "q-value", "by half-year", "Market up (60-day trend)"):
        assert needle in t, needle
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (None, None))
    assert "Edge [interval]" not in client.get("/pattern/BROKER2-ASING-AKUM").text


def test_public_visitors_do_not_get_the_private_research_numbers_on_the_pattern_page(client, monkeypatch):
    # Owner decision 6 Dec 2026: /research is private, so its intervals, q-value, folds and regimes are not shown on public /pattern pages.
    import datetime as dt

    from vg.web import pattern as patternmod

    monkeypatch.setattr(patternmod, "load", lambda t: _pattern_raw())
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: date(2026, 11, 5))
    monkeypatch.setattr(webapp, "_cached_view_rows", lambda since, fresh=False: ([_fwd_row()], 0.0, True))
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (None, None))
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_research_payload(), dt.datetime(2026, 11, 3, 23, 0)))
    monkeypatch.setattr(webapp.CONFIG, "web_public", True, raising=False)
    t = re.sub(r"<script.*?</script>", "", client.get("/pattern/BROKER2-ASING-AKUM").text, flags=re.S)     # the glossary popover data names every term
    for needle in ("Edge [interval]", "q-value", "by half-year", "Market up (60-day trend)", "Is the edge real?"):
        assert needle not in t, needle
    assert "Month by month" in t or "BROKER2-ASING-AKUM" in t                    # the rest of the page is still there


def test_research_glossary_terms_exist_for_every_term_the_page_uses():
    from vg.web import glossary

    for key in ("ci95", "eff_blocks", "neutral_edge", "net_edge", "fdr_q", "folds_pos", "regime"):
        assert key in glossary.TERMS and glossary.TERMS[key].group == "research"


# ---- /health ---------------------------------------------------------------------------------------

def test_health_page_shows_checks_progress_and_when_you_hear_from_the_system(client, monkeypatch):
    from vg import status as st

    view = {"level": "warn", "headline": "1 warning", "now": "04 Nov 2026 08:00", "last_report": "04 Nov 2026 07:59", "budget": 15000,
            "checks": [{"level": "ok", "name": "EOD", "text": "3 Nov 2026", "mark": "\u2713"},
                       {"level": "warn", "name": "Backup", "text": "backup-2026-10-20 (15 days old)", "mark": "\u26a0"}],
            "progress": st.deep_progress({"total_days": 805, "pending_days": 705, "pending_calls": 150_000}),
            "last_deep": {"status": "ok", "calls": 15000, "error": None, "started_at": "2026-11-04T00:12:00+07:00"},
            "recent": [{"phase": "compute", "status": "ok", "rows": 361, "started_at": "2026-11-03T19:25:00+07:00"},
                       {"phase": "collect_broker", "status": "error", "rows": 0, "started_at": "2026-11-03T19:26:00+07:00"}]}
    monkeypatch.setattr(webapp, "_health_view", lambda: view)
    webapp._HEALTH_CACHE.clear()
    r = client.get("/health")
    assert r.status_code == 200
    for needle in ("Is the system running?", "1 warning", "backup-2026-10-20 (15 days old)", 'role="progressbar"', 'aria-valuenow="12"',
                   "705 days and about 150,000 calls left", "Latest run of each job", "When you hear from the system",
                   "healthchecks.io", "no message means something is wrong"):
        assert needle in r.text, needle
    assert 'href="/health"' in r.text


def test_health_page_database_failure_is_an_error_panel_not_a_crash(client, monkeypatch):
    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(webapp, "_health_view", boom)
    webapp._HEALTH_CACHE.clear()
    r = client.get("/health")
    assert r.status_code == 200 and "Cannot read the data" in r.text and "db down" in r.text


# ---- session sentences and rows (today.py; the Today page itself was merged into /market on 5 Dec 2026, see test_web_market.py) -------

def _session_raw():
    D = Decimal
    row = lambda tk, c, p, v, d0, w1, q, cons, lo, hi, n: (tk, D(c), D(p), D(v), D(d0), D(w1), q, cons, lo, hi, n)  # noqa: E731
    return {"ihsg": (D("7500"), D("7600")), "breadth": (300, 550, 100, D("12000000000000")),
            "foreign": (D("-900000000000"), D("-850000000000")),
            "lists": {"watch": [row("BBCA", 4840, 4980, 250_000_000_000, -24_400_000_000, 486_600_000_000, "AKUMULASI", 2, None, None, 3)],
                      "inflow": [row("ASII", 4750, 4860, 90_000_000_000, 46_000_000_000, 160_000_000_000, "MARKUP", 7, None, None, 1)],
                      "outflow": [row("TLKM", 3000, 3100, 120_000_000_000, -30_000_000_000, -200_000_000_000, "MARKDOWN", 1, None, None, 2)]}}


def test_session_sentences_describe_the_market_and_the_rows_are_formatted():
    from vg.web import today

    raw = _session_raw()
    sentences = today.market_sentences(raw)
    assert sentences[0] == "The Jakarta Composite closed at 7,500, down 1.32%."
    assert "300 stocks rose, 550 fell and 100 were unchanged" in sentences[1] and "Rp12.0 trillion" in sentences[1]
    assert "net sellers of Rp900.0 billion" in sentences[2] and "in liquid stocks alone" in sentences[2]
    v = today.session_view(raw["lists"])
    w = v["watch"][0]
    assert w["ticker"] == "BBCA" and w["chg"]["t"] == "-2.8%" and w["w1"] == "+486.6B" and w["d0"] == "-24.4B" and w["quad_word"] == "Accumulation"
    assert w["n_tags"] == 3 and v["inflow"][0]["quad_word"] == "Markup" and v["outflow"][0]["d0_c"] == "neg" and v["liquid_bn"] == 5
    assert today.session_view(None) == {"watch": [], "inflow": [], "outflow": [], "liquid_bn": 5}


def test_pattern_data_is_cached_per_pattern(client, monkeypatch):
    from vg.web import pattern as patternmod

    calls = []
    monkeypatch.setattr(patternmod, "load", lambda t: (calls.append(t), _pattern_raw())[1])
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: LATEST)
    monkeypatch.setattr(webapp, "_cached_view_rows", lambda since, fresh=False: ([], 0.0, True))
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (None, None))
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (None, None))
    webapp._PATTERN_CACHE.clear()
    client.get("/pattern/BROKER2-ASING-AKUM")
    client.get("/pattern/BROKER2-ASING-AKUM")
    assert calls == ["BROKER2-ASING-AKUM"]
    client.get("/pattern/AKUM-ASING")
    client.get("/pattern/BROKER2-ASING-AKUM?fresh=1")
    assert calls == ["BROKER2-ASING-AKUM", "AKUM-ASING", "BROKER2-ASING-AKUM"]


def test_every_page_carries_the_theme_button(client):
    for path in ("/guide", "/health"):
        assert 'id="theme-btn"' in client.get(path).text


# ---- net flow by broker group ------------------------------------------------------------------------------------

def _with_brokers(raw, copy_last=False, n=12):
    """Per-broker rows for the chart days: foreign AK, retail YP, other ZZ. Every day's table is different (scaled by
    the day number) unless `copy_last`, which makes the last day an exact copy of the day before it."""
    raw = _with_charts(raw, n=n)
    flows, levels = [], []
    for i, r in enumerate(raw["chart_flow"]):
        d = r[0]
        k = i if (copy_last and i == len(raw["chart_flow"]) - 1) else i + 1
        D = Decimal
        flows.append((d, "AK", D(100 * k), D(40 * k)))
        levels += [(d, "B", "AK", D(100 * k)), (d, "S", "AK", D(40 * k)), (d, "B", "YP", D(30 * k)),
                   (d, "S", "YP", D(90 * k)), (d, "B", "ZZ", D(20 * k)), (d, "S", "ZZ", D(20 * k))]
    raw["chart_brokers"] = {"flows": flows, "levels": levels}
    return raw


def test_group_series_splits_into_three_groups_that_add_to_zero_as_a_share_of_value():
    g = stockmod.group_series(_with_brokers(_raw()))
    assert g and len(g["days"]) == 12 and g["hidden"] == 0
    i = 0                                                                      # day 1: value = 250,000,000,000 in _with_charts
    value = 250_000_000_000
    assert g["foreign"][0][i] == pytest.approx(60 / value) and g["retail"][0][i] == pytest.approx(-60 / value)
    assert g["other"][0][i] == pytest.approx(0.0)
    assert g["churn"][i] == pytest.approx((40 + 30 + 20) / value)


def test_group_series_leaves_out_a_day_that_is_an_exact_copy_of_the_previous_one():
    g = stockmod.group_series(_with_brokers(_raw(), copy_last=True))
    assert g["hidden"] == 1 and g["foreign"][0][-1] is None and g["churn"][-1] is None
    assert g["foreign"][0][-2] is not None


def test_group_series_is_none_without_broker_rows_or_ladders():
    assert stockmod.group_series(_with_charts(_raw())) is None
    raw = _with_brokers(_raw())
    raw["chart_brokers"]["levels"] = []
    assert stockmod.group_series(raw) is None


def test_view_and_page_show_the_group_chart_with_its_caveats(client, monkeypatch):
    v = stockmod.build_view(_with_brokers(_raw()), TRACK)
    assert v["charts"]["groups"].startswith("<svg") and v["charts"]["groups_m"].startswith("<svg") and v["group_hidden"] == 0
    monkeypatch.setattr(stockmod, "load", lambda t: _with_brokers(_raw(), copy_last=True))
    r = client.get("/stock/BBCA")
    for needle in ("Who is buying and selling?", "Net flow by group</a>", "round-trip</a>", "an estimate", "not proof of a market maker", "share one scale",
                   "1 day left out", 'aria-labelledby="groups-t groups-d"', 'aria-labelledby="groups-m-t groups-m-d"'):
        assert needle in r.text, needle


# ---- 'On this page' + folded secondary sections ------------------------------------------------------------

def test_stock_page_sections_have_anchors_for_the_on_this_page_bar(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    t = inline_assets(client.get("/stock/BBCA").text)
    assert '<nav id="toc" class="toc" aria-label="On this page" hidden></nav>' in t       # hidden until the script fills it
    for sid in ("patterns", "risk", "last-sessions", "historical-edge", "ownership", "filings", "brokers"):      # was "recent": that id belongs to the sidebar nav
        assert re.search(rf'class="panel[^"]*" id="{sid}"', t), sid
        assert f'["{sid}", ' in t, sid                                                          # every anchor has a short label in the bar
    assert t.index('id="toc"') < t.index('id="patterns"')                                    # the bar comes before the sections


def test_secondary_sections_start_folded_with_their_heading_visible(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    t = inline_assets(client.get("/stock/BBCA").text)
    for sid, heading in (("brokers", "Biggest brokers"), ("ownership", "Ownership (KSEI, monthly)"),
                         ("filings", "Ownership filings")):
        assert re.search(rf'<details class="panel fold" id="{sid}">\s*<summary><h2>{re.escape(heading)}', t), sid
    assert 'class="panel fold" id="patterns"' not in t and '<details class="panel fold" id="risk"' not in t   # the core stays open


def test_the_ownership_filings_panel_links_to_the_insider_page_for_this_stock(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    t = client.get("/stock/BBCA").text
    panel = t.split('id="filings"', 1)[1].split("</details>", 1)[0]
    assert '<a href="/insider?ticker=BBCA">All filings for BBCA on the Insider filings page</a>' in panel


def test_corp_detail_shows_a_bare_cash_dividend_as_rupiah_and_leaves_ratios_alone():
    from vg.web.stock import corp_detail

    assert corp_detail("cash_dividend", "1", "55") == "Rp 55 per share"          # KSEI: proceed 55, instrument IDR
    assert corp_detail("cash_dividend", None, "1.250,5") == "Rp 1.250,5 per share"
    assert corp_detail("cash_dividend", None, "Rp 125") == "Rp 125"    # already labelled: not doubled
    assert corp_detail("stock_dividend", "5", "1") == "1"
    assert corp_detail("rights", "5 : 1", None) == "5 : 1"
    assert corp_detail("cash_dividend", None, None) == ""


def test_stock_page_shows_the_same_retail_flow_as_the_lists(client, monkeypatch):
    from .test_web_retailflow import DAYS, B, raw_row

    monkeypatch.setattr(stockmod, "load", lambda t: _raw() if t == "BBCA" else None)
    monkeypatch.setattr(webapp.retailflowmod, "load_one", lambda t: {"days": DAYS, "rows": [
        raw_row("BBCA", 2300 * B, 3117 * B, 17700 * B, sold=10, rbv=448e6, rsv=602e6, px_before=4900, px_now=5500, chg=0.122, px_prev=5450)]})
    t = client.get("/stock/BBCA").text
    for needle in ('id="retail-flow"', "Retail flow, last 15 sessions", "On the Non-retail flow (retail net selling) list",
                   'href="/retail-flow#sell"', "-817.0B", "4,900 → 5,500", "today +0.9%", "tested: no edge"):
        assert needle in t, needle


def test_stock_page_says_why_a_stock_is_not_on_either_list_and_survives_a_failure(client, monkeypatch):
    from .test_web_retailflow import DAYS, B, raw_row

    monkeypatch.setattr(stockmod, "load", lambda t: _raw() if t == "BBCA" else None)
    monkeypatch.setattr(webapp.retailflowmod, "load_one", lambda t: {"days": DAYS, "rows": [raw_row("BBCA", 100 * B, 140 * B, 2000 * B)]})
    assert "Not on either list</b>: the retail net is below 5% of traded value" in client.get("/stock/BBCA").text
    webapp._ANALYSIS_CACHE.clear()

    def boom(t):
        raise RuntimeError("db down")

    monkeypatch.setattr(webapp.retailflowmod, "load_one", boom)
    t = client.get("/stock/BBCA").text
    assert "Retail flow</h2><p class=\"note\">Could not be read (RuntimeError)" in t and "Price zones" in t


def test_the_title_card_then_the_tabs_then_the_overview_grid_then_the_rest():
    from pathlib import Path
    html = Path("src/vg/web/templates/stock.html").read_text(encoding="utf-8")
    js = Path("src/vg/web/static/js/stock.js").read_text(encoding="utf-8")
    order = ['<section class="stock-head panel"', '<nav id="toc" class="toc"', '<div class="ov-grid" id="overview">', 'id="price"',
             '<div class="ov-right">', 'class="panel ov-profile"', '<section class="panel peers"', 'id="summary"', 'id="broker-map"']
    pos = [html.index(x) for x in order]
    assert pos == sorted(pos)
    assert '["Overview", [["price", "Price"], ["summary", "Summary"]]]' in js      # the first group opens the Overview



def _toc_groups():
    """GROUPS from stock.js as [(label, [(id, label), ...]), ...]: parsed from the shipped script, not copied into the test."""
    import json
    from pathlib import Path
    js = Path("src/vg/web/static/js/stock.js").read_text(encoding="utf-8")
    body = js[js.index("var GROUPS = ") + len("var GROUPS = "):]
    return json.loads(body[:body.index("];") + 1])


def test_the_menu_categories_have_the_names_and_order_of_the_category_headers_in_the_page():
    from pathlib import Path
    html = Path("src/vg/web/templates/stock.html").read_text(encoding="utf-8")
    heads = [h.replace("&amp;", "&") for h in re.findall(r'class="cat-name" id="cat-[a-z]+-h">([^<]+)<', html)]
    menu = [g[0] for g in _toc_groups()]
    assert menu == ["Overview"] + heads, (menu, heads)          # Overview has no header: it is the cards above the first category


def test_the_menu_links_follow_the_document_order_and_each_target_exists_once(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    t = client.get("/stock/BBCA").text
    ids = [i for _, items in _toc_groups() for i, _ in items]
    assert len(ids) == len(set(ids))
    seen = [(i, [m.start() for m in re.finditer(rf'\bid="{re.escape(i)}"', t)]) for i in ids]
    present = [(i, p[0]) for i, p in seen if p]
    # 6 Dec 2026: the pattern began with a raw backspace (0x08) instead of \b, so it matched nothing and this test checked nothing.
    assert len(present) >= 10, f"only {len(present)} of {len(ids)} menu targets found: the pattern no longer matches the page"
    assert all(len(p) == 1 for _, p in seen if p), seen          # an anchor that exists is unique
    assert [p for _, p in present] == sorted(p for _, p in present), present     # the menu reads in the order the page does


def test_the_menu_is_two_rows_categories_then_the_links_of_the_one_in_view():
    from pathlib import Path
    js = Path("src/vg/web/static/js/stock.js").read_text(encoding="utf-8")
    css = Path("src/vg/web/static/css/stock.css").read_text(encoding="utf-8")
    assert 'bar.className = "toc-tabs"' in js and 'ul.className = "toc-sub"' in js
    assert "tab.href" not in js                  # chart.js hides the flow card's link with a[href="#flow"]: a category button must never match it
    assert "nav.toc .toc-tabs" in css and "nav.toc ul.toc-sub[hidden] { display:none; }" in css      # `nav.toc ul { display:flex }` would otherwise beat [hidden]
    assert "toc-group" not in css and "toc-cat" not in css


def test_the_executive_summary_points_fill_the_panel_instead_of_a_narrow_column():
    from pathlib import Path
    css = Path("src/vg/web/static/css/base.css").read_text(encoding="utf-8")
    rule = next(line for line in css.splitlines() if line.startswith(".panel.exec > ul.exec-list"))
    assert "max-width:none" in rule and "repeat(3, minmax(0, 1fr))" in rule     # beats `.panel > ul:not(.legend) { max-width:72ch }`


# ---- Overview: 52-week line, same-sector stocks, the watchlist star (22 Nov 2026) ----------------------------------------------------

def _range_rows(n, start=date(2025, 11, 3), split_from=None):
    """n weekday sessions, close rising 100 -> 100 + n - 1, high = close + 5, low = close - 5; before `split_from` the raw prices are
    doubled with split factor 0.5 (a 2:1 split), so the adjusted series is the same straight line."""
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            c = 100 + len(out)
            f = 0.5 if split_from and d < split_from else 1
            out.append((d, Decimal(c + 5) / Decimal(f), Decimal(c - 5) / Decimal(f), Decimal(c) / Decimal(f), Decimal(str(f))))
        d += timedelta(days=1)
    return out


def test_range52_places_the_close_in_the_year_and_reads_three_returns():
    rows = _range_rows(250)
    r = stockmod.range52(rows)
    assert r["lo"] == "95" and r["hi"] == "354" and r["n"] == 250 and r["since"] == "2025-11-03"
    assert r["pos"] == round((349 - 95) / (354 - 95) * 100, 1)
    assert r["r52"]["t"] == f"{(349 / 100 - 1) * 100:+.1f}%"
    assert r["from_high"]["t"] == f"{(349 / 354 - 1) * 100:+.1f}%" and r["from_high"]["c"] == "neg"
    last_2025 = max(c for d, _h, _l, c, _f in rows if d.year == 2025)
    assert r["ytd"]["t"] == f"{(349 / float(last_2025) - 1) * 100:+.1f}%"


def test_range52_uses_split_adjusted_prices_and_needs_enough_sessions():
    assert stockmod.range52(_range_rows(250, split_from=date(2026, 3, 2))) == stockmod.range52(_range_rows(250))
    assert stockmod.range52(_range_rows(119)) is None and stockmod.range52([]) is None
    no_year_before = stockmod.range52(_range_rows(130, start=date(2026, 1, 5)))
    assert no_year_before["ytd"]["t"] == "N/A" or no_year_before["ytd"]["t"] in ("—", "n/a")


def test_peers_never_list_the_stock_itself_and_keep_the_loaded_order():
    rows = [("BBRI", Decimal(3080), Decimal(3090), 9e11), ("BBCA", Decimal(5550), Decimal(5650), 8e11),
            ("BMRI", Decimal(5000), Decimal(4900), 5e11)]
    p = stockmod.peers_view(rows, "BBCA")
    assert [x["ticker"] for x in p] == ["BBRI", "BMRI"] and p[1]["chg"]["c"] == "pos"
    assert stockmod.peers_view([], "BBCA") == [] and len(stockmod.peers_view(rows * 5, "ZZZZ", n=6)) == 6


def test_the_title_card_has_a_watchlist_star_that_posts_and_returns_to_the_stock(client, monkeypatch):
    raw = {**_raw(), "peers": [("BBRI", Decimal(3080), Decimal(3090), 9e11)], "range_rows": _range_rows(250)}
    monkeypatch.setattr(stockmod, "load", lambda t: raw)
    t = client.get("/stock/BBCA").text
    head = re.search(r'<section class="stock-head panel".*?</section>', t, re.DOTALL).group(0)
    assert '<form method="post" action="/watchlist/add">' in head and 'name="tickers" value="BBCA"' in head
    assert 'name="next" value="/stock/BBCA"' in head and "★ Watchlist" in head and '<h1>BBCA' in head
    assert '<header class="pagehead">' not in t                                 # one title: the card's
    assert 'class="range52"' in t and "From 52W high" in t and 'href="/stock/BBRI"' in t
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(webapp, "_watchlist", lambda: ["BBCA"])
    head = re.search(r'<section class="stock-head panel".*?</section>', client.get("/stock/BBCA").text, re.DOTALL).group(0)
    assert 'action="/watchlist/remove"' in head and 'name="ticker" value="BBCA"' in head and "★ On watchlist" in head


def test_an_unknown_stock_still_gets_the_plain_page_title(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: None)
    t = client.get("/stock/ZZZZ").text
    assert '<header class="pagehead"><h1>ZZZZ' in t and 'class="stock-head' not in t


def test_the_stock_page_shows_the_holders_above_1pct_panel_and_the_largest_holder(client, monkeypatch):
    from tests.test_holders1pct import _db_rows
    monkeypatch.setattr(stockmod, "load", lambda t: {**_raw(), "holders1": _db_rows()})
    t = client.get("/stock/BBCA").text
    panel = re.search(r'<div class="panel" id="holders1pct">.*?</div>\s*{%|<div class="panel" id="holders1pct">.*?Months on file', t, re.DOTALL)
    assert panel and "Shareholders above 1%" in t and "677.3M lot" in t and "Controller" in t
    assert "Changes since 2026-09-30" in t and "New above 1%" in t and "No longer above 1%" in t
    assert "Largest holder" in t and "PT DWIMURIA INVESTAMA ANDALAN 54.94%" in t
    assert 'href="https://www.idx.co.id/Media/w/oct.xlsx"' in t
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    assert 'id="holders1pct"' not in client.get("/stock/BBCA").text                # no data: no panel


# ---- agreed view changes: English, chart cards, flow card ---------------------------------------------


def test_stock_page_has_no_indonesian_order_sizes(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()) if t == "BBCA" else None)
    r = client.get("/stock/BBCA")
    assert r.status_code == 200
    assert "juta" not in r.text.lower(), "an order size or label still carries the old Indonesian word"
    assert "million" in r.text, "the new 'million' order sizes were not rendered"


def test_stock_page_sector_is_shown_in_english(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw(sector="Keuangan")) if t == "BBCA" else None)
    r = client.get("/stock/BBCA")
    assert r.status_code == 200
    assert "Financials" in r.text, "the sector was not translated to English on the stock page"
    assert "Keuangan" not in r.text, "the Indonesian sector name is still shown on the stock page"


def test_chart_svg_fills_the_card_with_no_fixed_cap(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()) if t == "BBCA" else None)
    t = inline_assets(client.get("/stock/BBCA").text)
    assert "max-width:1040px" not in t, "the chart-wide CSS still carries a fixed pixel cap"
    # the svg itself keeps its inline design-width cap (other pages rely on it); only this page lifts it, and an inline style
    # can only be beaten by !important
    assert 'style="max-width:720px;' in t, "the chart svg lost its inline default cap"
    assert ".chart-wide > svg { display:block; width:100%; max-width:none !important; }" in t, "the stock page does not lift the cap"


def test_execution_table_puts_the_amount_on_its_own_line(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()) if t == "BBCA" else None)
    t = inline_assets(client.get("/stock/BBCA").text)
    assert 'Rp25 million<span class="sub">Rp25,000,000</span>' in t, "the execution row label and amount are not rendered"
    assert "#execution td.key .sub { display:block;" in t, "the amount runs into the label ('Rp25 millionRp25,000,000')"


def test_flow_card_hidden_flag_set_by_chart_js():
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "src" / "vg" / "web" / "static" / "js" / "chart.js").read_text(encoding="utf-8")
    assert 'card.classList.add("lwc-hide")' in src, "chart.js does not set the hidden flag on the flow card"
    assert 'name === "flow"' in src, "chart.js does not hide the flow card when its pane is drawn"


def test_a_menu_link_hidden_by_chart_js_is_not_drawn(client, monkeypatch):
    # 6 Dec 2026, live /stock/BBCA: chart.js sets `hidden` on the "Foreign flow" link once the flow pane moves into the price chart, but
    # `nav.toc a { display:inline-flex }` beat the attribute, so the link stayed in the menu (28 px) and a click went nowhere.
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()) if t == "BBCA" else None)
    t = inline_assets(client.get("/stock/BBCA").text)
    assert "nav.toc a { display:inline-flex;" in t                        # the rule that overrides [hidden] is still there...
    assert "nav.toc a[hidden], nav.toc li:has(> a[hidden]) { display:none; }" in t, "a hidden menu link is still drawn"


def test_first_visit_after_new_data_shows_the_new_rows(client, monkeypatch):
    # 24 Nov 2026: the stock cache served the page built before the evening run on the first visit after it (stale-while-revalidate),
    # so the owner had to reload. A new run_log id (app._data_version) now makes that first visit wait for the rebuild. The loader and the
    # token are swapped through one dict, not monkeypatch.setattr, because conftest clears the page caches on every setattr.
    state = {"version": 1, "name": "Bank Central Asia (before the run)"}

    def load(t):
        raw = _with_charts(_raw()) if t == "BBCA" else None
        if raw:
            raw["meta"] = (state["name"], raw["meta"][1])
        return raw

    monkeypatch.setattr(stockmod, "load", load)
    monkeypatch.setattr(webapp, "_data_version", lambda: state["version"])
    assert "(before the run)" in client.get("/stock/BBCA").text
    state.update(version=2, name="Bank Central Asia (after the run)")
    assert "(after the run)" in client.get("/stock/BBCA").text           # the very first visit, no second reload
    state["name"] = "Bank Central Asia (not yet run)"                    # same version: the cached page is reused, nothing reloaded
    assert "(after the run)" in client.get("/stock/BBCA").text


def test_every_id_on_the_stock_page_is_unique(client, monkeypatch):  # noqa: F811
    # The Last 10 sessions panel once shared id="recent" with the sidebar's recent-stocks nav (all stock pages, found 26 Nov 2026 on the live site).
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()) if t == "BBCA" else None)
    html = client.get("/stock/bbca?capital=100&risk_pct=1").text
    ids = re.findall(r'\sid="([^"]+)"', html)
    dup = sorted({i for i in ids if ids.count(i) > 1})
    assert not dup, f"duplicate ids: {dup}"
    assert 'id="last-sessions"' in html and 'id="recent"' in html            # the panel moved; the sidebar nav keeps its id (base.js reads it)


def test_the_broker_distribution_nodes_are_keyboard_reachable_and_wired_to_the_highlight_script():
    from pathlib import Path
    html = Path("src/vg/web/templates/stock.html").read_text(encoding="utf-8")
    js = Path("src/vg/web/static/js/stock.js").read_text(encoding="utf-8")
    assert 'data-c="{{ n.code }}" data-side="f" tabindex="0"' in html and 'data-f="{{ r[\'from\'] }}"' in html
    assert '".bdist-svg"' in js and 'e.key === "Enter"' in js


CATEGORIES = (
    ("cat-flow", ("broker-map", "flow", "broker-days", "groups", "retail-flow", "bounds", "brokers")),
    ("cat-signal", ("patterns", "broker-scoring", "historical-edge")),
    ("cat-price", ("risk", "execution", "last-sessions")),
    ("cat-own", ("holders1pct", "ownership", "filings", "insider-feed")),
    ("cat-fund", ("financials", "corp")),
)


def test_the_panels_sit_in_their_category_in_the_analysis_order():
    from pathlib import Path
    html = Path("src/vg/web/templates/stock.html").read_text(encoding="utf-8")
    heads = [html.index(f'<section class="cat" id="{cid}"') for cid, _ in CATEGORIES]
    assert html.index('id="summary"') < heads[0] and heads == sorted(heads)                  # summary, then flow, signals, price, ownership, fundamentals
    ends = heads[1:] + [html.index("{% endif %}", heads[-1])]
    for (cid, ids), start, end in zip(CATEGORIES, heads, ends):
        body = html[start:end]
        pos = [body.index(f'id="{i}"') for i in ids if f'id="{i}"' in body]
        assert pos == sorted(pos) and len(pos) >= 1, cid
        for other_cid, other_ids in CATEGORIES:
            if other_cid != cid:
                assert not any(f'class="panel' in body and f'id="{i}"' in body for i in other_ids), (cid, other_cid)


def test_bounds_and_last_sessions_are_folded_panels_and_the_page_renders_the_categories(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    t = inline_assets(client.get("/stock/BBCA").text)
    assert re.search(r'<details class="panel fold" id="last-sessions">\s*<summary><h2>Last 10 sessions</h2></summary>', t)
    for cid in ("cat-flow", "cat-signal", "cat-price", "cat-own"):
        assert f'<section class="cat" id="{cid}" aria-labelledby="{cid}-h">' in t, cid
    assert t.index('id="cat-flow"') < t.index('id="cat-signal"') < t.index('id="cat-price"') < t.index('id="cat-own"')


def test_the_corporate_actions_panel_lists_the_announcements_with_a_link_and_survives_none(client, monkeypatch):
    raw = _raw()
    raw["events"] = [(date(2026, 11, 30), "buyback_plan", "Rencana Pembelian Kembali Saham", "https://idx.example/a.pdf"),
                     (date(2026, 11, 24), "rups_call", "Pemanggilan Rapat Umum Pemegang Saham Luar Biasa", None)]
    monkeypatch.setattr(stockmod, "load", lambda t: raw)
    t = inline_assets(client.get("/stock/BBCA").text)
    assert "Corporate actions and announcements" in t and "Buyback: plan" in t and "RUPS: call" in t
    assert 'href="https://idx.example/a.pdf"' in t and t.index('id="cat-own"') < t.index('id="corp"')
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    assert "Announcements" not in inline_assets(client.get("/stock/BBCA").text)           # no announcements: the second table is not drawn


def test_stock_page_has_the_transaction_chart_panel_and_survives_its_failure(client, monkeypatch):
    from vg.web import txchart

    days = [date(2026, 6, 1) + timedelta(days=i) for i in range(10)]
    rows = [(d, c, "D", b, s, 0, 0) for d in days for c, b, s in (("AK", 100, 0), ("YP", 0, 60), ("CC", 0, 40))]
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()))
    monkeypatch.setattr(txchart, "load", lambda t, r: {"period": days, "complete": days, "rows": rows, "closes": {d: 1000.0 for d in days}})
    r = client.get("/stock/BBCA")
    assert r.status_code == 200 and 'id="txchart"' in r.text and "running net by broker group" in r.text
    assert 'href="/transaction-chart?ticker=BBCA"' in r.text and "Sultan houses for BBCA" in r.text

    def boom(t, rng):
        raise RuntimeError("db down")

    monkeypatch.setattr(txchart, "load", boom)
    r = client.get("/stock/BBCA")
    assert r.status_code == 200 and "Transaction chart</h2>" in r.text and "Could not be read (RuntimeError)" in r.text
    assert "What happened to BBCA?" in r.text                           # the rest of the page is unaffected


def test_pattern_history_hides_the_old_domicile_tag_next_to_a_v2_one_but_the_verdict_table_keeps_it(client, monkeypatch):
    # TLKM, 3 Dec 2026: "disagree (old one-sided measure)" next to "agree (certain)". The chips fold; the per-pattern verdict table stays complete.
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw(tags=("BROKER-DOMISILI-DIVERGEN", "BROKER2-DOMISILI-KONFIRM"))) if t == "BBCA" else None)
    t = client.get("/stock/BBCA").text
    hist = t[t.index('aria-label="Pattern history"'):]
    hist = hist[:hist.index("</table>")]
    assert 'href="/pattern/BROKER2-DOMISILI-KONFIRM"' in hist and 'href="/pattern/BROKER-DOMISILI-DIVERGEN"' not in hist
    today = t[t.index('aria-label="Patterns flagged today with their verdicts"'):]
    assert 'href="/pattern/BROKER-DOMISILI-DIVERGEN"' in today[:today.index("</table>")]


def test_research_verdicts_say_unreadable_not_unresearched_when_the_snapshot_cannot_be_read(monkeypatch):
    # Audit 6 Dec 2026: a DB failure made the stock summary say today's patterns were "not researched yet".
    from vg import research
    from vg.web import narrative

    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(research, "load_snapshot", boom)
    v = stockmod.research_verdicts(["BROKER2-ASING-AKUM"])
    assert v == {"BROKER2-ASING-AKUM": "Research result could not be read"}
    assert stockmod.research_verdicts([]) == {}
    lines = " ".join(narrative.broker_summary({}, ["BROKER2-ASING-AKUM"], v, {}))
    assert "could not be read" in lines and "not researched yet" not in lines
