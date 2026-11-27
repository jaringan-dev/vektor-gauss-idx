"""Indices screen: grouping, the changes, stopped indices, the history chart and the page with the database stubbed."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from vg.web import app as webapp
from vg.web import charts, freshness, indices

LATEST = date(2026, 11, 12)


def _days(n, end=LATEST):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def _rows(code, closes, end=LATEST, value=5e12, n=30):
    return [(code, d, c, value, n) for d, c in zip(_days(len(closes), end), closes, strict=True)]


def _raw():
    comp = _rows("COMPOSITE", [8000.0 + i for i in range(300)])                  # rises 1 point a session
    lq = _rows("LQ45", [1000.0] * 299 + [1010.0])
    new = _rows("IDXNEWTHING", [100.0, 101.0])                                    # a code in no group
    old = _rows("AGRI", [900.0] * 30, end=date(2021, 3, 31))                       # stopped in 2021
    hist = [(d, 8000.0 + i) for i, d in enumerate(_days(60))]
    return {"latest": LATEST, "rows": comp + lq + new + old, "hist": hist}


def test_clean_whitelists_every_parameter():
    p = indices.clean({"group": "<x>", "sort": "zz", "code": "../etc", "range": "9Y"})
    assert p == {"group": "all", "sort": "default", "code": "", "range": "1Y"}
    assert indices.clean({"group": "SECTOR", "sort": "YTD", "code": "LQ45", "range": "3M"}) == {"group": "sector", "sort": "ytd", "code": "LQ45", "range": "3M"}


def test_every_group_code_is_in_exactly_one_group():
    codes = [c for g in indices.GROUPS for c in g[2]]
    assert len(codes) == len(set(codes))


def test_changes_are_worked_out_from_the_indexs_own_closes():
    rows = {r["code"]: r for r in indices.table_rows(_raw())}
    c = rows["COMPOSITE"]
    assert c["last"] == 8299.0 and c["stopped"] is False
    assert c["d1"] == pytest.approx(8299 / 8298 - 1) and c["w1"] == pytest.approx(8299 / 8294 - 1) and c["m1"] == pytest.approx(8299 / 8278 - 1)
    ytd_base = [x for x in _raw()["rows"] if x[0] == "COMPOSITE" and x[1].year < 2026][-1][2]
    assert c["ytd"] == pytest.approx(8299 / ytd_base - 1)
    assert rows["LQ45"]["d1"] == pytest.approx(0.01)
    assert rows["IDXNEWTHING"]["w1"] is None and rows["IDXNEWTHING"]["m1"] is None and rows["IDXNEWTHING"]["ytd"] is None   # too little history: no guess


def test_a_stopped_index_is_listed_apart_and_a_new_code_lands_in_other():
    v = indices.build_view(_raw(), indices.clean({}))
    assert [r["code"] for r in v["stopped"]] == ["AGRI"] and "AGRI" not in [r["code"] for r in v["rows"]]
    assert indices.group_of("IDXNEWTHING") == "other"
    assert [r["code"] for r in v["rows"]][:2] == ["COMPOSITE", "LQ45"] and v["rows"][-1]["code"] == "IDXNEWTHING"


def test_sorting_puts_the_biggest_first_and_a_missing_value_last():
    v = indices.build_view(_raw(), indices.clean({"sort": "d1"}))
    assert {r["code"] for r in v["rows"][:2]} == {"LQ45", "IDXNEWTHING"} and v["rows"][-1]["code"] == "COMPOSITE"      # both +1.0%, composite +0.01%
    v = indices.build_view(_raw(), indices.clean({"sort": "ytd"}))
    assert v["rows"][-1]["code"] == "IDXNEWTHING"
    v = indices.build_view(_raw(), indices.clean({"group": "blue"}))
    assert [r["code"] for r in v["rows"]] == ["LQ45"]


def test_empty_database_gives_an_empty_view():
    assert indices.build_view({"latest": None, "rows": [], "hist": []}, indices.clean({})) == {"empty": True}


def test_history_chart_needs_two_points_and_never_prints_junk():
    assert charts.index_line([LATEST], [1.0]) is None
    svg = charts.index_line(_days(60), [100.0 + i for i in range(60)])
    assert svg.startswith("<svg") and "<title" in svg and "<desc" in svg and "var(--pos)" in svg and "nan" not in svg.lower() and "None" not in svg
    assert "var(--neg)" in charts.index_line(_days(5), [5.0, 4.0, 3.0, 2.0, 1.0])
    flat = charts.index_line(_days(5), [7.0] * 5)
    assert flat and "nan" not in flat.lower()


@pytest.fixture()
def client(monkeypatch):
    days = [LATEST - timedelta(days=i) for i in range(30) if (LATEST - timedelta(days=i)).weekday() < 5]
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=LATEST, eod_date=LATEST, price_counts={d: 962 for d in days}, broker_counts={d: 190 for d in days}, ksei_month_end=date(2026, 9, 30)))
    monkeypatch.setattr(indices, "load", lambda code, hist_days: _raw())
    webapp._STRIP_CACHE.clear()
    webapp._INDICES_CACHE.clear()
    return TestClient(webapp.app)


def test_indices_page_lists_the_groups_the_table_and_the_stopped_note(client):
    r = client.get("/indices")
    assert r.status_code == 200
    for needle in ("How are the market's indices doing", 'aria-label="Indices"', 'aria-label="Group"', "Stopped indices", "AGRI (2021-03-31)", "Not investment advice"):
        assert needle in r.text, needle
    assert "Jakarta Composite Index (IHSG)" in r.text and 'href="?code=LQ45#detail"' in r.text


def test_indices_chip_rows_mark_the_current_group_and_range_with_aria_current(client):
    from .chip_a11y import assert_chip_rows_are_accessible
    assert assert_chip_rows_are_accessible(client.get("/indices").text, rows=1, labels=("Group",)) >= 1
    assert assert_chip_rows_are_accessible(client.get("/indices?code=COMPOSITE&range=3M").text, rows=2, labels=("Group", "Range")) >= 2


def test_the_index_chart_names_its_hidden_svg_description_that_exists_on_the_page(client):
    t = client.get("/indices?code=COMPOSITE&range=3M").text
    host = re.search(r'<div class="lwc"[^>]*>', t).group(0)
    ref = re.search(r'aria-describedby="([^"]+)"', host)
    assert ref, host                                                              # WCAG 1.1.1: the SVG is hidden once the chart is drawn, its summary must stay reachable
    assert len(re.findall(rf'<desc id="{re.escape(ref.group(1))}">', t)) == 1     # the id it names is on this page, exactly once


def test_indices_page_for_one_index_draws_the_history(client):
    t = client.get("/indices?code=COMPOSITE&range=3M").text
    assert "Index history" in t and 'aria-label="Range"' in t and "sessions):" in t and "No history is available" not in t


def test_indices_page_survives_junk_an_unknown_code_and_a_dead_database(client, monkeypatch):
    assert client.get("/indices?group=%3Cscript%3E&sort=zz&code=%00&range=x").status_code == 200
    monkeypatch.setattr(indices, "load", lambda code, hist_days: {"latest": LATEST, "rows": _raw()["rows"], "hist": []})
    webapp._INDICES_CACHE.clear()
    assert "No history is available" in client.get("/indices?code=ZZZZ").text

    def boom(code, hist_days):
        raise RuntimeError("db down")
    monkeypatch.setattr(indices, "load", boom)
    webapp._INDICES_CACHE.clear()
    r = client.get("/indices")
    assert r.status_code == 200 and "db down" in r.text
