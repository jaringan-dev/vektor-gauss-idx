"""The quadrant bands behind the candles: the smoothing, the JSON kind, the two pages, and the chart script. DB stubbed.

The quadrant itself is the engine's stored word (frozen by ruleset.py); these tests only cover what the web layer adds on top of it."""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp  # noqa: E402
from vg.web import chartapi, phase  # noqa: E402
from vg.web import stock as stockmod  # noqa: E402

from .test_web_stock import _raw, _with_charts, client  # noqa: E402, F401

STATIC = Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static"
D0 = date(2026, 11, 2)


def _rows(words):
    return [(D0 + timedelta(days=i), w) for i, w in enumerate(words)]


# ---- the smoothing -------------------------------------------------------------------------------------------------------------------

def test_a_quadrant_is_drawn_only_where_it_held_for_three_sessions_in_a_row():
    days, runs = phase.smooth(_rows(["MARKUP", "MARKUP", "DISTRIBUSI", "DISTRIBUSI", "DISTRIBUSI", "MARKDOWN", "MARKUP", "MARKDOWN"]))
    assert [r["phase"] for r in runs] == ["DISTRIBUSI"] and runs[0]["n"] == 3                  # the 2-day MARKUP and the single days are left out
    assert [d["time"] for d in days] == ["2026-11-04", "2026-11-05", "2026-11-06"] and {d["phase"] for d in days} == {"DISTRIBUSI"}
    assert runs[0]["from"] == "2026-11-04" and runs[0]["to"] == "2026-11-06" and runs[0]["word"] == "Distribution"


def test_a_short_run_is_never_filled_in_from_its_neighbours():
    days, runs = phase.smooth(_rows(["AKUMULASI"] * 3 + ["MARKUP"] * 2 + ["AKUMULASI"] * 3))
    assert [r["n"] for r in runs] == [3, 3] and len(days) == 6                                  # the 2 MARKUP days stay uncoloured: no bridge between the two runs
    assert "2026-11-05" not in {d["time"] for d in days} and "2026-11-06" not in {d["time"] for d in days}


def test_neutral_and_missing_days_have_no_band_even_in_a_long_run():
    assert phase.smooth(_rows(["NETRAL"] * 6 + [None] * 6)) == ([], [])
    days, runs = phase.smooth(_rows(["MARKDOWN"] * 2 + [None] + ["MARKDOWN"] * 2))              # a missing day ends the run: 2 + 2, neither reaches 3
    assert days == [] and runs == []


def test_rows_in_any_order_and_a_repeated_date_keep_the_last():
    rows = list(reversed(_rows(["MARKUP"] * 3)))
    rows.append((D0, "MARKDOWN"))                                                               # D0 again: the last one wins, so the run is 2 days of MARKUP
    assert phase.smooth(rows) == ([], [])
    days, runs = phase.smooth(list(reversed(_rows(["MARKUP"] * 4))))
    assert [d["time"] for d in days] == sorted(d["time"] for d in days) and runs[0]["n"] == 4


def test_min_run_is_a_parameter_and_the_words_come_from_the_glossary():
    days, runs = phase.smooth(_rows(["MARKUP", "MARKUP"]), min_run=2)
    assert len(days) == 2 and runs[0]["word"] == "Markup"
    assert phase.words() == {"AKUMULASI": "Accumulation", "MARKUP": "Markup", "DISTRIBUSI": "Distribution", "MARKDOWN": "Markdown"}


# ---- the JSON kind -------------------------------------------------------------------------------------------------------------------

def test_the_payload_carries_the_days_the_runs_and_the_words():
    out = chartapi.phase_payload(_rows(["MARKUP"] * 3 + ["NETRAL"] * 2 + ["MARKDOWN"] * 3), "BBCA")
    assert out["ok"] and out["kind"] == "phase" and out["min_run"] == 3 and out["asof"] == "2026-11-09"
    assert [r["phase"] for r in out["runs"]] == ["MARKUP", "MARKDOWN"] and len(out["series"]["phase"]) == 6
    assert out["words"]["AKUMULASI"] == "Accumulation"


def test_nothing_to_draw_is_no_data_not_an_empty_chart():
    assert chartapi.phase_payload([], "BBCA")["error"] == "no_data"
    assert chartapi.phase_payload(_rows(["MARKUP", "MARKUP"]), "BBCA")["ok"] is False


def test_the_route_serves_the_phase_kind_and_never_answers_500(client, monkeypatch):  # noqa: F811
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_phase", lambda t: _rows(["AKUMULASI"] * 4))
    body = client.get("/api/chart/phase/bbca").json()
    assert body["ok"] and body["ticker"] == "BBCA" and len(body["series"]["phase"]) == 4
    assert client.get("/api/chart/phase/BBCA?interval=1w").json()["error"] == "bad_params"       # a daily-only kind, like the other panes
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_phase", lambda t: (_ for _ in ()).throw(RuntimeError("db down")))
    r = client.get("/api/chart/phase/BBCA")
    assert r.status_code == 200 and r.json()["error"] == "unavailable" and r.json()["kind"] == "phase"


# ---- the pages -----------------------------------------------------------------------------------------------------------------------

def _note(t):
    return re.search(r'<p class="note" data-lwc-note="phase"[^>]*>.*?</p>', t, re.S).group(0)


def test_the_stock_page_has_no_bands_it_keeps_the_quadrant_card_in_words(client, monkeypatch):  # noqa: F811
    """3 Dec 2026: the bands live on /transaction-chart only. /stock is already crowded (four panes, broker lines, a long legend) and has the
    Quadrant card in words, so it sends no phase pane: no band, no Quadrants button, no key, no note."""
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _with_charts(_raw()))
    t = client.get("/stock/BBCA").text
    box = re.search(r'<div class="lwc"[^>]*>', t).group(0)
    assert "data-src-phase" not in box and 'data-lwc-note="phase"' not in t and "/api/chart/phase/" not in t
    assert 'data-src-patterns="/api/chart/patterns/BBCA"' in box                                # the other panes are untouched


def test_the_transaction_chart_page_has_the_bands_and_says_what_they_are(client, monkeypatch):  # noqa: F811
    from vg.web import txchart
    from .test_web_txchart import DAYS, _raw as txraw

    monkeypatch.setattr(txchart, "load", lambda t, r: txraw(complete=DAYS))
    t = client.get("/transaction-chart?ticker=BBCA&range=6M").text
    assert 'data-src-phase="/api/chart/phase/BBCA"' in re.search(r'<div class="lwc"[^>]*>', t).group(0)
    note = _note(t)
    assert " hidden" in note.split(">")[0]                                                       # shown by chart.js only once the bands are drawn
    assert "not a Wyckoff phase" in note and "Not tested" in note and "3 sessions in a row" in note
    for word in ("Accumulation", "Markup", "Distribution", "Markdown"):
        assert word in note
    low = note.lower()
    assert not any(bad in low for bad in ("buy now", "sell now", "you should", "recommend", "will rise", "will fall"))


# ---- the script ----------------------------------------------------------------------------------------------------------------------

def _js():
    return (STATIC / "js" / "chart.js").read_text(encoding="utf-8")


def test_chart_js_paints_the_bands_behind_the_candles_on_a_scale_of_their_own():
    js = _js()
    assert '"phase"' in js.split("var PANES = [")[1].split("]")[0]                                 # fetched like the other panes (daily interval only)
    assert 'var hasPhase = daily && ok(d.phase, "phase") && ctx.phaseOn !== false;' in js
    band = js.index('priceScaleId: "phase"')
    assert band < js.index("chart.addSeries(LW.CandlestickSeries")                                 # added first, so it is painted behind the candles
    assert 'chart.priceScale("phase").applyOptions({ visible: false' in js and "minValue: 0, maxValue: 1" in js
    assert "color: alpha(PHASE_COLORS[r.phase]" in js and "phaseAlpha(p)" in js                    # the colour comes through the same alpha helper, by panel luminance
    assert "innerHTML" not in js and "eval(" not in js


def test_chart_js_names_the_quadrant_in_the_legend_and_in_a_key_so_colour_is_not_the_only_cue():
    js = _js()
    assert 'line += "  Quadrant " + ph.word' in js                                                  # the hovered day's quadrant, in words
    assert "function phaseKey(ctx, p, on)" in js and 'sw.setAttribute("aria-hidden", "true")' in js and "document.createTextNode(" in js
    assert "phaseKey(ctx, p, hasPhase);" in js and "phase: hasPhase }" in js                        # the key and the note follow whether the bands are drawn
    assert all(f'{k}: "#' in js.split("var PHASE_COLORS = {")[1].split("}")[0] for k in ("AKUMULASI", "MARKUP", "DISTRIBUSI", "MARKDOWN"))


def test_chart_js_has_a_button_that_switches_the_bands_off_without_losing_the_range():
    js = _js()
    assert 'group("Quadrant bands", [{ k: "Quadrants" }], "Quadrants"' in js and "ctx.phaseOn = ctx.phaseOn === false;" in js
    assert 'aria-pressed", ctx.phaseOn === false ? "false" : "true"' in js
    toggle = js.split("ctx.phaseOn = ctx.phaseOn === false;")[1].split("});")[0]
    assert "build(ctx, false);" in toggle and "build(ctx, true)" not in toggle                             # not 'fresh': the visible range is kept
    assert "ctx.phaseSeg.firstChild.disabled = !daily;" in js                                       # the bands are for daily candles


def test_the_key_is_styled_and_the_bands_do_not_touch_the_engine():
    css = (STATIC / "css" / "base.css").read_text(encoding="utf-8")
    assert ".lwc-phasekey {" in css and ".lwc-phaseitem i {" in css
    src = (Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "phase.py").read_text(encoding="utf-8")
    assert "from ..engine" not in src and "import engine" not in src                                # reads the stored word; the frozen rule is not imported or recomputed
