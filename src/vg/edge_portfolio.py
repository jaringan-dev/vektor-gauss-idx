"""What would holding a pattern have looked like as a portfolio? Equity curve and drawdown (audit step 6).

An expectancy says what the average signal earned; it says nothing about the road. This turns a pattern's episodes into a
ROLLING portfolio, the simplest honest one:
  * every session's new episodes form a cohort, equal-weighted, entered at the VWAP of t+1 and held H sessions
    (`ret2_hH`, total return), minus the per-signal round-trip cost;
  * capital is split into H equal slots, so a cohort is 1/H of the book and rolls over every H sessions;
  * a cohort's result lands on its exit day, and the book compounds on those days: equity[j] = equity[j-1] * (1 + R[j-H] / H),
    with R[i] the cohort's net average return.
The same cohorts' MARKET return over the same windows (`market_breadth2.ret2_hH_all`, the whole-market average) is run through
the identical machine, so the drawdown of "just owning the market over the same days" sits next to it.

What this is NOT, and the page says so: gains and losses are booked on exit days only, so a drawdown that happens inside a
holding period is invisible and the real one is deeper; there is no position limit, no capacity check (an order of the assumed
size in every name, every day, is not always fillable), and in-sample only. It is gross of nothing but the modelled costs.

Pure functions; `edge_inference.run` feeds them the stored daily sums.
"""

from __future__ import annotations

TRADING_DAYS = 252
CURVE_POINTS = 60


def cohort_returns(n: list[float], r: list[float], c: list[float]) -> list[float | None]:
    """Net average return of each day's cohort (None on days without episodes). `r` = sum of raw returns, `c` = sum of costs."""
    return [((r[i] - c[i]) / n[i]) if n[i] > 0 else None for i in range(len(n))]


def equity_curve(rets: list[float | None], h: int) -> list[float]:
    """Equity at each day, starting at 1.0 and compounding R[j-h]/h on day j (flat where no cohort exits). Length = len(rets)."""
    eq = [1.0]
    for j in range(1, len(rets)):
        i = j - h
        step = (rets[i] / h) if i >= 0 and rets[i] is not None else 0.0
        eq.append(eq[-1] * (1.0 + step))
    return eq


def drawdown(eq: list[float]) -> tuple[float, int]:
    """(max drawdown as a negative fraction, longest stretch in sessions below the previous peak)."""
    peak, worst, run, longest = eq[0], 0.0, 0, 0
    for x in eq:
        if x >= peak:
            peak, run = x, 0
        else:
            run += 1
            longest = max(longest, run)
            worst = min(worst, x / peak - 1.0)
    return worst, longest


def downsample(eq: list[float], points: int = CURVE_POINTS) -> list[float]:
    if len(eq) <= points:
        return [round(x, 4) for x in eq]
    step = (len(eq) - 1) / (points - 1)
    return [round(eq[round(i * step)], 4) for i in range(points)]


def summarize(eq: list[float]) -> dict:
    """Total and annualised return, max drawdown, longest underwater stretch, Calmar (annualised / |max drawdown|)."""
    if len(eq) < 2:
        return {"total": None, "annual": None, "max_dd": None, "dd_days": None, "calmar": None, "end": None}
    years = (len(eq) - 1) / TRADING_DAYS
    total = eq[-1] - 1.0
    annual = (eq[-1] ** (1.0 / years) - 1.0) if eq[-1] > 0 and years > 0 else -1.0
    dd, days = drawdown(eq)
    return {"total": total, "annual": annual, "max_dd": dd, "dd_days": days, "end": eq[-1],
            "calmar": (annual / abs(dd)) if dd < 0 else None}


def portfolio(n: list[float], r: list[float], c: list[float], mk: list[float], h: int) -> dict | None:
    """The full block for one pattern, one horizon: {strategy, market, worst_cohort, exposure, curve, market_curve}, or None
    when the pattern never had a signal. `mk` = sum over the cohort of the market-wide return of the same horizon."""
    if sum(n) <= 0:
        return None
    strat = cohort_returns(n, r, c)
    mkt = [(mk[i] / n[i]) if n[i] > 0 else None for i in range(len(n))]
    eq, eqm = equity_curve(strat, h), equity_curve(mkt, h)
    active = sum(1 for j in range(len(n)) if any(n[k] > 0 for k in range(max(0, j - h), j)))
    worst = min((x for x in strat if x is not None), default=None)
    return {"strategy": summarize(eq), "market": summarize(eqm), "worst_cohort": worst,
            "exposure": active / len(n), "curve": downsample(eq), "market_curve": downsample(eqm)}
