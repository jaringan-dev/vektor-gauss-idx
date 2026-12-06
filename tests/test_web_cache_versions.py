"""Caches follow the data they show (audit 6 Dec 2026, AGENTS.md section 8): the broker-analysis pages and the /stock charts rebuild on
a new EOD data version, and the saved-analysis panels on a new `analysis_snapshot` row, while the visitor waits, instead of first
showing what was cached before."""

from __future__ import annotations

import datetime as dt

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp  # noqa: E402
from vg.web import chartapi, txchart  # noqa: E402

from .test_web_chartapi import _rows  # noqa: E402
from .test_web_ios_ui import client  # noqa: E402, F401
from .test_web_txchart import DAYS, _raw  # noqa: E402


def test_the_transaction_chart_page_is_rebuilt_on_new_eod_data(client, monkeypatch):  # noqa: F811
    calls, state = [], {"v": 1}
    monkeypatch.setattr(txchart, "load", lambda t, r: (calls.append(t), _raw(complete=list(DAYS)))[1])
    monkeypatch.setattr(webapp, "_data_version", lambda: state["v"])
    webapp._ANALYSIS_CACHE.clear()
    client.get("/transaction-chart?ticker=BBCA&range=6M")
    client.get("/transaction-chart?ticker=BBCA&range=6M")
    assert len(calls) == 1                                                       # same data: from the cache
    state["v"] = 2                                                               # the evening run wrote a run_log row
    client.get("/transaction-chart?ticker=BBCA&range=6M")
    assert len(calls) == 2                                                       # the first visit after it gets the new numbers


def test_the_stock_charts_follow_the_same_data_version(client, monkeypatch):  # noqa: F811
    calls, state = [], {"v": 1}
    monkeypatch.setattr(chartapi, "load_daily", lambda t: calls.append(t) or _rows())
    monkeypatch.setattr(webapp, "_data_version", lambda: state["v"])
    chartapi._CACHE.clear()
    client.get("/api/chart/candles/BBCA")
    client.get("/api/chart/candles/BBCA")
    assert calls == ["BBCA"]
    state["v"] = 2
    client.get("/api/chart/candles/BBCA")
    assert calls == ["BBCA", "BBCA"]


def test_a_newly_saved_research_snapshot_shows_at_once(monkeypatch):
    payloads, state = iter([({"n": 1}, dt.datetime(2026, 12, 1)), ({"n": 2}, dt.datetime(2026, 12, 6))]), {"v": ("a", 1)}
    monkeypatch.setattr(webapp.research, "load_snapshot", lambda: next(payloads))
    monkeypatch.setattr(webapp, "_snapshot_version", lambda: state["v"])
    webapp._RESEARCH_CACHE.clear()
    assert webapp._research_snapshot()[0] == {"n": 1}
    assert webapp._research_snapshot()[0] == {"n": 1}                            # unchanged table: the cached one
    state["v"] = ("b", 1)                                                        # `vg research --save` replaced the row
    assert webapp._research_snapshot()[0] == {"n": 2}
