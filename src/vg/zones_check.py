"""Walk-forward calibration of the price zones (vg.zones): is a level marked "reached in 10% of past windows" really reached in about 10%
of the windows that FOLLOW, on data the level never saw?

This checks the arithmetic of the zones, nothing else. It does not say the zones make money (that is a separate pre-registered test);
a level can be perfectly calibrated and still be useless as a trading rule.

For one stock, every `step`-th session t (default: the horizon, so test windows do not overlap inside a stock):
  * the levels come ONLY from windows whose whole path was already observed at the close of t (window j needs j + horizon <= t), the
    last `zones.LOOKBACK` of them, with at least `zones.MIN_WINDOWS`; nothing after t is read;
  * outcome: the realized MAE (lowest low of the next `horizon` bars over the close of t) is at or below the low level, or the realized
    MFE is at or above the high level. A tie counts as reached (the price touched the level).
Pooling stocks: hits and counts are summed per calendar day, then `research.interval` resamples whole blocks of days (block = the horizon),
so stocks that move together on the same days do not make the interval look tighter than it is. Calibrated = the nominal share lies inside
the interval. Stocks are split into liquid (median traded value over their last 250 sessions >= research.LIQUID_VALUE_IDR) and all.
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median

from . import research, zones
from .risk_eval import Bar, entry_and_path, excursion

KINDS = (("low", zones.STOP_TOUCH), ("high", zones.TARGET_TOUCH))
BATCH_TICKERS = 80


def excursions(rows: list, horizon: int) -> list[tuple[float, float] | None]:
    """Per row index i: (MAE, MFE) of the next `horizon` bars over the close of row i, or None when the path is not complete."""
    out: list[tuple[float, float] | None] = []
    for i in range(len(rows)):
        got = entry_and_path(rows, None, i, "close", horizon)
        if got is None or not got[0] or got[0] <= 0 or not got[2]:
            out.append(None)
            continue
        entry, _j, path = got
        hi, lo = excursion(entry, path)
        out.append((lo / entry - 1.0, hi / entry - 1.0))
    return out


def levels_at(exc: list, t: int, horizon: int, lookback: int = zones.LOOKBACK) -> dict | None:
    """The zone quantiles as they stood at the close of row t: {("low", q): MAE quantile, ("high", q): MFE quantile}, from windows
    j <= t - horizon only. None when fewer than `zones.MIN_WINDOWS` complete windows existed then."""
    hi_j = t - horizon
    if hi_j < 0:
        return None
    past = [e for e in exc[max(0, hi_j - lookback + 1):hi_j + 1] if e is not None]
    if len(past) < zones.MIN_WINDOWS:
        return None
    maes = sorted(e[0] for e in past)
    mfes = sorted(e[1] for e in past)
    out = {}
    for q in zones.STOP_TOUCH:
        out[("low", q)] = research.percentile(maes, q)
    for q in zones.TARGET_TOUCH:
        out[("high", q)] = research.percentile(mfes, 1 - q)
    return out


def walk_forward(rows: list, horizon: int, step: int | None = None, lookback: int = zones.LOOKBACK) -> list[tuple]:
    """[(date, kind, q, hit)] for one stock ([(date, Bar)] oldest first, split-adjusted)."""
    step = step or horizon
    exc = excursions(rows, horizon)
    out = []
    for t in range(0, len(rows), step):
        if exc[t] is None:
            continue
        lv = levels_at(exc, t, horizon, lookback)
        if lv is None:
            continue
        mae, mfe = exc[t]
        for (kind, q), level in lv.items():
            hit = mae <= level if kind == "low" else mfe >= level
            out.append((rows[t][0], kind, q, 1 if hit else 0))
    return out


@dataclass
class Pool:
    """Per (scope, horizon, kind, q): hits and counts by calendar day."""
    hits: dict
    counts: dict


def add(pool: dict, scope: str, horizon: int, records: list[tuple]) -> None:
    for d, kind, q, hit in records:
        p = pool.setdefault((scope, horizon, kind, q), Pool({}, {}))
        p.hits[d] = p.hits.get(d, 0) + hit
        p.counts[d] = p.counts.get(d, 0) + 1


def summarize(pool: dict, reps: int = research.REPS) -> list[dict]:
    rows = []
    for (scope, horizon, kind, q), p in sorted(pool.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2], kv[0][3])):
        days = sorted(p.counts)
        n = sum(p.counts.values())
        iv = research.interval([float(p.hits[d]) for d in days], [float(p.counts[d]) for d in days],
                               null=q, block=horizon, reps=reps)
        lo, hi = iv["lo"], iv["hi"]
        if lo is None or hi is None:
            verdict = "too little data"
        elif lo <= q <= hi:
            verdict = "calibrated"
        else:
            verdict = "reached MORE often than stated" if iv["point"] > q else "reached LESS often than stated"
        rows.append({"scope": scope, "horizon": horizon, "kind": kind, "q": q, "n": n, "days": len(days),
                     "observed": iv["point"], "lo": lo, "hi": hi, "verdict": verdict})
    return rows


def format_text(rows: list[dict]) -> str:
    lines = ["Walk-forward calibration of the price zones (levels from past data only; the share of the FOLLOWING windows that reached them)",
             "scope   horizon  level   stated  observed  95% interval         windows   days  verdict"]
    for r in rows:
        ob = "—" if r["observed"] is None else f"{r['observed'] * 100:5.1f}%"
        ci = "—" if r["lo"] is None else f"[{r['lo'] * 100:5.1f}%, {r['hi'] * 100:5.1f}%]"
        lines.append(f"{r['scope']:7} {r['horizon']:>3}      {r['kind']:5} {r['q'] * 100:6.0f}%  {ob:>8}  {ci:19} {r['n']:>8} {r['days']:>6}  {r['verdict']}")
    lines.append("Calibrated means the stated share lies inside the interval. It says nothing about whether trading on the levels pays.")
    return "\n".join(lines)


def run(horizons=zones.HORIZONS, max_tickers: int | None = None, reps: int = research.REPS) -> list[dict]:
    """Read-only: every stock's stored, split-adjusted bars (no feed call), batch by batch."""
    from .db import connect

    pool: dict = {}
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT ticker FROM price_bars GROUP BY ticker HAVING count(*) >= %s ORDER BY ticker",
                    (zones.MIN_WINDOWS + 2 * max(horizons),))
        tickers = [r[0] for r in cur.fetchall()][:max_tickers]
        for i in range(0, len(tickers), BATCH_TICKERS):
            batch = tickers[i:i + BATCH_TICKERS]
            cur.execute(
                "SELECT b.ticker, b.session_date, b.open, b.high, b.low, b.close, b.value, COALESCE(a.split_factor, 1) "
                "FROM price_bars b LEFT JOIN price_adj a USING (session_date, ticker) "
                "WHERE b.ticker = ANY(%s) AND b.close > 0 AND b.high > 0 AND b.low > 0 ORDER BY b.ticker, b.session_date", (batch,))
            per: dict[str, list] = {}
            for tk, d, o, h, low, c, v, f in cur.fetchall():
                per.setdefault(tk, []).append((d, o, h, low, c, v, f))
            for tk, raw in per.items():
                rows = [(r[0], Bar(float(r[1]) * float(r[6]) if r[1] else None, float(r[2]) * float(r[6]),
                                   float(r[3]) * float(r[6]), float(r[4]) * float(r[6]))) for r in raw]
                vals = [float(r[5]) for r in raw[-250:] if r[5] is not None]
                liquid = bool(vals) and median(vals) >= research.LIQUID_VALUE_IDR
                for h in horizons:
                    recs = walk_forward(rows, h)
                    add(pool, "all", h, recs)
                    if liquid:
                        add(pool, "liquid", h, recs)
    return summarize(pool, reps)
