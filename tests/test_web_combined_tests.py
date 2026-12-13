"""The Combined tests section of /research (web/combined_tests.py): rows built from saved snapshots, and the rendered page."""

from __future__ import annotations

import datetime as dt
import re

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg import breakout_flow_research, smc_research, ta_flow_research  # noqa: E402
from vg.web import app as webapp  # noqa: E402
from vg.web import combined_tests as ct  # noqa: E402
from vg.web.narrative import FORBIDDEN  # noqa: E402

from .test_web_home import client  # noqa: E402,F401 — the shared page-test fixture

WHEN = dt.datetime(2026, 12, 13, 20, 0)


def _rep(dev_d, oos_d, oos_p, eff=(80.0, 21.0)):
    def win(d, p, e):
        return {"a": {"n": 500, "eff_blocks": e[0]}, "b": {"n": 900, "eff_blocks": e[1]}, "d": {"point": d[0], "lo": d[1], "hi": d[2], "p": p}}
    return {"dev": win(dev_d, 0.2, (90.0, 110.0)), "oos": win(oos_d, oos_p, eff), "full": win(dev_d, 0.2, (90.0, 110.0))}


def _payload(module, key, verdict, rep, reasons=()):
    return {"rules": {"file": module.RULES_FILE, "commit": module.RULES_COMMIT}, "window": ["2020-01-02", "2026-11-27"],
            "forward_since": "2026-01-02", "last_exit": "2026-11-06", "params": {"reps": 2000},
            "primary": {"report": rep, "verdict": {key: verdict, "worth_discussing_as_signal": False, "reasons": list(reasons)}}}


def _snaps():
    return {
        smc_research.SNAPSHOT_NAME: (_payload(smc_research, "flow_adds_information", "not supported",
                                              _rep((0.0017, -0.0023, 0.0062), (0.0052, -0.001, 0.011), 0.0412),
                                              ["the development interval of D contains 0"]), WHEN),
        ta_flow_research.SNAPSHOT_NAME: (_payload(ta_flow_research, "bpi_adds_information", "partial",
                                                  _rep((0.004, 0.001, 0.008), (-0.0123, -0.03, 0.005), 0.9)), WHEN),
    }


def test_rows_follow_the_saved_verdicts_and_numbers_and_a_missing_test_is_not_run_yet():
    rows = ct.view(_snaps())
    assert [r["name"] for r in rows] == [smc_research.SNAPSHOT_NAME, ta_flow_research.SNAPSHOT_NAME, breakout_flow_research.SNAPSHOT_NAME]
    smc, ta, brk = rows
    assert smc["verdict"] == "Not supported" and smc["rules_commit"] == smc_research.RULES_COMMIT
    assert smc["dev"]["d"]["t"] == "+0.17%" and smc["dev"]["d"]["ci"] == "[-0.23%, +0.62%]"
    assert smc["oos"]["p"] == "0.041" and smc["oos"]["eff"] == [80, 21] and smc["oos"]["n"] == [500, 900]
    assert smc["reasons"] == ["the development interval of D contains 0"] and smc["computed_at"] == "13 Dec 2026"
    assert ta["verdict"] == "Partial" and ta["oos"]["d"]["t"] == "-1.23%"
    assert brk["run"] is False and brk["doc"] == "ANALISIS-BREAKOUT-FLOW.md"
    assert all(r["run"] is False for r in ct.view({}))


def test_each_test_reads_its_own_verdict_key():
    for name, _q, key, _arms, _doc in ct.TESTS:
        rows = ct.view({name: ({"primary": {"verdict": {key: "supported"}, "report": None}}, None)})
        assert next(r for r in rows if r["name"] == name)["verdict"] == "Supported"


def _section(html: str) -> str:
    i = html.index('id="combined"')
    return " ".join(re.sub(r"<[^>]+>", " ", html[i:html.index("</table>", i)]).split())


def test_research_page_shows_the_section_even_without_the_main_snapshot(client, monkeypatch):
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (None, None))
    monkeypatch.setattr(webapp, "_research_snapshot_or_error", lambda: (None, None, None))
    monkeypatch.setattr(webapp, "_combined_tests", lambda: (ct.view(_snaps()), None))
    r = client.get("/research")
    assert r.status_code == 200
    text = _section(r.text)
    for needle in ("Combined tests: technical × transactions", "Not tested as a signal", "Not supported", "Partial", "No saved result on this server",
                   "+0.17%", "[-0.23%, +0.62%]", "p 0.041", smc_research.RULES_COMMIT, ta_flow_research.RULES_COMMIT,
                   "ANALISIS-BREAKOUT-FLOW.md", "before 9 Nov 2026", "Out of sample from 2026-01-02"):
        assert needle in text, needle
    assert "Events " not in text and "2020-01-02" not in text and "Not run yet" not in text   # the payload window is the loaded calendar, not the events
    low = text.lower()
    assert not [w for w in FORBIDDEN if re.search(rf"\b{re.escape(w)}\b", low)]


def test_a_failed_read_is_the_sections_own_message(client, monkeypatch):
    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(webapp.combinedmod, "load", boom)
    webapp._COMBINED_CACHE.clear()
    rows, err = webapp._combined_tests()
    assert rows is None and "db down" in err
    monkeypatch.setattr(webapp, "_combined_tests", lambda: (None, "RuntimeError: db down"))
    r = client.get("/research")
    assert r.status_code == 200 and 'id="combined"' in r.text and "db down" in r.text
