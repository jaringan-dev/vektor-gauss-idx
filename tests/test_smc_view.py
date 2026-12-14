"""SMC-style drawings for /technical (vg.smc_view, 14 Dec 2026). Small synthetic paths with a 3-session swing so every rule can be checked by hand."""

from datetime import date, timedelta

import pytest

from vg import smc_view

D0 = date(2026, 1, 1)
# closes of a path with a swing high at bar 4 (high 21), a swing low at bar 7 (low 10), a break up at bar 10, a break down at bar 16, ...
BASE = [10, 11, 12, 13, 20, 13, 12, 11, 12, 14, 22, 21, 23, 18, 15, 12, 9, 10, 11, 12, 11, 8, 7, 6, 7, 8, 9, 5, 6, 7, 8]
# ... then a gap up (high 9 -> low 12) that is traded back into exactly to its edge (low 9), then two gaps down that stay open
GAPS = [(8, 9, 7, 8), (8, 12, 8, 11), (12, 14, 12, 13), (13, 14, 12, 13), (13, 14, 9, 9.5), (9, 10, 8, 9), (9, 10, 8, 9), (9, 9.5, 4, 5),
        (5, 6, 4, 5), (5, 6, 4, 5)]


def _day(i: int) -> str:
    return (D0 + timedelta(days=i)).isoformat()


def _bars(closes=BASE, extra=()) -> list[tuple]:
    """open = previous close, high/low = 1 beyond the body; `extra` = (open, high, low, close) rows appended as they are."""
    rows, prev = [], closes[0]
    for c in closes:
        rows.append((prev, max(prev, c) + 1, min(prev, c) - 1, c))
        prev = c
    rows += list(extra)
    return [(D0 + timedelta(days=i), o, h, lo, c, 100) for i, (o, h, lo, c) in enumerate(rows)]


def test_swings_need_n_sessions_on_both_sides():
    b = _bars()
    hs, ls = smc_view.pivots([x[2] for x in b], [x[3] for x in b], 3)
    assert hs == [4, 12, 26] and ls == [7, 16, 23, 27]
    # bar 4 is a swing only once 3 sessions after it exist
    cut = _bars(BASE[:7])
    assert smc_view.pivots([x[2] for x in cut], [x[3] for x in cut], 3)[0] == []


def test_breaks_are_bos_then_choch_when_the_direction_turns():
    r = smc_view.build(_bars(), 3)
    assert [(x["from"], x["to"], x["price"], x["side"], x["kind"]) for x in r["breaks"]] == [
        (_day(4), _day(10), 21.0, "up", "BOS"),          # first break: nothing to change from
        (_day(7), _day(16), 10.0, "down", "CHoCH"),      # the previous break went up
        (_day(16), _day(22), 8.0, "down", "BOS"),        # same way again
    ]


def test_order_blocks_and_their_mitigation():
    r = smc_view.build(_bars(), 3)
    assert [(x["from"], x["to"], x["top"], x["bottom"], x["side"], x["mitigated"]) for x in r["blocks"]] == [
        (_day(7), _day(16), 13.0, 10.0, "up", True),     # last down candle at or before the lowest bar (8) since the swing; closed below at bar 16
        (_day(12), _day(30), 24.0, 20.0, "down", False),  # last up candle at or before the highest bar since swing low 7
        (_day(19), _day(30), 13.0, 10.0, "down", False),  # the highest bar is 20 (a down candle), so the up candle before it: 19
    ]


def test_no_drawing_uses_a_bar_after_the_day_it_is_dated_known():
    """Every break is found again on the data cut at the break bar, and never before the swing is confirmed (swing bar + n)."""
    b = _bars()
    full = smc_view.build(b, 3)["breaks"]
    for x in full:
        t = [i for i, row in enumerate(b) if row[0].isoformat() == x["to"]][0]
        s = [i for i, row in enumerate(b) if row[0].isoformat() == x["from"]][0]
        assert t >= s + 3
        cut = smc_view.build(b[:t + 1], 3)
        assert cut and any(y["from"] == x["from"] and y["to"] == x["to"] and y["kind"] == x["kind"] for y in cut["breaks"]), x


def test_fair_value_gaps_use_the_frozen_rule_and_end_when_traded_back_into():
    r = smc_view.build(_bars(extra=GAPS[:5]), 3)                       # up to the bar that trades back into the gap up
    assert r["gaps"] == [{"from": _day(31), "to": _day(35), "top": 12.0, "bottom": 9.0, "side": "up", "filled": True}]
    r = smc_view.build(_bars(extra=GAPS), 3)                            # two gaps down stay open: only the open ones are drawn
    assert [(g["from"], g["top"], g["bottom"], g["side"], g["filled"]) for g in r["gaps"]] == [
        (_day(34), 12.0, 10.0, "down", False), (_day(37), 8.0, 6.0, "down", False)]


def test_zones_split_the_range_since_the_older_of_the_last_two_swings():
    z = smc_view.build(_bars(), 3)["zones"]
    assert (z["from"], z["top"], z["bottom"]) == (_day(26), 10.0, 4.0)
    assert z["premium"] == [9.7, 10.0] and z["equilibrium"] == [6.85, 7.15] and z["discount"] == [4.0, 4.3]


def test_zone_bounds_on_the_isat_example():
    """TradingView ISAT, 14 Dec 2026: top 2,850 (Aug), bottom 1,280 (Nov): premium 2,771.5-2,850, equilibrium 2,025.75-2,104.25 (2,065 +- 39.25), discount
    1,280-1,358.5."""
    up = [1500 + 10 * i for i in range(60)] + [2849] + [2000 - 5 * i for i in range(60)]
    path = up + [1700 - 4 * i for i in range(60)] + [1281] + [1400 + i for i in range(55)]
    b = [(D0 + timedelta(days=i), c, c + 1 if c in (2849,) else c + 0.5, c - 1 if c == 1281 else c - 0.5, c, 100) for i, c in enumerate(path)]
    z = smc_view.build(b)["zones"]
    assert (z["top"], z["bottom"]) == (2850, 1280)
    assert z["premium"] == pytest.approx([2771.5, 2850]) and z["equilibrium"] == pytest.approx([2025.75, 2104.25])
    assert z["discount"] == pytest.approx([1280, 1358.5])


def test_too_short_or_no_swings_gives_none():
    assert smc_view.build(_bars(BASE[:6]), 3) is None
    assert smc_view.build(_bars([10 + i for i in range(30)]), 3) is None          # a straight rise has no swing high inside the data


def test_choch_exactly_when_a_break_goes_the_other_way_than_the_one_before():
    """A random walk with breaks both ways: the first break is a BOS; after that CHoCH <=> the side differs from the previous break."""
    import random

    rnd, closes, c = random.Random(5), [], 100.0
    for _ in range(600):
        c = max(5.0, c + rnd.gauss(0, 2))
        closes.append(round(c, 2))
    b = _bars(closes)
    old = smc_view.MAX_BREAKS
    smc_view.MAX_BREAKS = 10_000                      # all of them, so the first one is the real first
    try:
        br = smc_view.build(b, 5)["breaks"]
    finally:
        smc_view.MAX_BREAKS = old
    sides = [x["side"] for x in br]
    assert "up" in sides and "down" in sides and len(br) > 10
    assert br[0]["kind"] == "BOS"
    for prev, cur in zip(br, br[1:]):
        assert cur["kind"] == ("CHoCH" if cur["side"] != prev["side"] else "BOS"), (prev, cur)
    assert any(x["kind"] == "CHoCH" and x["side"] == "up" for x in br) and any(x["kind"] == "CHoCH" and x["side"] == "down" for x in br)
