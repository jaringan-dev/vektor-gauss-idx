"""The live trade list on `/running-trade`: the newest trades one by one, and the big ones of a session, from `trade_tape`.

The recorder (`vg record-trades`, src/vg/tradeflow.py) is the ONLY client of the feed's running-trade WebSocket (the feed allows one connection
per account; a second one takes over the first, close 4408, and the recording would have holes). So this module never connects to the feed.
The recorder writes every accepted trade into `trade_tape` about every two seconds; the page asks for "rows after id N" about every two
seconds, so what you see is a few seconds behind the exchange (the delay is shown), not a push.

`trade_tape` is a ring plus a keeper: ordinary trades live one hour (the recorder prunes them), trades of at least
`tradeflow.TAPE_BIG_VALUE` rupiah are kept for good. The order of the list is the order trades ARRIVED here: a trade the feed gave back
after a dropped connection (from its snapshot) can appear a little later than its exchange clock says, so the clock column is shown too.
"Buy" and "sell" are the side the feed labels each match with (documented as the aggressive side, not verified here).

`load*` touch the database (SELECT only); everything else is pure and unit-tested.
"""

from __future__ import annotations

from datetime import date, datetime

from . import fmt
from .runtrade import LIVE_MAX_AGE_S, WIB, clean_ticker, idr_abs

FIRST_ROWS = 50            # rows drawn by the server (the page is useful without JavaScript)
MAX_ROWS = 200             # rows one API call returns / the page keeps
BIG_ROWS = 100             # big trades shown for a session
MIN_CHOICES = (("all", "All trades", 0.0), ("100", "At least Rp 100 million", 100e6), ("500", "At least Rp 500 million", 500e6))
SIDES = (("", "Both sides"), ("B", "Buy-labelled"), ("S", "Sell-labelled"))


# ---- input cleaning -----------------------------------------------------------------------------------------------------------------

def clean_after(raw) -> int:
    """The newest row id the page already has. Anything else is 0 (= the newest rows)."""
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 0
    return n if 0 < n < 2**62 else 0


def clean_min(raw) -> str:
    k = (raw or "").strip().lower()
    return k if k in {c[0] for c in MIN_CHOICES} else "all"


def min_value(key: str) -> float:
    return next(c[2] for c in MIN_CHOICES if c[0] == key)


def clean_side(raw) -> str:
    s = (raw or "").strip().upper()
    return s if s in ("B", "S") else ""


def clean_limit(raw, default: int = FIRST_ROWS) -> int:
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return default
    return min(max(n, 1), MAX_ROWS)


clean_stock = clean_ticker


# ---- database (SELECT only) ---------------------------------------------------------------------------------------------------------

_COLS = "id, session_date, at, ticker, side, price, lots, value, big, recv_at"


def load(after: int, minimum: float, side: str, ticker: str | None, limit: int) -> dict:
    """The newest session's trades newest first, only those with id > `after`, at most `limit`. `last_id`/`updated` describe the table
    itself (not the filter), so the page can tell "nothing matches" from "nothing arrives"."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM trade_tape")
        day = cur.fetchone()[0]
        if day is None:
            return {"day": None, "rows": [], "last_id": 0, "updated": None}
        cur.execute("SELECT id, recv_at FROM trade_tape WHERE session_date = %s ORDER BY id DESC LIMIT 1", (day,))     # the newest row, off the primary key
        last_id, updated = cur.fetchone()
        where, args = ["session_date = %s", "id > %s"], [day, after]
        if minimum > 0:
            where.append("value >= %s")
            args.append(minimum)
        if side:
            where.append("side = %s")
            args.append(side)
        if ticker:
            where.append("ticker = %s")
            args.append(ticker)
        cur.execute(f"SELECT {_COLS} FROM trade_tape WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT %s", (*args, limit))
        rows = cur.fetchall()
    # the two statements may see different moments: the cursor must never be BEHIND a row that was returned, or the page would draw it twice
    return {"day": day, "rows": rows, "last_id": max([int(last_id or 0)] + [int(r[0]) for r in rows]), "updated": updated}


def load_big(day: date | None, ticker: str | None) -> dict:
    """The trades kept for good (`big`) of one session (None = the newest one that has any), newest first."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        if day is None:
            cur.execute("SELECT max(session_date) FROM trade_tape WHERE big")
            day = cur.fetchone()[0]
        if day is None:
            return {"day": None, "rows": [], "n": 0}
        args: list = [day]
        extra = ""
        if ticker:
            extra = " AND ticker = %s"
            args.append(ticker)
        cur.execute(f"SELECT count(*) FROM trade_tape WHERE big AND session_date = %s{extra}", tuple(args))
        n = cur.fetchone()[0]
        cur.execute(f"SELECT {_COLS} FROM trade_tape WHERE big AND session_date = %s{extra} ORDER BY id DESC LIMIT %s", (*args, BIG_ROWS))
        rows = cur.fetchall()
    return {"day": day, "rows": rows, "n": int(n)}


# ---- pure shaping ---------------------------------------------------------------------------------------------------------------------

def build_rows(rows: list[tuple]) -> list[dict]:
    """Database rows -> what the page draws (the API sends the same dicts)."""
    out = []
    for rid, _day, at, ticker, side, price, lots, value, big, _recv in rows:
        out.append({
            "id": int(rid), "at": at.strftime("%H:%M:%S"), "ticker": ticker, "side": "buy" if side == "B" else "sell",
            "price": fmt.price(float(price)), "lots": f"{float(lots):,.0f}", "value": idr_abs(float(value)), "big": bool(big),
        })
    return out


def freshness(day: date | None, updated: datetime | None, now: datetime) -> dict:
    """`delay` = seconds since the newest trade reached the table; live = today's session and it is recent. `now` must be timezone-aware."""
    if day is None or updated is None:
        return {"state": "none", "text": "No trade stored yet", "live": False, "delay": None}
    delay = max(0.0, (now - updated).total_seconds())
    if day != now.astimezone(WIB).date():
        return {"state": "past", "text": "Recorded session", "live": False, "delay": None}
    if delay <= LIVE_MAX_AGE_S:
        return {"state": "live", "text": "Live", "live": True, "delay": int(delay)}
    return {"state": "idle", "text": "No new trade (market closed, on a break, or the recorder is not running)", "live": False, "delay": int(delay)}


def build_api(raw: dict, now: datetime) -> dict:
    """The JSON the page polls: new rows (newest first), the id to ask after next time, and the freshness."""
    fresh = freshness(raw.get("day"), raw.get("updated"), now)
    return {"rows": build_rows(raw["rows"]), "last_id": raw["last_id"], "day": raw["day"].isoformat() if raw.get("day") else None,
            "live": fresh["live"], "state": fresh["state"], "text": fresh["text"], "delay": fresh["delay"]}


def build_view(raw: dict, big: dict, now: datetime, *, minimum: str, side: str, ticker: str | None, asked: date | None = None) -> dict:
    """The tape panels of `/running-trade`: the first rows drawn by the server, the controls, and the big trades of the session.

    `asked` = the session the visitor picked (None = the newest). The trade-by-trade list only exists for the newest session in the tape
    (ordinary trades are kept one hour), so when another session is asked for, the list is not filled with the newest session's trades
    under that date (audit 6 Dec 2026: `?day=2026-12-02` showed trades of 4 Dec): `other_day` is set, no rows, no polling, and the page
    points to the big trades, the only ones kept for that session."""
    api = build_api(raw, now)
    tape_day = raw.get("day")
    other = asked is not None and tape_day is not None and asked != tape_day
    fresh = {k: api[k] for k in ("state", "text", "live", "delay")}
    if other:
        fresh = {"state": "past", "text": "Recorded session", "live": False, "delay": None}
    return {
        "first": [] if other else api["rows"], "last_id": api["last_id"], "fresh": fresh,
        "tape_day": tape_day.isoformat() if tape_day else None, "other_day": asked.isoformat() if other else None,
        "mins": [{"key": k, "label": label, "on": k == minimum} for k, label, _v in MIN_CHOICES],
        "sides": [{"key": k, "label": label, "on": k == side} for k, label in SIDES],
        "min": minimum, "side": side, "ticker": ticker,
        "big": build_rows(big["rows"]), "big_day": big["day"].isoformat() if big.get("day") else None, "big_n": big.get("n", 0),
    }
