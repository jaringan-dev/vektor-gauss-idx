"""The /research page after audit stage 3: Exploratory status, separate Signal / Pays lines, avoid-signal badge, no stale sector text."""

from __future__ import annotations

import datetime as dt
import random
from datetime import date, timedelta

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg import research as rs
from vg.web import app as webapp

from .test_web_home import client  # noqa: F401 — the shared page-test fixture


def _piece(rng, mean):
    from .test_research_cluster import _cgm_by_hand, _obs

    obs = _obs(rng, mean=mean, noise=0.02, stock_sd=0.005)
    _m, _se, m, gs, gb = _cgm_by_hand(obs)
    return {"n": float(len(obs)), "gs": gs, "gb": gb, "neut": m, "fac": m, "unc": m, "net": dict(m, mean=m["mean"] - 0.005)}


def _payload():
    rng = random.Random(21)
    days = [date(2023, 1, 2) + timedelta(days=i) for i in range(1000) if (date(2023, 1, 2) + timedelta(days=i)).weekday() < 5][:700]

    def tag(mean, cost):
        n = [6.0] * len(days)
        raw = [6 * (mean + rng.gauss(0, 0.007)) for _ in days]
        return {"n": n, "raw": raw, "neut": list(raw), "cost": [6 * cost] * len(days), "unc": [x * 1.1 for x in raw]}

    cluster = {t: _piece(rng, m) for t, m in (("GOOD-PAYS", 0.03), ("REAL-COSTLY", 0.004), ("BAD-AVOID", -0.01))}
    res = rs.analyze(days, {"GOOD-PAYS": tag(0.03, 0.005), "REAL-COSTLY": tag(0.004, 0.017), "BAD-AVOID": tag(-0.01, 0.005)}, {}, reps=200,
                     cluster=cluster)
    params = {"block": 5, "reps": 200, "embargo": 10, "fold": "half-year", "regime_window": 60, "regime_band": 0.03, "fee": 0.004,
              "kappa": 0.5, "qty_idr": 100_000_000, "alpha": 0.05, "winsor": 0.01, "hurdle_net": rs.HURDLE_NET}
    return {"window": ["2023-01-02", "2025-09-30"], "forward_since": None, "params": params, "results": {"all": {"full": res}, "liquid": {"full": res}}}


def test_page_states_status_separates_signal_from_pays_and_flags_the_avoid_signal(client, monkeypatch):
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_payload(), dt.datetime(2026, 11, 13, 9, 0)))
    r = client.get("/research")
    assert r.status_code == 200
    for needle in ("Exploratory", "separately for every pattern", "a statistically significant edge of a tenth of a percent",
                   "<b>Signal:</b>", "<b>Pays:</b>", "Does not pay", "Pays: ", "Reliable shortfall: ", "reliable shortfall",
                   "At least 0.5%", "retail short selling is not available", "The sector map covers about 99%"):
        if needle == "At least 0.5%":
            needle = "of at least 0.5% per trade after costs"
        assert needle in r.text, needle
    low = r.text.lower()                                                          # AGENTS.md §5: no buy/sell/avoid advice on the web (3 Dec 2026)
    assert "avoid-signal" not in low and "reason not to buy" not in low and "hold off" not in low
    assert "we do not have yet" not in r.text and "None" not in r.text.split("<tbody>", 1)[-1].split("</tbody>", 1)[0]


def test_page_counts_signal_pays_and_avoid_in_the_headline(client, monkeypatch):
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_payload(), dt.datetime(2026, 11, 13, 9, 0)))
    t = client.get("/research").text
    assert "of 3 yes)" in t and "1 pattern shows a reliable shortfall" in t


def test_a_snapshot_saved_before_the_new_fields_still_renders(client, monkeypatch):
    p = _payload()
    for res in p["results"].values():
        for r in res["full"].values():
            for k in ("signal", "economics", "avoid", "avoid_value", "q_neg", "p_neg", "folds_neg_neut"):
                r.pop(k, None)
    p["params"].pop("hurdle_net")
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (p, dt.datetime(2026, 11, 3, 9, 0)))
    r = client.get("/research")
    assert r.status_code == 200 and "Exploratory" in r.text and "<b>Signal:</b>" not in r.text and "Reliable shortfall: " not in r.text


def test_page_shows_the_two_way_and_unclipped_columns_and_explains_them(client, monkeypatch):
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_payload(), dt.datetime(2026, 11, 13, 9, 0)))
    t = client.get("/research").text
    for needle in ("Matched, by stock and time", "Matched, unclipped", "q unclipped", "Cameron-Gelbach-Miller", "Depends on clipping extreme returns",
                   "not robust to the same stocks being flagged repeatedly", "Too little data:"):
        assert needle in t, needle
    body = t.split("<tbody>", 1)[-1].split("</tbody>", 1)[0]
    assert "None" not in body and body.count("wide-note") >= 3 * 6          # every pattern shows the six interval cells (raw, matched, adjusted, two-way, unclipped, after costs)


def test_a_snapshot_without_the_cluster_block_still_renders_with_empty_cells(client, monkeypatch):
    p = _payload()
    for res in p["results"].values():
        for r in res["full"].values():
            for k in ("cl", "n_stocks", "n_blocks", "edge_unc", "p_unc", "q_unc"):
                r.pop(k, None)
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (p, dt.datetime(2026, 11, 3, 9, 0)))
    r = client.get("/research")
    assert r.status_code == 200 and "Matched, by stock and time" in r.text


def test_research_table_becomes_labelled_cards_on_a_phone(client, monkeypatch):
    import re
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_payload(), dt.datetime(2026, 11, 13, 9, 0)))
    t = client.get("/research").text
    table = re.search(r'<table class="sticky cards"[^>]*aria-label="Edge analysis by pattern">.*?</table>', t, re.S).group(0)
    for td in re.findall(r"<td([^>]*)>", table.split("<tbody>", 1)[1]):
        assert "data-label=" in td or 'class="key"' in td, td                    # no bare number on a card
    for label in ("Raw edge", "Matched edge", "After costs", "q after costs", "Verdict"):
        assert f'data-label="{label}"' in table, label
    assert "Swipe the table sideways" not in t
