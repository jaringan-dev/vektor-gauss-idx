"""The weekly retail-flow test (retail_research.py, `vg research-retail`, weekly.sh, /retail-flow and the boxes on /). No database."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from vg import retail_research as rr
from vg.web import retailflow as rf

ROOT = Path(__file__).resolve().parent.parent


def _edge(point, lo, hi):
    return {"point": point, "lo": lo, "hi": hi}


def _r(neut, fac, net, strength, n=40_000, avoid=False, signal_like=False):
    """A research.analyze row with just the fields summary() reads (and signal_exists needs)."""
    r = {"n": n, "days": 900, "edge_neut": _edge(*neut), "edge_fac": _edge(*fac), "edge_net": _edge(*net), "edge_raw": _edge(0, -1, 1),
         "edge_unc": _edge(*neut), "q_neut": 0.01 if signal_like else 0.9, "q_fac": 0.01 if signal_like else 0.9,
         "q_unc": 0.01 if signal_like else 0.9, "strength": strength, "avoid": avoid, "cl": {}}
    return r


def _payload(sell_all, buy_all, fwd=None):
    full_all = {"RF-SELL": sell_all, "RF-BUY": buy_all}
    full_liq = {"RF-SELL": _r((0.001, -0.001, 0.003), (-0.0005, -0.003, 0.002), (-0.011, -0.013, -0.009), "No evidence of an edge", n=21_000),
                "RF-BUY": _r((-0.002, -0.004, -0.0003), (-0.001, -0.003, 0.001), (-0.015, -0.017, -0.013), "No evidence of an edge", n=30_000)}
    res = {"all": {"full": full_all}, "liquid": {"full": full_liq}}
    if fwd:
        res["all"]["forward"] = fwd
    return {"window": ["2020-01-02", "2026-11-03"], "forward_since": "2026-11-09", "results": res}


NO_EDGE = _payload(_r((0.0026, 0.0013, 0.0039), (0.0017, 0.0001, 0.0031), (-0.018, -0.0195, -0.0164), "Fades after sector and momentum controls"),
                   _r((-0.002, -0.0033, -0.0004), (-0.001, -0.0024, 0.0003), (-0.024, -0.026, -0.022), "No evidence of an edge"))


def test_the_signal_is_built_from_the_page_constants_so_test_and_page_cannot_drift():
    s = rr.SIGNALS
    assert f"RANGE BETWEEN {rf.WINDOW - 1} PRECEDING" in s and f"n_w >= {rf.MIN_SESSIONS}" in s
    assert repr(rf.MIN_SHARE) in s and repr(rf.MIN_NET_IDR) in s and repr(rf.MIN_AVG_VALUE) in s
    assert "broker_flows_full" in s and "broker_levels" in s and "raw_sha" not in s
    assert "%" not in rr.SOURCE                                    # research.py runs it with psycopg %(name)s parameters
    assert rr.SOURCE.strip().startswith("(") and "ret2_h5" in rr.SOURCE


def test_summary_reads_the_saved_result_and_says_there_is_no_edge():
    s = rr.summary(NO_EDGE, datetime(2026, 11, 22, 19, 25))
    assert [(x["tag"], x["scope"]) for x in s["rows"]] == [("RF-SELL", "all"), ("RF-SELL", "liquid"), ("RF-BUY", "all"), ("RF-BUY", "liquid")]
    sell = s["rows"][0]
    assert sell["matched"]["t"] == "+0.26%" and sell["matched"]["ci"] == "[+0.13, +0.39]" and sell["matched"]["above"]
    assert sell["fac"]["t"] == "+0.17%" and sell["net"]["t"] == "-1.80%" and sell["net"]["below"]
    assert sell["verdict"] == "Fades after sector and momentum controls" and sell["fwd_n"] == 0
    assert s["edge"] is False and rr.status(s) == "tested weekly: no edge" and s["forward_since"] == "2026-11-09"
    assert s["data_from"] == "2020-01-02"                        # no folds in this payload: falls back to the calendar start
    with_folds = {**NO_EDGE, "results": {**NO_EDGE["results"]}}
    with_folds["results"]["all"] = {"full": {**NO_EDGE["results"]["all"]["full"],
                                             "RF-SELL": {**NO_EDGE["results"]["all"]["full"]["RF-SELL"],
                                                         "folds": [{"label": "2022H2", "n": 0}, {"label": "2023H1", "n": 4110}]}}}
    assert rr.summary(with_folds)["data_from"] == "2023 H1"       # the first half-year that has signals, not 2020
    assert rr.summary(None) is None and rr.status(None) == "tested: no edge"


def test_a_real_edge_or_a_reliable_shortfall_changes_the_status():
    strong = _r((0.01, 0.005, 0.015), (0.008, 0.004, 0.012), (0.006, 0.002, 0.01), "Candidate: survives costs, factors and time", signal_like=True)
    assert rr.summary(_payload(strong, NO_EDGE["results"]["all"]["full"]["RF-BUY"]))["edge"] is True
    short = _r((-0.01, -0.015, -0.005), (-0.008, -0.012, -0.004), (-0.03, -0.035, -0.025), "No evidence of an edge", avoid=True)
    s = rr.summary(_payload(NO_EDGE["results"]["all"]["full"]["RF-SELL"], short))
    assert s["edge"] is True and rr.status(s) == "tested weekly: reliably worse"
    assert "stocks did worse than similar stocks by -0.80%" in s["headline"]


def test_the_forward_window_is_shown_once_it_has_days():
    fwd = {"RF-SELL": {"n": 812, "edge_neut": _edge(0.004, -0.01, 0.018)}}
    s = rr.summary(_payload(NO_EDGE["results"]["all"]["full"]["RF-SELL"], NO_EDGE["results"]["all"]["full"]["RF-BUY"], fwd=fwd))
    assert s["rows"][0]["fwd_n"] == 812 and s["rows"][0]["fwd_matched"]["t"] == "+0.40%" and s["rows"][2]["fwd_n"] == 0


def test_the_cli_runs_the_test_and_saves_it_only_when_asked(monkeypatch, capsys):
    from vg import __main__ as cli
    from vg import research

    calls = []
    monkeypatch.setattr(rr, "run", lambda since, reps=2000: calls.append(("run", since, reps)) or NO_EDGE)
    monkeypatch.setattr(rr, "save_snapshot", lambda p: calls.append(("save",)))
    monkeypatch.setattr(research, "format_text", lambda p, scope, window: f"[{scope} {window}]")
    assert cli.main(["research-retail", "--reps", "50"]) == 0 and [c[0] for c in calls] == ["run"] and calls[0][2] == 50
    assert calls[0][1] == rr.FORWARD_SINCE == datetime(2026, 11, 18).date()        # the rule's own forward date, not VG_FORWARD_SINCE
    assert cli.main(["research-retail", "--save"]) == 0 and calls[-1] == ("save",)
    assert "retail_flow_research_v1" in capsys.readouterr().out


def test_weekly_sh_runs_it_after_the_main_research_with_a_time_limit():
    text = (ROOT / "scripts" / "weekly.sh").read_text(encoding="utf-8")
    assert "vg research-retail --save" in text and text.index("vg research --save") < text.index("vg research-retail --save")
    line = next(ln for ln in text.splitlines() if "vg research-retail --save" in ln)
    assert "timeout" in line and "nice" in line and "|| echo" in line          # bounded, and a failure never stops the weekly job


# ---- pages ---------------------------------------------------------------------------------------------------------------------

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from .test_web_home import _raw, client  # noqa: F401
from .test_web_retailflow import _page_raw


def test_retail_flow_page_shows_the_weekly_test(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp

    webapp._ANALYSIS_CACHE.clear()
    webapp._RETAIL_TEST_CACHE.clear()
    monkeypatch.setattr(rf, "load_latest", _page_raw)
    monkeypatch.setattr(rr, "load_snapshot", lambda: (NO_EDGE, datetime(2026, 11, 22, 19, 25)))
    t = client.get("/retail-flow").text
    for needle in ('id="test"', "Weekly test", "last run 22 Nov 2026", "data 2020-01-02 to 2026-11-03", "Fades after sector and momentum controls", "+0.26%",
                   "[+0.13, +0.39]", "Liquid (≥ Rp5B a day)", "no resolved days yet", "Since 2026-11-09", "No edge: neither list does better or worse"):
        assert needle in t, needle
    assert "Tested, no edge." not in t                                           # the static 17 Nov text is the fallback only


def test_retail_flow_page_falls_back_to_the_17_nov_text_before_the_first_weekly_run(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp

    webapp._ANALYSIS_CACHE.clear()
    webapp._RETAIL_TEST_CACHE.clear()
    monkeypatch.setattr(rf, "load_latest", _page_raw)
    monkeypatch.setattr(rr, "load_snapshot", lambda: None)
    t = client.get("/retail-flow").text
    assert "Tested, no edge." in t and 'id="test"' not in t


def test_home_boxes_follow_the_weekly_result(client, monkeypatch):  # noqa: F811
    from vg.web import app as webapp
    from vg.web import home

    webapp._HOME_CACHE.clear()
    webapp._RETAIL_TEST_CACHE.clear()
    monkeypatch.setattr(home, "load", lambda sd: {**_raw(), "retail": _page_raw(), "retail_error": None})
    monkeypatch.setattr(rr, "load_snapshot", lambda: (NO_EDGE, datetime(2026, 11, 22, 19, 25)))
    t = client.get("/").text
    assert t.count(">tested weekly: no edge</a>") == 2 and 'href="/retail-flow#test"' in t and "Weekly test: No edge: neither list" in t
    webapp._HOME_CACHE.clear()
    webapp._RETAIL_TEST_CACHE.clear()
    strong = _r((0.01, 0.005, 0.015), (0.008, 0.004, 0.012), (0.006, 0.002, 0.01), "Candidate", signal_like=True)
    monkeypatch.setattr(rr, "load_snapshot", lambda: (_payload(strong, NO_EDGE["results"]["all"]["full"]["RF-BUY"]), None))
    t = client.get("/").text
    assert t.count(">tested weekly: small, below costs</a>") == 2 and "measurable difference shows" not in t
    assert "Weekly test: Measured difference: where retail net selling (all stocks), stocks did better than similar stocks by +0.80%" in t
    assert "which does not pay the cost of a trade (+0.60% after costs)" in t



def test_the_headline_names_the_list_the_size_and_the_cost_like_the_21_nov_run():
    """21 Nov 2026: only retail net selling in all stocks showed a statistical difference, +0.24% after sector and momentum, -1.74% after
    costs. The old wording said "a measurable difference" with no size and no cost; the sentence now carries all three."""
    sell = _r((0.0028, 0.0014, 0.0041), (0.0024, 0.0009, 0.0038), (-0.0174, -0.019, -0.016), "Real but too small to pay the costs", signal_like=True)
    s = rr.summary(_payload(sell, NO_EDGE["results"]["all"]["full"]["RF-BUY"]))
    assert s["edge"] is True and s["pays"] is False and rr.status(s) == "tested weekly: small, below costs"
    assert s["headline"] == ("Measured difference: where retail net selling (all stocks), stocks did better than similar stocks by +0.24% over "
                             "5 sessions after sector and momentum controls, which does not pay the cost of a trade (-1.74% after costs). "
                             "No difference for retail net buying (all stocks), retail net buying (liquid stocks), retail net selling (liquid stocks).")
    assert rr.headline([]) == "No weekly result yet."
