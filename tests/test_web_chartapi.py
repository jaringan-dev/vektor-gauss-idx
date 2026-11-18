"""The interactive charts (Lightweight Charts): the JSON route, the vendored library, and how the page carries the SVG fallback. DB stubbed."""

import hashlib
import json
import re
from datetime import date
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp  # noqa: E402
from vg.web import chartapi  # noqa: E402
from vg.web import stock as stockmod  # noqa: E402

from ._assets import inline_assets  # noqa: E402
from .test_web_stock import TRACK, _raw, _with_charts, client  # noqa: E402, F401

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


@pytest.mark.parametrize("url,error", [("/api/chart/candles/B%24CA", "bad_params"), ("/api/chart/candles/BBCA?interval=15m", "bad_params"),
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
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    t = client.get("/stock/BBCA").text
    assert 'class="lwc-wrap" data-lwc-wrap' in t and 'data-lwc="candles"' in t and 'data-src="/api/chart/candles/BBCA"' in t
    wrap = t.split('data-lwc-wrap>')[1].split('data-lwc="candles"')[0]
    assert '<svg' in wrap and 'class="chart-wide"' in wrap and 'class="chart-narrow"' in wrap          # the fallback is still in the page
    box = re.search(r'<div class="lwc"[^>]*>', t).group(0)
    assert 'role="img"' in box and re.search(r'aria-label="Candlestick chart of BBCA[^"]+Last close', box) and " hidden" in box
    levels = json.loads(re.search(r"data-levels='([^']*)'", box).group(1))
    assert 'data-title="Price"' in box and levels[0] == {"price": 4600.0, "label": "Stop", "kind": "stop"} and levels[1]["kind"] == "target"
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


def test_view_meta_carries_the_screen_reader_text_and_the_risk_levels():
    v = stockmod.build_view(_with_charts(_raw(atr=120)), TRACK)
    assert v["lwc"]["price_label"].startswith("Candlestick chart of BBCA") and "adjusted prices" in v["lwc"]["price_label"]
    assert v["lwc"]["price_levels"][0] == {"price": 4600.0, "label": "Stop", "kind": "stop"}
    assert json.dumps(v["lwc"])                                                                # plain JSON types only (Jinja tojson needs it)
    assert stockmod.build_view(_raw(atr=None), TRACK)["lwc"]["price_levels"] == []                  # no ATR, no risk plan, no lines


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
    assert "l.line.applyOptions({ color: l.stop ? p.neg : p.pos })" in js                       # the stop/target lines are re-coloured too (18 Nov, live check)


def test_css_hides_the_svg_only_when_the_chart_is_on():
    css = (STATIC / "css" / "base.css").read_text(encoding="utf-8")
    assert ".lwc-wrap.lwc-on > .chart-wide, .lwc-wrap.lwc-on > .chart-narrow { display:none; }" in css and ".lwc[hidden] { display:none; }" in css
