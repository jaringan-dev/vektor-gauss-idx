"""Search-as-you-type for the top search box (`GET /api/suggest?q=`).

`suggest()` is pure: it ranks an in-memory list of stocks plus the glossary's patterns and terms, so a keystroke never waits on the
database. `load_stocks()` is the only part that touches it (one SELECT, cached by the route): every stock still trading in the last
60 days with its name and the newest close / change, so the dropdown can show where each one stands.

Order: a stock whose code IS the query, codes that start with it, names that contain it (word starts first), then patterns, then terms.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..db import connect
from . import fmt

MAX_STOCKS, MAX_TAGS, MAX_TERMS = 7, 3, 3
MAX_Q = 60


@dataclass(frozen=True)
class Stock:
    ticker: str
    name: str
    close: float | None = None
    chg: float | None = None           # fraction against the previous close


def load_stocks() -> list[Stock]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT t.ticker, coalesce(t.name, ''), p.close, p.prev FROM tickers t "
            "LEFT JOIN price_bars p ON p.ticker = t.ticker AND p.session_date = (SELECT max(session_date) FROM price_bars) "
            "WHERE t.last_seen >= current_date - 60 ORDER BY t.ticker"
        )
        return [Stock(t, n, None if c is None else float(c), (float(c) / float(pv) - 1) if c is not None and pv else None)
                for t, n, c, pv in cur.fetchall()]


def _stock_rank(s: Stock, q: str) -> int | None:
    code, name = s.ticker.upper(), s.name.lower()
    if code == q.upper():
        return 0
    if code.startswith(q.upper()):
        return 1
    ql = q.lower()
    if len(ql) < 2:                    # one letter matches half the market by name: codes only
        return None
    if name.startswith(ql) or f" {ql}" in f" {name}":
        return 2
    if ql in name:
        return 3
    return None


def suggest(q: str, stocks: Iterable[Stock], tags: Iterable, terms: Iterable, hsc: frozenset | set = frozenset()) -> list[dict]:
    """At most MAX_STOCKS + MAX_TAGS + MAX_TERMS items: {kind, label, sub, href, close?, chg?, dir?, hsc?}. `hsc`: tickers on the
    official high-shareholding-concentration list today (marked in the dropdown as a risk note)."""
    q = (q or "").strip()[:MAX_Q]
    if not q:
        return []
    ranked = sorted(((r, s.ticker, s) for s in stocks if (r := _stock_rank(s, q)) is not None), key=lambda x: (x[0], x[1]))
    out: list[dict] = []
    for _r, _t, s in ranked[:MAX_STOCKS]:
        item = {"kind": "stock", "label": s.ticker, "sub": s.name, "href": f"/stock/{s.ticker}"}
        if s.close is not None:
            item["close"] = fmt.price(s.close)
        if s.chg is not None:
            item["chg"] = fmt.pct(s.chg, 2)            # signed text (+1.27% / -0.94%): never colour alone
            item["dir"] = "pos" if s.chg > 0 else "neg" if s.chg < 0 else ""
        if s.ticker in hsc:
            item["hsc"] = True
        out.append(item)
    ql = q.lower()
    if len(ql) >= 2:
        hit_tags = [t for t in tags if ql in t.tag.lower() or ql in t.name.lower()]
        out += [{"kind": "pattern", "label": t.name, "sub": t.tag, "href": f"/pattern/{t.tag}"} for t in hit_tags[:MAX_TAGS]]
        hit_terms = [t for t in terms if ql in t.key.lower() or ql in t.name.lower()]
        out += [{"kind": "term", "label": t.name, "sub": t.short[:90], "href": f"/guide#{t.key}"} for t in hit_terms[:MAX_TERMS]]
    return out
