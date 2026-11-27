"""Interactive charts on the other pages (phase 3): /pattern/{tag}, /indices?code=..., /inventory. Each page's own view already holds the series, so it
embeds them as JSON next to the SVG it still draws as the fallback. DB stubbed."""

import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp  # noqa: E402
from vg.web import indices, inventory  # noqa: E402
from vg.web import pattern as patternmod  # noqa: E402

from .chart_a11y import assert_host_names_an_svg_description
from .test_web_indices import LATEST, _days, _raw as idx_raw  # noqa: E402
from .test_web_indices import client as idx_client  # noqa: E402, F401
from .test_web_stock import _fwd_row, _pattern_raw, _snapshot, client  # noqa: E402, F401

STATIC = Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static"



def _data(html: str) -> dict:
    """The JSON the page embeds for its chart (the script next to the container)."""
    m = re.search(r'<script type="application/json" class="lwc-data">(.*?)</script>', html, re.S)
    assert m, "no embedded chart data"
    return json.loads(m.group(1))


def _loads_library_then_chart_js_and_carries_the_notice(html: str) -> None:
    """The vendored library must come first (chart.js needs `LightweightCharts`), both with defer, and the licence notice must be on the page (18 Nov 2026:
    the first draft of these pages forgot the scripts, so the charts silently stayed SVG)."""
    assert html.index("js/lightweight-charts.standalone.production.js") < html.index("js/chart.js")
    assert len(re.findall(r'<script src="[^"]*(?:lightweight-charts|chart\.js)[^"]*" defer>', html)) == 2
    assert "TradingView Lightweight Charts" in html and "/static/vendor/lightweight-charts/NOTICE" in html


def _box(html: str, kind: str) -> str:
    return re.search(rf'<div class="lwc" data-lwc="{kind}"[^>]*>', html).group(0)


# ---- /pattern/{tag}: stocks flagged per session ---------------------------------------------------------------------------------

def test_pattern_view_carries_one_point_per_session_including_quiet_days():
    v = patternmod.build_view(_pattern_raw(), _fwd_row(), None, None)
    cal = _pattern_raw()["calendar"]
    assert [p["time"] for p in v["lwc"]["points"]] == [d.isoformat() for d in cal] and v["lwc"]["label"] == "Stocks flagged"
    assert v["lwc"]["points"][-1]["value"] == 77 and v["lwc"]["points"][0]["value"] == 0           # the SVG's own counts, zeros kept


def test_pattern_page_embeds_the_series_keeps_the_svg_and_needs_no_request(client, monkeypatch):  # noqa: F811
    import datetime as dt

    monkeypatch.setattr(patternmod, "load", lambda t: _pattern_raw())
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: date(2026, 11, 5))
    monkeypatch.setattr(webapp, "_cached_view_rows", lambda since, fresh=False: ([_fwd_row()], 0.0, True))
    monkeypatch.setattr(webapp.CONFIG, "forward_since", date(2026, 9, 4), raising=False)
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (_snapshot(), dt.datetime(2026, 11, 3, 9, 0)))
    t = client.get("/pattern/broker2-asing-akum").text
    box = _box(t, "bars")
    assert "data-src" not in box and 'role="img"' in box and " hidden" in box and "BROKER2-ASING-AKUM" in box
    assert "Number of" in assert_host_names_an_svg_description(t, box)                              # the hidden SVG's summary stays reachable
    _loads_library_then_chart_js_and_carries_the_notice(t)
    assert _data(t)["points"][-1] == {"time": _pattern_raw()["calendar"][-1].isoformat(), "value": 77}
    assert '<svg' in t.split('class="lwc-wrap"')[1].split('class="lwc"')[0] and "How often it fires" in t


# ---- /indices?code=...: closes; ranges and the summary line switch in the browser ----------------------------------------------------

def _hist_all():
    return [(d, 7000.0 + i) for i, d in enumerate(_days(400))]


def test_index_detail_gives_the_chart_every_close_but_the_svg_only_the_chosen_range():
    raw = {**idx_raw(), "hist_all": _hist_all()}
    p = indices.clean({"code": "COMPOSITE", "range": "3M"})
    d = indices.build_view(raw, p)["detail"]
    assert len(d["lwc"]["points"]) == 400 and d["lwc"]["range"] == "3M" and d["lwc"]["ranges"] == [["1M", 31], ["3M", 92], ["6M", 183], ["1Y", 366], ["3Y", 1096], ["All", 20000]]
    assert d["n"] == 60 and d["lwc"]["points"][0]["time"] == _days(400)[0].isoformat()            # the summary/SVG still describe the range asked for
    assert indices.build_view(idx_raw(), p)["detail"]["lwc"]["points"][0]["value"] == 8000.0       # without the full history: the range's own rows


def test_index_page_embeds_the_history_and_marks_what_the_browser_will_update(idx_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(indices, "load", lambda code, hist_days: {**idx_raw(), "hist_all": _hist_all()})
    webapp._INDICES_CACHE.clear()
    t = idx_client.get("/indices?code=COMPOSITE&range=3M").text
    box = _box(t, "index")
    assert "data-src" not in box and 'aria-label="Line chart of the COMPOSITE index' in box
    assert "Daily closes from" in assert_host_names_an_svg_description(t, box)
    _loads_library_then_chart_js_and_carries_the_notice(t)
    assert len(_data(t)["points"]) == 400 and [r[0] for r in _data(t)["ranges"]] == ["1M", "3M", "6M", "1Y", "3Y", "All"]       # the order survives the JSON writer
    for name in ("start", "end", "n", "span", "lo", "hi"):
        assert f'data-stat="{name}"' in t
    assert 'data-lwc-part="idx-ranges"' in t and "range=6M#detail" in t and ">Close</a>" in t          # the links stay: they are the no-JS way


# ---- /inventory --------------------------------------------------------------------------------------------------------------------------

def _inv_raw(n=24):
    days = [date(2026, 10, 13) + timedelta(days=i) for i in range(n)]
    rows = [(d, "AK", "F", 100 + i, 50, 1000, 500) for i, d in enumerate(days)] + [(d, "YP", "D", 10, 80, 100, 800) for d in days]
    return {"days": days, "rows": rows, "closes": {d: 6000.0 + i for i, d in enumerate(days)}, "n_all": n}


def test_inventory_view_hands_over_the_lines_the_svg_draws_with_their_colours_and_the_closes():
    v = inventory.build_view(_inv_raw(), "BBCA", "3M", "value", "all")
    lw = v["lwc"]
    assert lw["unit"] == "value" and len(lw["days"]) == 24 and lw["closes"][0] == 6000.0 and lw["closes"][-1] == 6023.0
    by = {ln["code"]: ln for ln in lw["lines"]}
    assert by["AK"]["kind"] == "buy" and by["AK"]["dash"] is False and by["YP"]["kind"] == "sell" and by["YP"]["dash"] is True
    assert len(by["AK"]["vals"]) == 24 and by["AK"]["color"] != by["YP"]["color"]
    assert [r["code"] for r in v["table"]] == [ln["code"] for ln in lw["lines"]]                    # the table beneath lists the same brokers, same order
    assert inventory.build_view({"days": [], "rows": [], "closes": {}, "n_all": 0}, "BBCA", "3M", "value", "all")["lwc"] is None


def test_inventory_page_embeds_the_series_and_keeps_the_svg_and_the_table(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inventory, "load", lambda t, r: _inv_raw())
    webapp._ANALYSIS_CACHE.clear()
    t = client.get("/inventory?ticker=BBCA&range=3M&unit=lot").text
    box = _box(t, "inventory")
    assert "data-src" not in box and "Line chart: running net position" in box
    assert "Running net position" in assert_host_names_an_svg_description(t, box)
    _loads_library_then_chart_js_and_carries_the_notice(t)
    d = _data(t)
    assert d["unit"] == "lot" and {ln["code"] for ln in d["lines"]} == {"AK", "YP"}
    assert "<svg" in t.split('class="lwc-wrap"')[1].split('class="lwc"')[0] and 'aria-label="Biggest net buyers and sellers of BBCA"' in t


# ---- the script -----------------------------------------------------------------------------------------------------------------------

def test_chart_js_reads_embedded_data_only_as_json_and_registers_the_three_page_kinds():
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert "JSON.parse(el.textContent)" in js and "script.lwc-data" in js
    assert "bars: mountBars, index: mountIndex, inventory: mountInventory" in js
    assert "innerHTML" not in js and "eval(" not in js and "document.write" not in js
    assert 'parts({ "idx-ranges": true })' in js and 'stat("span"' in js
    assert "dot.style.borderTopColor = ln.color" in js                                               # legend colours go through the CSSOM, not markup
