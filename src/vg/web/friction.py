"""Execution friction: what one round trip (buy, then sell) of a given order size would cost in this stock, by the research cost model.

The numbers are the SAME model every edge verdict uses (`research.round_trip_cost`): commission + levy + tax (`research.FEE`), crossing the
tick-size spread once (one tick of the price), and a square-root market impact on each leg (`research.KAPPA` x the stock's daily volatility,
ATR / price, x sqrt(order / the day's traded value)). Shown next to price levels so an order size can be judged by what it costs, not chosen
blind. It is an estimate from an assumed model, not a quote from the order book, and the pages say so.

Pure: no database. Constants come from `research`, never rewritten here.
"""

from __future__ import annotations

import math

from .. import research

DEFAULT_ORDER_IDR = research.QTY_IDR                  # the order size every research verdict assumes (Rp100 million)
ORDER_SIZES_IDR = (25_000_000, 100_000_000, 500_000_000)  # the sizes the stock page lists next to the user's own plan
FALLBACK_SIGMA = 0.03                                 # the model's daily volatility when a stock has no ATR yet (research.round_trip_cost)
HIGH_PARTICIPATION = 0.05                             # an order above 5% of the day's traded value moves the price far more than any model says


def estimate(price: float | None, value: float | None, atr: float | None, order_idr: float = DEFAULT_ORDER_IDR) -> dict | None:
    """The cost of one round trip as fractions of the order, or None when the stock has no price or did not trade.

    fee / tick / impact add up to `total` before the model's cap (`research.COST_CAP`); `total` equals `research.round_trip_cost`."""
    if not price or price <= 0 or not value or value <= 0 or order_idr <= 0:
        return None
    sigma = (atr / price) if (atr and price) else FALLBACK_SIGMA
    impact = 2 * research.KAPPA * sigma * math.sqrt(order_idr / max(value, 1.0))
    tick = research.tick_size(price) / price
    total = research.round_trip_cost(price, value, atr, qty=order_idr)
    participation = order_idr / value
    return {"order": order_idr, "fee": research.FEE, "tick": tick, "impact": impact, "total": total, "total_idr": total * order_idr,
            "participation": participation, "high_participation": participation > HIGH_PARTICIPATION, "capped": total >= research.COST_CAP,
            "sigma_assumed": not (atr and price)}


def _pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def cell(est: dict | None) -> dict:
    """A compact table cell: the total as a percentage, the breakdown in the tooltip. N/A without an estimate."""
    if est is None:
        return {"t": "N/A", "raw": None, "title": "No estimate: the stock did not trade or has no price."}
    title = (f"Round trip of Rp{est['order'] / 1e6:,.0f} million: commission and tax {_pct(est['fee'])} + one tick {_pct(est['tick'])} "
             f"+ market impact {_pct(est['impact'])} = {_pct(est['total'])} (about Rp{est['total_idr']:,.0f}). "
             f"The order is {_pct(est['participation'])} of the day's traded value. Model estimate, not an order-book quote.")
    return {"t": _pct(est["total"]), "raw": est["total"], "title": title, "warn": est["high_participation"]}


def rows(price: float | None, value: float | None, atr: float | None, plan_idr: float | None = None) -> list[dict]:
    """The stock page table: one row per order size (the user's own planned position first, when there is one)."""
    sizes: list[tuple[str, float]] = []
    if plan_idr and plan_idr > 0:
        sizes.append(("Your planned position", plan_idr))
    sizes += [(f"Rp{s / 1e6:,.0f} million", float(s)) for s in ORDER_SIZES_IDR]
    out = []
    for label, size in sizes:
        est = estimate(price, value, atr, size)
        if est is None:
            continue
        out.append({"label": label, "order": f"Rp{size:,.0f}", "fee": _pct(est["fee"]), "tick": _pct(est["tick"]),
                    "impact": _pct(est["impact"]), "total": _pct(est["total"]), "total_idr": f"Rp{est['total_idr']:,.0f}",
                    "participation": _pct(est["participation"]), "high": est["high_participation"], "capped": est["capped"],
                    "breakeven": _pct(est["total"]), "own": label == "Your planned position"})
    return out
