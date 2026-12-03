"""Top movers (`/movers`): the five daily market rankings people reach for first - top gainer, top loser, top value, top volume,
top frequency - ranked from the stored end-of-day stock summary (`price_bars`).

It is end of day, not live: the page prints the session it ranks. Nothing here is a signal, a pattern or a score; it is a plain
sort of the day's numbers, with two switches that stop one odd stock from filling the list:

  * Liquid only   - keep only stocks that traded more than Rp5 billion that day (the same line the evaluation uses), so a
                    Rp50 stock that moved 30% on a handful of trades does not top the gainers.
  * Regular board - subtract the negotiated / cash board (`nonreg_*`) from value, volume and frequency, so one block deal does
                    not make a stock the "top value" of the day. A missing negotiated figure counts as zero.

`load()` is the only part that touches the database (psycopg, SELECT only); everything else is pure and unit-tested.
"""

from __future__ import annotations

from datetime import date

from ..db import connect
from . import fmt

# (key, label, what it ranks) - the order of the pills.
BOARDS = (
    ("gainer", "Top gainer", "biggest rise against the previous close"),
    ("loser", "Top loser", "biggest fall against the previous close"),
    ("value", "Top value", "most rupiah traded"),
    ("volume", "Top volume", "most shares (lots) traded"),
    ("freq", "Top frequency", "most trades done"),
)
BOARD_KEYS = tuple(k for k, _l, _n in BOARDS)
DEFAULT_BOARD = "gainer"
LIMIT = 20                       # rows in the table
PREVIEW = 3                      # leaders shown per board in the summary strip
RECENT_SESSIONS = 30             # sessions offered in the date picker
LIQUID_VALUE_IDR = 5_000_000_000  # same line as engine.LIQUID_VALUE_IDR (a test guards it)

_NUMERIC = ("close", "prev", "volume", "value", "frequency", "nonreg_volume", "nonreg_value", "nonreg_frequency", "listed_shares")


def _f(v) -> float | None:
    return None if v is None else float(v)


def load(want: date | None = None) -> dict:
    """The sessions that have price bars (newest first), the session to rank (`want` if it is one of them, else the newest) and its rows."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT c.session_date FROM trading_calendar c "
            "WHERE EXISTS (SELECT 1 FROM price_bars p WHERE p.session_date = c.session_date) "
            "ORDER BY c.session_date DESC LIMIT %s",
            (RECENT_SESSIONS,),
        )
        days = [r[0] for r in cur.fetchall()]
        session = want if want in days else (days[0] if days else None)
        rows: list[dict] = []
        if session is not None:
            cur.execute(
                "SELECT ticker, close, prev, volume, value, frequency, nonreg_volume, nonreg_value, nonreg_frequency, listed_shares "
                "FROM price_bars WHERE session_date = %s AND close IS NOT NULL",
                (session,),
            )
            cols = [d[0] for d in cur.description]
            rows = [{c: (v if c == "ticker" else _f(v)) for c, v in zip(cols, r, strict=True)} for r in cur.fetchall()]
    return {"session_date": session, "days": days, "wanted": want, "rows": rows}


FEED_TOP = 10                    # rows per feed ranking
FEED_MCAP_ROWS = 20              # largest stocks by the feed's market cap


def load_feed_block(session: date | None) -> dict | None:
    """The feed block for the page, read on a connection of its own so `load()` stays exactly what it was (and the home page's tape never waits for it)."""
    if session is None:
        return None
    with connect() as conn, conn.cursor() as cur:
        return load_feed(cur, session)


def load_feed(cur, session: date) -> dict:
    """The arjum-feed tables for this page (market_cap_daily, feed_movers_daily, feed_screener_daily), each in its own SAVEPOINT so a table that
    does not exist yet only hides its block. The newest snapshot on or before the session is used; its own date is shown."""
    def attempt(name, work, default):
        try:
            cur.execute(f"SAVEPOINT {name}")
            out = work()
            cur.execute(f"RELEASE SAVEPOINT {name}")
            return out
        except Exception:  # noqa: BLE001
            cur.execute(f"ROLLBACK TO SAVEPOINT {name}")
            return default

    def mcap():
        cur.execute("SELECT max(session_date) FROM market_cap_daily WHERE session_date <= %s", (session,))
        day = cur.fetchone()[0]
        if day is None:
            return None, 0, []
        cur.execute("SELECT count(*) FROM market_cap_daily WHERE session_date = %s", (day,))
        total = cur.fetchone()[0]
        cur.execute("SELECT ticker, name, close, market_cap, listed_shares, turnover_ratio FROM market_cap_daily WHERE session_date = %s "
                    "AND market_cap IS NOT NULL ORDER BY market_cap DESC LIMIT %s", (day, FEED_MCAP_ROWS))
        return day, total, cur.fetchall()

    def movers():
        cur.execute("SELECT max(session_date) FROM feed_movers_daily WHERE session_date <= %s", (session,))
        day = cur.fetchone()[0]
        if day is None:
            return None, []
        cur.execute("SELECT category, list_name, rank, ticker, last_price, change_pct, value FROM feed_movers_daily WHERE session_date = %s "
                    "AND rank <= %s ORDER BY category, list_name, rank", (day, FEED_TOP))
        return day, cur.fetchall()

    def screener():
        cur.execute("SELECT max(session_date) FROM feed_screener_daily WHERE session_date <= %s", (session,))
        day = cur.fetchone()[0]
        if day is None:
            return None, []
        cur.execute("SELECT ticker, name FROM feed_screener_daily WHERE session_date = %s ORDER BY ticker", (day,))
        return day, cur.fetchall()

    mc_day, mc_total, mc_rows = attempt("fd_mc", mcap, (None, 0, []))
    mv_day, mv_rows = attempt("fd_mv", movers, (None, []))
    sc_day, sc_rows = attempt("fd_sc", screener, (None, []))
    return {"mcap_day": mc_day, "mcap_total": mc_total, "mcap": mc_rows, "movers_day": mv_day, "movers": mv_rows, "screener_day": sc_day, "screener": sc_rows}


def change(row: dict) -> float | None:
    """Fraction the close moved against the previous close; None when either is missing or the previous close is not positive."""
    close, prev = row.get("close"), row.get("prev")
    return (close / prev - 1) if close is not None and prev else None


def market_cap(row: dict) -> float | None:
    """Close x listed shares, from the same stored stock summary (it matches the feed's /api/market-cap to the share). None when
    either is missing or not positive."""
    close, shares = row.get("close"), row.get("listed_shares")
    return close * shares if close and shares and close > 0 and shares > 0 else None


def _traded(row: dict, regular: bool) -> dict:
    """Value, volume and frequency of the row, all boards or the regular board only (never below zero)."""
    out = {}
    for key, nonreg in (("value", "nonreg_value"), ("volume", "nonreg_volume"), ("frequency", "nonreg_frequency")):
        v = row.get(key)
        if v is not None and regular:
            v = max(v - (row.get(nonreg) or 0.0), 0.0)
        out[key] = v
    return out


def _metric(board: str, row: dict, traded: dict) -> float | None:
    if board in ("gainer", "loser"):
        return change(row)
    return traded[{"value": "value", "volume": "volume", "freq": "frequency"}[board]]


def rank(rows: list[dict], board: str, *, liquid: bool = False, regular: bool = False, limit: int = LIMIT) -> list[dict]:
    """The top `limit` rows of one board. Gainers must be up and losers down (a day with three risers lists three); the other
    boards need a positive figure. Ties break by ticker so the order never flips between loads."""
    if board not in BOARD_KEYS:
        board = DEFAULT_BOARD
    scored = []
    for r in rows:
        t = _traded(r, regular)
        if liquid and (t["value"] or 0.0) <= LIQUID_VALUE_IDR:
            continue
        m = _metric(board, r, t)
        if m is None or (board == "gainer" and m <= 0) or (board == "loser" and m >= 0) or (board in ("value", "volume", "freq") and m <= 0):
            continue
        scored.append((m, r, t))
    scored.sort(key=lambda s: (s[0] if board == "loser" else -s[0], s[1]["ticker"]))
    top = scored[:limit]
    lead = abs(top[0][0]) if top else 0.0
    out = []
    for i, (m, r, t) in enumerate(top, 1):
        ch = change(r)
        cap = market_cap(r)
        out.append({
            "rank": i, "ticker": r["ticker"], "price": fmt.price(r.get("close")), "chg": fmt.cell(ch, 2),
            "value": _money(t["value"]), "lots": _int(None if t["volume"] is None else t["volume"] / 100),
            "freq": _int(t["frequency"]), "metric": m,
            "mcap": _money(cap), "turn": "n/a" if not cap or t["value"] is None else fmt.pct_plain(t["value"] / cap, 2),
            "bar": round(100 * abs(m) / lead) if lead else 0,                   # the leader fills the bar
        })
    return out


def _money(x: float | None) -> str:
    return "n/a" if x is None else fmt.idr(x).lstrip("+")


def _int(x: float | None) -> str:
    return "n/a" if x is None else f"{x:,.0f}"


def _href(board: str, liquid: bool, regular: bool, session: date | None, latest: date | None) -> str:
    q = [f"board={board}"]
    if liquid:
        q.append("liquid=1")
    if regular:
        q.append("reg=1")
    if session is not None and session != latest:
        q.append(f"date={session.isoformat()}")
    return "/movers?" + "&".join(q)


# Home-page tape (`tape()`): each board with the switch that keeps one odd stock off it, printed next to the board's name.
# Gainers/losers: liquid only (a Rp50 stock that moved 30% on a few trades is not news). Value/volume/frequency: regular board only
# (one negotiated block deal is not "the most traded").
TAPE_RULES = {"gainer": (True, False, "liquid"), "loser": (True, False, "liquid"),
              "value": (False, True, "regular board"), "volume": (False, True, "regular board"), "freq": (False, True, "regular board")}
TAPE_ICONS = {"gainer": "▲", "loser": "▼", "value": "Rp", "volume": "▤", "freq": "⇄"}
TAPE_PER_BOARD = 10


def _tape_metric(board: str, r: dict) -> str:
    return {"gainer": r["chg"]["t"], "loser": r["chg"]["t"], "value": f"Rp{r['value']}", "volume": f"{r['lots']} lot",
            "freq": f"{r['freq']}×"}[board]


def tape(raw: dict, per_board: int = TAPE_PER_BOARD) -> dict:
    """The home page's moving ticker tape and its five small cards, from the same stored end-of-day summary as /movers.
    Empty `boards` when there is no session yet. Every item links to its stock page; the change is always printed with its sign."""
    session = raw.get("session_date")
    rows = raw.get("rows") or []
    boards = []
    for key, label, note in BOARDS:
        liquid, regular, rule = TAPE_RULES[key]
        top = rank(rows, key, liquid=liquid, regular=regular, limit=per_board)
        if not top:
            continue
        boards.append({
            "key": key, "label": label, "note": note, "rule": rule, "icon": TAPE_ICONS[key],
            "href": _href(key, liquid, regular, None, None),
            # "entries", not "items": in a template `b.items` would be the dict's own .items method
            "entries": [{"ticker": r["ticker"], "chg": r["chg"], "metric": _tape_metric(key, r), "price": r["price"]} for r in top],
        })
    n = sum(len(b["entries"]) + 1 for b in boards)            # tape length in items (+1 per board label): sets the scroll speed
    return {"session_date": session, "boards": boards, "preview": PREVIEW, "seconds": max(30, round(n * 2.4))}


_FEED_LISTS = {("chg", "gainers"): "Top gainers", ("chg", "losers"): "Top losers", ("value", "top"): "Top value", ("lot", "top"): "Top volume (lots)",
               ("freq", "top"): "Top frequency"}
# feed_movers_daily stores one figure per row, the traded value, whatever the list was ranked by: on the volume and frequency lists the
# number on screen is therefore NOT the lots or the trades (3 Dec 2026 audit: "Top frequency … BBCA · 1.5T" read as 1.5T trades).
_FEED_RANKED_BY = {("lot", "top"): "lots", ("freq", "top"): "number of trades"}


def _feed_value(x: float | None) -> str:
    """Traded value with its unit always written: Rp1.5T, Rp76.7B, Rp15M, and Rp300,000 below a million (fmt.idr would print a bare 300000)."""
    if x is None:
        return "n/a"
    return f"Rp{x:,.0f}" if abs(x) < 1e6 else "Rp" + fmt.idr(x).lstrip("+")


def feed_view(feed: dict | None) -> dict | None:
    """The feed's own rankings, market cap table and screener codes, as the page shows them. None when none of the three is stored. Pure.
    The screener block carries codes and names only: the feed's own buckets, summaries and 'potential' are untested claims and are not shown."""
    if not feed:
        return None
    lists: dict = {}
    ranked_by: dict = {}
    for cat, name, rank_, ticker, price, chg, value in feed.get("movers") or []:
        title = _FEED_LISTS.get((cat, name)) or f"{cat} / {name}"
        if (cat, name) in _FEED_RANKED_BY:
            ranked_by[title] = _FEED_RANKED_BY[(cat, name)]
        lists.setdefault(title, []).append({"rank": rank_, "ticker": ticker, "price": _int(_f(price)),
                                            "chg": fmt.cell(None if chg is None else float(chg) / 100), "value": _feed_value(_f(value))})
    mcap = [{"rank": i, "ticker": t, "name": n or "", "close": _int(_f(c)), "market_cap": _money(_f(m)), "shares": _int(_f(sh)),
             "turn": "n/a" if tr is None else f"{float(tr) * 100:.3f}%"} for i, (t, n, c, m, sh, tr) in enumerate(feed.get("mcap") or [], start=1)]
    codes = [{"ticker": t, "name": n or ""} for t, n in feed.get("screener") or []]
    if not (lists or mcap or codes):
        return None
    return {"movers_day": feed["movers_day"].isoformat() if feed.get("movers_day") else None,
            "lists": [{"title": k, "rows": v, "ranked_by": ranked_by.get(k)} for k, v in lists.items()],
            "mcap_day": feed["mcap_day"].isoformat() if feed.get("mcap_day") else None, "mcap_total": feed.get("mcap_total") or 0, "mcap": mcap,
            "screener_day": feed["screener_day"].isoformat() if feed.get("screener_day") else None, "screener": codes}


def build_view(raw: dict, board: str = DEFAULT_BOARD, *, liquid: bool = False, regular: bool = False) -> dict:
    """Everything the template needs: the pills, the summary strip (leaders of every board), the table of the chosen board."""
    board = board if board in BOARD_KEYS else DEFAULT_BOARD
    session = raw.get("session_date")
    days = raw.get("days") or []
    latest = days[0] if days else None
    rows = raw.get("rows") or []
    pills = [{"key": k, "label": label, "title": note, "on": k == board,
              "href": _href(k, liquid, regular, session, latest)} for k, label, note in BOARDS]
    toggles = [
        {"label": "Liquid only", "on": liquid, "title": "Only stocks that traded more than Rp5 billion that day",
         "href": _href(board, not liquid, regular, session, latest)},
        {"label": "Regular board only", "on": regular, "title": "Leave out the negotiated board from value, volume and frequency",
         "href": _href(board, liquid, not regular, session, latest)},
    ]
    summary = [{"key": k, "label": label, "on": k == board, "href": _href(k, liquid, regular, session, latest),
                "leaders": [{"ticker": r["ticker"], "chg": r["chg"], "value": r["value"], "lots": r["lots"], "freq": r["freq"]}
                            for r in rank(rows, k, liquid=liquid, regular=regular, limit=PREVIEW)]}
               for k, label, _n in BOARDS]
    label, note = next((lb, n) for k, lb, n in BOARDS if k == board)
    notice = None
    wanted = raw.get("wanted")
    if wanted is not None and wanted != session:
        notice = f"{wanted} is not one of the last {RECENT_SESSIONS} sessions with price data, so the newest session is shown."
    return {
        "session_date": session, "latest": latest, "is_latest": session == latest, "board": board, "board_label": label, "board_note": note,
        "pills": pills, "toggles": toggles, "summary": summary, "rows": rank(rows, board, liquid=liquid, regular=regular),
        "n_stocks": len(rows), "liquid": liquid, "regular": regular, "notice": notice,
        "days": [{"iso": d.isoformat(), "on": d == session} for d in days],
        "feed": feed_view(raw.get("feed")),
    }
