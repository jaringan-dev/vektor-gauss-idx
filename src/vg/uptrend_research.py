"""Among stocks in an uptrend, do the screener's accumulation signs add anything? (`vg research-uptrend`; rules frozen in
PRAREGISTRASI-UJI-AKUMULASI-UPTREND-DRAF.md, commit 1a5d8a8)

Uptrend on day t (split-adjusted closes up to and including t): close > MA50, MA20 > MA50, and the 20-session return above the median of
that day's liquid stocks. Accumulation signs over the 5 sessions ending at t, read with the SCREENER's own functions so the test and the
"Accumulation signs agree" box cannot drift apart (`bpi_window.window_score`, `patterns.persistent_net_buyer` / `is_persistent`, the
thresholds of `evidence.read`): A-BPI (summed-ladder BPI >= +0.10), A-BUYER (window's top buyer among the day's top 3 on >= 3 sessions),
A-NET (a broker net buying on most sessions for a material share). Warnings (any one drops the stock-day): wash on day t, a crossing day,
selling concentrated over the window. HAKA and retail divergence are left out (no history before 2026).

Tags (one per stock-day, liquid stocks, all three signs known, no warning):

    UP-ACC   uptrend and >= 2 signs            UP-NONE  uptrend and 0 signs     (frozen primary: D_H = edge(UP-ACC) - edge(UP-NONE), H = 5 and 20)
    UP-ONE / UP-THREE    exactly 1 / all 3 signs (S1)     UP-S-BPI / UP-S-BUYER / UP-S-NET   that sign present, any count (S2)
    ALL-ACC / ALL-NONE   >= 2 / 0 signs with no uptrend condition (S4)              UP-BASE  every uptrend stock-day that qualifies (S5 join)

The measuring is `research.py` (entry at the VWAP of t+1, total return over the horizon, size x liquidity leave-out benchmark, sector +
momentum controls, per-signal costs); the paired block bootstrap by day, the dev / out-of-sample windows and the embargo are
`smc_research.diff_report`; Holm over the two primary out-of-sample p is `group_research.holm_adjusted`.

Implementation notes, so the frozen text and the code can be compared (none changes a rule):
  * The tag rows are built in Python (`build`) from stored rows and written to `uptrend_events` (rebuilt each run, like
    `pattern_events`), because the signs ARE the screener's Python functions. One row per (variant, horizon, day, stock, tag):
    rights / share-count exclusions depend on the horizon ([t - RIGHTS_BACK, t + H] sessions).
  * Windows are the market's sessions (`trading_calendar`), as on the screen; MA and the 20-session return use the stock's own bars.
    Liquid = the mean traded value of the stock's 20 previous bars >= research.LIQUID_VALUE_IDR, as in the broker-group test.
  * A sign is "known" exactly as in `evidence.read`: A-BPI and A-BUYER need the window's BPI (>= bpi_window.MIN_DAYS ladder sessions),
    A-NET needs at least one session with a broker table. Stock-days with an unknown sign are left out of every arm.
  * Wash on day t = `engine.is_wash` on that day's ladders read with `engine.scoring.bandar_power` (the engine's own rule).
  * Events from DATA_FROM (2023-01-02) to DATA_UNTIL (the freeze date, 2026-11-20); out of sample from 2026-01-02.
  * The secondary tests run at horizon 5 (the frozen text does not name a horizon for them). S6 reads gross ladders and nets from the
    complete table `broker_flows_full` (2026 only, all brokers instead of the top-25 ladders).
  * Sensitivity "signs over 10 sessions" scales the session counts of the signs by 10/5 (BPI and net need 8 sessions with data, net
    buying on >= 8, top buyer among the top 3 on >= 6); reported only, never chosen from.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from statistics import median

from . import group_research, research, smc_research
from .engine import is_wash
from .engine.scoring import bandar_power
from .web import bpi_window, evidence, patterns

RULES_COMMIT = "1a5d8a8"
RULES_FILE = "PRAREGISTRASI-UJI-AKUMULASI-UPTREND-DRAF.md"
SNAPSHOT_NAME = "uptrend_edge_research_v1"
FORWARD_SINCE = smc_research.FORWARD_SINCE            # 2026-01-02
DATA_FROM = smc_research.DATA_FROM                    # 2023-01-02
LOOKBACK_FROM = date(2022, 9, 1)                      # bars before DATA_FROM for MA50 and the 20-bar liquidity mean
DATA_UNTIL = date(2026, 11, 20)                       # the freeze date: no event after it
RIGHTS_BACK = smc_research.RIGHTS_BACK
HORIZONS = (5, 20)
ALPHA_FAMILY = 0.05
ACC_MIN = 2
LIQ_BARS = 20
PRIMARY = "primary"
FULL_VARIANT = "S6 complete table 2026"


@dataclass(frozen=True, slots=True)
class Variant:
    ma: tuple[int, int] = (20, 50)
    ret_cond: bool = True             # the 20-session return above the day's liquid median
    bpi_pts: float = evidence.BPI_PTS
    window: int = bpi_window.WINDOW
    full: bool = False                # read broker_flows_full instead of the ladders / broker_flows


VARIANTS = {
    PRIMARY: Variant(),
    "BPI line 0.05": Variant(bpi_pts=0.05),
    "BPI line 0.15": Variant(bpi_pts=0.15),
    "uptrend without the return condition": Variant(ret_cond=False),
    "MA 10/30": Variant(ma=(10, 30)),
    "signs over 10 sessions": Variant(window=10),
    FULL_VARIANT: Variant(full=True),
}
SENSITIVITY = ("BPI line 0.05", "BPI line 0.15", "uptrend without the return condition", "MA 10/30", "signs over 10 sessions")


# ---------------------------------------------------------------------------------------
# Pure pieces
# ---------------------------------------------------------------------------------------

def ma_condition(closes: list[float], short: int, long: int) -> bool | None:
    """close > MA(long) and MA(short) > MA(long), from the stock's closes up to and including t (oldest first). None = too few bars."""
    if len(closes) < long:
        return None
    ma_l = sum(closes[-long:]) / long
    ma_s = sum(closes[-short:]) / short
    return closes[-1] > ma_l and ma_s > ma_l


def ret20(closes: list[float]) -> float | None:
    """close_t / close_{t-20} - 1 from the stock's closes up to and including t."""
    if len(closes) < 21 or not closes[-21]:
        return None
    return closes[-1] / closes[-21] - 1


def liquid(values: list[float]) -> bool:
    """The mean traded value of the 20 bars BEFORE t (`values` = the stock's values up to and including t) >= the liquid line."""
    prev = values[-LIQ_BARS - 1:-1]
    return len(prev) == LIQ_BARS and sum(prev) / LIQ_BARS >= research.LIQUID_VALUE_IDR


def reading(win: bpi_window.WindowScore | None, net: patterns.NetBuyer | None, wash: bool, crossing: float | None,
            bpi_pts: float = evidence.BPI_PTS, scale: int = 1) -> dict:
    """The three historical signs and the warnings, with `evidence.read`'s rules (BPI line `bpi_pts`; `scale` multiplies the session
    counts for the 10-session sensitivity). {"signs": {"bpi", "buyer", "net"} -> bool | None, "warnings": [...], "known": bool, "n": int}."""
    bpi_known = win is not None and win.bpi3 is not None
    if net is not None and net.days_ok:
        persistent = (net.broker is not None and net.days_ok >= patterns.MIN_DAYS * scale and net.days >= patterns.NET_MIN_DAYS * scale
                      and net.net_val > 0 and net.share is not None and net.share >= patterns.NET_MIN_SHARE)
    else:
        persistent = None
    signs = {
        "bpi": (win.bpi3 >= bpi_pts) if bpi_known else None,
        "buyer": (win.top_buyer_days >= evidence.BUYER_DAYS * scale) if bpi_known else None,
        "net": persistent,
    }
    warnings = []
    if wash:
        warnings.append("wash")
    if crossing is not None and crossing >= patterns.CROSSING_SHARE:
        warnings.append("crossing")
    if bpi_known and win.bpi3 <= -bpi_pts:
        warnings.append("dist")
    known = all(v is not None for v in signs.values())
    return {"signs": signs, "warnings": warnings, "known": known, "n": sum(1 for v in signs.values() if v)}


def compact(r: dict) -> tuple:
    """A `reading` as (usable, n signs, bpi, buyer, net): usable = all three signs known and no warning. Small, for many stock-days."""
    s = r["signs"]
    return (r["known"] and not r["warnings"], r["n"], bool(s["bpi"]), bool(s["buyer"]), bool(s["net"]))


def tags_for(c: tuple, up: bool | None) -> list[str]:
    """The tags of one stock-day from its `compact` reading and its uptrend flag (None = unknown: no UP-* tag)."""
    usable, n, s_bpi, s_buyer, s_net = c
    if not usable:
        return []
    out = []
    if n >= ACC_MIN:
        out.append("ALL-ACC")
    if n == 0:
        out.append("ALL-NONE")
    if up:
        out.append("UP-BASE")
        out.append("UP-ACC" if n >= ACC_MIN else "UP-NONE" if n == 0 else "UP-ONE")
        if n == 3:
            out.append("UP-THREE")
        for present, tag in ((s_bpi, "UP-S-BPI"), (s_buyer, "UP-S-BUYER"), (s_net, "UP-S-NET")):
            if present:
                out.append(tag)
    return out


def excluded(i: int, ca_idx: list[int], horizon: int) -> bool:
    """A rights / share-count ex-date (as a calendar index) inside [i - RIGHTS_BACK, i + horizon]."""
    return any(i - RIGHTS_BACK <= c <= i + horizon for c in ca_idx)


def stock_days(cal: list[date], bars: list[tuple], ladders: dict, flows: dict, variants: dict[str, Variant],
               full_ladders: dict | None = None, full_flows: dict | None = None):
    """For ONE stock: yields (d, i_cal, r20, {variant: (ma_ok, reading)}) for each liquid day in [DATA_FROM, DATA_UNTIL].
    `cal`: market sessions oldest first; `bars`: (d, close_adj, value, nonreg) oldest first; `ladders`: {d: (buys, sells)} with
    (broker, gross value); `flows`: {d: {broker: net}}. Everything read for day t is on or before t."""
    pos = {d: k for k, d in enumerate(cal)}
    bar_of = {b[0]: b for b in bars}
    closes: list[float] = []
    values: list[float] = []
    for b in bars:
        d, close, value, nonreg = b
        closes.append(close)
        values.append(value or 0.0)
        if d < DATA_FROM or d > DATA_UNTIL or d not in pos or not liquid(values):
            continue
        i = pos[d]
        crossing = patterns.crossing_share(value, nonreg)
        out = {}
        for name, v in variants.items():
            if v.full and d < FORWARD_SINCE:
                continue
            lad, fl = (full_ladders or {}, full_flows or {}) if v.full else (ladders, flows)
            if v.full and d not in lad:
                continue
            window = cal[max(0, i - v.window + 1):i + 1]
            scale = max(1, v.window // bpi_window.WINDOW)
            win_days = {s: (lad[s][0], lad[s][1], (bar_of[s][2] if s in bar_of else None)) for s in window if s in lad}
            win = bpi_window.window_score(win_days, n_window=len(window), min_days=bpi_window.MIN_DAYS * scale)
            net = patterns.persistent_net_buyer({s: fl[s] for s in window if s in fl}, len(window),
                                                {s: (bar_of[s][2] or 0.0) for s in window if s in bar_of})
            wash = False
            if d in lad:
                bp = bandar_power(lad[d][0], lad[d][1], value)
                wash = bp is not None and is_wash(bp.bpi3, bp.overlap3)
            out[name] = (ma_condition(closes, *v.ma), compact(reading(win, net, wash, crossing, v.bpi_pts, scale)))
        yield d, i, ret20(closes), out


def day_medians(rows: list[tuple]) -> dict[date, float]:
    """{day: median 20-session return of that day's liquid stocks} from (d, r20) pairs (None left out)."""
    by: dict[date, list[float]] = defaultdict(list)
    for d, r in rows:
        if r is not None:
            by[d].append(r)
    return {d: median(v) for d, v in by.items()}


def event_rows(ticker: str, feats: list[tuple], medians: dict[date, float], ca_idx: list[int], variants: dict[str, Variant]):
    """(variant, horizon, d, ticker, tag) rows for one stock from its `stock_days` output and the day medians."""
    for d, i, r, per in feats:
        above = r is not None and d in medians and r > medians[d]
        for name, (ma_ok, rd) in per.items():
            v = variants[name]
            up = None if ma_ok is None or (v.ret_cond and r is None) else (ma_ok and (above if v.ret_cond else True))
            tags = tags_for(rd, up)
            if not tags:
                continue
            for h in HORIZONS:
                if excluded(i, ca_idx, h):
                    continue
                for tag in tags:
                    yield name, h, d, ticker, tag


def primary_verdict(rep: dict | None, oos_p_adj: float | None) -> dict:
    """The frozen decision rule for one horizon. `rep` = diff_report of UP-ACC vs UP-NONE; `oos_p_adj` = the Holm-adjusted one-sided p.

    signs_add  'supported'      dev interval of D above 0, out-of-sample D > 0 with Holm-adjusted p < 0.05, and every arm in both windows
                                has >= MIN_EFF_BLOCKS effective blocks (horizon 20 cannot reach that out of sample: at best 'partial')
               'not supported'  the dev interval of D contains 0 (or lies below it)
               'partial'        anything else; 'no data' when a window has no events
    worth_citing  only when 'supported' AND the lower bound of the UP-ACC arm's net edge in dev > HURDLE_NET AND its out-of-sample point > 0."""
    v = group_research.group_verdict(rep, oos_p_adj)
    return {"signs_add": v["entry_area"], "worth_citing": v["worth_displaying"], "reasons": v["reasons"]}


def primary_family(reports: dict[int, dict | None]) -> dict:
    """{horizon: {"report", "p_oos", "p_adj", "verdict"}} for the two frozen primary hypotheses, Holm over the out-of-sample one-sided p."""
    ps = [((reports.get(h) or {}).get("oos") or {}).get("d", {}).get("p") if reports.get(h) else None for h in HORIZONS]
    adj = group_research.holm_adjusted(ps)
    return {h: {"report": reports.get(h), "p_oos": p, "p_adj": a, "verdict": primary_verdict(reports.get(h), a)} for h, p, a in zip(HORIZONS, ps, adj)}


def evidence_note(payload: dict | None, computed=None) -> dict:
    """For the screener box: was the test run, and is a horizon 'worth citing'? Nothing passes: the box stays descriptive."""
    if not payload:
        return {"known": False, "passed": False}
    fam = payload.get("primary") or {}
    passed = [str(h) for h, x in fam.items() if (x.get("verdict") or {}).get("worth_citing") is True]
    when = computed.date().isoformat() if hasattr(computed, "date") else (str(computed)[:10] if computed else None)
    detail = {}
    for h, x in fam.items():
        d = ((((x.get("report") or {}).get("dev") or {}).get("d")) or {}).get("point")
        detail[str(h)] = {"signs_add": (x.get("verdict") or {}).get("signs_add"), "d_dev": None if d is None else f"{d * 100:+.2f}%"}
    return {"known": True, "passed": bool(passed), "horizons": passed, "tested_on": when, "commit": (payload.get("rules") or {}).get("commit"),
            "detail": detail}


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

CREATE_EVENTS = """CREATE UNLOGGED TABLE IF NOT EXISTS uptrend_events (
    variant TEXT NOT NULL, h SMALLINT NOT NULL, session_date DATE NOT NULL, ticker TEXT NOT NULL, tag TEXT NOT NULL,
    PRIMARY KEY (variant, h, session_date, ticker, tag))"""


def source(horizon: int, variant: str = PRIMARY) -> str:
    """The rows research.py reads instead of the tag rows: (session_date, ticker, tag, ret2_h5) with the return over `horizon`."""
    if horizon not in HORIZONS or variant not in VARIANTS:
        raise ValueError("unknown horizon or variant")
    col = research.HORIZONS[horizon]
    name = variant.replace("'", "''")
    return f"""(
  SELECT e.session_date, e.ticker, e.tag, r.{col} AS ret2_h5
  FROM uptrend_events e JOIN ret2_daily r ON r.session_date = e.session_date AND r.ticker = e.ticker
  WHERE e.variant = '{name}' AND e.h = {int(horizon)} AND r.{col} IS NOT NULL
)"""


def group_source(horizon: int = 5) -> str:
    """S5: uptrend stock-days (UP-BASE, primary) on which foreign or local houses are the main buyer (`group_research`), as UP-GROUP,
    next to the primary rows (for UP-NONE)."""
    col = research.HORIZONS[horizon]
    return f"""(
  SELECT x.session_date, x.ticker, x.tag, r.{col} AS ret2_h5 FROM (
    SELECT DISTINCT u.session_date, u.ticker, 'UP-GROUP' AS tag
    FROM uptrend_events u JOIN ({group_research.signals_sql(horizon=horizon)}) g ON g.session_date = u.session_date AND g.ticker = u.ticker
    WHERE u.variant = '{PRIMARY}' AND u.h = {int(horizon)} AND u.tag = 'UP-BASE' AND g.tag IN ('F-MAIN', 'L-MAIN')
    UNION ALL
    SELECT session_date, ticker, tag FROM uptrend_events WHERE variant = '{PRIMARY}' AND h = {int(horizon)} AND tag = 'UP-NONE') x
  JOIN ret2_daily r ON r.session_date = x.session_date AND r.ticker = x.ticker
  WHERE r.{col} IS NOT NULL
)"""


def _f(v):
    return None if v is None else float(v)


def _grouped(cur):
    """Yields (ticker, rows) from a cursor ordered by ticker."""
    current, rows = None, []
    for row in cur:
        if row[0] != current:
            if current is not None:
                yield current, rows
            current, rows = row[0], []
        rows.append(row[1:])
    if current is not None:
        yield current, rows


class _Stream:
    """A server-side cursor ordered by ticker, read one ticker at a time in step with the others."""

    def __init__(self, it):
        self.it, self.head = it, next(it, None)

    def take(self, ticker: str) -> list:
        while self.head is not None and self.head[0] < ticker:
            self.head = next(self.it, None)
        if self.head is not None and self.head[0] == ticker:
            rows = self.head[1]
            self.head = next(self.it, None)
            return rows
        return []


def build(variants: dict[str, Variant] | None = None) -> dict:
    """Rebuild `uptrend_events` from stored rows. Returns {variant: {horizon: {tag: count}}} (counts only, no return is read)."""
    from .db import connect

    variants = variants or VARIANTS
    feats: dict[str, list] = {}
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT session_date FROM trading_calendar WHERE session_date BETWEEN %s AND %s ORDER BY session_date",
                        (LOOKBACK_FROM, DATA_UNTIL))
            cal = [r[0] for r in cur.fetchall()]
            pos = {d: k for k, d in enumerate(cal)}
            cur.execute("SELECT ticker, ex_date FROM corp_actions WHERE type IN ('rights', 'share_count_change') AND ex_date >= %s",
                        (LOOKBACK_FROM,))
            ca: dict[str, list[int]] = defaultdict(list)
            for t, ex in cur.fetchall():
                k = next((pos[d] for d in cal if d >= ex), None)
                if k is not None:
                    ca[t].append(k)
        cb = conn.cursor(name="up_bars")
        cb.itersize = 50_000
        cb.execute("SELECT p.ticker, p.session_date, a.close_adj, p.value, p.nonreg_value FROM price_bars p "
                   "JOIN price_bars_adj a ON a.session_date = p.session_date AND a.ticker = p.ticker "
                   "WHERE p.session_date BETWEEN %s AND %s AND p.close > 0 ORDER BY p.ticker COLLATE \"C\", p.session_date", (LOOKBACK_FROM, DATA_UNTIL))
        cl = conn.cursor(name="up_levels")
        cl.itersize = 100_000
        cl.execute("SELECT ticker, session_date, side, broker_code, val FROM broker_levels WHERE session_date BETWEEN %s AND %s "
                   "ORDER BY ticker COLLATE \"C\", session_date", (LOOKBACK_FROM, DATA_UNTIL))
        cf = conn.cursor(name="up_flows")
        cf.itersize = 100_000
        cf.execute("SELECT ticker, session_date, broker_code, sum(net_val) FROM broker_flows WHERE session_date BETWEEN %s AND %s "
                   "GROUP BY 1, 2, 3 ORDER BY ticker COLLATE \"C\", session_date", (LOOKBACK_FROM, DATA_UNTIL))
        full = any(v.full for v in variants.values())
        sl, sf = _Stream(_grouped(cl)), _Stream(_grouped(cf))
        sx = None
        if full:
            cx = conn.cursor(name="up_full")
            cx.itersize = 100_000
            cx.execute("SELECT ticker, session_date, broker_code, buy_val, sell_val FROM broker_flows_full WHERE session_date BETWEEN %s AND %s "
                       "ORDER BY ticker COLLATE \"C\", session_date", (FORWARD_SINCE, DATA_UNTIL))
            sx = _Stream(_grouped(cx))
        for ticker, brows in _grouped(cb):
            bars = [(d, _f(c), _f(v), _f(nr)) for d, c, v, nr in brows if c]
            ladders: dict[date, tuple[list, list]] = defaultdict(lambda: ([], []))
            for d, side, code, val in sl.take(ticker):
                ladders[d][0 if side == "B" else 1].append((code, _f(val)))
            flows: dict[date, dict[str, float]] = defaultdict(dict)
            for d, code, net in sf.take(ticker):
                flows[d][code] = _f(net) or 0.0
            fl_lad: dict[date, tuple[list, list]] = defaultdict(lambda: ([], []))
            fl_net: dict[date, dict[str, float]] = defaultdict(dict)
            if sx is not None:
                for d, code, bv, sv in sx.take(ticker):
                    bv, sv = _f(bv) or 0.0, _f(sv) or 0.0
                    if bv > 0:
                        fl_lad[d][0].append((code, bv))
                    if sv > 0:
                        fl_lad[d][1].append((code, sv))
                    fl_net[d][code] = bv - sv
            f = list(stock_days(cal, bars, dict(ladders), dict(flows), variants, dict(fl_lad), dict(fl_net)))
            if f:
                feats[ticker] = f
        conn.rollback()                      # close the server-side cursors' transaction before writing
        medians = day_medians([(d, r) for f in feats.values() for d, _i, r, _p in f])
        counts: dict[str, dict[int, dict[str, int]]] = {n: {h: defaultdict(int) for h in HORIZONS} for n in variants}
        with conn.cursor() as cur:
            cur.execute(CREATE_EVENTS)
            cur.execute("TRUNCATE uptrend_events")
            with cur.copy("COPY uptrend_events (variant, h, session_date, ticker, tag) FROM STDIN") as cp:
                for ticker, f in feats.items():
                    for row in event_rows(ticker, f, medians, ca.get(ticker, []), variants):
                        cp.write_row(row)
                        counts[row[0]][row[1]][row[4]] += 1
    return {n: {h: dict(c) for h, c in hs.items()} for n, hs in counts.items()}


def _diff(days, per, a, b, h, reps):
    return smc_research.diff_report(days, per, a, b, forward_since=FORWARD_SINCE, embargo=research.embargo_for(h), block=research.block_for(h), reps=reps)


def run(reps: int = research.REPS, *, sensitivity: bool = False, rebuild: bool = True) -> dict:
    """Build the tag rows (unless `rebuild` is False), then the primary pair at both horizons, the secondary tests and (optional)
    the sensitivity variants. Reads stored rows only; writes only `uptrend_events`."""
    from .research import arrays, load_series

    counts = build() if rebuild else None
    reports, tags = {}, {}
    per5 = days5 = None
    for h in HORIZONS:
        if h == 5:
            calendar, rows, index_close, pieces = load_series(source(h), with_cluster=True, horizon=h)
        else:
            (calendar, rows, index_close), pieces = load_series(source(h), with_cluster=False, horizon=h), {}
        days, per = arrays(calendar, rows, scope="all")
        tags[h] = research.analyze(days, per, index_close, reps=reps, cluster=pieces.get("all") if h == 5 else None,
                                   block=research.block_for(h), embargo=research.embargo_for(h))
        reports[h] = _diff(days, per, "UP-ACC", "UP-NONE", h, reps)
        if h == 5:
            days5, per5 = days, per
    primary = primary_family(reports)

    sec: dict[str, dict | None] = {}
    for a in ("UP-ONE", "UP-THREE"):
        sec[f"S1 {a} vs UP-NONE"] = _diff(days5, per5, a, "UP-NONE", 5, reps)
    for a in ("UP-S-BPI", "UP-S-BUYER", "UP-S-NET"):
        sec[f"S2 {a} vs UP-NONE"] = _diff(days5, per5, a, "UP-NONE", 5, reps)
    sec["S4 ALL-ACC vs ALL-NONE (no uptrend condition)"] = _diff(days5, per5, "ALL-ACC", "ALL-NONE", 5, reps)
    cg, rg, _ = load_series(group_source(5), with_cluster=False, horizon=5)
    dg, pg = arrays(cg, rg, scope="all")
    sec["S5 UP-GROUP (foreign or local main buyer) vs UP-NONE"] = _diff(dg, pg, "UP-GROUP", "UP-NONE", 5, reps)
    cx, rx, _ = load_series(source(5, FULL_VARIANT), with_cluster=False, horizon=5, data_since=FORWARD_SINCE)
    dx, px = arrays(cx, rx, scope="all")
    sec["S6 UP-ACC vs UP-NONE, 2026 complete table"] = _diff(dx, px, "UP-ACC", "UP-NONE", 5, reps)
    singles = {}
    for tag in ("UP-ACC", "UP-NONE"):
        s = smc_research.net_series(per5, tag)
        singles[f"S3 {tag} arm alone (net vs benchmark)"] = smc_research._arm(s[0], s[1], research.block_for(5), reps) if s else None  # noqa: SLF001
    rows_sec = group_research.secondary_rows(sec, singles)

    result = {"rules": {"file": RULES_FILE, "commit": RULES_COMMIT}, "window": [days5[0].isoformat(), days5[-1].isoformat()] if days5 else None,
              "forward_since": FORWARD_SINCE.isoformat(), "data_until": DATA_UNTIL.isoformat(),
              "params": {"reps": reps, "horizons": list(HORIZONS), "hurdle_net": research.HURDLE_NET, "min_eff_blocks": research.MIN_EFF_BLOCKS,
                         "alpha_family": ALPHA_FAMILY, "q_max": research.Q_MAX, "acc_min": ACC_MIN, "bpi_pts": evidence.BPI_PTS,
                         "buyer_days": evidence.BUYER_DAYS, "ma": [20, 50]},
              "counts": counts, "primary": {str(h): v for h, v in primary.items()}, "secondary": rows_sec,
              "tags": {str(h): v for h, v in tags.items()}}
    if sensitivity:
        result["sensitivity"] = {}
        for name in SENSITIVITY:
            cal, rws, _ = load_series(source(5, name), with_cluster=False, horizon=5)
            d, p = arrays(cal, rws, scope="all")
            result["sensitivity"][name] = _diff(d, p, "UP-ACC", "UP-NONE", 5, reps)
    return result


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload, default=str)))


def format_counts(counts: dict) -> str:
    """Pure. Rows per arm (no return) for the check allowed before the run."""
    out = ["Rows per arm (no return read):"]
    for name, hs in counts.items():
        for h, c in hs.items():
            out.append(f"  {name:<40} h{h:<3} " + "  ".join(f"{t}={n}" for t, n in sorted(c.items())))
    return "\n".join(out)


def format_text(result: dict) -> str:
    """Pure. The result as plain text; only numbers that are in `result`."""
    _iv = smc_research._iv      # noqa: SLF001 - the same number format as the SMC report
    out = [f"Uptrend x accumulation signs (rules {result['rules']['file']} @ {result['rules']['commit']}; window {result['window'][0]}..{result['window'][1]}; "
           f"out of sample from {result['forward_since']}; events up to {result['data_until']})", "",
           "PRIMARY (Holm over the two out-of-sample p): D = edge(uptrend, >= 2 signs) - edge(uptrend, 0 signs)"]
    for h in (str(x) for x in HORIZONS):
        x = result["primary"][h]
        rep = x["report"]
        out.append(f"  horizon {h} sessions")
        if rep:
            for w in ("dev", "oos", "full"):
                r = rep[w]
                out.append(f"    {w:4s} ACC n={r['a']['n']:>6} {_iv(r['a'])} | NONE n={r['b']['n']:>6} {_iv(r['b'])} | D {_iv(r['d'])}"
                           f"  p={r['d']['p'] if r['d']['p'] is None else round(r['d']['p'], 4)}  blocks {r['a']['eff_blocks']}/{r['b']['eff_blocks']}")
        v = x["verdict"]
        out.append(f"    Holm-adjusted out-of-sample p: {'n/a' if x['p_adj'] is None else round(x['p_adj'], 4)}; signs add: {v['signs_add']}; "
                   f"worth citing: {v['worth_citing']}" + (f" ({'; '.join(v['reasons'])})" if v["reasons"] else ""))
    out += ["", "SECONDARY (exploratory, horizon 5; BH q over these):"]
    for r in result["secondary"]:
        full = r.get("full") or {}
        body = _iv(full.get("d")) if r["kind"] == "diff" else _iv(full)
        out.append(f"  {r['name']:<52} {body}  q={'n/a' if r.get('q') is None else round(r['q'], 3)}")
    if result.get("sensitivity"):
        out += ["", "SENSITIVITY (primary pair, horizon 5, full window; reported, never chosen from):"]
        for name, rep in result["sensitivity"].items():
            out.append(f"  {name:<40} D {_iv(((rep or {}).get('full') or {}).get('d'))}")
    out.append("")
    out.append("Retrospective; says nothing about the future. The screener box stays descriptive unless a horizon is 'worth citing'.")
    return "\n".join(out)
