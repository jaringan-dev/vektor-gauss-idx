"""The PRE-REGISTERED broker test (`vg research-broker`). Rules locked in CHECKPOINT.md on 8 Nov 2026, before any result was seen.

Do the broker readings the dashboard shows predict anything? Every liquid stock-day from 2023-01-02 on (the K7 broker history) is
marked with the labels below, using the very functions the screen uses (`web.patterns.persistent_net_buyer` / `is_persistent`), so
the test and the screen cannot drift apart. The events go to `broker_test_events` (rebuilt on every run) and are measured by
`research.py`: outcome v2, block bootstrap, size x liquidity neutral edge, per-signal costs (QTY Rp100M), half-year folds, BH q.

Labels (research labels, not tags; nothing here fires a signal):
    B-NETBUY          the 🏦 badge: one broker net buyer on >= 4 of 5 sessions, net >= 10% of traded value, >= 4 sessions with data
    B-BPI-TOP         5-session mean of the daily `bpi5` in the TOP quintile among liquid stocks that day
    B-BPI-BOTTOM      ... in the BOTTOM quintile (the mirror: must do worse if the story is true)
    B-NETBUY+BPI-TOP  both on the same day
Plus the engine's existing BROKER-* tags, as they are (rows from engine.EVAL_SOURCE, liquid scope, same window).

Deviation from the locked text, stated: the entry is the VWAP of t+1 (outcome v2), not the open of t+1 - IDX leaves `open` empty on
92-96% of bars before 2025 (decision 7 Nov 2026), so an open entry cannot be measured. The BPI mean needs >= MIN_DAYS (4) sessions
with a value, the same rule as the dashboard's 5-session BPI.

No look-ahead: a day's label uses broker tables and bpi5 up to and including that day; the return starts at the next session.

`netbuy_days`, `bpi_means`, `quintile_events` are pure; `build` / `run` / `diagnostic` touch the database.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date

from .web import patterns as P

START = date(2023, 1, 2)                 # first session of the K7 broker history
LIQUID_VALUE_IDR = 5_000_000_000         # engine / research liquid cut
WINDOW = P.WINDOW                        # 5 sessions
MIN_BPI_DAYS = P.MIN_DAYS                # 4
TAGS = ("B-NETBUY", "B-BPI-TOP", "B-BPI-BOTTOM", "B-NETBUY+BPI-TOP")


def _source() -> str:
    from .engine import EVAL_SOURCE

    return f"""(
    SELECT e.session_date, e.ticker, e.tag, r.r5 AS ret2_h5
    FROM broker_test_events e JOIN ret2_daily r USING (session_date, ticker)
    UNION ALL
    SELECT s.session_date, s.ticker, s.tag, s.ret2_h5
    FROM {EVAL_SOURCE} s
    WHERE s.tag LIKE 'BROKER-%%' AND s.session_date >= DATE '{START.isoformat()}'
)"""


def windows(calendar: list[date]) -> dict[date, list[date]]:
    """{session: the WINDOW calendar sessions ending at it} - the same window `patterns.load` reads (calendar, not the stock's bars)."""
    return {d: calendar[max(0, i + 1 - WINDOW):i + 1] for i, d in enumerate(calendar)}


def netbuy_days(flows: dict[date, dict[str, float]], values: dict[date, float], days: Iterable[date],
                win: dict[date, list[date]]) -> list[date]:
    """Days (of `days`) on which ONE ticker shows the 🏦 badge. `flows`: {session: {broker: net}} for sessions WITH a broker table."""
    out = []
    for d in days:
        w = win.get(d) or []
        sub = {s: flows[s] for s in w if s in flows}
        if P.is_persistent(P.persistent_net_buyer(sub, len(w), values)):
            out.append(d)
    return out


def bpi_means(bpi: dict[date, float], days: Iterable[date], win: dict[date, list[date]]) -> dict[date, float]:
    """{day: mean daily bpi5 over the window} for ONE ticker; only days with >= MIN_BPI_DAYS values in the window."""
    out = {}
    for d in days:
        vals = [bpi[s] for s in win.get(d) or [] if s in bpi]
        if len(vals) >= MIN_BPI_DAYS:
            out[d] = sum(vals) / len(vals)
    return out


def quintiles(scores: dict[str, float]) -> dict[str, int]:
    """{ticker: 1..5} by score (5 = highest) - like SQL ntile(5) over the day's liquid stocks; ties broken by ticker."""
    ranked = sorted(scores, key=lambda t: (scores[t], t))
    n = len(ranked)
    return {t: i * 5 // n + 1 for i, t in enumerate(ranked)}


def quintile_events(by_day: dict[date, dict[str, float]], netbuy: set[tuple[date, str]]) -> Iterable[tuple[date, str, str]]:
    """BPI top / bottom / combined labels from {day: {ticker: 5-session mean bpi5}} (liquid stocks only)."""
    for d, scores in by_day.items():
        if len(scores) < 5:
            continue                                  # a quintile of fewer than 5 stocks means nothing
        for t, q in quintiles(scores).items():
            if q == 5:
                yield d, t, "B-BPI-TOP"
                if (d, t) in netbuy:
                    yield d, t, "B-NETBUY+BPI-TOP"
            elif q == 1:
                yield d, t, "B-BPI-BOTTOM"


def _f(v):
    return None if v is None else float(v)


def _load(conn):
    """(calendar, liquid {ticker: {day: value}}, all values {ticker: {day: value}}). Values only from START minus a window."""
    with conn.cursor() as cur:
        cur.execute("SELECT session_date FROM trading_calendar WHERE session_date <= current_date ORDER BY session_date")
        cal_all = [r[0] for r in cur.fetchall()]
        first = max(0, next(i for i, d in enumerate(cal_all) if d >= START) - WINDOW)
        calendar = cal_all[first:]
        cur.execute("SELECT ticker, session_date, value FROM price_bars WHERE session_date >= %s AND value > 0", (calendar[0],))
        values: dict[str, dict[date, float]] = defaultdict(dict)
        for t, d, v in cur.fetchall():
            values[t][d] = float(v)
    liquid = {t: [d for d, v in vs.items() if d >= START and v >= LIQUID_VALUE_IDR] for t, vs in values.items()}
    return calendar, {t: sorted(ds) for t, ds in liquid.items() if ds}, values


def build() -> dict:
    """Rebuild `broker_test_events`. Returns counts per label."""
    from .db import connect

    out: list[tuple] = []
    with connect() as conn:
        calendar, liquid, values = _load(conn)
        win = windows(calendar)
        netbuy: set[tuple[date, str]] = set()
        # broker tables streamed per ticker (server-side cursor): ~15M rows, never all in memory
        with conn.cursor(name="bt_flows") as cur:
            cur.itersize = 100_000
            cur.execute("SELECT ticker, session_date, broker_code, sum(net_val) FROM broker_flows WHERE session_date >= %s "
                        "AND ticker = ANY(%s) GROUP BY 1, 2, 3 ORDER BY 1, 2", (calendar[0], list(liquid)))
            current, flows = None, defaultdict(dict)

            def flush():
                if current is not None:
                    for d in netbuy_days(flows, values.get(current, {}), liquid[current], win):
                        netbuy.add((d, current))

            for t, d, code, net in cur:
                if t != current:
                    flush()
                    current, flows = t, defaultdict(dict)
                flows[d][code] = _f(net) or 0.0
            flush()
        with conn.cursor() as cur:
            cur.execute("SELECT ticker, session_date, bpi5 FROM signal_components WHERE session_date >= %s AND bpi5 IS NOT NULL "
                        "AND ticker = ANY(%s)", (calendar[0], list(liquid)))
            bpi: dict[str, dict[date, float]] = defaultdict(dict)
            for t, d, b in cur.fetchall():
                bpi[t][d] = float(b)
        by_day: dict[date, dict[str, float]] = defaultdict(dict)
        for t, ds in liquid.items():
            for d, m in bpi_means(bpi.get(t, {}), ds, win).items():
                by_day[d][t] = m
        out.extend((d, t, "B-NETBUY") for d, t in netbuy)
        out.extend(quintile_events(by_day, netbuy))
        with conn.cursor() as cur:
            cur.execute("TRUNCATE broker_test_events")
            with cur.copy("COPY broker_test_events (session_date, ticker, tag) FROM STDIN") as cp:
                for row in out:
                    cp.write_row(row)
    counts = dict.fromkeys(TAGS, 0)
    for _d, _t, tag in out:
        counts[tag] += 1
    return counts


def run(*, reps: int = 2000, rebuild: bool = True) -> tuple[dict, dict | None]:
    """(research result over START.., event counts or None). Same shape as research.run's result."""
    from . import research

    counts = build() if rebuild else None
    calendar, rows, index_close = research.load_series(_source())
    result: dict = {"window": [START.isoformat(), calendar[-1].isoformat()], "forward_since": None, "results": {}}
    for scope in ("liquid", "all"):
        days, per = research.arrays(calendar, rows, scope=scope, since=START)
        result["results"][scope] = {"full": research.analyze(days, per, index_close, reps=reps)}
    return result, counts


DIAG_SQL = """
WITH m AS (                                   -- 5-session mean bpi5 per liquid stock-day, >= 4 sessions with a value
  SELECT sc.ticker, sc.session_date,
         avg(sc.bpi5) OVER w AS bpi_m, count(sc.bpi5) OVER w AS n_bpi
  FROM signal_components sc
  WHERE sc.session_date >= %(start)s::date - 10
  WINDOW w AS (PARTITION BY sc.ticker ORDER BY sc.session_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW)
), nb AS (
  SELECT session_date, ticker, count(DISTINCT broker_code) AS brokers FROM broker_flows
  WHERE session_date >= %(start)s GROUP BY 1, 2
), q AS (
  SELECT m.session_date, m.ticker, nb.brokers, p.value,
         ntile(5) OVER (PARTITION BY m.session_date ORDER BY m.bpi_m, m.ticker) AS bq,
         ntile(5) OVER (PARTITION BY m.session_date ORDER BY p.value, m.ticker) AS lq
  FROM m JOIN price_bars p USING (session_date, ticker)
  LEFT JOIN nb USING (session_date, ticker)
  WHERE m.session_date >= %(start)s AND m.n_bpi >= 4 AND m.bpi_m IS NOT NULL AND p.value >= %(liq)s
)
SELECT bq, lq, count(*), avg(brokers), percentile_cont(0.5) WITHIN GROUP (ORDER BY value) FROM q GROUP BY 1, 2 ORDER BY 1, 2
"""


def diagnostic() -> list[tuple]:
    """Pre-registered DIAGNOSTIC (not a pass criterion): BPI quintile x liquidity quintile among liquid stock-days -> (bq, lq, n,
    mean brokers active, median value). Does 'high BPI' just pick quieter stocks (fewer brokers -> higher concentration)?
    NOTE: the window here is the stock's own last 5 rows of signal_components, an approximation of the calendar window."""
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(DIAG_SQL, {"start": START, "liq": LIQUID_VALUE_IDR})
        return [(int(b), int(lq), int(n), _f(br), _f(v)) for b, lq, n, br, v in cur.fetchall()]


def format_diagnostic(rows: list[tuple]) -> str:
    cells = {(b, lq): (n, br, v) for b, lq, n, br, v in rows}
    lines = ["DIAGNOSTIC - share of each BPI quintile by liquidity quintile (row = BPI q, 1 = lowest; cols = liquidity q1 quiet .. q5 busy)",
             f"{'BPI q':>6} " + " ".join(f"{'L' + str(lq):>7}" for lq in range(1, 6)) + f" {'brokers':>8} {'med value':>11}"]
    for b in range(1, 6):
        tot = sum(cells.get((b, lq), (0, 0, 0))[0] for lq in range(1, 6)) or 1
        br_n = sum(cells[(b, lq)][0] * (cells[(b, lq)][1] or 0) for lq in range(1, 6) if (b, lq) in cells)
        vals = [cells[(b, lq)][2] for lq in range(1, 6) if (b, lq) in cells and cells[(b, lq)][2]]
        lines.append(f"{b:>6} " + " ".join(f"{cells.get((b, lq), (0,))[0] / tot * 100:6.1f}%" for lq in range(1, 6))
                     + f" {br_n / tot:8.1f} {('Rp%.1fB' % (sorted(vals)[len(vals) // 2] / 1e9)) if vals else '-':>11}")
    return "\n".join(lines)
