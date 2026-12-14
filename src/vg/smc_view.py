"""SMC-style structure for DRAWING on the /technical chart (14 Dec 2026, owner's request with a TradingView example of ISAT): premium /
equilibrium / discount zones, order blocks, break of structure (BOS) and change of character (CHoCH) lines, fair value gaps.

Descriptive only, labelled Not tested on the page. Premium/discount zones and order blocks have never been tested on this site; BOS and fair
value gaps were (ANALISIS-SMC-FLOW.md, 19 Nov 2026) and showed no difference after costs. Nothing here is a tag or a signal, and the frozen
research rules in `smc_features.py` are not changed (the gap rule P1/P1' is reused from there as it is). The definitions are written here
from the general concepts; they are not a copy of any vendor's indicator, so the drawings can differ from TradingView's in places.

Rules, on daily TRADED bars (split-adjusted), oldest first:
- Swing high at bar i: high_i above every high of the SWING_N bars before it and not below any high of the SWING_N bars after it (swing low:
  the mirror). It is known only at bar i + SWING_N ("confirmed"); before that bar nothing below uses it.
- Break: a close above the latest confirmed swing high that has not been broken yet is an upward break (mirror: a close below the latest
  confirmed swing low). It is a BOS when the previous break went the same way (or there was none), a CHoCH when it went the other way.
- Order block of an upward break: the last down candle (close < open) at or before the bar with the lowest low between the swing bar and the
  break, back to the swing bar; without one, that lowest bar itself. The box spans that candle's high to low and ends at the first close
  below its low ("mitigated"). Mirror for a downward break.
- Fair value gap: smc_features P1 (low_t > high_(t-2), at least GAP_ATR x ATR14) and its mirror P1'. The box spans the gap and ends at the
  first bar that trades back through it ("filled").
- Zones: top = highest high and bottom = lowest low from the older of the latest confirmed swing high and swing low to the last bar; R = top
  - bottom. Premium = the top ZONE_EDGE of R, discount = the bottom ZONE_EDGE, equilibrium = the middle +- EQ_HALF of R.
Pure: rows in, a dict out; no database.
"""

from __future__ import annotations

from . import smc_features

SWING_N = 50          # sessions on each side of a swing high/low (the owner's choice, as in the TradingView example)
ZONE_EDGE = 0.05      # premium / discount: the top / bottom 5% of the range
EQ_HALF = 0.025       # equilibrium: the middle of the range +- 2.5% of it
MAX_BLOCKS = 3        # order blocks per side drawn: the ones not mitigated, else the latest
MAX_GAPS = 5          # fair value gaps drawn: the ones not filled, else the latest
MAX_BREAKS = 8        # BOS / CHoCH lines drawn: the latest


def pivots(high: list[float], low: list[float], n: int = SWING_N) -> tuple[list[int], list[int]]:
    """(indices of swing highs, indices of swing lows), oldest first; only those confirmed inside the data (i + n < len)."""
    hs, ls = [], []
    for i in range(n, len(high) - n):
        if high[i] > max(high[i - n:i]) and high[i] >= max(high[i + 1:i + n + 1]):
            hs.append(i)
        if low[i] < min(low[i - n:i]) and low[i] <= min(low[i + 1:i + n + 1]):
            ls.append(i)
    return hs, ls


def _round(x: float) -> float:
    return round(float(x), 4)


def build(bars: list[tuple], n: int = SWING_N) -> dict | None:
    """bars = [(date, open, high, low, close, volume)] traded and adjusted, oldest first. None when no swing high and swing low are confirmed."""
    if len(bars) < 2 * n + 1:
        return None
    day = [b[0].isoformat() if hasattr(b[0], "isoformat") else str(b[0]) for b in bars]
    op = [b[1] for b in bars]
    hi = [float(b[2]) for b in bars]
    lo = [float(b[3]) for b in bars]
    cl = [float(b[4]) for b in bars]
    last = len(bars) - 1
    hs, ls = pivots(hi, lo, n)
    if not hs or not ls:
        return None
    confirm_h = {i + n: i for i in hs}               # bar at which each swing becomes known -> its bar
    confirm_l = {i + n: i for i in ls}

    breaks, blocks = [], []
    sh = sl = None                                    # latest confirmed swing high / low not broken yet: bar index
    trend = 0
    for t in range(len(bars)):
        if t in confirm_h:
            sh = confirm_h[t]
        if t in confirm_l:
            sl = confirm_l[t]
        if sh is not None and cl[t] > hi[sh]:
            breaks.append({"from": day[sh], "to": day[t], "price": _round(hi[sh]), "side": "up", "kind": "CHoCH" if trend == -1 else "BOS"})
            m = min(range(sh, t + 1), key=lambda k: (lo[k], -k))
            k = next((j for j in range(m, sh - 1, -1) if op[j] is not None and cl[j] < float(op[j])), m)
            end = next((j for j in range(t + 1, len(bars)) if cl[j] < lo[k]), None)
            blocks.append({"from": day[k], "to": day[end if end is not None else last], "top": _round(hi[k]), "bottom": _round(lo[k]),
                           "side": "up", "mitigated": end is not None})
            trend, sh = 1, None
        if sl is not None and cl[t] < lo[sl]:
            breaks.append({"from": day[sl], "to": day[t], "price": _round(lo[sl]), "side": "down", "kind": "CHoCH" if trend == 1 else "BOS"})
            m = min(range(sl, t + 1), key=lambda k: (-hi[k], -k))
            k = next((j for j in range(m, sl - 1, -1) if op[j] is not None and cl[j] > float(op[j])), m)
            end = next((j for j in range(t + 1, len(bars)) if cl[j] > hi[k]), None)
            blocks.append({"from": day[k], "to": day[end if end is not None else last], "top": _round(hi[k]), "bottom": _round(lo[k]),
                           "side": "down", "mitigated": end is not None})
            trend, sl = -1, None

    gaps = []
    up, down = smc_features.bull_events(hi, lo, cl)["P1"], smc_features.bear_events(hi, lo, cl)["P1"]
    for t in range(len(bars)):
        if up[t]:
            top, bottom = lo[t], hi[t - 2]
            end = next((j for j in range(t + 1, len(bars)) if lo[j] <= bottom), None)
        elif down[t]:
            top, bottom = lo[t - 2], hi[t]
            end = next((j for j in range(t + 1, len(bars)) if hi[j] >= top), None)
        else:
            continue
        gaps.append({"from": day[t - 2], "to": day[end if end is not None else last], "top": _round(top), "bottom": _round(bottom),
                     "side": "up" if up[t] else "down", "filled": end is not None})

    a, b = hs[-1], ls[-1]
    start = min(a, b)
    top, bottom = max(hi[start:]), min(lo[start:])
    r = top - bottom
    mid = (top + bottom) / 2
    zones = {"from": day[start], "to": day[last], "top": _round(top), "bottom": _round(bottom),
             "premium": [_round(top - ZONE_EDGE * r), _round(top)], "equilibrium": [_round(mid - EQ_HALF * r), _round(mid + EQ_HALF * r)],
             "discount": [_round(bottom), _round(bottom + ZONE_EDGE * r)]}

    def keep(items: list[dict], live: str, cap: int, side: str | None = None) -> list[dict]:
        pool = [x for x in items if side is None or x["side"] == side]
        open_ = [x for x in pool if not x[live]]
        return (open_ if open_ else pool)[-cap:]

    return {"swing": n, "asof": day[last], "zones": zones, "breaks": breaks[-MAX_BREAKS:],
            "blocks": keep(blocks, "mitigated", MAX_BLOCKS, "up") + keep(blocks, "mitigated", MAX_BLOCKS, "down"),
            "gaps": keep(gaps, "filled", MAX_GAPS)}
