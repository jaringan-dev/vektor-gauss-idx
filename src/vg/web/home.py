"""Home screen: the interactive score screener (`/`).

One row per stock that has a pattern OR a Bandar Power Index on the latest signalled session, with the broker-scoring
numbers next to the price (BPI, how many houses sit on both sides, Aggressor Ratio) and the wash flag as a badge. Above it: one
market line (`today.market_sentences`), the eight short boxes and the watchlist's chips in the hero. (The "In several lists" table, added 22 Nov 2026, was taken off on 6 Dec 2026: its own note said the combinations were tested and not supported.)
Every stock shown above the table carries its
stored quadrant (`quadrant_map`).

`load()` is the only part that touches the database (psycopg, read-only, two or three small queries); `clean`, `apply`,
`build_view`, `chips`, `sort_link` and `query` are pure, so everything is unit-tested without Postgres. Filters, sorting and
page numbers are plain links with the state in the address (same approach as `listing.py` for `/screener`): bookmarkable,
back button works, no JavaScript needed.

No new methodology: every number already exists in `signal_components` / `signal_log` / `price_bars`.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlencode

from .. import ruleset, tradeflow
from ..engine import FREEZE_SINCE, is_wash
from . import (
    bpi_window,
    evidence,
    fmt,
    foreignflow,
    friction,
    glossary,
    listing,
    live_scores,
    patterns,
    retailflow,
    today,
    uptrend,
)

WASH_TAG = "AKUM-NETRAL-WASH"
# "Accumulation" = any pattern named *-AKUM / AKUM-*. The wash flag is excluded on purpose: its own description says
# it is NOT read as one hand accumulating, so it gets its own card instead of inflating this one. Derived from the
# glossary, so a newly documented AKUM pattern is counted without touching this file.
ACCUMULATION_TAGS = frozenset(
    t for t in glossary.TAGS if (t.startswith("AKUM-") or t.endswith("-AKUM")) and t != WASH_TAG
)

# The broker-scoring columns this screen reads. They are created by `vg init-db`; until it has run, each one is
# selected as NULL so the page still renders (everything shows N/A) instead of failing.
SCORE_COLS = ("bpi3", "bpi_overlap3", "aggr_haka_share", "aggr_ratio", "aggr_coverage", "retail_div_state")
CLUSTER_MAX = 5           # cards in each of the four clusters above the table
POPULAR_MAX = 6           # codes under the big search box: the watchlist first, then the session's most traded
NA = "N/A"
BAR_FULL = 0.5            # a BPI of +/-50 points fills the little bar; larger values are clipped

PER_PAGE = listing.PER_PAGE
# sort key -> (row field, natural first direction)
SORTS = {"ticker": ("ticker", "asc"), "price": ("price_raw", "desc"), "change": ("chg_raw", "desc"), "bpi": ("bpi_raw", "desc"),
         "bpi5d": ("bpi5d_raw", "desc"), "evidence": ("evidence_raw", "desc"), "overlap": ("overlap_raw", "desc"),
         "aggr": ("aggr_raw", "desc"), "signals": ("n_tags", "desc"), "cost": ("cost_raw", "asc"), "fbound": ("fb_share", "desc")}
# The quick pills, in the order they are drawn. `acc` stays a valid address (the Total-accumulation card links to it) but has no pill.
VIEWS = (("acc", "Accumulation"), ("agree", "Accumulation signs agree"), ("warn", "Warnings"), ("surge", "Volume surge"),
         ("net", "Broker net buy"), ("top", "Top Accumulation"), ("haka", "Haka Dominant"), ("wash", "Wash Alert"),
         ("uptrend", "Uptrend with accumulation signs"), ("fbound", "Foreign net buy (certain)"))
PILL_VIEWS = ("agree", "uptrend", "fbound", "warn", "top", "haka", "wash")
# Foreign broker-cohort net bounds (signal_components.bkr_foreign_net_lo/hi, broker_bounds.cohort_net_bounds): the stored ladders only show the
# top 25 houses a side, so the foreign houses' net is an interval. "Certain" = even its LOWER bound is a net buy; "narrow" = the interval is at
# most this share of the day's traded value wide, so the unseen houses could not have changed the picture much. Descriptive, not tested.
FOREIGN_NARROW = 0.10
HAKA_DOMINANT = 0.55      # buyers lifted the offer on at least 55% of the volume whose aggressor is known
AGGR_MIN_SHARE = 0.10     # show the Aggressor-ratio column only when at least 10% of the session's rows have order-flow data
DEFAULTS = {"q": "", "view": "", "liquid": 0, "wl": 0, "sort": "bpi", "dir": "desc", "page": 1}


# ---- database --------------------------------------------------------------------------------------------------

def load(session_date: date) -> dict:
    """Raw rows for `session_date`. READ-ONLY.

    `columns_present` is False when `vg init-db` has not created the scoring columns yet; `last_scored` is the newest
    session that has any BPI, looked up only when this session has none (so the page can say where the scores stop)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'signal_components' AND column_name = ANY(%s)",
            (list(SCORE_COLS),))
        have = {r[0] for r in cur.fetchall()}
        select = ", ".join(f"sc.{c}" if c in have else f"NULL AS {c}" for c in SCORE_COLS)      # names come from the constant above
        scored = "OR sc.bpi3 IS NOT NULL" if "bpi3" in have else ""
        cur.execute(
            f"""
            SELECT pb.ticker, pb.close, pb.prev, pb.value, sc.quadrant, {select}, sc.atr14, sc.bkr_foreign_net_lo, sc.bkr_foreign_net_hi, tg.tags
            FROM price_bars pb
            LEFT JOIN signal_components sc ON sc.session_date = pb.session_date AND sc.ticker = pb.ticker
            LEFT JOIN (SELECT ticker, string_agg(DISTINCT tag, ', ' ORDER BY tag) AS tags
                       FROM signal_log WHERE session_date = %(d)s GROUP BY ticker) tg ON tg.ticker = pb.ticker
            WHERE pb.session_date = %(d)s AND (tg.tags IS NOT NULL {scored})
            ORDER BY pb.ticker
            """,
            {"d": session_date})
        cols = [d[0] for d in cur.description]
        rows = [{k: (float(v) if isinstance(v, Decimal) else v) for k, v in zip(cols, r, strict=True)} for r in cur.fetchall()]
        last_scored = None
        stored_n = sum(r["bpi3"] is not None for r in rows)
        live_n = 0
        if "bpi3" in have and stored_n < len(rows):
            if not stored_n:
                cur.execute("SELECT max(session_date) FROM signal_components WHERE bpi3 IS NOT NULL")
                last_scored = cur.fetchone()[0]
            # Sessions the engine has not scored (the forward-test window) get the same numbers computed on the fly from the stored
            # broker ladders. Read-only; marked computed on the page. See live_scores.py for why they are not stored.
            live_n = live_scores.fill_rows(rows, live_scores.load_ladders(cur, session_date))
        # The five-session view of the same index (bpi_window.py): summed ladders, up days, the same top buyer, coverage. Read-only.
        windows = bpi_window.load(cur, session_date, [r["ticker"] for r in rows])
        pats = patterns.load(cur, session_date, [r["ticker"] for r in rows])      # badges: compression, persistent net buyer
        for r in rows:
            r["win"] = windows.get(r["ticker"])
            r["pat"] = pats.get(r["ticker"])
        # Retail flow over the last 15 sessions up to this one (retailflow.py). Last on this connection and on its own: a failure here
        # only empties the two retail boxes (and says why), never the screener.
        retail, retail_error = None, None
        try:
            retail = retailflow.load(cur, session_date)
        except Exception as exc:  # noqa: BLE001
            retail_error = type(exc).__name__
    # Foreign flow boxes (foreignflow.py), on their own connection: a failure here only empties those two boxes and says why.
    foreign, foreign_error = None, None
    try:
        with connect() as conn, conn.cursor() as cur:
            foreign = foreignflow.load(cur, session_date)
    except Exception as exc:  # noqa: BLE001
        foreign_error = type(exc).__name__
    # Uptrend flags for the "Uptrend with accumulation signs" filter (uptrend.py), on their own connection: a failure here only
    # empties that filter and says why.
    ups, uptrend_error = {}, None
    try:
        with connect() as conn, conn.cursor() as cur:
            ups = uptrend.load(cur, session_date)
    except Exception as exc:  # noqa: BLE001
        uptrend_error = type(exc).__name__
    for r in rows:
        r["up"] = ups.get(r["ticker"])
    # The market line (today.market_raw, the same numbers /today writes out), on its own connection: a failure only drops that line.
    market, market_error = None, None
    try:
        with connect() as conn, conn.cursor() as cur:
            market = today.market_raw(cur, session_date)
    except Exception as exc:  # noqa: BLE001
        market_error = type(exc).__name__
    return {"session_date": session_date, "rows": rows, "columns_present": "bpi3" in have, "last_scored": last_scored,
            "stored_n": stored_n, "live_n": live_n, "retail": retail, "retail_error": retail_error,
            "foreign": foreign, "foreign_error": foreign_error, "uptrend_error": uptrend_error,
            "market": market, "market_error": market_error}


# ---- view (pure) -----------------------------------------------------------------------------------------------

def _pts(x: float | None) -> dict:
    """A concentration index in [-1, 1] as percentage points of the day's traded value, with a sign (never colour alone)."""
    return {"t": f"{x * 100:+.1f} pts", "c": fmt.signcls(x)} if x is not None else {"t": NA, "c": ""}


def split_bar(haka: float | None) -> dict | None:
    """HAKA vs HAKI as two shares of the volume whose aggressor is known (they add up to 100%). None when there is no order-flow data."""
    if haka is None:
        return None
    h = max(0.0, min(1.0, float(haka)))
    return {"haka": round(h * 100), "haki": 100 - round(h * 100), "dominant": h >= HAKA_DOMINANT}


def win_cell(w) -> dict:
    """The five-session BPI cell: the number, then the evidence under it (up days, the same top buyer), or why there is no number."""
    if w is None:
        return {"bpi": _pts(None), "raw": None, "sub": f"no broker data in the last {bpi_window.WINDOW} sessions", "short": True,
                "confirmed": None, "title": ""}
    if w.bpi3 is None:
        return {"bpi": _pts(None), "raw": None, "sub": f"data on {w.days_ok} of {w.n_window} sessions", "short": True,
                "confirmed": None, "title": f"A {w.n_window}-session number needs broker data on at least {bpi_window.MIN_DAYS} of them."}
    sub = f"up {w.days_up}/{w.days_ok} · {w.top_buyer} top-3 {w.top_buyer_days}/{w.days_ok}"
    if w.days_ok < w.n_window:
        sub += f" · {w.days_ok} of {w.n_window} sessions"
    if w.n_crossing:
        sub += f" · {w.n_crossing} crossing day{'s' if w.n_crossing > 1 else ''}"
    title = (f"Summed over {w.days_ok} sessions. BPI was positive on {w.days_up} of them; the biggest buyer over the window, "
             f"{w.top_buyer}, was among the day's top 3 buyers on {w.top_buyer_days}. Same houses on both sides: {w.overlap3} of 3.")
    if w.n_crossing:
        title += (f" {w.n_crossing} of these sessions were mostly negotiated-market (block/crossing) trades; being large, they weigh "
                  "heavily in the sum.")
    return {"bpi": _pts(w.bpi3), "raw": w.bpi3, "sub": sub, "short": False, "confirmed": bpi_window.is_confirmed(w), "title": title}


def foreign_bound(lo: float | None, hi: float | None, value: float | None) -> dict | None:
    """The foreign houses' net as an interval [lo, hi] (rupiah) read against the day's traded value. None without bounds or value."""
    if lo is None or hi is None or not value or value <= 0:
        return None
    lo, hi = float(lo), float(hi)
    width = (hi - lo) / value
    mid = (lo + hi) / 2
    text = f"{fmt.signed(lo / value * 100, 1)}% .. {fmt.signed(hi / value * 100, 1)}%"
    return {"lo": lo, "hi": hi, "share": mid / value, "width": width, "narrow": width <= FOREIGN_NARROW,
            "certain_buy": lo > 0, "certain_sell": hi < 0, "t": text,
            "c": "pos" if lo > 0 else ("neg" if hi < 0 else ""),
            "title": (f"Foreign houses' net between {fmt.idr(lo)} and {fmt.idr(hi)} ({text} of the day's traded value); the interval is "
                      f"{width * 100:.1f}% of the value wide" + (" (narrow)." if width <= FOREIGN_NARROW else ".")
                      + " Only the top 25 houses a side are stored, so the rest is bounded, not known.")}


def sample_state(session_date: date) -> dict:
    """In-sample or forward: which part of the record a session's signals belong to (engine.FREEZE_SINCE)."""
    if session_date >= FREEZE_SINCE:
        return {"key": "forward", "word": "Forward period",
                "text": (f"Signals on sessions from {FREEZE_SINCE.isoformat()} are in the forward test: only their first-seen capture counts, "
                         "and no pattern has passed it yet.")}
    return {"key": "in-sample", "word": "In-sample",
            "text": f"Sessions before {FREEZE_SINCE.isoformat()} are the history the rules were built on: results there flatter a pattern."}


# FORWARD-REGISTER.md §5: the first forward evaluation needs 60 exchange sessions from the clock start, plus 5 more so the 5-session
# return of the last signal is settled. The date is counted from `tradeflow.NON_TRADING_DAYS`, not written by hand: 15 Feb 2027 from
# the 9 Nov clock (the register said "about 12 Feb" until 5 Dec 2026, before the 2027 exchange calendar was in the repo).
FORWARD_MIN_SESSIONS = 60
FORWARD_SETTLE_SESSIONS = 5


def nth_session(start: date, n: int, is_open=tradeflow.is_trading_day) -> date:
    """The n-th exchange session on or after `start` (n >= 1)."""
    d, seen = start, 0
    while True:
        if is_open(d):
            seen += 1
            if seen == n:
                return d
        d += timedelta(days=1)


def sessions_between(start: date, end: date, is_open=tradeflow.is_trading_day) -> int:
    """Exchange sessions from `start` to `end`, both included (0 when `end` is before `start`)."""
    n, d = 0, start
    while d <= end:
        n += is_open(d)
        d += timedelta(days=1)
    return n


def _clock(label: str, since: date, session_date: date, is_open) -> dict:
    done = min(sessions_between(since, session_date, is_open), FORWARD_MIN_SESSIONS)
    earliest = nth_session(since, FORWARD_MIN_SESSIONS + FORWARD_SETTLE_SESSIONS, is_open)
    return {"label": label, "since": since, "since_t": f"{since.day} {since:%b %Y}", "done": done, "need": FORWARD_MIN_SESSIONS,
            "pct": round(100 * done / FORWARD_MIN_SESSIONS), "earliest": earliest, "earliest_t": f"{earliest.day} {earliest:%b %Y}",
            # a year without the exchange's holiday list is counted as weekdays only: say so instead of printing a firm date
            "rough": not {since.year, earliest.year} <= tradeflow.CALENDAR_YEARS}


def forward_status(session_date: date, *, since: date = FREEZE_SINCE, restarts=ruleset.FORWARD_RESTARTS,
                   is_open=tradeflow.is_trading_day) -> dict:
    """Where the forward test stands on `session_date`: one clock from engine.FREEZE_SINCE, and one per in-place amendment in
    ruleset.FORWARD_RESTARTS (those tags count only from that version, so their clock started later). Counted on the exchange calendar."""
    clocks = [_clock("Patterns", since, session_date, is_open)]
    for version, tags in restarts:
        judged = [t for t in tags if t not in ruleset.VERDICT_RETIRED]   # a retired tag is judged nowhere: it has no clock to show
        if not judged:
            continue
        start = date.fromisoformat(version[:10])                    # versions are "YYYY-MM-DD.n"
        clocks.append(_clock(f"{len(judged)} patterns amended on {start.day} {start:%b %Y}", start, session_date, is_open))
    if len(clocks) > 1:
        clocks[0]["label"] = "Other patterns"
    return {"clocks": clocks, "earliest_t": clocks[0]["earliest_t"]}


def _row(r: dict, wl: set, held: set) -> dict:
    tags = glossary.split_tags(r.get("tags"))
    close, prev = r.get("close"), r.get("prev")
    chg = (close / prev - 1) if (close and prev) else None
    bpi, overlap, ratio, cov = r.get("bpi3"), r.get("bpi_overlap3"), r.get("aggr_ratio"), r.get("aggr_coverage")
    haka = r.get("aggr_haka_share")
    win = win_cell(r.get("win"))
    pat = r.get("pat") or {}
    ev = evidence.read(r.get("win"), pat.get("net"), haka=haka, retail_div=r.get("retail_div_state"), tags=tags,
                       crossing=pat.get("cross"))
    cost = friction.cell(friction.estimate(close, r.get("value"), r.get("atr14")))
    fb = foreign_bound(r.get("bkr_foreign_net_lo"), r.get("bkr_foreign_net_hi"), r.get("value"))
    return {
        "win": win, "bpi5d_raw": win["raw"], "badges": patterns.badges(r.get("pat")),
        # the badge facts as numbers (None when the badge is not drawn), for the Volume surge / Broker net buy boxes and views
        "surge_x": pat["surge"].x if pat.get("surge") is not None and patterns.is_surge(pat["surge"]) else None,
        "net": pat["net"] if pat.get("net") is not None and patterns.is_persistent(pat["net"]) else None,
        "net_share": pat["net"].share if pat.get("net") is not None and patterns.is_persistent(pat["net"]) else None,
        # sort: warnings last among the known, unknown always last (None); within a state more agreeing signs first
        "ev": ev, "evidence_raw": None if ev["state"] == "unknown" else (-1.0 if ev["warnings"] else ev["agree"] + ev["agree"] / 10 / max(ev["known"], 1)),
        "ticker": r["ticker"], "in_wl": r["ticker"] in wl, "held": r["ticker"] in held,
        "price": fmt.price(close), "chg": fmt.cell(chg, 1),
        "bpi_live": bool(r.get("bpi_live")),
        "bpi": _pts(bpi), "bpi_bar": 0 if bpi is None else round(min(abs(bpi), BAR_FULL) / BAR_FULL * 100),
        "bpi_heat": 0 if bpi is None else round(min(abs(bpi), BAR_FULL) / BAR_FULL, 2),      # 0..1: how strongly the cell is tinted
        "overlap": f"{overlap} of 3" if overlap is not None else NA,
        "aggr": f"{ratio:.2f}" if ratio is not None else NA,
        "haka": split_bar(haka),
        "aggr_note": f"{cov * 100:.0f}% of the volume was classified" if (ratio is not None and cov is not None) else "",
        "wash": WASH_TAG in tags,
        # the frozen UP-ACC reading of the uptrend test (uptrend.py); wash also from today's own numbers so computed sessions count it
        "up_acc": uptrend.is_up_acc(r.get("up"), r.get("win"), pat.get("net"), WASH_TAG in tags or is_wash(bpi, overlap),
                                    pat.get("cross")),
        "acc": any(t in ACCUMULATION_TAGS for t in tags),
        "acc_tags": [t for t in tags if t in ACCUMULATION_TAGS],
        "tag_list": [t for t in tags if t != WASH_TAG and t not in ACCUMULATION_TAGS],
        # raw values for server-side filtering and sorting
        "price_raw": close, "chg_raw": chg, "bpi_raw": bpi, "overlap_raw": overlap, "aggr_raw": ratio, "haka_raw": haka,
        "value_raw": r.get("value"), "n_tags": len(tags),
        "liquid": (r.get("value") or 0) > listing.LIQUID_VALUE_IDR,     # the engine's rule: MORE than Rp5B
        "cost": cost, "cost_raw": cost["raw"],
        "fb": fb, "fb_share": fb["share"] if fb else None, "fb_certain": bool(fb and fb["certain_buy"] and fb["narrow"]),
        "search": " ".join([r["ticker"], r.get("tags") or "", *[glossary.plain_tag(t) for t in tags],
                            glossary.quad_word(r.get("quadrant"))]).upper(),
    }


def eod_card(raw: dict, scored_today: bool) -> dict:
    """Where the end-of-day run stands: the newest session that has prices and signals, and the newest one that has broker scores.
    Three honest states: scored (this session has BPI), behind (an older session has scores), none (no session has any)."""
    sd = raw["session_date"]
    if not raw.get("columns_present", True):
        return {"state": "none", "t": NA, "word": "Not set up", "c": "", "sub": f"EOD session {sd}; the scoring columns are not in the database yet."}
    if scored_today and raw.get("live_n", 0) and not raw.get("stored_n", 0):
        last = raw.get("last_scored")
        return {"state": "computed", "t": sd.isoformat(), "word": "Computed", "c": "warnfg",
                "sub": f"EOD session {sd}: scores computed on the fly, not stored yet" + (f" (last stored: {last})." if last else ".")}
    if scored_today:
        return {"state": "scored", "t": sd.isoformat(), "word": "Scored", "c": "pos", "sub": f"EOD session {sd}: broker scores are in."}
    last = raw.get("last_scored")
    if last:
        gap = (sd - last).days
        return {"state": "behind", "t": last.isoformat(), "word": "Behind", "c": "warnfg",
                "sub": f"Newest EOD session is {sd}, {gap} day{'s' if gap != 1 else ''} after the last scored one."}
    return {"state": "none", "t": NA, "word": "No scores yet", "c": "", "sub": f"EOD session {sd}; no session has a broker score yet."}


# The four boxes above the table, in the order drawn (one per KPI tile above them): key, title, what the line under a ticker shows.
# The two retail-flow boxes after them come from retailflow.py (`v["retail"]`), not from these rows.
CLUSTERS = (("agree", "Accumulation signs agree"), ("warn", "Warnings"), ("surge", "Volume surge"), ("net", "Broker net buy"))


def clusters(rows: list[dict], n: int = CLUSTER_MAX) -> dict:
    """The four short lists above the table, each the top `n` of a filter the table can show in full (?view=<key>).
    Accumulation signs agree: more agreeing signs first, then the stronger five-session BPI. Warnings: the strongest five-session SELLING
    first, then by traded value. Volume surge: the biggest multiple of the usual value first. Broker net buy: the biggest net as a
    share of the stock's traded value first."""
    picks = {
        "agree": sorted((r for r in rows if r["ev"]["state"] == "agree"),
                        key=lambda r: (-r["ev"]["agree"], -(r["bpi5d_raw"] or 0), r["ticker"])),
        "warn": sorted((r for r in rows if r["ev"]["state"] == "warning"),
                       key=lambda r: (r["bpi5d_raw"] if r["bpi5d_raw"] is not None else 0, -(r["value_raw"] or 0), r["ticker"])),
        "surge": sorted((r for r in rows if r["surge_x"] is not None), key=lambda r: (-r["surge_x"], r["ticker"])),
        "net": sorted((r for r in rows if r["net_share"] is not None), key=lambda r: (-r["net_share"], r["ticker"])),
    }
    out: dict = {"order": CLUSTERS}
    for key, items in picks.items():
        out[key], out["n_" + key], out["all_" + key] = items[:n], len(items), items
    return out


def quadrant_map(raw_rows: list[dict], foreign_raw: dict | None) -> dict[str, dict]:
    """Pure. ticker -> {key, word, code}: the engine's stored quadrant for the session (signal_components.quadrant: 5-session price
    direction x 5-session foreign net). The foreign-flow rows cover every stock with a weekly foreign net (the quadrant needs one);
    the screener rows fill the rest. A description of two numbers, not a phase of a cycle (glossary q_*)."""
    out: dict[str, str] = {}
    for r in raw_rows or []:
        if r.get("quadrant"):
            out[r["ticker"]] = r["quadrant"]
    for r in (foreign_raw or {}).get("rows") or []:
        if r.get("quadrant"):
            out[r["ticker"]] = r["quadrant"]
    return {t: {"key": glossary.quad_key(q), "word": glossary.quad_word(q), "code": q} for t, q in out.items()
            if glossary.quad_key(q)}


def popular(rows: list[dict], watchlist=(), n: int = POPULAR_MAX) -> list[str]:
    """Pure. The codes under the search box on `/`: the user's watchlist in its own order, then the session's most traded stocks
    (traded value) until `n`, without repeats. A shortcut to open pages, not a selection."""
    out: list[str] = []
    for t in list(watchlist) + [r["ticker"] for r in sorted(rows, key=lambda r: -(r.get("value_raw") or 0))]:
        if t and t not in out:
            out.append(t)
        if len(out) >= n:
            break
    return out


def build_view(raw: dict, watchlist=(), holdings=()) -> dict:
    """Rows, the market line, the boxes, and an honest notice when the scores are missing for this session."""
    wl, held = set(watchlist), set(holdings)
    rows = [_row(r, wl, held) for r in raw["rows"]]
    scored = [r for r in rows if r["bpi_raw"] is not None]
    notice = None
    live_n, stored_n = raw.get("live_n", 0), raw.get("stored_n", len(scored) - raw.get("live_n", 0))
    if not raw.get("columns_present", True):
        notice = "The scoring columns are not in the database yet (they are created by vg init-db), so BPI and Aggressor Ratio show N/A."
    elif live_n and not stored_n:
        notice = (f"The engine has not stored scores for {raw['session_date']} yet, so BPI and the shared-houses count are computed on the fly from today's "
                  "broker table (marked computed). They are the same numbers the engine would store; nothing is written. The wash flag only appears once the engine has run.")
    elif not scored:
        last = raw.get("last_scored")
        notice = (f"BPI has not been computed for {raw['session_date']}; the newest scored session is {last}. "
                  "Run vg compute to fill it." if last else
                  f"BPI has not been computed for {raw['session_date']} (no session has a score yet). Run vg compute to fill it.")
    n_aggr = sum(r["haka_raw"] is not None for r in rows)
    cl = clusters(rows)
    quads = quadrant_map(raw["rows"], raw.get("foreign"))
    retail_full = retailflow.build(raw["retail"]) if raw.get("retail") else None
    market, cells, market_error = [], [], raw.get("market_error")
    if raw.get("market"):
        try:
            market = today.market_sentences(raw["market"])
            cells = today.market_cells(raw["market"])
        except (TypeError, IndexError, ValueError, AttributeError) as exc:     # malformed numbers: say so on the line, never break the page
            market, cells, market_error = [], [], type(exc).__name__
    return {
        "session_date": raw["session_date"], "rows": rows, "n_rows": len(rows), "notice": notice,
        "sample": sample_state(raw["session_date"]), "forward": forward_status(raw["session_date"]), "cost_order": f"Rp{friction.DEFAULT_ORDER_IDR / 1e6:,.0f} million",
        "n_fbound": sum(r["fb_certain"] for r in rows), "foreign_narrow": f"{FOREIGN_NARROW * 100:.0f}%",
        "clusters": cl, "tested_note": evidence.TESTED_NOTE,
        "market": market, "market_cells": cells, "market_error": market_error,
        "popular": popular(rows, watchlist),
        "eod": eod_card(raw, bool(scored)),
        "quad": quads,
        # A column that is N/A on (nearly) every row is noise: hide it and say why in the note under the table instead.
        "n_aggr": n_aggr, "show_aggr": bool(rows) and n_aggr / len(rows) >= AGGR_MIN_SHARE,
        "retail": retailflow.boxes(retail_full) if retail_full else None,
        "retail_error": raw.get("retail_error"),
        "retail_note": retailflow.TESTED_SHORT,
        "foreign": foreignflow.build(raw["foreign"]) if raw.get("foreign") else None,
        "foreign_error": raw.get("foreign_error"),
        "uptrend_error": raw.get("uptrend_error"),
    }


# ---- filter, sort, page ----------------------------------------------------------------------------------------

def clean(params: dict) -> dict:
    """Coerce untrusted query values into safe, known ones."""
    p = dict(DEFAULTS)
    p["q"] = str(params.get("q", ""))[:40].strip()
    p["view"] = params.get("view") if params.get("view") in {k for k, _ in VIEWS} else ""
    p["liquid"] = 1 if str(params.get("liquid", "0")) in ("1", "true", "True") else 0
    p["wl"] = 1 if str(params.get("wl", "0")) in ("1", "true", "True") else 0
    p["sort"] = params.get("sort") if params.get("sort") in SORTS else DEFAULTS["sort"]
    p["dir"] = params.get("dir") if params.get("dir") in ("asc", "desc") else SORTS[p["sort"]][1]
    try:
        p["page"] = max(1, int(params.get("page", 1)))
    except (TypeError, ValueError):
        p["page"] = 1
    return p


def apply(rows: list[dict], p: dict) -> list[dict]:
    out = rows
    if p["q"]:
        out = [r for r in out if p["q"].upper() in r["search"]]
    if p["view"] == "acc":
        out = [r for r in out if r["acc"]]
    elif p["view"] == "top":                                      # accumulation pattern, and not a negative BPI (an unscored stock stays, last)
        out = [r for r in out if r["acc"] and (r["bpi_raw"] is None or r["bpi_raw"] > 0)]
    elif p["view"] == "agree":
        out = [r for r in out if r["ev"]["state"] == "agree"]
    elif p["view"] == "warn":
        out = [r for r in out if r["ev"]["state"] == "warning"]
    elif p["view"] == "surge":
        out = [r for r in out if r["surge_x"] is not None]
    elif p["view"] == "net":
        out = [r for r in out if r["net_share"] is not None]
    elif p["view"] == "haka":
        out = [r for r in out if r["haka_raw"] is not None and r["haka_raw"] >= HAKA_DOMINANT]
    elif p["view"] == "wash":
        out = [r for r in out if r["wash"]]
    elif p["view"] == "uptrend":
        out = [r for r in out if r["up_acc"]]
    elif p["view"] == "fbound":
        out = [r for r in out if r["fb_certain"]]
    if p["liquid"]:
        out = [r for r in out if (r.get("value_raw") or 0) > listing.LIQUID_VALUE_IDR]
    if p["wl"]:
        out = [r for r in out if r["in_wl"] or r["held"]]
    field = SORTS[p["sort"]][0]
    known = [r for r in out if r.get(field) is not None]
    unknown = [r for r in out if r.get(field) is None]                      # N/A always sorts last, in either direction
    known.sort(key=lambda r: (r[field], r["ticker"]), reverse=(p["dir"] == "desc"))
    if p["sort"] == "ticker":
        known.sort(key=lambda r: r["ticker"], reverse=(p["dir"] == "desc"))
    return known + unknown


def query(p: dict, **over) -> str:
    """Query string for `p` with `over` applied; defaults are left out. Changing a filter returns to page 1."""
    q = dict(p)
    if any(k != "page" for k in over):
        q["page"] = 1
    q.update(over)
    items = {k: v for k, v in q.items() if v not in ("", 0) and not (k in DEFAULTS and v == DEFAULTS[k])}
    if q.get("sort") != DEFAULTS["sort"] or q.get("dir") != SORTS[q["sort"]][1]:
        items["sort"], items["dir"] = q["sort"], q["dir"]
    return "?" + urlencode(items) if items else "?"


def sort_link(p: dict, key: str) -> dict:
    """Header link: first click sorts in the column's natural direction, a second click reverses it."""
    if p["sort"] == key:
        return {"href": query(p, sort=key, dir="asc" if p["dir"] == "desc" else "desc"),
                "arrow": "▼" if p["dir"] == "desc" else "▲", "active": True}
    return {"href": query(p, sort=key, dir=SORTS[key][1]), "arrow": "", "active": False}


PILL_TITLES = {
    "All": "Every stock with a pattern or a score; clears the filters.",
    "Liquid Only": "Stocks that traded more than Rp5 billion on the day (about 200).",
    "Accumulation signs agree": "At least 3 accumulation signs agree and nothing warns against them. Not a tested signal.",
    "Warnings": "Wash, a crossing day, or selling concentrated over 5 sessions: read the broker numbers with care.",
    "Top Accumulation": "Stocks with an accumulation pattern and no negative BPI; stocks without a score come last.",
    "Haka Dominant": "Buyers lifted the offer on at least 55% of the volume whose aggressor is known (needs order-flow data).",
    "Uptrend with accumulation signs": uptrend.TITLE,
    "Wash Alert": "Concentrated buying, but the same houses also sell (AKUM-NETRAL-WASH).",
    "Foreign net buy (certain)": (f"Even the lower bound of the foreign houses' net is a net buy, and the interval is at most {FOREIGN_NARROW * 100:.0f}% "
                                  "of the day's traded value wide. A description of one session's flow, not a tested signal."),
    "My Watchlist": "Your watchlist and your holdings.",
}


def chips(p: dict) -> list[dict]:
    """The quick pills: All | Liquid Only | Top Accumulation | Haka Dominant | Wash Alert | My Watchlist. The three views are one
    single-choice group; Liquid Only and My Watchlist toggle on their own; All is lit when nothing is filtered."""
    labels = dict(VIEWS)
    out = [{"label": "All", "on": not any((p["view"], p["liquid"], p["wl"])), "href": query(p, view="", liquid=0, wl=0)},
           {"label": "Liquid Only", "on": bool(p["liquid"]), "href": query(p, liquid=0 if p["liquid"] else 1)}]
    for code in PILL_VIEWS:
        out.append({"label": labels[code], "on": p["view"] == code, "href": query(p, view="" if p["view"] == code else code)})
    out.append({"label": "My Watchlist", "on": bool(p["wl"]), "href": query(p, wl=0 if p["wl"] else 1)})
    for c in out:
        c["title"] = PILL_TITLES[c["label"]]
    return out
