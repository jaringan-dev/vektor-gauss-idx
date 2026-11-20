"""vg.web.uptrend: the "Uptrend with accumulation signs" filter shows exactly the stock-days the frozen test called UP-ACC."""
from __future__ import annotations

import inspect
from datetime import date
from itertools import product

import pytest

from vg import research
from vg import uptrend_research as ur
from vg.web import bpi_window, patterns, uptrend

LINE = research.LIQUID_VALUE_IDR


def _win(bpi3, top_days=0):
    return bpi_window.WindowScore(5, 5, bpi3, 0, 0, "AA" if bpi3 is not None else None, top_days)


def _net(days=0, days_ok=5, share=0.2):
    return patterns.NetBuyer("AA", days, days_ok, 1.0, 5, share)


def _series(closes, value=LINE):
    return (closes, [value] * len(closes))


def test_flags_uptrend_needs_liquidity_the_moving_averages_and_a_return_above_the_liquid_median():
    rising_fast = [100.0 + 2 * i for i in range(51)]
    rising_slow = [100.0 + 0.1 * i for i in range(51)]
    falling = [200.0 - i for i in range(51)]
    flags = uptrend.flags({
        "FAST": _series(rising_fast), "SLOW": _series(rising_slow), "DOWN": _series(falling),
        "THIN": _series(rising_fast, value=LINE / 10),                  # illiquid: never in the uptrend, and not in the median
        "NEW": _series(rising_fast[-30:]),                              # fewer than 50 bars: unknown
    })
    # liquid 20-bar returns: FAST, SLOW, DOWN (NEW's is known too) -> FAST is above the median, SLOW is not
    assert flags["FAST"] is True and flags["SLOW"] is False and flags["DOWN"] is False
    assert flags["THIN"] is False and flags["NEW"] is None


def test_flags_uses_the_same_pieces_as_the_test():
    src = inspect.getsource(uptrend.flags)
    assert "ma_condition(closes, 20, 50)" in src and "liquid(values)" in src and "ret20(closes)" in src
    assert ur.VARIANTS[ur.PRIMARY].ma == (20, 50) and ur.VARIANTS[ur.PRIMARY].ret_cond


@pytest.mark.parametrize("up, bpi3, top_days, net_days, wash, crossing", list(product(
    (None, False, True), (None, -0.2, 0.0, 0.3), (0, 3), (0, 4), (False, True), (None, 0.6))))
def test_is_up_acc_is_the_frozen_up_acc_tag(up, bpi3, top_days, net_days, wash, crossing):
    win, net = _win(bpi3, top_days), _net(days=net_days)
    tags = ur.tags_for(ur.compact(ur.reading(win, net, wash, crossing)), up)
    assert uptrend.is_up_acc(up, win, net, wash, crossing) == ("UP-ACC" in tags)


def test_load_reads_split_adjusted_closes_and_only_stocks_with_a_bar_that_day():
    calls = []

    class Cur:
        def __init__(self):
            self.res = None

        def execute(self, sql, params):
            calls.append(sql)
            if "trading_calendar" in sql:
                self.res = [(date(2026, 11, 20),), (date(2026, 11, 19),)]
            else:
                self.res = [("AAAA", date(2026, 11, 19), 100, 1), ("AAAA", date(2026, 11, 20), 101, 1),
                            ("BBBB", date(2026, 11, 19), 50, 1)]

        def fetchall(self):
            return self.res

    out = uptrend.load(Cur(), date(2026, 11, 20))
    assert out == {"AAAA": False}                      # BBBB did not trade on the 20th; AAAA is illiquid in this stub
    assert "price_bars_adj" in calls[1] and "close_adj" in calls[1]


def test_the_title_says_it_was_tested_and_not_supported_and_gives_no_advice():
    from vg.web.narrative import FORBIDDEN

    assert "not supported" in uptrend.TITLE and "Tested 20 Nov 2026" in uptrend.TITLE
    low = uptrend.TITLE.lower()
    assert not any(w.lower() in low for w in FORBIDDEN)
