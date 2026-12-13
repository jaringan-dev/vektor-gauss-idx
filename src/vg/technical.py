"""Classic technical-analysis measures on daily bars, as plain readable rules (RENCANA tahap 5a, 13 Dec 2026).

Descriptive only: nothing here is a tag, a signal or part of the frozen ruleset (`vg.ruleset` fingerprints `vg.engine`,
`vg.engine.scoring` and `vg.disclosure_rules`, not this module). Whether any of these readings, alone or next to the broker flow,
precedes a price move is **Not tested**; a test belongs in a pre-registered draft run through `research.py`.

Input: bars oldest first, prices already adjusted for splits / bonus issues (the caller multiplies by its split factor, as the charts do).
Sessions without trades (IDX writes them with `high = low = 0` and volume 0) are dropped first, the same choice the engine makes for its
ATR (audit BL-14, 12 Nov 2026: keeping them inflated DUTI's ATR from 129 to 1,476). So "20 sessions" here means 20 traded sessions.

Definitions (t = the latest traded session; every value uses no bar after t):

    SMA n          mean of the last n closes
    EMA n          seeded with the SMA of the first n closes, then e_t = e_(t-1) + 2/(n+1) * (close_t - e_(t-1))
    RSI 14         Wilder: average gain / loss seeded with the mean of the first 14 changes, then avg = (avg * 13 + x) / 14;
                   RSI = 100 - 100 / (1 + gain / loss); 100 when there is no loss, 50 when there is neither
    MACD 12/26/9   EMA12 - EMA26; signal = EMA9 of MACD; histogram = MACD - signal
    Bollinger 20/2 middle = SMA20, bands = middle +/- 2 x population standard deviation; width = (upper - lower) / middle
    ATR 14         `smc_features.atr` (mean true range of 14 sessions), on traded sessions
    Volume ratio   volume_t / mean volume of the 20 sessions BEFORE t
    OBV            running sum of +volume (close up), -volume (close down), 0 (unchanged); starts at 0
    Swing 20       highest high and lowest low of the 20 sessions before t (`smc_features.WINDOW`)

Pure: lists in, lists / dicts out; no database, no feed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from . import smc_features

MA_PERIODS = (20, 50, 200)
EMA_N = 20
RSI_N = 14
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
BB_N, BB_K = 20, 2.0
VOL_N = 20
SWING_N = smc_features.WINDOW
SLOPE_LAG = 10          # MA50 slope = SMA50_t / SMA50_(t-10) - 1
SQUEEZE_LOOKBACK = 120  # Bollinger width rank against the last 120 traded sessions


def traded(rows: Sequence[tuple]) -> list[tuple]:
    """Keep the sessions that traded. rows = [(date, open, high, low, close, volume)] oldest first; a row with a missing or zero high,
    low, close or volume is a session without trades (or a hole) and is dropped."""
    out = []
    for r in rows or []:
        _d, _o, h, lo, c, v = r
        if h and lo and c and v:
            out.append((r[0], float(r[1]) if r[1] else float(c), float(h), float(lo), float(c), float(v)))
    return out


def sma(values: Sequence[float], n: int) -> list[float | None]:
    """Simple moving average per day; None until n values exist."""
    out: list[float | None] = []
    run = 0.0
    for t, x in enumerate(values):
        run += x
        if t >= n:
            run -= values[t - n]
        out.append(run / n if t >= n - 1 else None)
    return out


def ema(values: Sequence[float | None], n: int) -> list[float | None]:
    """Exponential moving average seeded with the SMA of the first n values that are not None (leading Nones are kept as None)."""
    out: list[float | None] = []
    alpha = 2.0 / (n + 1)
    seed: list[float] = []
    cur: float | None = None
    for x in values:
        if x is None:
            out.append(None)
            continue
        if cur is None:
            seed.append(x)
            if len(seed) == n:
                cur = sum(seed) / n
            out.append(cur)
            continue
        cur = cur + alpha * (x - cur)
        out.append(cur)
    return out


def rsi(closes: Sequence[float], n: int = RSI_N) -> list[float | None]:
    """Wilder's RSI per day; None until n changes exist (the first value is on day n)."""
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= n:
        return out
    ch = [closes[t] - closes[t - 1] for t in range(1, len(closes))]
    gain = sum(max(x, 0.0) for x in ch[:n]) / n
    loss = sum(max(-x, 0.0) for x in ch[:n]) / n

    def value(g: float, lo: float) -> float:
        if lo == 0:
            return 100.0 if g > 0 else 50.0
        return 100.0 - 100.0 / (1.0 + g / lo)

    out[n] = value(gain, loss)
    for t in range(n + 1, len(closes)):
        x = ch[t - 1]
        gain = (gain * (n - 1) + max(x, 0.0)) / n
        loss = (loss * (n - 1) + max(-x, 0.0)) / n
        out[t] = value(gain, loss)
    return out


def macd(closes: Sequence[float], fast: int = MACD_FAST, slow: int = MACD_SLOW, signal: int = MACD_SIGNAL
         ) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """(MACD line, signal line, histogram) per day; None until each is defined."""
    ef, es = ema(closes, fast), ema(closes, slow)
    line = [f - s if f is not None and s is not None else None for f, s in zip(ef, es, strict=True)]
    sig = ema(line, signal)
    hist = [m - s if m is not None and s is not None else None for m, s in zip(line, sig, strict=True)]
    return line, sig, hist


def bollinger(closes: Sequence[float], n: int = BB_N, k: float = BB_K
              ) -> tuple[list[float | None], list[float | None], list[float | None], list[float | None]]:
    """(middle, upper, lower, width) per day; width = (upper - lower) / middle. Population standard deviation."""
    mid = sma(closes, n)
    up: list[float | None] = []
    lo: list[float | None] = []
    wd: list[float | None] = []
    for t, m in enumerate(mid):
        if m is None:
            up.append(None)
            lo.append(None)
            wd.append(None)
            continue
        win = closes[t - n + 1:t + 1]
        sd = math.sqrt(sum((x - m) ** 2 for x in win) / n)
        up.append(m + k * sd)
        lo.append(m - k * sd)
        wd.append(2 * k * sd / m if m else None)
    return mid, up, lo, wd


def obv(closes: Sequence[float], volumes: Sequence[float]) -> list[float]:
    """On-balance volume, starting at 0 on the first day."""
    out = [0.0] * len(closes)
    for t in range(1, len(closes)):
        step = volumes[t] if closes[t] > closes[t - 1] else -volumes[t] if closes[t] < closes[t - 1] else 0.0
        out[t] = out[t - 1] + step
    return out


def volume_ratio(volumes: Sequence[float], n: int = VOL_N) -> list[float | None]:
    """volume_t / mean volume of the n sessions before t; None until n earlier sessions exist or when that mean is 0."""
    out: list[float | None] = [None] * len(volumes)
    for t in range(n, len(volumes)):
        base = sum(volumes[t - n:t]) / n
        out[t] = volumes[t] / base if base else None
    return out


def swing(high: Sequence[float], low: Sequence[float], n: int = SWING_N) -> tuple[list[float | None], list[float | None]]:
    """(highest high, lowest low) of the n sessions before t; None until n earlier sessions exist."""
    hi: list[float | None] = [None] * len(high)
    lo: list[float | None] = [None] * len(low)
    for t in range(n, len(high)):
        hi[t] = max(high[t - n:t])
        lo[t] = min(low[t - n:t])
    return hi, lo


def _rank(values: Sequence[float | None], t: int, lookback: int) -> float | None:
    """Share of the defined values in the `lookback` sessions ending at t that are <= the value at t (0..1); None if undefined."""
    if values[t] is None:
        return None
    win = [v for v in values[max(0, t - lookback + 1):t + 1] if v is not None]
    if len(win) < 2:
        return None
    return sum(v <= values[t] for v in win) / len(win)


def _pct(a: float | None, b: float | None) -> float | None:
    return a / b - 1 if a is not None and b else None


def snapshot(rows: Sequence[tuple]) -> dict | None:
    """Every measure at the latest traded session. rows = [(date, open, high, low, close, volume)] oldest first, adjusted.
    None when there is no traded session. Measures that need more history than there is are None (never 0)."""
    bars = traded(rows)
    if not bars:
        return None
    hi = [b[2] for b in bars]
    lo = [b[3] for b in bars]
    cl = [b[4] for b in bars]
    vo = [b[5] for b in bars]
    t = len(bars) - 1
    close = cl[t]
    out: dict = {"asof": bars[t][0], "close": close, "sessions": len(bars)}
    for n in MA_PERIODS:
        m = sma(cl, n)[t]
        out[f"sma{n}"] = m
        out[f"vs_sma{n}"] = _pct(close, m)
    out[f"ema{EMA_N}"] = ema(cl, EMA_N)[t]
    s50 = sma(cl, 50)
    out["sma50_slope"] = _pct(s50[t], s50[t - SLOPE_LAG]) if t >= SLOPE_LAG else None
    out["rsi14"] = rsi(cl)[t]
    line, sig, hist = macd(cl)
    out["macd"], out["macd_signal"], out["macd_hist"] = line[t], sig[t], hist[t]
    mid, up, low_b, wd = bollinger(cl)
    out["bb_mid"], out["bb_upper"], out["bb_lower"], out["bb_width"] = mid[t], up[t], low_b[t], wd[t]
    out["bb_pos"] = ((close - low_b[t]) / (up[t] - low_b[t]) if up[t] is not None and up[t] > low_b[t] else None)
    out["bb_width_rank"] = _rank(wd, t, SQUEEZE_LOOKBACK)
    a = smc_features.atr(hi, lo, cl)[t]
    out["atr14"] = a
    out["atr_pct"] = a / close if a is not None and close else None
    out["volume_ratio20"] = volume_ratio(vo)[t]
    ob = obv(cl, vo)
    out["obv_change20"] = ob[t] - ob[t - VOL_N] if t >= VOL_N else None
    sh, sl = swing(hi, lo)
    out["swing_high20"], out["swing_low20"] = sh[t], sl[t]
    out["vs_swing_high20"] = _pct(close, sh[t])
    out["vs_swing_low20"] = _pct(close, sl[t])
    return out


def trend_state(s: dict | None) -> str | None:
    """A plain description of where the close sits against SMA50 and SMA200: 'above both', 'below both', 'between', or None when either
    average is missing. A description of two numbers, not a forecast."""
    if not s or s.get("sma50") is None or s.get("sma200") is None:
        return None
    c = s["close"]
    if c > s["sma50"] and c > s["sma200"]:
        return "above both"
    if c < s["sma50"] and c < s["sma200"]:
        return "below both"
    return "between"


__all__ = [
    "MA_PERIODS", "bollinger", "ema", "macd", "obv", "rsi", "sma", "snapshot", "swing", "traded", "trend_state", "volume_ratio",
]
