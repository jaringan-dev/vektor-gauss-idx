"""The "Today" page: what happened in the market, and which stocks are worth a look (RENCANA-ROMBAK-UI-v3 / UX review 4 Nov 2026).

The first screen used to be a statistics table. A person choosing stocks wants three things first: how the market did, how
THEIR stocks did, and which liquid stocks had the most unusual flow. Every shortlist here is built by a rule written on the page
(liquid stocks only, ranked by one named measure); none of it is a recommendation, and the page says that no pattern has been
proven yet. `load()` is the only DB part; `build_view()` is pure.
"""

from __future__ import annotations

from datetime import date, timedelta

from . import fmt
from .glossary import plain_tag, quad_key, quad_word

LIQUID_VALUE_IDR = 5_000_000_000
LIST_SIZE = 8
IHSG_LOOKBACK = 21        # sessions back for the "1 month" change of the Composite (21 trading days is about a month)
IHSG_SESSIONS = 5         # ... and for the "5 sessions" change
FOREIGN_SESSIONS = 5      # sessions summed for the market-wide foreign net on `/`
VALUE_SESSIONS = 20       # sessions before today that make the "usual" traded value
VALUE_MIN_SESSIONS = 10   # fewer than this and no comparison is drawn
VALUE_LOOKBACK_DAYS = 45  # calendar window that always holds VALUE_SESSIONS + 1 trading days, even over a long holiday


def _f(v):
    return None if v is None else float(v)


def market_raw(cur, session_date: date) -> dict:
    """The three market numbers behind `market_sentences` (index close, up/down/unchanged + value, foreign net). READ-ONLY.
    Shared by /today and the market line on `/`."""
    cur.execute("SELECT close, prev FROM index_bars WHERE index_code = 'COMPOSITE' AND session_date = %s", (session_date,))
    ihsg = cur.fetchone()
    # Only stocks that traded (value > 0), the same population /market counts, so both pages show the same up/down/unchanged.
    cur.execute(
        "SELECT count(*) FILTER (WHERE close > prev), count(*) FILTER (WHERE close < prev), count(*) FILTER (WHERE close = prev), "
        "sum(value) FROM price_bars WHERE session_date = %s AND prev > 0 AND close > 0 AND value > 0", (session_date,))
    breadth = cur.fetchone()
    cur.execute(
        "SELECT sum(sc.nff_d0), sum(sc.nff_d0) FILTER (WHERE pb.value >= %s) FROM signal_components sc "
        "JOIN price_bars pb ON pb.session_date = sc.session_date AND pb.ticker = sc.ticker "
        "WHERE sc.session_date = %s AND sc.nff_d0 IS NOT NULL", (LIQUID_VALUE_IDR, session_date))
    foreign = cur.fetchone()
    # Longer view for the Market summary on `/` (6 Dec 2026). All three read stored rows only, and all are dropped (empty) unless the newest row
    # is THIS session, so a gap in the index or price rows never compares today with a stale day.
    cur.execute("SELECT session_date, close FROM index_bars WHERE index_code = 'COMPOSITE' AND session_date <= %s AND close > 0 "
                "ORDER BY session_date DESC LIMIT %s", (session_date, IHSG_LOOKBACK + 1))
    ihsg_hist = _current_only(cur.fetchall(), session_date)
    cur.execute("SELECT session_date, sum(value) FROM price_bars WHERE session_date <= %s AND session_date > %s "
                "AND prev > 0 AND close > 0 AND value > 0 GROUP BY session_date ORDER BY session_date DESC LIMIT %s",
                (session_date, session_date - timedelta(days=VALUE_LOOKBACK_DAYS), VALUE_SESSIONS + 1))
    value_hist = _current_only(cur.fetchall(), session_date)
    # Net foreign over the last 5 sessions of the Composite's own calendar: the sum of each day's market-wide net (the same `nff_d0` sum as the
    # day cell). Not `nff_w1`: the engine's `nff_w1` is the 5 sessions BEFORE the day, today excluded.
    days5 = [d for d, _ in ihsg_hist[:FOREIGN_SESSIONS]]
    foreign_5d = None
    if len(days5) == FOREIGN_SESSIONS:
        cur.execute("SELECT count(DISTINCT session_date), sum(nff_d0) FROM signal_components WHERE session_date = ANY(%s) AND nff_d0 IS NOT NULL",
                    (days5,))
        foreign_5d = cur.fetchone()
    return {"ihsg": ihsg, "breadth": breadth, "foreign": foreign, "ihsg_hist": ihsg_hist, "value_hist": value_hist,
            "foreign_5d": foreign_5d}


def _current_only(rows, session_date: date) -> list:
    """`rows` (session_date, number), newest first, kept only when the newest one is `session_date` itself; else []."""
    rows = list(rows or [])
    return rows if rows and rows[0][0] == session_date else []


def load(session_date: date, watch: list[str]) -> dict:
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        mk = market_raw(cur, session_date)
        ihsg, breadth, foreign = mk["ihsg"], mk["breadth"], mk["foreign"]

        base = """
            SELECT pb.ticker, pb.close, pb.prev, pb.value, sc.nff_d0, sc.nff_w1, sc.quadrant, sc.foreign_consistency_10d,
                   sc.bkr_foreign_net_lo, sc.bkr_foreign_net_hi,
                   (SELECT count(*) FROM signal_log sl WHERE sl.session_date = pb.session_date AND sl.ticker = pb.ticker) AS n_tags
            FROM price_bars pb LEFT JOIN signal_components sc ON sc.session_date = pb.session_date AND sc.ticker = pb.ticker
            WHERE pb.session_date = %s
        """
        watch_rows = []
        if watch:
            cur.execute(base + " AND pb.ticker = ANY(%s)", (session_date, watch))
            by = {r[0]: r for r in cur.fetchall()}
            watch_rows = [by[t] for t in watch if t in by]
        liquid = base + " AND pb.value >= %s AND sc.nff_w1 IS NOT NULL ORDER BY sc.nff_w1 {order} LIMIT %s"
        cur.execute(liquid.format(order="DESC"), (session_date, LIQUID_VALUE_IDR, LIST_SIZE))
        inflow = cur.fetchall()
        cur.execute(liquid.format(order="ASC"), (session_date, LIQUID_VALUE_IDR, LIST_SIZE))
        outflow = cur.fetchall()
        certain = {}
        for tag in ("BROKER2-ASING-AKUM", "BROKER2-ASING-DIST"):
            cur.execute(base + " AND pb.ticker IN (SELECT ticker FROM signal_log WHERE session_date = %s AND tag = %s) "
                        "ORDER BY pb.value DESC NULLS LAST LIMIT %s", (session_date, session_date, tag, LIST_SIZE))
            certain[tag] = cur.fetchall()
            cur.execute("SELECT count(*) FROM signal_log WHERE session_date = %s AND tag = %s", (session_date, tag))
            certain[tag + ":n"] = cur.fetchone()[0]
    return {"session_date": session_date, "ihsg": ihsg, "breadth": breadth, "foreign": foreign, "watch": watch_rows,
            "inflow": inflow, "outflow": outflow, "certain": certain}


def _row(r) -> dict:
    tk, close, prev, value, d0, w1, quad, cons, lo, hi, n_tags = r
    close, prev, value = _f(close), _f(prev), _f(value)
    chg = (close / prev - 1) if (close and prev) else None
    bounds = None
    if lo is not None and hi is not None and value:
        bounds = f"{fmt.pct(_f(lo) / value, 1)} to {fmt.pct(_f(hi) / value, 1)}"
    return {"ticker": tk, "price": fmt.price(close), "chg": fmt.cell(chg, 1), "value": fmt.idr(value).lstrip("+"),
            "d0": fmt.idr(_f(d0)), "d0_c": fmt.signcls(_f(d0)), "w1": fmt.idr(_f(w1)), "w1_c": fmt.signcls(_f(w1)),
            "quad": quad, "quad_key": quad_key(quad), "quad_word": quad_word(quad),
            "cons": f"{int(cons)}/10" if cons is not None else "—", "n_tags": n_tags or 0, "bounds": bounds}


def market_sentences(raw: dict) -> list[str]:
    out = []
    ihsg = raw["ihsg"]
    if ihsg and ihsg[0] and ihsg[1]:
        c, p = float(ihsg[0]), float(ihsg[1])
        out.append(f"The Jakarta Composite closed at {c:,.0f}, {'up' if c >= p else 'down'} {abs(c / p - 1) * 100:.2f}%.")
    b = raw["breadth"]
    if b and b[0] is not None:
        out.append(f"{b[0]:,} stocks rose, {b[1]:,} fell and {b[2]:,} were unchanged; total traded value was {fmt.money_words(_f(b[3]))}.")
    fr = raw["foreign"]
    if fr and fr[0] is not None:
        side = "net buyers" if float(fr[0]) >= 0 else "net sellers"
        liquid = ""
        if fr[1] is not None:
            liquid = f" (in liquid stocks alone: {'net buyers' if float(fr[1]) >= 0 else 'net sellers'} of {fmt.money_words(_f(fr[1]))})"
        out.append(f"Foreign investors were {side} of {fmt.money_words(_f(fr[0]))} across the market{liquid}.")
    return out


def market_cells(raw: dict) -> list[dict]:
    """The same three numbers as `market_sentences`, as cells for the Market summary strip on `/`: index close and change, how many
    stocks rose / fell / did not move with the total value, and the market-wide foreign net. Pure; a missing number drops its cell."""
    out = []
    ihsg = raw.get("ihsg")
    if ihsg and ihsg[0] and ihsg[1]:
        c, p = float(ihsg[0]), float(ihsg[1])
        out.append({"label": "Jakarta Composite", "value": f"{c:,.0f}", "chip": fmt.pct(c / p - 1, 2), "c": fmt.signcls(c - p),
                    "subs": _ihsg_subs(raw.get("ihsg_hist")), "bar": None})
    b = raw.get("breadth")
    if b and b[0] is not None:
        out.append({"label": "Stocks up / down / flat", "value": f"{b[0]:,} / {b[1]:,} / {b[2]:,}",
                    "chip": fmt.money_words(_f(b[3])) + " traded" if b[3] is not None else "", "c": "", "subs": [], "bar": _breadth_bar(b)})
    fr = raw.get("foreign")
    if fr and fr[0] is not None:
        net = float(fr[0])
        out.append({"label": "Foreign net, market", "value": _signed_money(net),
                    "chip": "net buyers" if net >= 0 else "net sellers", "c": fmt.signcls(net),
                    "subs": _foreign_subs(raw.get("foreign_5d")), "bar": None})
    usual = _value_cell(raw.get("value_hist"))
    if usual:
        out.append(usual)
    return out


def _signed_money(x: float) -> str:
    return ("+" if x >= 0 else "−") + fmt.money_words(abs(x))


def _ihsg_subs(hist) -> list[dict]:
    """The Composite's change over 5 sessions and about a month, from `hist` = [(session_date, close)], newest first. A change whose base
    session is not in the list (a short history) is left out, never estimated."""
    subs = []
    if not hist or not hist[0][1]:
        return subs
    now = float(hist[0][1])
    for n, word in ((IHSG_SESSIONS, "5 sessions"), (IHSG_LOOKBACK, "1 month")):
        if len(hist) > n and hist[n][1]:
            chg = now / float(hist[n][1]) - 1
            subs.append({"t": f"{word} {fmt.pct(chg, 1)}", "c": fmt.signcls(chg),
                         "title": f"The close against the one {n} sessions back ({hist[n][0].isoformat()})."})
    return subs


def _breadth_bar(b) -> dict | None:
    """Up / down / unchanged as shares of the stocks that traded, for a three-part bar. None when nothing traded."""
    up, down, flat = (int(x or 0) for x in b[:3])
    n = up + down + flat
    if not n:
        return None
    return {"up": round(up / n * 100, 1), "down": round(down / n * 100, 1), "flat": round(flat / n * 100, 1),
            "label": f"{up:,} up ({up / n * 100:.0f}%), {down:,} down ({down / n * 100:.0f}%), {flat:,} unchanged ({flat / n * 100:.0f}%)"}


def _foreign_subs(five) -> list[dict]:
    """The market-wide foreign net summed over the last 5 sessions, from `five` = (sessions with data, sum). Left out unless all 5 have data."""
    if not five or five[1] is None or int(five[0] or 0) != FOREIGN_SESSIONS:
        return []
    net = float(five[1])
    return [{"t": f"{FOREIGN_SESSIONS} sessions {_signed_money(net)}", "c": fmt.signcls(net),
             "title": f"The day's market-wide foreign net added over the last {FOREIGN_SESSIONS} sessions."}]


def _value_cell(hist) -> dict | None:
    """Today's total traded value against the average of the sessions before it, from `hist` = [(session_date, value)], newest first.
    Needs VALUE_MIN_SESSIONS earlier sessions; otherwise no cell. Descriptive: a busy or quiet day, not a signal."""
    if not hist or not hist[0][1]:
        return None
    prior = [float(v) for _, v in hist[1:VALUE_SESSIONS + 1] if v]
    if len(prior) < VALUE_MIN_SESSIONS:
        return None
    avg = sum(prior) / len(prior)
    ratio = float(hist[0][1]) / avg
    return {"label": "Traded value vs usual", "value": f"{ratio:.2f}x", "c": "", "bar": None, "subs": [],
            "chip": f"average of {len(prior)} sessions: {fmt.money_words(avg)}"}


def build_view(raw: dict, track: dict | None = None) -> dict:
    """`track`: {"n": patterns tracked, "passed": ..., "probation": ..., "failing": ...} from the forward-test rows, or None."""
    return {
        "session_date": raw["session_date"].isoformat(), "market": market_sentences(raw),
        "watch": [_row(r) for r in raw["watch"]], "inflow": [_row(r) for r in raw["inflow"]], "outflow": [_row(r) for r in raw["outflow"]],
        "certain": {"buy": [_row(r) for r in raw["certain"].get("BROKER2-ASING-AKUM", [])], "buy_n": raw["certain"].get("BROKER2-ASING-AKUM:n", 0),
                    "sell": [_row(r) for r in raw["certain"].get("BROKER2-ASING-DIST", [])], "sell_n": raw["certain"].get("BROKER2-ASING-DIST:n", 0)},
        "track": track, "liquid_bn": LIQUID_VALUE_IDR // 1_000_000_000,
        "tag_name": {t: plain_tag(t) for t in ("BROKER2-ASING-AKUM", "BROKER2-ASING-DIST")},
    }
