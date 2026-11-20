"""The "Uptrend with accumulation signs" filter on the home screener (`/?view=uptrend`). Descriptive; Not tested as a signal.

Same definitions as the pre-registered test (`uptrend_research.py`, rules frozen in 1a5d8a8), so the filter shows exactly the stock-days
the test called UP-ACC:

  * uptrend on the screen's session: the stock traded that day, is liquid (mean value of its 20 previous bars >= Rp5 billion),
    split-adjusted close > MA50 and MA20 > MA50 (its own bars), and its 20-bar return above the median of that day's liquid stocks;
  * >= 2 of the three historical accumulation signs (5-session BPI, the same top buyer, a persistent net buyer), all three known,
    and no warning (wash, crossing day, selling concentrated over 5 sessions). HAKA and retail divergence are not used.

Result of that test (20 Nov 2026, ANALISIS-AKUMULASI-UPTREND.md): NOT supported at 5 or 20 sessions; these days did no better than
uptrend days without any sign. So the filter is a description of today's tape, never a claim about what follows.

`load` is the only part that reads the database (one SELECT, read-only); `flags` and `is_up_acc` are pure.
"""

from __future__ import annotations

from datetime import date

BARS = 51          # MA50 needs 50 closes; liquidity needs 20 bars before t plus t; the 20-bar return needs 21
TITLE = ("Liquid stock in an uptrend (close above its 50-day average, 20-day above 50-day, 20-day return above the liquid median) "
         "with at least 2 of 3 accumulation signs and no warning. Tested 20 Nov 2026: not supported, these days did no better than "
         "uptrend days without the signs.")


def flags(series: dict[str, tuple[list[float], list[float]]]) -> dict[str, bool | None]:
    """{ticker: uptrend?} from {ticker: (closes, values)} oldest first, each ending at the screen's session (only tickers with a bar
    that day). None = too few bars to know; False for an illiquid stock (the test never looks at those)."""
    from ..uptrend_research import liquid, ma_condition, ret20
    from statistics import median

    per: dict[str, tuple[bool, bool | None, float | None]] = {}
    for t, (closes, values) in series.items():
        per[t] = (liquid(values), ma_condition(closes, 20, 50), ret20(closes))
    rets = [r for liq, _ma, r in per.values() if liq and r is not None]
    med = median(rets) if rets else None
    out: dict[str, bool | None] = {}
    for t, (liq, ma_ok, r) in per.items():
        if not liq:
            out[t] = False
        elif ma_ok is None or r is None or med is None:
            out[t] = None
        else:
            out[t] = ma_ok and r > med
    return out


def is_up_acc(up: bool | None, win, net, wash: bool, crossing: float | None) -> bool:
    """True when the stock is in an uptrend and the frozen reading (uptrend_research.reading) is usable with >= ACC_MIN signs."""
    from ..uptrend_research import ACC_MIN, compact, reading

    if not up:
        return False
    usable, n, *_ = compact(reading(win, net, wash, crossing))
    return usable and n >= ACC_MIN


def load(cur, session_date: date) -> dict[str, bool | None]:
    """Uptrend flags for every stock with a bar on `session_date`. READ-ONLY."""
    cur.execute("SELECT session_date FROM trading_calendar WHERE session_date <= %s ORDER BY session_date DESC LIMIT %s",
                (session_date, BARS + 30))
    cal = [r[0] for r in cur.fetchall()]
    if not cal:
        return {}
    cur.execute("SELECT p.ticker, p.session_date, a.close_adj, p.value FROM price_bars p "
                "JOIN price_bars_adj a ON a.session_date = p.session_date AND a.ticker = p.ticker "
                "WHERE p.session_date BETWEEN %s AND %s AND p.close > 0 ORDER BY p.ticker, p.session_date",
                (min(cal), session_date))
    bars: dict[str, list[tuple]] = {}
    for t, d, c, v in cur.fetchall():
        if c:
            bars.setdefault(t, []).append((d, float(c), float(v or 0)))
    series = {t: ([b[1] for b in bs[-BARS:]], [b[2] for b in bs[-BARS:]]) for t, bs in bars.items() if bs[-1][0] == session_date}
    return flags(series)
