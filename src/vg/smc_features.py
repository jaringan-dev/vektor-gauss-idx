"""SMC-style price patterns as exact, mechanical rules (rules frozen in PRAREGISTRASI-UJI-SMC-DRAF.md, commit 4ee08ba).

Three bullish patterns on daily bars (high, low, close already adjusted for splits / bonus issues), each known at the CLOSE of day t
and using no bar after t, and their mirror images:

    P1  fair value gap up     low_t > high_(t-2)  and  low_t - high_(t-2) >= GAP_ATR x ATR14_t
    P2  liquidity sweep up    low_t < min(low_(t-WINDOW..t-1))  and  close_t > min(low_(t-WINDOW..t-1))
    P3  break of structure    close_t > max(high_(t-WINDOW..t-1))
    P1' / P2' / P3'           the same with high and low swapped and the inequalities reversed

ATR14_t is the mean true range of the 14 sessions ending at t (true range = max(high-low, |high-close_prev|, |low-close_prev|)).

The flow condition is the stock's 5-session foreign net volume / volume, ranked on the day among the liquid stocks: bucket 3 of 3 is
F+ (net buying side), bucket 1 is F- (net selling side). `bucket` reproduces SQL's ntile (larger buckets first).

This module is the readable specification and what the unit tests check. The production query in `smc_research.py` writes the same
rules in SQL (the stored bars live in Postgres and the test must run over ~1M stock-days), and builds them from the constants below
so the two cannot drift; `tests/test_smc_research.py` checks that, and the parity check against these functions is part of the run
notes. Pure: plain lists in, plain lists out; no database, no feed.
"""

from __future__ import annotations

WINDOW = 20          # sessions of structure the sweep and the break look back over (t-1 .. t-WINDOW)
ATR_N = 14           # sessions in the average true range
GAP_ATR = 0.5        # minimum fair value gap, in ATRs
FLOW_DAYS = 5        # sessions of foreign flow
BUCKETS = 3          # F+ = top third of the day's liquid stocks, F- = bottom third

PATTERNS = ("P1", "P2", "P3")


def true_range(high: list[float], low: list[float], close: list[float]) -> list[float | None]:
    """True range per day; None on day 0 (no previous close)."""
    out: list[float | None] = [None]
    for t in range(1, len(close)):
        out.append(max(high[t] - low[t], abs(high[t] - close[t - 1]), abs(low[t] - close[t - 1])))
    return out


def atr(high: list[float], low: list[float], close: list[float], n: int = ATR_N) -> list[float | None]:
    """Mean true range of the n sessions ending at t; None until n true ranges exist."""
    tr = true_range(high, low, close)
    out: list[float | None] = []
    for t in range(len(close)):
        win = tr[t - n + 1:t + 1] if t - n + 1 >= 0 else []
        out.append(sum(win) / n if len(win) == n and all(x is not None for x in win) else None)
    return out


def bull_events(high: list[float], low: list[float], close: list[float], *, window: int = WINDOW, gap_atr: float = GAP_ATR,
                atr_n: int = ATR_N) -> dict[str, list[bool]]:
    """{'P1': [...], 'P2': [...], 'P3': [...]}: does each bullish pattern hold at the close of day t? (False where the look-back is incomplete.)"""
    n = len(close)
    a = atr(high, low, close, atr_n)
    p1, p2, p3 = [False] * n, [False] * n, [False] * n
    for t in range(n):
        if t >= 2 and a[t] is not None:
            p1[t] = low[t] > high[t - 2] and (low[t] - high[t - 2]) >= gap_atr * a[t]
        if t >= window:
            prior_low = min(low[t - window:t])
            prior_high = max(high[t - window:t])
            p2[t] = low[t] < prior_low and close[t] > prior_low
            p3[t] = close[t] > prior_high
    return {"P1": p1, "P2": p2, "P3": p3}


def bear_events(high: list[float], low: list[float], close: list[float], *, window: int = WINDOW, gap_atr: float = GAP_ATR,
                atr_n: int = ATR_N) -> dict[str, list[bool]]:
    """The mirror image: P1' (gap down), P2' (sweep of the highs that closes back below them), P3' (close below the window's lowest low).
    Keys are 'P1', 'P2', 'P3' too (the mirror of each)."""
    n = len(close)
    a = atr(high, low, close, atr_n)
    p1, p2, p3 = [False] * n, [False] * n, [False] * n
    for t in range(n):
        if t >= 2 and a[t] is not None:
            p1[t] = high[t] < low[t - 2] and (low[t - 2] - high[t]) >= gap_atr * a[t]
        if t >= window:
            prior_low = min(low[t - window:t])
            prior_high = max(high[t - window:t])
            p2[t] = high[t] > prior_high and close[t] < prior_high
            p3[t] = close[t] < prior_low
    return {"P1": p1, "P2": p2, "P3": p3}


def any_event(events: dict[str, list[bool]]) -> list[bool]:
    """One event per stock-day: P1 or P2 or P3 (a day that meets two is still one event)."""
    return [a or b or c for a, b, c in zip(events["P1"], events["P2"], events["P3"])]


def flow_ratio(net_vol: list[float], vol: list[float], days: int = FLOW_DAYS) -> list[float | None]:
    """Foreign net volume over the last `days` sessions / volume over the same sessions; None until `days` sessions exist or when the volume is 0."""
    out: list[float | None] = []
    for t in range(len(vol)):
        if t - days + 1 < 0:
            out.append(None)
            continue
        v = sum(vol[t - days + 1:t + 1])
        out.append(sum(net_vol[t - days + 1:t + 1]) / v if v > 0 else None)
    return out


def bucket(values: dict[str, float | None], buckets: int = BUCKETS) -> dict[str, int]:
    """SQL ntile(buckets) over `values` ascending (ties broken by key so the result is deterministic): {ticker: 1..buckets}. None is left out.
    Bucket sizes differ by at most one, the larger ones first, exactly like ntile."""
    ranked = sorted((k for k, v in values.items() if v is not None), key=lambda k: (values[k], k))
    n = len(ranked)
    base, extra = divmod(n, buckets)
    out: dict[str, int] = {}
    pos = 0
    for b in range(1, buckets + 1):
        size = base + (1 if b <= extra else 0)
        for k in ranked[pos:pos + size]:
            out[k] = b
        pos += size
    return out
