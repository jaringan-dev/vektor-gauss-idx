"""Descriptive price zones for one stock: what its OWN past 5- and 10-session paths did (pure arithmetic, no DB, no judgement).

Replaces the arithmetic "Risk plan" (stop = reference - 2 x ATR14) on the stock page. Everything here is a statistic of the stock's own
history, not a forecast and not an instruction:

  * Past paths. For every session t with a full path of H later bars, entry = close of t (the same reference price the page shows),
    MAE = lowest low of the next H bars / entry - 1, MFE = highest high / entry - 1 (`risk_eval.excursion`: the price left alone,
    ignoring any stop or target). Windows overlap (t and t+1 share H-1 bars), so the number of INDEPENDENT windows is about n / H;
    that is the number reported next to every zone.
  * Zones. A "low touched in q of past windows" level is the q-quantile of MAE (so a lower q is a deeper level); a "high touched in q"
    level is the (1 - q)-quantile of MFE. Levels are the latest close times (1 + quantile), snapped to the IDX tick.
  * Broker cost. Value-weighted average price of the top-N gross buyers of the stored ladders over the last sessions (split-adjusted).
    The ladder holds only the top 25 per side, so it is a LOWER BOUND of what the whole market paid.
  * VWAP of the regular board over the last sessions (negotiated trades taken out, split-adjusted).

Nothing here has been tested as a trading rule (`Not tested`). BPI is shown by the page as context only: the pre-registered 5-session
BPI test (8 Nov 2026) found no edge, so it never widens or moves a level.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import research, risk
from .risk_eval import Bar, entry_and_path, excursion

HORIZONS = (5, 10)                    # trading sessions
LOOKBACK = 750                        # sessions of history used (about three years)
STOP_TOUCH = (0.10, 0.20)             # a low level touched in 10% / 20% of the past windows (MAE quantiles)
TARGET_TOUCH = (0.50, 0.25)           # a high level touched in 50% / 25% of the past windows (MFE quantiles 0.50 / 0.75)
MIN_WINDOWS = research.MIN_N          # below this many windows a stock gets no zones ("thin"), same guard as the research module
COST_SESSIONS = (5, 10)
COST_TOP_N = 5


@dataclass(frozen=True)
class Level:
    touched: float                    # share of past windows in which the price reached this level (0.10 = 10%)
    price: float                      # snapped to the IDX tick
    pct: float                        # distance from the reference price as a fraction (negative for lows)


@dataclass(frozen=True)
class HorizonZones:
    horizon: int
    n: int                            # overlapping windows
    independent: float                # about n / horizon
    first: object                     # first and last signal session used (dates)
    last: object
    lows: tuple[Level, ...]           # deepest first
    highs: tuple[Level, ...]          # nearest first


def windows(rows: list, horizon: int) -> list[tuple]:
    """[(date, MAE, MFE)] for every session of `rows` ([(date, Bar)], oldest first) that has `horizon` later bars."""
    out = []
    for i in range(len(rows)):
        got = entry_and_path(rows, None, i, "close", horizon)
        if got is None:
            continue
        entry, _j, path = got
        if not entry or entry <= 0 or not path:
            continue
        hi, lo = excursion(entry, path)
        out.append((rows[i][0], lo / entry - 1.0, hi / entry - 1.0))
    return out


def zones_for(rows: list, horizon: int, ref: float | None = None) -> HorizonZones | None:
    """The zones for one horizon, or None when there are fewer than MIN_WINDOWS past windows (thin history is reported, not guessed)."""
    rows = rows[-(LOOKBACK + horizon):]
    w = windows(rows, horizon)
    if len(w) < MIN_WINDOWS:
        return None
    ref = ref if ref and ref > 0 else rows[-1][1].c
    maes = sorted(m for _d, m, _f in w)
    mfes = sorted(f for _d, _m, f in w)
    lows = tuple(Level(q, risk.round_down(ref * (1 + research.percentile(maes, q))), research.percentile(maes, q)) for q in STOP_TOUCH)
    highs = tuple(Level(q, risk.round_nearest(ref * (1 + research.percentile(mfes, 1 - q))), research.percentile(mfes, 1 - q))
                  for q in TARGET_TOUCH)
    return HorizonZones(horizon, len(w), len(w) / horizon, w[0][0], w[-1][0], lows, highs)


def regular_vwap(days: list[tuple], sessions: int) -> float | None:
    """Split-adjusted VWAP of the regular board over the last `sessions` days.

    `days` = [(date, value, volume, nonreg_value, nonreg_volume, split_factor)], oldest first. A day without usable regular-board
    numbers is skipped; fewer than half of the wanted sessions left means no figure (None)."""
    take = days[-sessions:]
    num = den = 0.0
    used = 0
    for _d, value, volume, nv, nvol, f in take:
        if value is None or volume is None:
            continue
        rv, rvol = float(value) - float(nv or 0), float(volume) - float(nvol or 0)
        if rv <= 0 or rvol <= 0:
            continue
        f = float(f or 1)
        num += rv
        den += rvol / f                       # adjusted shares: the raw VWAP times the split factor is value / (volume / factor)
        used += 1
    if used * 2 < sessions or den <= 0:
        return None
    return num / den


def broker_cost(ladder: list[tuple], factors: dict, sessions: int, top_n: int = COST_TOP_N) -> float | None:
    """Value-weighted average (split-adjusted) price of the top-`top_n` gross buyers over the last `sessions` ladder days.

    `ladder` = [(date, broker, val, vol, avg_price)] for the BUY side; `factors` maps date -> split factor. Only the stored top 25 per
    side exists, so this is a lower bound of what everyone paid; fewer than half of the wanted days with data means no figure."""
    days = sorted({r[0] for r in ladder})[-sessions:]
    num = den = 0.0
    used = 0
    for d in days:
        top = sorted((r for r in ladder if r[0] == d and r[2] and r[4] and float(r[2]) > 0 and float(r[4]) > 0),
                     key=lambda r: float(r[2]), reverse=True)[:top_n]
        if not top:
            continue
        f = float(factors.get(d) or 1)
        for _d, _b, val, _vol, avg in top:
            num += float(val)
            den += float(val) / (float(avg) * f)      # adjusted shares bought
        used += 1
    if used * 2 < sessions or den <= 0:
        return None
    return num / den


def entry_zone(cost: float | None, vwap: float | None, ref: float) -> dict | None:
    """The reference band between the broker cost and the regular VWAP, and where the latest close sits against it."""
    pts = [p for p in (cost, vwap) if p]
    if not pts or ref <= 0:
        return None
    lo, hi = risk.round_down(min(pts)), risk.round_nearest(max(pts))
    if ref > hi:
        where, gap = "above", ref / hi - 1
    elif ref < lo:
        where, gap = "below", ref / lo - 1
    else:
        where, gap = "inside", 0.0
    return {"lo": lo, "hi": hi, "where": where, "gap": gap}


def bars_from(rows: list[tuple]) -> list[tuple]:
    """[(date, o, h, l, c, ..., split_factor)] -> [(date, Bar)] with split-adjusted prices (the same adjustment the charts use)."""
    out = []
    for r in rows:
        d, o, h, l, c = r[0], r[1], r[2], r[3], r[4]
        f = float(r[-1] or 1)
        if not (h and l and c) or float(c) <= 0:
            continue
        out.append((d, Bar(float(o) * f if o else None, float(h) * f, float(l) * f, float(c) * f)))
    return out
