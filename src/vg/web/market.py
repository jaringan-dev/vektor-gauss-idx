"""Market screen (`/market`): one page for "what happened in the market", from data we already hold.

  * the Jakarta Composite and the day's breadth (stocks up, down, unchanged) and total traded value;
  * the day's leaders (liquid gainers, losers and most value), reusing the Top movers ranking;
  * the latest events: ownership filings, trading halts, corporate actions still to come (and the last few done), HSC list changes.

Nothing here is a forecast or a signal. An event feed that is empty says so; it is never padded. IPOs and new listings are NOT shown:
we have no feed for them yet.

`load()` is the only part that touches the database (SELECT only); everything else is pure and unit-tested.
"""

from __future__ import annotations

from datetime import date

from . import fmt, movers

LEADERS = 5
FEED = 10
UPCOMING = 12
RECENT = 5
TYPE_WORDS = {"cash_dividend": "Cash dividend", "stock_dividend": "Stock dividend", "rights": "Rights issue", "merger": "Merger",
              "share_count_change": "Share count change", "stock_split": "Stock split", "reverse_split": "Reverse split", "warrant": "Warrant"}


def load() -> dict:
    """The newest session (via the Top movers loader), the Composite's last two closes and the four event feeds (SELECT only)."""
    from ..db import connect

    base = movers.load(None)
    session = base["session_date"]
    out = {"session": session, "rows": base["rows"], "composite": [], "filings": [], "halts": [], "upcoming": [], "recent": [], "hsc": []}
    if session is None:
        return out
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date, close FROM index_bars WHERE index_code = 'COMPOSITE' AND session_date <= %s AND close > 0 "
                    "ORDER BY session_date DESC LIMIT 2", (session,))
        out["composite"] = cur.fetchall()
        cur.execute("SELECT ticker, filed_date, title, party FROM disclosure_filings ORDER BY filed_at DESC LIMIT %s", (FEED,))
        out["filings"] = cur.fetchall()
        cur.execute("SELECT ticker, filed_date, title, is_halt FROM trading_halts ORDER BY filed_at DESC LIMIT %s", (FEED,))
        out["halts"] = cur.fetchall()
        cur.execute("SELECT ticker, ex_date, type, exercise_ratio, proceed_ratio FROM corp_actions WHERE ex_date >= %s ORDER BY ex_date, ticker LIMIT %s", (session, UPCOMING * 3))
        out["upcoming"] = cur.fetchall()
        cur.execute("SELECT ticker, ex_date, type, exercise_ratio, proceed_ratio FROM corp_actions WHERE ex_date < %s ORDER BY ex_date DESC, ticker LIMIT %s", (session, RECENT * 3))
        out["recent"] = cur.fetchall()
        cur.execute("SELECT ticker, action, event_at, description FROM hsc_events ORDER BY event_at DESC LIMIT %s", (FEED,))
        out["hsc"] = cur.fetchall()
    return out


def breadth(rows: list[dict]) -> dict:
    """Stocks up, down and unchanged against the previous close, among stocks that traded; plus the total rupiah traded."""
    up = down = flat = 0
    total = 0.0
    for r in rows:
        if not (r.get("value") or 0) > 0:
            continue
        total += r["value"]
        ch = movers.change(r)
        if ch is None:
            continue
        if ch > 0:
            up += 1
        elif ch < 0:
            down += 1
        else:
            flat += 1
    n = up + down + flat
    return {"up": up, "down": down, "flat": flat, "n": n, "total_value": total, "up_share": (up / n) if n else None}


def _dedupe(rows: list[tuple], limit: int) -> list[dict]:
    """Corporate actions come from more than one source: keep one row per (ticker, date, type)."""
    seen, out = set(), []
    for tk, d, typ, *rest in rows:
        ratio = fmt.corp_detail(typ, rest[0] if rest else None, rest[1] if len(rest) > 1 else None)   # rows may carry just the exercise ratio
        if (tk, d, typ) in seen:
            continue
        seen.add((tk, d, typ))
        out.append({"ticker": tk, "date": d, "kind": TYPE_WORDS.get(typ, str(typ).replace("_", " ").capitalize()), "ratio": ratio})
        if len(out) == limit:
            break
    return out


def build_view(raw: dict) -> dict:
    if raw["session"] is None:
        return {"empty": True}
    b = breadth(raw["rows"])
    comp = None
    if raw["composite"]:
        d, last = raw["composite"][0][0], float(raw["composite"][0][1])
        prev = float(raw["composite"][1][1]) if len(raw["composite"]) > 1 else None
        comp = {"date": d, "last": last, "chg": fmt.cell((last / prev - 1) if prev else None)}
    leaders = {k: movers.rank(raw["rows"], k, liquid=True, limit=LEADERS) for k in ("gainer", "loser", "value")}
    return {"empty": False, "session": raw["session"], "comp": comp, "breadth": b,
            "total_value": fmt.idr(b["total_value"]).lstrip("+") if b["total_value"] else "n/a", "leaders": leaders,
            "filings": [{"ticker": tk, "date": d, "title": t or "", "party": p or ""} for tk, d, t, p in raw["filings"]],
            "halts": [{"ticker": tk, "date": d, "title": t or "", "halt": bool(h)} for tk, d, t, h in raw["halts"]],
            "upcoming": _dedupe(raw["upcoming"], UPCOMING), "recent": _dedupe(raw["recent"], RECENT),
            "hsc": [{"ticker": tk, "action": a, "date": e.date() if hasattr(e, "date") else e, "text": (t or "")} for tk, a, e, t in raw["hsc"]]}
