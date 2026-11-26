"""Stock page: 12-month local vs foreign (scripless) with the scripless-jump flag, and the monthly number of shareholders."""

from __future__ import annotations

from datetime import date

import pytest

from vg.web import stock as stockmod


def _month(d, local, foreign, scripless):
    return (d, {"local": {"ID": local}, "foreign": {"IS": foreign}, "scripless_pct": scripless})


def test_local_foreign_by_month_and_the_scripless_jump_is_flagged():
    rows = [_month(date(2026, m, 28), 60, 40, 0.45) for m in range(1, 9)]
    rows.append(_month(date(2026, 9, 30), 70, 30, 0.46))
    rows.append(_month(date(2026, 10, 31), 80, 20, 1.00))            # SGER-like: 46% -> 100% scripless in one month
    v = stockmod.holding_view(rows)
    assert len(v["months"]) == 10 and v["latest"]["month"] == "Oct 2026"
    assert v["latest"]["local"] == "80.0%" and v["latest"]["foreign"] == "20.0%"
    assert [m["jump"] for m in v["months"]][-2:] == [False, True] and v["any_jump"]
    assert v["foreign_change"] == "-20.0 pts" and v["foreign_change_c"] == "neg" and v["since"] == "Jan 2026"


def test_only_the_last_twelve_months_and_nothing_without_data():
    rows = [_month(date(2025 + (m - 1) // 12, (m - 1) % 12 + 1, 28), 50, 50, 0.5) for m in range(1, 19)]
    v = stockmod.holding_view(rows)
    assert len(v["months"]) == 12 and not v["any_jump"] and v["foreign_change"] == "+0.0 pts"
    assert stockmod.holding_view([]) is None and stockmod.holding_view([(date(2026, 1, 31), None)]) is None


def test_shareholders_newest_first_with_the_change_and_no_future_month():
    rows = [(date(2026, 8, 31), 767_281), (date(2026, 10, 31), 808_353), (date(2026, 9, 30), 759_569),
            (date(2026, 11, 30), 900_000)]                            # a report month in the future (misread): left out
    v = stockmod.holders_view(rows, today=date(2026, 11, 11))
    assert [r["month"] for r in v["rows"]] == ["Oct 2026", "Sep 2026", "Aug 2026"]
    assert v["latest"]["holders"] == "808,353" and v["latest"]["change"] == "+48,784" and v["latest"]["change_c"] == "pos"
    assert v["rows"][1]["change"] == "-7,712" and v["rows"][1]["change_c"] == "neg" and v["rows"][2]["change"] is None
    assert stockmod.holders_view([], today=date(2026, 11, 11)) is None


def test_the_panel_renders_both_sections_and_no_longer_says_the_count_is_missing():
    # vg.web.app needs fastapi (the optional `web` extra). CI installs only `.[dev]`; without this guard the test failed there with
    # ModuleNotFoundError and turned CI red from 10 Nov 2026 (audit BL-02 / T30).
    pytest.importorskip("fastapi")
    from vg.web import app as webapp

    rows = [_month(date(2026, m, 28), 60, 40, 0.45) for m in range(1, 4)]
    v = {"own_chart": None, "holding": stockmod.holding_view(rows),
         "holders": stockmod.holders_view([(date(2026, 9, 30), 10), (date(2026, 10, 31), 8)], today=date(2026, 11, 11))}
    html = webapp._TEMPLATES.env.get_template("_own_panel.html").render(v=v)
    assert "Local vs foreign" in html and "Number of shareholders" in html and "-2 (-20.0%)" in html
    assert "not in our data" not in html


def test_a_month_with_zero_holders_is_not_a_count_and_never_a_base_for_a_percentage():
    # SCMA, 26 Nov 2026: April 2026 stored as 0 (a blank cell), May then showed "+32,437 (None)" on the page.
    rows = [(date(2026, 3, 31), 32884), (date(2026, 4, 30), 0), (date(2026, 5, 31), 32437), (date(2026, 7, 31), 32649)]
    v = stockmod.holders_view(rows, today=date(2026, 11, 11))
    assert v["skipped"] == ["Apr 2026"]
    assert [r["month"] for r in v["rows"]] == ["Jul 2026", "May 2026", "Mar 2026"]
    may = v["rows"][1]
    assert may["change"] == "-447" and may["change_pct"] is not None            # against March, the last real count
    assert all(r["holders"] != "0" for r in v["rows"])
    assert stockmod.holders_view([(date(2026, 4, 30), 0)], today=date(2026, 11, 11)) is None      # only zeros: nothing to show


def test_the_own_panel_never_prints_none_for_a_missing_percentage():
    from vg.web import app as webapp

    env = webapp._TEMPLATES.env
    hs = {"latest": {"month": "May 2026", "holders": "32,437", "change": "+5", "change_c": "pos", "change_pct": None},
          "rows": [{"month": "May 2026", "holders": "32,437", "change": "+5", "change_pct": None, "change_c": "pos"}], "skipped": ["Apr 2026"]}
    html = env.get_template("_own_panel.html").render(v={"holders": hs, "own_chart": None, "ownership": [], "holding": None, "sector": "x"}, ticker="SCMA")
    assert "None" not in html and "+5" in html
    assert "Left out: Apr 2026" in html and "blank or unreadable cell" in html
