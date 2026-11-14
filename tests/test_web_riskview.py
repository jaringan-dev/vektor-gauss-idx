"""The Stop & target test page after audit stage 2: exit kinds, ambiguity, left-alone path, significance, Exploratory status."""

from __future__ import annotations

import datetime as dt
import json

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg import risk_eval
from vg.risk_eval import Bar, Sig
from vg.web import app as webapp
from vg.web import riskview

from .test_risk_eval import D, _days, _flat, _universe
from .test_web_home import client  # noqa: F401 — the shared page-test fixture
from ._assets import inline_assets  # noqa: E402

from .test_web_stock import _snapshot


def B(o, h, l, c):  # noqa: E741
    return Bar(o, h, l, c)


def _payload(extra=None):
    sigs = _universe(_days(160), 0.0, 0.01)
    # an "AMB" pattern: every trade sits on a bar holding both levels, so stop-first and target-first disagree in sign
    for i, d in enumerate(_days(5)):
        for j in range(50):
            sigs.append((Sig(d, "A%d_%d" % (i, j), "AMB", True), 100.0, 5.0, [B(100, 130, 85, 100)] + _flat(9)))
    groups = risk_eval.evaluate(sigs + (extra or []))
    return json.loads(json.dumps(risk_eval.snapshot_payload(groups, (D, D), min_n=1, cost_mode="model", reps=100, grid=_grid())))


def _grid():
    def cell(net):
        return {"net": net, "net_r": net * 10, "win": 0.3, "stop_pct": 0.3, "target_pct": 0.1, "time_pct": 0.6}

    rows = []
    for scope in ("all", "liquid"):
        for k in (1.0, 2.0):
            for h in (5, 10):
                good = scope == "all" and k == 2.0 and h == 10
                rows.append({"scope": scope, "k": k, "horizon": h, "n": 1000 - int(k * 10), "hold": -0.01 - h / 1000,
                             "r": {"1": cell(-0.012), "2": cell(-0.011), "3": cell(0.002 if good else -0.01)}})
    return {"sample_every": 10, "horizons": [5, 10], "stops_atr": [1.0, 2.0], "n_signals": 4000, "cost": 0.017,
            "window": ["2020-01-15", "2026-10-29"], "entry_mode": "close", "rows": rows}


@pytest.fixture(scope="module")
def payload():
    return _payload()


def _old_payload():
    """A snapshot as `vg risk-eval --save` wrote it before audit stage 2: no exits, path, net in R, inference or cost mode."""
    p = json.loads(json.dumps(_snapshot()))
    p.pop("inference", None)
    p.pop("cost_mode", None)
    for rows in p["scopes"].values():
        for row in rows:
            row.pop("path", None)
            row.pop("hold_r", None)
            for s in row["r"].values():
                for k in ("exits", "net_r", "ambiguous_pct", "net_target_first", "win_target_first", "mae_r", "mfe_r"):
                    s.pop(k, None)
    return p


# ---- pure view functions ----------------------------------------------------------------------------------

def test_pick_r_accepts_only_the_known_targets():
    assert [riskview.pick_r(x) for x in ("1", "2", "3", "9", None, "")] == ["1", "2", "3", "2", "2", "2"]


def test_a_payload_saved_before_the_new_blocks_gives_none_everywhere():
    old = _old_payload()
    assert not riskview.has_detail(old, "all")
    assert riskview.exit_rows(old, "all", "2") is None and riskview.ambiguity(old, "all", "2") is None
    assert riskview.path_rows(old, "all") is None and riskview.inference_view(old, "all") is None
    assert riskview.exit_rows(None, "all", "2") is None and riskview.inference_view(None, "all") is None


def test_exit_rows_show_share_net_mae_mfe_and_net_in_r_with_the_baseline_flagged(payload):
    rows = riskview.exit_rows(payload, "all", "2")
    assert rows[0]["is_baseline"] and rows[0]["tag"] == payload["baseline"]
    amb = next(r for r in rows if r["tag"] == "AMB")
    assert amb["kinds"]["stop"]["share"] == "100%" and amb["kinds"]["target"]["net"]["t"] == "n/a"      # no target hits at 2R: stop first
    assert amb["net_r"]["t"].endswith("R") and amb["kinds"]["stop"]["mae"].endswith("R")
    assert "None" not in repr(rows)


def test_ambiguity_reports_the_share_the_gap_and_the_patterns_whose_sign_flips(payload):
    a = riskview.ambiguity(payload, "all", "1")
    assert a["max_tag"] == "AMB" and a["max_pct"] == "100.00%" and "AMB" in a["flips"]
    assert float(a["max_gap"]) > 10                          # -10% with the stop first, +10% with the target first
    assert "None" not in repr(a)


def test_path_rows_give_the_reach_shares_and_best_and_worst_in_r(payload):
    rows = riskview.path_rows(payload, "all")
    amb = next(r for r in rows if r["tag"] == "AMB")
    assert amb["r1"] == "100%" and amb["stop"] == "100%" and amb["mfe"].startswith("+") and amb["mae"].startswith("-")


def test_inference_view_counts_the_tests_and_labels_thin_cells(payload):
    v = riskview.inference_view(payload, "all")
    assert v["cols"] == ("hold", "1", "2", "3") and v["family"] > 0
    edge = next(r for r in v["rows"] if r["tag"] == "EDGE")
    noise = next(r for r in v["rows"] if r["tag"] == "NOISE")
    assert edge["cells"][0]["verdict"] == "Positive after costs" and edge["cells"][0]["cls"] == "pos"     # +3% edge against a 1.7% cost
    assert all(c["verdict"] != "Positive after costs" for c in noise["cells"]) and v["n_positive"] >= 1
    assert {r["tag"] for r in v["rows"]} >= {"EDGE", "NOISE", "AMB"}
    amb = next(r for r in v["rows"] if r["tag"] == "AMB")
    assert amb["cells"][0]["tested"] is False                # 250 trades over 5 sessions: below the 40-session floor
    assert "None" not in repr(v)


# ---- the page ---------------------------------------------------------------------------------------------

def test_page_with_the_new_blocks_shows_status_exits_ambiguity_path_and_significance(client, monkeypatch, payload):
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (payload, dt.datetime(2026, 11, 13, 9, 0)))
    r = client.get("/risk-test")
    assert r.status_code == 200
    for needle in ("Exploratory", "cannot create an edge", 'id="exits"', 'id="ambiguity"', 'id="path"', 'id="inference"',
                   "Where the trades ended", "Does the order of stop and target matter?", "Left alone",
                   "Does a pattern beat the market-wide rule", "own modelled cost", "Result in R",
                   "Worst dip", "Best run", "r=1#exits", "scope=liquid"):
        assert needle in r.text, needle
    assert 'href="/pattern/EDGE"' in r.text


def test_page_accepts_each_target_and_falls_back_on_a_bad_one(client, monkeypatch, payload):
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (payload, dt.datetime(2026, 11, 13, 9, 0)))
    for url in ("/risk-test?r=1", "/risk-test?r=3", "/risk-test?r=bogus", "/risk-test?scope=liquid&r=3", "/risk-test?scope=bogus"):
        assert client.get(url).status_code == 200, url
    assert "Where the trades ended (target 3R)" in client.get("/risk-test?r=3").text
    assert "Where the trades ended (target 2R)" in client.get("/risk-test?r=bogus").text


def test_page_with_a_snapshot_from_before_says_how_to_compute_the_new_blocks(client, monkeypatch):
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (_old_payload(), dt.datetime(2026, 11, 3, 9, 0)))
    r = client.get("/risk-test")
    assert r.status_code == 200 and "Exploratory" in r.text and "predates" in r.text and "vg risk-eval --save" in r.text
    assert 'id="exits"' not in r.text and "Not computed yet" in r.text
    assert "1.7% trading cost" in r.text                                              # the flat-cost wording of the old snapshot


def test_new_glossary_terms_exist_and_are_in_the_risk_group():
    from vg.web import glossary

    for key in ("mae", "mfe", "ambiguous_bar"):
        assert glossary.TERMS[key].group == "risk"


def test_page_wording_follows_the_snapshots_entry_mode(client, monkeypatch, payload):
    close = dict(payload)
    vw = dict(payload, entry_mode="vwap")
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (vw, dt.datetime(2026, 11, 13, 9, 0)))
    t = inline_assets(client.get("/risk-test").text)
    assert "average price of the <i>next</i> session" in t and "after the signal, which is what an end-of-day signal allows" in t
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (close, dt.datetime(2026, 11, 13, 9, 0)))
    t = inline_assets(client.get("/risk-test").text)
    assert "the signal day's close" in t and "vg risk-eval --entry vwap" in t


# ---- sensitivity grid and the risk-parity book (audit stage 2, 13 Nov 2026) -----------------------------------------------------------

def test_grid_view_is_a_matrix_with_the_best_cell_and_the_count_above_zero(payload):
    g = riskview.grid_view(payload, "all")
    assert g["n_cells"] == 16 and g["n_pos"] == 1 and g["labels"] == ["hold", "1R", "2R", "3R"]
    assert g["best"] == {"k": "2", "h": 10, "label": "3R", "t": "+0.20%"} and g["sample"] == 10 and g["cost"] == "1.7%"
    assert [r["k"] for r in g["rows"]] == ["1", "2"] and [c["h"] for c in g["rows"][0]["cells"]] == [5, 10]
    assert g["rows"][1]["cells"][1]["cells"][3] == {"label": "3R", "t": "+0.20%", "c": "pos"}
    assert riskview.grid_view(payload, "liquid")["n_pos"] == 0
    assert riskview.grid_view(dict(payload, grid=None), "all") is None and riskview.grid_view(None, "all") is None
    assert "None" not in repr(g)


def test_rupiah_book_view_puts_the_baseline_first_and_marks_thin_patterns(payload):
    v = riskview.portfolio_rp_view(payload, "all")
    assert v["capital"] == "Rp100 jt" and v["rows"][0]["is_baseline"] and v["rows"][0]["tag"] == payload["baseline"]
    amb = next(r for r in v["rows"] if r["tag"] == "AMB")
    assert amb["thin"] is True                                                                  # 5 sessions: shown, never a result
    cell = v["rows"][0]["cells"][0]
    assert cell["ok"] and cell["label"] == "Hold 10d" and cell["final"].startswith("Rp") and cell["final"].endswith(" jt") and cell["spark"]
    assert riskview.portfolio_rp_view({}, "all") is None and riskview.portfolio_rp_view(dict(payload, portfolio={"all": {}}), "all") is None
    assert "None" not in repr(v)


def test_page_shows_the_grid_and_the_rupiah_book_and_hides_them_for_an_older_snapshot(client, monkeypatch, payload):
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (payload, dt.datetime(2026, 11, 13, 9, 0)))
    t = inline_assets(client.get("/risk-test").text)
    for needle in ('id="grid"', 'id="rp-portfolio"', "sensitivity grid", "of the 16 cells are above zero", "risk parity", "Final", "Equal weights", "Illiquid",
                   "Rp100 jt", "× ATR"):
        assert needle in t, needle
    old = dict(payload)
    for k in ("grid", "portfolio", "capital_idr"):
        old.pop(k, None)
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (old, dt.datetime(2026, 11, 3, 9, 0)))
    t = inline_assets(client.get("/risk-test").text)
    assert 'id="grid"' not in t and 'id="rp-portfolio"' not in t and 'id="exits"' in t


def test_the_risk_parity_term_is_in_the_glossary():
    from vg.web import glossary

    assert glossary.TERMS["risk_parity"].group == "risk" and "1 /" in glossary.TERMS["risk_parity"].how


def test_every_risk_table_becomes_cards_on_a_phone_with_a_label_on_every_value(client, monkeypatch, payload):
    import re
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (payload, dt.datetime(2026, 11, 13, 9, 0)))
    t = inline_assets(client.get("/risk-test").text)
    tables = re.findall(r"<table[^>]*>.*?</table>", t, re.S)
    assert len(tables) >= 3
    for tb in tables:
        assert 'class="sticky cards' in tb.split(">")[0]
        body = tb[tb.index("<tbody"):]
        for row in re.findall(r"<tr.*?</tr>", body, re.S):
            for td in re.findall(r"<td([^>]*)>", row):
                assert "data-label=" in td or 'class="key"' in td, td            # a card value without its label would be a bare number
    assert "Swipe the table sideways" not in t                                     # nothing to swipe any more
    assert "4R stop" not in t and "1R stop" in t and "Stopped out: share" in t


def test_risk_cards_fold_after_eight_while_other_card_lists_keep_the_default(client, monkeypatch, payload):
    import re
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (payload, dt.datetime(2026, 11, 13, 9, 0)))
    t = inline_assets(client.get("/risk-test").text)
    assert len(re.findall(r'<table class="sticky cards[^"]*" data-keep="8"', t)) >= 3
    assert 'parseInt(t.getAttribute("data-keep") || t.getAttribute("data-fold"), 10) || 15' in t               # tables without the attribute keep 15
