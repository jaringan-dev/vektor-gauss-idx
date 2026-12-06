"""Transaction chart: the broker groups, the cumulative lines with gaps, the Sultan overlay, the SVG, and the pages (DB stubbed)."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.sources.vektorgauss import FOREIGN_BROKERS, RETAIL_BROKERS
from vg.web import app as webapp
from vg.web import charts, txchart

from .test_web_ios_ui import client  # noqa: F401 — the shared page-test fixture

_REAL_LOAD = txchart.load       # conftest replaces txchart.load in every test (no database); the real function is kept from import time

START = date(2026, 6, 1)
DAYS = [START + timedelta(days=i) for i in range(10)]


def _day_rows(d, buys, sells):
    """Rows of one day: `buys` / `sells` {broker: rupiah}. Every rupiah bought is sold by someone, so the totals must match."""
    codes = set(buys) | set(sells)
    return [(d, c, "F" if c in FOREIGN_BROKERS else "D", buys.get(c, 0), sells.get(c, 0), 0, 0) for c in codes]


def _rows():
    rows = []
    for d in DAYS:                                   # AK (foreign) buys 100, YP (retail) sells 60, CC (institution) sells 40, every day
        rows += _day_rows(d, {"AK": 100}, {"YP": 60, "CC": 40})
    return rows


def test_a_house_belongs_to_exactly_one_group_and_zombi_comes_first():
    assert txchart.category("AK") == "foreign" and txchart.category("YP") == "retail" and txchart.category("CC") == "institution"
    assert txchart.category("AK", {"AK"}) == "zombie"                 # a house in the proprietary list is counted nowhere else
    assert not (FOREIGN_BROKERS & RETAIL_BROKERS)                     # the groups cannot overlap by construction of the shared lists


def test_cumulate_breaks_at_a_gap_and_does_not_count_that_day():
    assert txchart.cumulate([1.0, 2.0, 5.0, 3.0], [True, True, False, True]) == [1.0, 3.0, None, 6.0]


def test_the_four_groups_cancel_out_and_the_running_net_is_right():
    s = txchart.build_series(DAYS, set(DAYS), _rows())
    assert s["groups"]["foreign"][-1] == 1000 and s["groups"]["retail"][-1] == -600 and s["groups"]["institution"][-1] == -400
    assert s["groups"]["zombie"][-1] == 0
    for i in range(len(DAYS)):                                        # the groups add up to zero on every day
        assert sum(s["groups"][k][i] for k in s["groups"]) == 0
    assert s["groups"]["foreign"][:3] == [100, 200, 300] and s["traded"] == 1000


def test_zombi_takes_a_house_out_of_the_other_groups():
    s = txchart.build_series(DAYS, set(DAYS), _rows(), {"YP"})
    assert s["groups"]["zombie"][-1] == -600 and s["groups"]["retail"][-1] == 0
    assert sum(s["groups"][k][-1] for k in s["groups"]) == 0


def test_a_day_without_a_complete_table_is_a_gap_and_its_rows_are_ignored():
    s = txchart.build_series(DAYS, set(DAYS) - {DAYS[4]}, _rows())
    assert s["groups"]["foreign"][4] is None and s["groups"]["foreign"][3] == 400 and s["groups"]["foreign"][5] == 500
    assert s["groups"]["foreign"][-1] == 900 and s["traded"] == 900


def test_sultan_is_the_biggest_net_accumulators_outside_zombi_and_never_a_net_seller():
    rows = []
    for d in DAYS:
        rows += _day_rows(d, {"AK": 100, "BK": 50, "ZP": 20, "KZ": 10, "PD": 5}, {"YP": 150, "CC": 40})
    picks = txchart.sultans({"AK": [1000.0], "BK": [500.0], "ZP": [200.0], "KZ": [100.0], "YP": [-1500.0]})
    assert picks == ["AK", "BK", "ZP"]                                # three, largest first; the seller is not one
    assert txchart.sultans({"AK": [1000.0], "BK": [500.0]}, {"AK"}) == ["BK"]
    assert txchart.sultans({"YP": [-5.0]}) == []
    s = txchart.build_series(DAYS, set(DAYS), rows)
    assert s["sultan_codes"] == ["AK", "BK", "ZP"] and s["sultan"][-1] == 1700      # 10 days x (100 + 50 + 20)
    assert s["groups"]["foreign"][-1] == 1800                          # the overlay does not take houses out of their group


def _raw(complete=None, rows=None):
    return {"period": list(DAYS), "complete": list(DAYS if complete is None else complete), "rows": _rows() if rows is None else rows,
            "closes": {d: 1000.0 + i * 10 for i, d in enumerate(DAYS)}}


def test_the_view_has_a_line_per_group_a_table_and_says_zombi_is_not_set():
    v = txchart.build_view(_raw(), "BBCA", "6M")
    labels = [r["label"] for r in v["table"]]
    assert labels == ["Foreign", "Retail", "Institution", "Sultan"] and not v["zombie_defined"]
    assert v["chart"] and v["chart_m"] and v["lwc"] and len(v["lwc"]["lines"]) == 4
    assert v["n_days"] == 10 and v["n_gap"] == 0 and v["first"] == DAYS[0] and v["last"] == DAYS[-1]
    assert v["table"][0]["net"].startswith("+") and v["sultan_table"][0]["code"] == "AK"
    z = txchart.build_view(_raw(), "BBCA", "6M", proprietary={"CC"})
    assert z["zombie_defined"] and "Zombi" in [r["label"] for r in z["table"]]


def test_the_view_counts_the_gap_days_and_the_lines_carry_none():
    v = txchart.build_view(_raw(complete=DAYS[:8] + DAYS[9:]), "BBCA", "6M")
    assert v["n_gap"] == 1 and v["n_days"] == 9 and v["lwc"]["lines"][0]["vals"][8] is None


def test_the_view_has_nothing_to_draw_without_complete_days():
    none = txchart.build_view({"period": list(DAYS), "complete": [], "rows": [], "closes": {}}, "BBCA", "6M")
    assert none["incomplete"] and not none["chart"] and not none["lwc"]
    empty = txchart.build_view({"period": [], "complete": [], "rows": [], "closes": {}}, "ZZZZ", "6M")
    assert not empty["incomplete"] and not empty["has_data"]


def test_the_svg_is_an_accessible_image_with_one_label_per_line_and_a_break_at_a_gap():
    lines = [{"code": "Foreign", "color": "#4f7cff", "dash": False, "vals": [1.0, 2.0, None, 4.0, 5.0, 6.0]},
             {"code": "Sultan", "color": "#c9a227", "dash": True, "vals": [0.0, 1.0, None, 2.0, 3.0, 4.0]}]
    days = DAYS[:6]
    svg = charts.category_chart(days, lines, [10.0, 11.0, 12.0, 13.0, 14.0, 15.0])
    root = ET.fromstring(svg)
    assert root.get("role") == "img" and root.get("aria-labelledby")
    ids = {e.get("id") for e in root.iter() if e.get("id")}
    assert set(root.get("aria-labelledby").split()) <= ids
    texts = [t.text for t in root.iter("text")]
    assert "Foreign" in texts and "Sultan" in texts                    # named at the end, not by colour alone
    polylines = [p for p in root.iter("polyline") if p.get("stroke") == "#4f7cff"]
    assert len(polylines) == 2                                         # the gap splits the line in two instead of bridging it
    assert "1 session without a complete broker table" in svg
    assert charts.category_chart(days[:4], lines, []) is None           # too few days
    assert charts.category_chart(days, [{"code": "x", "color": "#000", "dash": False, "vals": [None] * 6}], []) is None


def test_inputs_are_cleaned():
    assert txchart.clean_range("1y") == "1Y" and txchart.clean_range("all") == "ALL" and txchart.clean_range("x") == "6M"
    assert txchart.clean_ticker(" bbca ") == "BBCA" and txchart.clean_ticker("<b>") == "BBCA"


def test_the_page_draws_the_chart_the_notes_and_the_gap_count(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(txchart, "load", lambda t, r: _raw(complete=DAYS[:8] + DAYS[9:]))
    t = client.get("/transaction-chart?ticker=BBCA&range=6M").text
    assert "Which groups of brokers bought BBCA" in t and "Not tested" in t and "Zombi is not drawn" in t
    assert "1 of 10 sessions are gaps" in t and "Sultan houses for BBCA" in t
    assert t.count('data-lwc="candles"') == 1 and 'data-src="/api/chart/candles/BBCA"' in t     # the candles, with the broker pane under them
    assert 'data-src-txchart="/api/chart/txchart/BBCA"' in t and 'data-lwc="inventory"' not in t  # no second, repeated line chart
    assert t.count("<svg") == 2 and 'data-lwc-note="txchart"' in t                              # the line charts (wide + narrow) are only the no-script fallback
    assert 'href="/transaction-chart"' in t                                # the sidebar entry
    assert '<option value="3M">3M (63 sessions)</option>' in t and 'value="ALL">ALL</option>' in t and "calendar months back from the latest day" in t   # the form's 3M is 63 sessions, the chart's 3M button is calendar months: said, so two different sums are not read as a contradiction
    assert "Net as share of value bought" in t and "Share of traded value" not in t   # the column is net / value BOUGHT (it was labelled as a share of traded value: a net of -10.7% looked like a negative share)
    assert 'data-src-bpi="/api/chart/bpi/BBCA"' in t and 'data-lwc-note="bpi"' in t              # the BPI pane (the same API as the bars on /stock) and the note that names whose BPI it is
    assert re.search(r'<div class="lwc" data-lwc="candles"[^>]* data-bpi-over', t)                    # the BPI is a line over the candles on this page, not a pane
    bpi_note = t[t.index('data-lwc-note="bpi"'):]
    assert "of Vektor Gauss</b>, not the index of any other site" in bpi_note and "Not tested" in bpi_note and "line is the 5-session average" in bpi_note and "green line" in bpi_note and "too noisy" in bpi_note and "labelled BPI" in bpi_note
    assert t.index('data-lwc-note="bpi"') > table_at_ if (table_at_ := t.index('aria-label="Net by broker group')) else False   # with the long notes, after the table
    chart_at, table_at, notes_at = t.index('data-lwc="candles"'), t.index('aria-label="Net by broker group'), t.index('Each line is the running net')
    assert chart_at < table_at < notes_at and t.index('Zombi is not drawn') > table_at and t.index('1 of 10 sessions are gaps') > table_at   # chart, then the table, the long notes last
    assert re.search(r'<div class="lwc" data-lwc="candles"[^>]* data-base-h="560"', t)                  # a taller chart than the 330 px of a chart without panes
    assert "buy now" not in t.lower()
    monkeypatch.setattr(txchart, "load", lambda t, r: {"period": list(DAYS), "complete": [], "rows": [], "closes": {}})
    inc = client.get("/transaction-chart?ticker=BBCA").text
    assert "stored broker tables are incomplete" in inc and 'data-lwc="candles"' not in inc
    monkeypatch.setattr(txchart, "load", lambda t, r: {"period": [], "complete": [], "rows": [], "closes": {}})
    assert "No broker data for ZZZZ" in client.get("/transaction-chart?ticker=ZZZZ").text


def test_a_database_failure_is_an_error_panel_not_a_500(client, monkeypatch):  # noqa: F811
    def boom(t, r):
        raise RuntimeError("db down")

    monkeypatch.setattr(txchart, "load", boom)
    r = client.get("/transaction-chart?ticker=BBCA")
    assert r.status_code == 200 and "db down" in r.text


# ---- the pane under the candles: DAILY nets, the browser adds them up from the left edge of the range on screen ----------------------------------

def test_daily_nets_are_per_day_not_running_and_a_gap_day_adds_nothing():
    d = txchart.daily_nets(DAYS, set(DAYS) - {DAYS[4]}, _rows())
    assert d["groups"]["foreign"][:3] == [100, 100, 100] and d["groups"]["retail"][0] == -60 and d["groups"]["institution"][0] == -40
    assert d["present"][4] is False and d["groups"]["foreign"][4] == 0 and d["traded"] == 900
    for i in range(len(DAYS)):
        assert sum(d["groups"][k][i] for k in d["groups"]) == 0


def test_the_pane_series_sends_daily_rows_with_null_for_a_gap_and_the_biggest_accumulators_as_the_sultan_pool():
    rows = []
    for d in DAYS:
        rows += _day_rows(d, {f"B{i}": 10 * (i + 1) for i in range(10)}, {"YP": 550})
    p = txchart.pane_series(_raw(complete=DAYS[:4] + DAYS[5:], rows=rows))
    assert [r["time"] for r in p["rows"]] == [d.isoformat() for d in DAYS]
    assert p["rows"][4]["foreign"] is None and p["rows"][4]["institution"] is None and p["rows"][3]["institution"] == 550
    assert p["rows"][0]["retail"] == -550 and "zombie" not in p["rows"][0] and p["zombie_defined"] is False
    assert len(p["sultan_pool"]) == txchart.SULTAN_POOL == 8 and "B9" in p["sultan_pool"] and "B0" not in p["sultan_pool"]
    assert p["sultan_pool"]["B9"][4] == 0                              # a gap day is 0 for a house, never a made-up number
    z = txchart.pane_series(_raw(), {"YP"})
    assert z["zombie_defined"] and z["rows"][0]["zombie"] == -60 and z["rows"][0]["retail"] == 0
    assert "YP" not in z["sultan_pool"]
    assert txchart.pane_series(_raw(complete=DAYS[:4])) is None        # fewer than 5 complete days: nothing to draw


class _Cur:
    def __init__(self, results):
        self.results, self.sqls = list(results), []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        self.sqls.append((sql, params))

    def fetchall(self):
        return self.results.pop(0)


class _Conn:
    def __init__(self, cur):
        self.cur = cur

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self.cur


def test_the_coverage_rule_can_be_skipped_so_the_pane_shows_gaps_instead_of_nothing(monkeypatch):
    period = [(d,) for d in DAYS[:5]]
    for gate, expect in ((True, []), (False, [DAYS[0]])):
        cur = _Cur([period, [(DAYS[0], True)] + [(d, False) for d in DAYS[1:5]], [(DAYS[0], "AK", "F", 1, 1, 0, 0)], [(DAYS[0], 1000.0)]])   # 1 of 5 stored days complete
        monkeypatch.setattr("vg.db.connect", lambda cur=cur: _Conn(cur))
        out = _REAL_LOAD("BBCA", "ALL", gate=gate)
        assert out["complete"] == expect and len(out["period"]) == 5
        assert all(s.lstrip().upper().startswith(("SELECT", "WITH")) for s, _p in cur.sqls)
