"""The interactive charts (Lightweight Charts): the JSON route, the vendored library, and how the page carries the SVG fallback. DB stubbed."""

import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp  # noqa: E402
from vg.web import chartapi  # noqa: E402
from vg.web import stock as stockmod  # noqa: E402

from ._assets import inline_assets  # noqa: E402
from .chart_a11y import assert_host_names_an_svg_description
from .test_web_stock import PASSED, TRACK, _raw, _with_charts, _with_zones, client  # noqa: E402, F401

STATIC = Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static"
D1, D2, D3 = date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18)



def _rows():
    return [(D2, 100, 110, 95, 105, 1000, 1), (D1, 98, 101, 96, 100, 800, 2), (D3, None, 112, 104, 108, 900, 1)]


# ---- the pure builder ----------------------------------------------------------------------------------------------------------

def test_candles_are_sorted_unique_and_adjusted_by_the_split_factor():
    out = chartapi.candles_payload(_rows() + [(D2, 100, 110, 95, 106, 1100, 1)], "BBCA")          # D2 twice: the last one wins
    times = [c["time"] for c in out["series"]["candles"]]
    assert out["ok"] and times == ["2026-11-16", "2026-11-17", "2026-11-18"] == [v["time"] for v in out["series"]["volume"]]
    assert out["series"]["candles"][0] == {"time": "2026-11-16", "open": 196.0, "high": 202.0, "low": 192.0, "close": 200.0}    # x2 factor
    assert out["series"]["candles"][1]["close"] == 106.0 and out["adjusted"] is True and out["asof"] == "2026-11-18"


def test_a_day_without_an_open_stays_on_the_axis_as_a_whitespace_point_and_is_never_invented():
    out = chartapi.candles_payload(_rows(), "BBCA")
    assert out["series"]["candles"][2] == {"time": "2026-11-18"}
    assert out["series"]["volume"][2] == {"time": "2026-11-18", "value": 900.0, "up": None}


def test_volume_marks_up_and_down_days_by_candle_direction():
    out = chartapi.candles_payload([(D1, 100, 110, 95, 105, 10, 1), (D2, 105, 106, 90, 95, 20, 1)], "BBCA")
    assert [v["up"] for v in out["series"]["volume"]] == [True, False]


def test_no_usable_price_is_no_data_not_an_empty_chart():
    assert chartapi.candles_payload([], "BBCA")["error"] == "no_data"
    assert chartapi.candles_payload([(D1, None, 0, 0, 0, 1, 1), (D2, 5, None, 4, 4, 1, 1)], "BBCA")["ok"] is False


# ---- the route: never a 500 ----------------------------------------------------------------------------------------------------------

def test_route_answers_with_the_series_and_caches_it(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    calls = []
    monkeypatch.setattr(chartapi, "load_daily", lambda t: calls.append(t) or _rows())
    body = client.get("/api/chart/candles/bbca").json()
    assert body["ok"] and body["ticker"] == "BBCA" and len(body["series"]["candles"]) == 3
    client.get("/api/chart/candles/BBCA")
    assert calls == ["BBCA"]                                                                   # the second request came from the cache


@pytest.mark.parametrize("url,error", [("/api/chart/candles/B%24CA", "bad_params"), ("/api/chart/candles/BBCA?interval=5m", "bad_params"),
                                       ("/api/chart/candles/TOOLONGTICKER", "bad_params")])
def test_bad_parameters_are_http_200_with_an_error_not_a_422_or_500(client, url, error):  # noqa: F811
    r = client.get(url)
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["error"] == error


def test_a_failing_query_is_unavailable_with_http_200_and_is_not_cached(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()

    def boom(t):
        raise RuntimeError("db down")

    monkeypatch.setattr(chartapi, "load_daily", boom)
    r = client.get("/api/chart/candles/BBCA")
    assert r.status_code == 200 and r.json() == {"ok": False, "error": "unavailable", "kind": "candles", "ticker": "BBCA", "interval": "1d", "series": {}}
    monkeypatch.setattr(chartapi, "load_daily", lambda t: _rows())
    assert client.get("/api/chart/candles/BBCA").json()["ok"] is True                         # the failure was not remembered


def test_an_unknown_ticker_with_no_rows_is_no_data(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_daily", lambda t: [])
    assert client.get("/api/chart/candles/ZZZZ").json()["error"] == "no_data"


# ---- the page: SVG fallback + interactive container ----------------------------------------------------------------------------------

def test_stock_page_keeps_the_svg_and_adds_the_interactive_container(client, monkeypatch):  # noqa: F811
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(webapp, "_zone_evidence", lambda: PASSED)
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_with_charts(_raw())))
    t = client.get("/stock/BBCA").text
    assert 'class="lwc-wrap" data-lwc-wrap' in t and 'data-lwc="candles"' in t and 'data-src="/api/chart/candles/BBCA"' in t
    wrap = t.split('data-lwc-wrap>')[1].split('data-lwc="candles"')[0]
    assert '<svg' in wrap and 'class="chart-wide"' in wrap and 'class="chart-narrow"' in wrap          # the fallback is still in the page
    box = re.search(r'<div class="lwc"[^>]*>', t).group(0)
    assert 'role="img"' in box and re.search(r'aria-label="Candlestick chart of BBCA[^"]+Last close', box) and " hidden" in box
    assert "Daily candles for the last" in assert_host_names_an_svg_description(t, box)
    levels = json.loads(re.search(r"data-levels='([^']*)'", box).group(1))
    assert 'data-title="Price"' in box and levels[0] == {"price": 4900.0, "label": "Low 10%", "kind": "stop"} and levels[2]["kind"] == "target"
    assert "Price, last 90 sessions" in t                                                           # the no-JS heading is unchanged


def test_stock_page_loads_the_vendored_library_before_chart_js_with_defer_and_carries_the_notice(client, monkeypatch):  # noqa: F811
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    t = client.get("/stock/BBCA").text
    lib = t.index("js/lightweight-charts.standalone.production.js")
    assert lib < t.index("js/chart.js") and re.search(r'<script src="[^"]*lightweight-charts[^"]*" defer>', t)
    assert "TradingView Lightweight Charts" in t and "/static/vendor/lightweight-charts/NOTICE" in t       # the notice, on the page that uses it
    assert "https://" not in "".join(re.findall(r"<script[^>]*src=[^>]*>", t))                          # no third-party script


def test_the_page_html_with_assets_inlined_still_has_one_chart_container(client, monkeypatch):  # noqa: F811
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    assert inline_assets(client.get("/stock/BBCA").text).count('data-lwc="candles"') == 1


def test_a_stock_page_without_chart_data_has_no_interactive_container(client, monkeypatch):  # noqa: F811
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _raw())
    assert 'data-lwc="candles"' not in client.get("/stock/BBCA").text


def test_view_meta_carries_the_screen_reader_text_and_the_price_zone_levels():
    v = stockmod.build_view(_with_zones(_with_charts(_raw())), TRACK, zone_evidence=PASSED)
    assert v["lwc"]["price_label"].startswith("Candlestick chart of BBCA") and "adjusted prices" in v["lwc"]["price_label"]
    assert v["lwc"]["price_levels"][0] == {"price": 4900.0, "label": "Low 10%", "kind": "stop"}
    assert json.dumps(v["lwc"])                                                                # plain JSON types only (Jinja tojson needs it)
    assert stockmod.build_view(_raw(), TRACK)["lwc"]["price_levels"] == []                  # no price history, no zones, no lines


# ---- the vendored library and the script ----------------------------------------------------------------------------------------------

def test_the_vendored_library_is_the_pinned_file_with_its_licence_and_notice():
    js = (STATIC / "js" / "lightweight-charts.standalone.production.js").read_bytes()
    vendor = (STATIC / "vendor" / "lightweight-charts" / "VENDOR.md").read_text(encoding="utf-8")
    assert hashlib.sha256(js).hexdigest() in vendor and "5.3.0" in vendor and b"Apache License 2.0" in js[:300]
    assert "Apache License" in (STATIC / "vendor" / "lightweight-charts" / "LICENSE").read_text(encoding="utf-8")
    assert "TradingView, Inc." in (STATIC / "vendor" / "lightweight-charts" / "NOTICE").read_text(encoding="utf-8")


def test_chart_js_is_progressive_enhancement_that_never_edits_html_from_the_api():
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert "attributionLogo: true" in js                                                       # the TradingView link stays on the chart
    assert "innerHTML" not in js and "document.write" not in js and "eval(" not in js
    assert 'classList.add("lwc-on")' in js and "host.hidden = true" in js and 'src.charAt(0) !== "/"' in js
    assert "MutationObserver" in js and '"data-theme"' in js and "prefers-color-scheme: dark" in js
    # a theme change rebuilds the whole chart from the cached data, so the stop/target lines get the new theme's colours too (18 Nov, live check)
    assert "function retheme() { charts.forEach(function (c) { try { if (c.rebuild) c.rebuild(); else build(c); }" in js and 'color: l.kind === "stop" ? p.neg : p.pos' in js


def test_css_hides_the_svg_only_when_the_chart_is_on():
    css = (STATIC / "css" / "base.css").read_text(encoding="utf-8")
    assert ".lwc-wrap.lwc-on > .chart-wide, .lwc-wrap.lwc-on > .chart-narrow { display:none; }" in css and ".lwc[hidden] { display:none; }" in css


# ---- phase 1: the panes under the candles, weekly candles -------------------------------------------------------------------------------

def _bpi_inputs():
    """Seven days; each day a ladder of one buyer and one seller, so bandar_power gives a BPI."""
    days = [date(2026, 11, 9 + i) for i in range(7) if (9 + i) % 7 not in (0, 6)]
    levels, values = [], []
    for i, d in enumerate(days):
        levels += [(d, "B", "AK", 80_000_000_000 * (i + 1)), (d, "B", "BK", 10_000_000_000), (d, "S", "CC", 20_000_000_000 * (i + 1)), (d, "S", "DX", 5_000_000_000)]
        values.append((d, 500_000_000_000, 0))
    return levels, values, days


def test_bpi_payload_uses_the_svgs_own_numbers_and_the_same_colour_bands():
    from vg.web import bpi_window

    levels, values, _days = _bpi_inputs()
    out = chartapi.bpi_payload(levels, values, "BBCA")
    want = bpi_window.daily_bpi(levels, values)
    assert out["ok"] and [p["time"] for p in out["series"]["bpi"]] == [d.isoformat() for d in sorted(want)]
    assert [p["value"] for p in out["series"]["bpi"]] == [round(want[d] * 100, 1) for d in sorted(want)]
    for p in out["series"]["bpi"]:
        assert p["side"] == ("pos" if p["value"] > 10 else "neg" if p["value"] < -10 else "flat")
    assert out["band"] == 10.0


def test_bpi_with_fewer_than_five_days_is_no_data_not_a_chart():
    levels, values, days = _bpi_inputs()
    assert chartapi.bpi_payload([r for r in levels if r[0] in days[:3]], values, "BBCA")["error"] == "no_data"


def test_flow_payload_is_one_bar_per_day_sorted_and_skips_days_without_a_number():
    rows = [(date(2026, 11, 13), -5.0e9), (date(2026, 11, 9), 2.0e9), (date(2026, 11, 10), None), (date(2026, 11, 11), 1.0e9),
            (date(2026, 11, 12), 3.0e9), (date(2026, 11, 16), 4.0e9)]
    out = chartapi.flow_payload(rows, "BBCA")
    assert out["ok"] and [p["time"] for p in out["series"]["flow"]] == ["2026-11-09", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16"]
    assert out["series"]["flow"][3]["value"] == -5.0e9
    assert chartapi.flow_payload(rows[:2], "BBCA")["error"] == "no_data"


def test_patterns_payload_counts_per_day_and_has_no_zero_days():
    out = chartapi.patterns_payload([(date(2026, 11, 10), 3), (date(2026, 11, 9), 1), (date(2026, 11, 11), 0)], "BBCA")
    assert out["series"]["patterns"] == [{"time": "2026-11-09", "value": 1}, {"time": "2026-11-10", "value": 3}]
    assert chartapi.patterns_payload([], "BBCA")["error"] == "no_data"


def test_weekly_candles_open_of_the_first_day_close_of_the_last_highest_high_lowest_low_summed_volume():
    mon, tue, fri, nxt = date(2026, 11, 9), date(2026, 11, 10), date(2026, 11, 13), date(2026, 11, 16)
    rows = [(mon, 100, 110, 95, 105, 1000, 1), (tue, 105, 120, 100, 118, 2000, 1), (fri, 118, 119, 90, 92, 500, 1), (nxt, 92, 99, 91, 98, 700, 1)]
    out = chartapi.candles_payload(rows, "BBCA", "1w")
    assert out["interval"] == "1w"
    assert out["series"]["candles"] == [{"time": "2026-11-09", "open": 100.0, "high": 120.0, "low": 90.0, "close": 92.0},
                                        {"time": "2026-11-16", "open": 92.0, "high": 99.0, "low": 91.0, "close": 98.0}]
    assert out["series"]["volume"] == [{"time": "2026-11-09", "value": 3500.0, "up": False}, {"time": "2026-11-16", "value": 700.0, "up": True}]


def test_a_week_whose_first_day_has_no_open_is_whitespace_never_an_open_borrowed_from_a_later_day():
    rows = [(date(2026, 11, 9), None, 110, 95, 105, 1000, 1), (date(2026, 11, 10), 105, 120, 100, 118, 2000, 1),
            (date(2026, 11, 16), 92, 99, 91, 98, 700, 1)]
    cs = chartapi.candles_payload(rows, "BBCA", "1w")["series"]["candles"]
    assert cs[0] == {"time": "2026-11-09"} and cs[1]["open"] == 92.0


def _group(retail):
    days = [date(2026, 11, 9 + i) for i in range(len(retail))]
    return {"days": days, "foreign": ([None] * len(days), [None] * len(days)), "retail": ([r[0] for r in retail], [r[1] for r in retail]),
            "other": ([None] * len(days), [None] * len(days)), "churn": [None] * len(days), "hidden": 0, "value": [1.0] * len(days)}


def test_retail_payload_sends_the_certain_part_in_percent_and_the_whole_range(monkeypatch):
    rng = [(0.012, 0.03), (-0.04, -0.01), (-0.008, 0.011), (None, None), (0.02, 0.02), (-0.02, -0.005)]
    monkeypatch.setattr(chartapi, "group_series", lambda raw: _group(rng))
    body = chartapi.retail_payload({}, "BBCA")
    pts = body["series"]["retail"]
    assert body["ok"] is True and body["kind"] == "retail" and body["asof"] == pts[-1]["time"]
    assert [p["time"] for p in pts] == ["2026-11-09", "2026-11-10", "2026-11-11", "2026-11-13", "2026-11-14"]      # a day without a range is absent
    assert pts[0] == {"time": "2026-11-09", "value": 1.2, "lo": 1.2, "hi": 3.0, "side": "pos"}                    # buying certain: the lower bound
    assert pts[1] == {"time": "2026-11-10", "value": -1.0, "lo": -4.0, "hi": -1.0, "side": "neg"}                 # selling certain: the upper bound
    assert pts[2] == {"time": "2026-11-11", "value": 0.0, "lo": -0.8, "hi": 1.1, "side": "unclear"}               # crosses zero: no number invented


def test_retail_with_too_little_data_is_no_data(monkeypatch):
    monkeypatch.setattr(chartapi, "group_series", lambda raw: None)
    assert chartapi.retail_payload({}, "BBCA")["error"] == "no_data"
    monkeypatch.setattr(chartapi, "group_series", lambda raw: _group([(0.01, 0.02)] * 4))
    assert chartapi.retail_payload({}, "BBCA")["error"] == "no_data"


def test_the_retail_route_answers_http_200_loads_once_and_a_failure_is_unavailable(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    calls = []
    monkeypatch.setattr(chartapi, "load_retail", lambda t: calls.append(t) or {})
    monkeypatch.setattr(chartapi, "group_series", lambda raw: _group([(0.01, 0.02)] * 6))
    r1 = client.get("/api/chart/retail/BBCA")
    assert r1.status_code == 200 and r1.json()["ok"] is True and r1.json()["kind"] == "retail"
    client.get("/api/chart/retail/BBCA")
    assert calls == ["BBCA"]
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_retail", lambda t: (_ for _ in ()).throw(RuntimeError("db down")))
    r = client.get("/api/chart/retail/BBCA")
    assert r.status_code == 200 and r.json()["error"] == "unavailable" and r.json()["kind"] == "retail"


def test_the_stock_page_points_the_chart_at_the_retail_pane_only_when_the_groups_chart_exists(client, monkeypatch):  # noqa: F811
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    box = re.search(r'<div class="lwc"[^>]*>', client.get("/stock/BBCA").text).group(0)
    assert "data-src-retail" not in box                                      # no per-broker rows in this fixture: no groups SVG, so no pane
    monkeypatch.setattr(stockmod, "_build_charts", lambda raw, levels, g=None: {"groups": "<svg></svg>", "price": "<svg></svg>", "price_m": "<svg></svg>", "bpi": None,
                        "bpi_m": None, "flow": None, "flow_m": None, "band": None, "band_m": None, "groups_m": None})
    webapp._STOCK_CACHE.clear()
    t = client.get("/stock/BBCA").text
    assert 'data-src-retail="/api/chart/retail/BBCA"' in t and 'data-lwc-note="retail"' in t


@pytest.mark.parametrize("kind,loader,payload", [
    ("bpi", "load_bpi", lambda: _bpi_inputs()[:2]),
    ("flow", "load_flow", lambda: [(date(2026, 11, 9 + i), 1.0e9 * i) for i in range(6)]),
    ("patterns", "load_patterns", lambda: [(date(2026, 11, 9), 2)])])
def test_every_kind_has_a_route_that_answers_http_200_and_caches(client, monkeypatch, kind, loader, payload):  # noqa: F811
    chartapi._CACHE.clear()
    calls = []
    monkeypatch.setattr(chartapi, loader, lambda t: calls.append(t) or payload())
    r1 = client.get(f"/api/chart/{kind}/BBCA")
    assert r1.status_code == 200 and r1.json()["kind"] == kind and r1.json()["ok"] is True
    client.get(f"/api/chart/{kind}/BBCA")
    assert calls == ["BBCA"]


def test_unknown_kinds_and_non_daily_intervals_for_the_panes_are_bad_params(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_daily", lambda t: _rows())                                # never the real database (the VPS has one)
    for url in ("/api/chart/nope/BBCA", "/api/chart/bpi/BBCA?interval=1w", "/api/chart/flow/BBCA?interval=15m"):
        r = client.get(url)
        assert r.status_code == 200 and r.json()["error"] == "bad_params"
    weekly = client.get("/api/chart/candles/BBCA?interval=1w").json()
    assert weekly["ok"] is True and weekly["interval"] == "1w"


def test_a_failing_pane_query_is_unavailable_with_http_200(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_flow", lambda t: (_ for _ in ()).throw(RuntimeError("db down")))
    r = client.get("/api/chart/flow/BBCA")
    assert r.status_code == 200 and r.json()["error"] == "unavailable" and r.json()["kind"] == "flow"


def test_the_stock_page_points_the_chart_at_the_panes_it_has_data_for_and_keeps_their_svgs_as_fallback(client, monkeypatch):  # noqa: F811
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    t = client.get("/stock/BBCA").text
    box = re.search(r'<div class="lwc"[^>]*>', t).group(0)
    assert 'data-src-patterns="/api/chart/patterns/BBCA"' in box
    for kind, part in (("bpi", "bpi"), ("flow", "flow")):
        has = f'data-src-{kind}="/api/chart/{kind}/BBCA"' in box
        assert has == (f'data-lwc-part="{part}"' in t)                       # a pane URL only when the page also has that SVG to fall back on
    assert 'data-lwc-note="flow"' in t and "hidden" in re.search(r'<p class="note" data-lwc-note="flow"[^>]*>', t).group(0)
    svg_flow = t.split('data-lwc-part="flow"')[1].split("</div>")[0]
    assert "<svg" in svg_flow                                                  # the SVG is still in the page


def test_chart_js_draws_the_panes_with_one_crosshair_and_keeps_the_fallbacks_honest():
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert "addSeries(LW.HistogramSeries" in js and ", pane);" in js and "setStretchFactor" in js          # panes of one chart: one time axis, one crosshair
    assert 'data-lwc-part=' in js and "classList.toggle(\"lwc-hide\"" in js and 'data-lwc-note=' in js
    assert 'k: "15M", off: has ? null : INTRADAY' in js and 'k: "1H", off: has ? null : INTRADAY' in js and "a failed fetch keeps the chart" in js
    assert "innerHTML" not in js and "eval(" not in js and 'charAt(0) !== "/"' in js


def test_the_mouse_wheel_scrolls_the_page_not_the_chart_while_drag_pinch_and_axes_still_zoom():
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert "handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false }" in js
    assert "handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true }" in js


# ---- phase 2: intraday candles from the minute open/close -------------------------------------------------------------------------------

def _minute_rows():
    """Two sessions of minute rows with open/close: 09:00..09:29 on 19 Nov and 09:00..09:14 on 20 Nov; price walks up one tick a minute."""
    rows = []
    for day, n, base in ((date(2026, 11, 19), 30, 1000.0), (date(2026, 11, 20), 15, 1100.0)):
        for i in range(n):
            o = base + i
            rows.append((day, 540 + i, o, o + 2, o - 1, o + 1, 3, 2))                  # open, high, low, close, buy_lot, sell_lot
    rows.append((date(2026, 11, 19), 538, 990.0, 991.0, 989.0, 990.0, 1, 1))          # 08:58 pre-open: outside the regular session
    rows.append((date(2026, 11, 19), 545, None, 1, 1, None, 1, 1))                      # a minute without open/close (an old row): never guessed
    return rows


def test_fifteen_minute_candles_take_the_first_open_the_last_close_the_extremes_and_sum_the_volume_in_shares():
    out = chartapi.intraday_payload(_minute_rows(), "BBCA", "15m")
    cs, vs = out["series"]["candles"], out["series"]["volume"]
    assert out["ok"] and out["adjusted"] is False and out["interval"] == "15m" and len(cs) == 3 == len(vs)      # 2 buckets on the 19th, 1 on the 20th
    first = cs[0]
    assert (first["open"], first["close"], first["high"], first["low"]) == (1000.0, 1015.0, 1016.0, 999.0)    # minute 0 open .. minute 14 close (1014+1)
    assert vs[0]["value"] == 15 * (3 + 2) * 100                                                              # 15 minutes x 5 lots x 100 shares
    assert vs[0]["up"] is True and cs[2]["open"] == 1100.0


def test_intraday_time_is_the_exchange_clock_written_as_utc_so_the_axis_reads_in_exchange_time():
    out = chartapi.intraday_payload(_minute_rows(), "BBCA", "15m")
    t0 = out["series"]["candles"][0]["time"]
    assert t0 == int(datetime(2026, 11, 19, 9, 0, tzinfo=UTC).timestamp())
    assert out["series"]["candles"][1]["time"] - t0 == 15 * 60


def test_hourly_candles_group_by_the_clock_hour_and_the_closing_auction_minute_is_kept():
    rows = _minute_rows() + [(date(2026, 11, 19), 960, 1050.0, 1051.0, 1049.0, 1050.0, 9, 9)]        # 16:00
    out = chartapi.intraday_payload(rows, "BBCA", "1h")
    hours = [datetime.fromtimestamp(c["time"], UTC).strftime("%H:%M") for c in out["series"]["candles"]]
    assert hours == ["09:00", "16:00", "09:00"]


def test_pre_open_minutes_and_minutes_without_open_close_are_left_out_and_nothing_at_all_is_no_data():
    out = chartapi.intraday_payload(_minute_rows(), "BBCA", "15m")
    assert all(c["time"] >= int(datetime(2026, 11, 19, 9, 0, tzinfo=UTC).timestamp()) for c in out["series"]["candles"])
    assert chartapi.intraday_payload([(date(2026, 11, 19), 545, None, 1, 1, None, 1, 1)], "BBCA", "15m")["error"] == "no_data"
    assert chartapi.intraday_payload([], "BBCA", "1h")["error"] == "no_data"


def test_the_daily_payload_says_whether_intraday_exists_and_a_failure_of_that_check_never_costs_the_chart(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_daily", lambda t: _rows())
    monkeypatch.setattr(chartapi, "load_intraday_days", lambda t: (3, date(2026, 11, 19)))
    assert client.get("/api/chart/candles/BBCA").json()["intraday"] == {"days": 3, "since": "2026-11-19"}
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_intraday_days", lambda t: (_ for _ in ()).throw(RuntimeError("old schema")))
    body = client.get("/api/chart/candles/BBCA").json()
    assert body["ok"] is True and body["intraday"] == {"days": 0, "since": None}


def test_the_intraday_routes_answer_http_200_and_cache(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    calls = []
    monkeypatch.setattr(chartapi, "load_intraday", lambda t: calls.append(t) or _minute_rows())
    r = client.get("/api/chart/candles/BBCA?interval=15m").json()
    assert r["ok"] and r["interval"] == "15m"
    client.get("/api/chart/candles/BBCA?interval=15m")
    assert calls == ["BBCA"]
    assert client.get("/api/chart/candles/BBCA?interval=1h").json()["interval"] == "1h"


def test_chart_js_offers_intraday_only_when_the_daily_answer_says_it_exists_and_reads_the_axis_as_a_clock():
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert 'var IVS = { "15M": "15m", "1H": "1h", "1D": "1d", "1W": "1w" }' in js and "info.days > 0" in js
    assert "timeVisible: true, secondsVisible: false" in js and 'typeof t === "number"' in js and "toISOString().slice(0, 16)" in js
    assert 'ctx.builtInterval === ctx.interval' in js                                  # a zoom of one interval is never applied to another
    assert "b.disabled = intra" in js                                                  # the 1M..All ranges are for daily/weekly bars


# ---- the transaction chart pane under the candles --------------------------------------------------------------------------------------------

def _txraw():
    from vg.web import txchart as tx

    days = [date(2026, 6, 1) + timedelta(days=i) for i in range(8)]
    rows = [(d, c, "D", b, s, 0, 0) for d in days for c, b, s in (("AK", 100, 0), ("YP", 0, 60), ("CC", 0, 40))]
    return {"period": days, "complete": days, "rows": rows, "closes": {}}, tx


def test_txchart_payload_is_daily_with_a_sultan_pool_and_no_data_is_an_error():
    raw, _tx = _txraw()
    body = chartapi.txchart_payload(raw, "BBCA")
    pts = body["series"]["txchart"]
    assert body["ok"] is True and body["kind"] == "txchart" and body["asof"] == pts[-1]["time"] == "2026-06-08"
    assert pts[0] == {"time": "2026-06-01", "foreign": 100, "retail": -60, "institution": -40}      # the day's net, not a running sum
    assert body["sultan_pool"] == {"AK": [100.0] * 8} and body["zombie_defined"] is False
    assert chartapi.txchart_payload({"period": [], "complete": [], "rows": []}, "BBCA")["error"] == "no_data"


def test_the_txchart_route_answers_http_200_loads_once_and_a_failure_is_unavailable(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    raw, _tx = _txraw()
    calls = []
    monkeypatch.setattr(chartapi, "load_txchart", lambda t: calls.append(t) or raw)
    r1 = client.get("/api/chart/txchart/BBCA")
    assert r1.status_code == 200 and r1.json()["ok"] is True and r1.json()["kind"] == "txchart"
    client.get("/api/chart/txchart/BBCA")
    assert calls == ["BBCA"]
    assert client.get("/api/chart/txchart/BBCA?interval=1w").json()["error"] == "bad_params"
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_txchart", lambda t: (_ for _ in ()).throw(RuntimeError("db down")))
    r = client.get("/api/chart/txchart/BBCA")
    assert r.status_code == 200 and r.json()["error"] == "unavailable" and r.json()["kind"] == "txchart"


def test_the_stock_page_points_the_chart_at_the_txchart_pane_only_when_the_panel_has_a_chart(client, monkeypatch):  # noqa: F811
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    t = client.get("/stock/BBCA").text
    assert "data-src-txchart" not in re.search(r'<div class="lwc"[^>]*>', t).group(0)           # no broker table: no panel chart, so no pane
    raw, tx = _txraw()
    monkeypatch.setattr(tx, "load", lambda ticker, rng: raw)
    webapp._STOCK_CACHE.clear()
    webapp._ANALYSIS_CACHE.clear()
    t = client.get("/stock/BBCA").text
    box = re.search(r'<div class="lwc"[^>]*>', t).group(0)
    assert 'data-src-txchart="/api/chart/txchart/BBCA"' in box and "data-base-h" not in box                # /stock keeps its own height
    note = re.search(r'<p class="note" data-lwc-note="txchart"[^>]*>.*?</p>', t, re.S).group(0)
    assert "hidden" in note.split(">")[0] and "Price chart above" in note                          # shown by chart.js once the pane is drawn; it points at the pane
    assert 'data-lwc-part="txchart"' not in t                                                       # nothing hides the panel's own chart any more...
    assert t.count('data-lwc="inventory"') == 1 and t.split('id="txchart"')[1].split('id="retail-flow"')[0].count('data-lwc="inventory"') == 1   # ...so the card never turns empty


def test_chart_js_adds_the_broker_groups_up_from_the_left_edge_of_the_range_on_screen():
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert '"txchart"' in js and "function updateTx()" in js and "updateCum(); updateTx(); showNewest();" in js
    assert "txchart: hasTx" in js and "txPool" in js and "run += v;" in js                     # sums start at zero at the first visible day
    assert "slice(0, 3)" in js and "{ time: x.time }" in js                                      # Sultan = top 3 of the pool; a gap is a time-only point
    assert 'priceScaleId: "left"' in js and "leftPriceScale: { visible: true" in js and "}, 0);" in js   # the broker lines sit in the candle pane (0), on a left scale of their own...
    assert "(hasTx ? 1 : 0)" not in js and "pane++; stretch.push(3)" not in js                    # ...so they add no pane of their own
    assert 'host.getAttribute("data-base-h")) || 330' in js                                      # the standalone page can ask for a taller chart; the default stays 330
    assert "function lastOnOrBefore(days, t)" in js and "maps.txDays" in js                      # the legend falls back to the last day with a complete broker table...
    assert '", as of " + tx' in js and "tx !== null && maps.tx[tx] !== undefined" in js           # ...says which day it is, and shows nothing before the first one
    assert "innerHTML" not in js and "eval(" not in js


def test_the_stock_chart_keeps_the_bpi_as_a_pane_and_only_asks_for_the_overlay_where_a_page_says_so(client, monkeypatch):  # noqa: F811
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    t = client.get("/stock/BBCA").text
    assert "data-bpi-over" not in re.search(r'<div class="lwc"[^>]*>', t).group(0)               # /stock: the BPI stays the pane under the candles


def test_chart_js_draws_the_bpi_over_the_candles_only_when_the_page_asks_and_then_adds_no_pane():
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert 'host.hasAttribute("data-bpi-over")' in js and "var bpiOver = hasBpi &&" in js
    assert "(hasBpi && !bpiOver ? 1 : 0)" in js and "if (hasBpi && !bpiOver) {" in js            # the pane (and its height) only without the overlay
    assert 'priceScaleId: "bpi"' in js and 'chart.priceScale("bpi").applyOptions({ visible: false' in js   # a scale of its own that is not drawn...
    assert "maps.bpi[r.time] = r.value;" in js and "avgLine(orows, maps.bpiAvg)" in js          # ...the legend still reads the day's value and the 5-session average
    assert "parts({ bpi: hasBpi," in js                                                           # the note about the BPI shows for either form
    over = js.split("if (bpiOver) {")[1].split("var txLines")[0]
    assert over.count("chart.addSeries(LW.LineSeries") == 1 and "od.setData" not in over           # one line only (the 5-session average): the day's own value drawn as a line made the chart too noisy
    assert "maps.bpi[r.time] = r.value;" in over                                                   # ...but the day's own value is still in the legend
    assert 'var BPI_COLOR = "#84cc16"' in js and "color: bpi.line, lineWidth: 2" in js           # the BPI lines are lime green (not the candles' --pos, not a broker colour)
    assert 'tag.className = "lwc-tag"' in js and '"BPI " + (row.value > 0' in js                 # a label at the right end of the line: "BPI" and its value on the last day on screen
    assert 'if (ctx.bpiTag) { ctx.bpiTag.remove(); ctx.bpiTag = null; }' in js                   # a redraw (range, theme) never leaves a second label behind
    css = (STATIC / "css" / "base.css").read_text(encoding="utf-8")
    assert ".lwc-tag { position:absolute;" in css and "pointer-events:none" in css.split(".lwc-tag {")[1].split("}")[0]   # the label never takes the pointer from the chart


def test_chart_js_second_first_draw_applies_the_range_again_instead_of_keeping_what_the_fresh_chart_reports():
    """3 Dec 2026: the first draw is built twice (the legend gets its first text), and the second used to restore the visible range the first chart reported at once: the
    library's default view (107 sessions at 640 px, 267 at 1600 px), not the 6M that was just set. The 6M button was pressed, but the sessions on screen followed the window's
    width and so did the broker sums (from the left edge on screen). Reproduced in a plain page with the same library; a rebuild without `keep` (1W then 1D) was right."""
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert "function build(ctx, fresh) {" in js and "keep = !fresh && ctx.builtInterval === ctx.interval ?" in js     # a fresh chart's reading is never restored
    assert "build(ctx, true);" in js and js.count("build(ctx);") == 1                                               # the legend rebuild is the only 'fresh' one; the interval load keeps calling build(ctx)
    assert "settleRange" not in js and "rangeChosen" not in js                                                      # (an earlier attempt that only reacted to a width change did not fix it)
    assert 'else setRange(ctx, ctx.range, false);' in js                                                            # without `keep`, the pressed range is applied


def _lum(hexcolor):
    v = [int(hexcolor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def _contrast(a, b):
    x, y = sorted((_lum(a), _lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def test_the_bpi_line_and_label_keep_their_contrast_on_every_light_and_dark_panel():
    """Live check 3 Dec: lime #84cc16 on the light panel was 1.8:1 (line) and its white label 2.0:1. The light themes now use the darker green; the
    label text follows. WCAG: 3:1 for a line, 4.5:1 for text, on every panel colour the stylesheet defines."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static"
    js, css = (root / "js" / "chart.js").read_text(encoding="utf-8"), (root / "css" / "base.css").read_text(encoding="utf-8")
    light, dark = re.search(r'BPI_COLOR_LIGHT = "(#[0-9a-f]{6})"', js).group(1), re.search(r'BPI_COLOR = "(#[0-9a-f]{6})"', js).group(1)
    assert 'l !== null && l > 0.5 ? { line: BPI_COLOR_LIGHT, text: "#ffffff" } : { line: BPI_COLOR, text: "#111827" }' in js
    assert "var bpi = bpiColors(p);" in js and "tag.style.color = bpi.text;" in js and "alpha(bpi.line," in js
    panels = re.findall(r"--panel:(#[0-9a-f]{6})", css)
    assert len(panels) >= 6
    for pn in panels:
        if _lum(pn) > 0.5:                                                           # a light panel: darker green line, white label text
            assert _contrast(light, pn) >= 3 and _contrast("#ffffff", light) >= 4.5, (pn, light)
        else:                                                                        # a dark panel: lime line, dark label text
            assert _contrast(dark, pn) >= 3 and _contrast("#111827", dark) >= 4.5, (pn, dark)


def test_chart_js_marks_the_librarys_layout_tables_as_presentation():
    """The a11y audit (3 Dec, /stock and /transaction-chart) flagged the library's own <table> pane layout as unnamed data tables. Every chart
    that is created (candles, and the other three mounts) is marked straight after creation; /stock has two charts and the first fix only covered one."""
    import re
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static" / "js" / "chart.js").read_text(encoding="utf-8")
    assert 'host.querySelectorAll("table").forEach(function (t) { t.setAttribute("role", "presentation"); });' in js
    made = len(re.findall(r"var chart = LW\.createChart\(host,", js))
    assert made >= 4 and len(re.findall(r"var chart = LW\.createChart\(host,[^\n]*\n\s*layoutTables\(host\);", js)) == made
