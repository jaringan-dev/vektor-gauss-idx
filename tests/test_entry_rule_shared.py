"""One entry rule for every study that enters at the VWAP of t+1 (21 Nov 2026): outcomes2 (the signal returns and the benchmark),
risk_eval (stop/target test) and zones_research all refuse an entry on a session locked limit-up, with the same threshold."""

from __future__ import annotations

import inspect
import re

from vg import outcomes2, risk_eval, zones_research


def _calls(mod):
    src = inspect.getsource(mod)
    return re.findall(r"entry_vwap\((.*?)\)\n", src, re.DOTALL)


def test_both_studies_pass_the_reference_price_and_the_close():
    for mod in (risk_eval, zones_research):
        calls = _calls(mod)
        assert calls, mod.__name__
        for c in calls:
            assert "prev=" in c and "close=" in c, (mod.__name__, c)
            assert "lock=" not in c                     # the default threshold, i.e. outcomes2.LOCK_UP, never a private one


def test_both_studies_read_prev_from_price_bars():
    assert "b.volume, b.prev " in inspect.getsource(risk_eval)
    assert "COALESCE(a.split_factor, 1), b.prev FROM price_bars b" in inspect.getsource(zones_research)


def test_the_shared_rule_refuses_a_locked_limit_up_session():
    # what both studies now get for a one-price session +25% over the reference price
    assert outcomes2.entry_vwap(1250.0 * 100, 100, 1250.0, 1250.0, prev=1000.0, close=1250.0) is None
    assert outcomes2.entry_vwap(1010.0 * 100, 100, 1000.0, 1020.0, prev=1000.0, close=1015.0) == 1010.0
