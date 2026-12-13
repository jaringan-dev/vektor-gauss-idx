"""Does buyer concentration (BPI) add information over a technical state? (`vg research-ta-flow`; rules frozen in
PRAREGISTRASI-UJI-TEKNIKAL-FLOW-DRAF.md, commit 9b3a9d4)

The question: on stock-days with RSI 14 <= 30, do the days whose top-3 buyer concentration (`signal_components.bpi3`) is in the day's top
tertile beat the days that are not? The measuring is `research.py` unchanged (entry at the next session's VWAP, size x liquidity leave-out
benchmark, sector + momentum adjusted, winsorized, per-signal costs); the difference D between two tags and the frozen verdict rule are
`smc_research`'s (paired block bootstrap by day), reused, not rewritten.

Tags (a stock-day carries every tag whose condition it meets):

    TA-RSI30        RSI 14 <= 30                                    (S4: the state alone)
    TA-RSI30-BP     ... and B+ (bpi3 in the day's top tertile)       primary arm A
    TA-RSI30-NB     ... and not B+                                   primary arm B
    TA-RSI70-BM     RSI 14 >= 70 and B- (bottom tertile)             S2 mirror: D' = NM - BM
    TA-RSI70-NM     RSI 14 >= 70 and not B-
    TA-SQZ-FP       Bollinger width rank <= 0.20 and F+ (foreign)    S3
    TA-SQZ-NF       ... and not F+
    TA-BP-ONLY      B+ and not RSI 14 <= 30                          (S5: BPI alone)

How the frozen text is implemented (none of this changes a rule):
  * RSI 14 and the Bollinger width rank are computed in Python with `vg.technical` (the readable specification the rules name), over every
    stored traded session of the ticker (no start date: Wilder's smoothing starts at the first stored bar), split-adjusted. Only stock-days
    that could carry a tag in some variant (RSI <= 35 or >= 70, or rank <= 0.20) are sent to SQL, as a VALUES list; a day without a row is
    "no state". Sessions without trades never get a row (they are skipped, as the rules say).
  * Everything else is SQL in one subquery: the population (average traded value of the 20 traded sessions before t >= Rp5B, bpi3 present),
    the BPI and foreign tertiles by `ntile` over that population, the rights / share-count exclusion over [t - 20, t + H] sessions, and the
    observation-mode cut: the session t + H must be on or before 2026-11-06.
  * F+ uses the SMC flow ratio (`smc_features.flow_ratio`: 5-session foreign net volume / volume, all 5 sessions present), ranked within this
    test's population (which also requires bpi3), as the population line of the frozen text says.
  * "Net of costs and after the controls" is `fac - cost`, as in smc_research. Scope 'all' (the population is already liquid).
Stored rows only; temp tables dropped at commit; no feed call; signal_snapshot is never read.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import date

from . import research, smc_research, technical
from . import smc_features as sf

RULES_COMMIT = "9b3a9d4"
RULES_FILE = "PRAREGISTRASI-UJI-TEKNIKAL-FLOW-DRAF.md"
FORWARD_SINCE = date(2026, 1, 2)        # out of sample from here (development 2023-01-02 .. 2025-12-31)
DATA_FROM = date(2023, 1, 2)            # first session with bpi3
LAST_EXIT = date(2026, 11, 6)           # observation mode: the return window t + H ends on or before this session (FREEZE_SINCE = 2026-11-09)
RIGHTS_BACK = smc_research.RIGHTS_BACK
SNAPSHOT_NAME = "ta_flow_research_v1"

RSI_LOW, RSI_HIGH = 30.0, 70.0
SQUEEZE_RANK = 0.20
SQUEEZE_MIN_DEFINED = 60                # widths that must be defined in the 120-session window before a rank counts
BUCKETS = 3
# rows sent to SQL: wide enough for every sensitivity variant
SEND_RSI_LOW, SEND_SQUEEZE = 35.0, 0.20

PRIMARY = ("TA-RSI30-BP", "TA-RSI30-NB")
MIRROR = ("TA-RSI70-NM", "TA-RSI70-BM")         # D' = edge(not B-) - edge(B-): positive = selling concentration adds information downward
SQUEEZE_PAIR = ("TA-SQZ-FP", "TA-SQZ-NF")
TAGS = ("TA-RSI30", "TA-RSI30-BP", "TA-RSI30-NB", "TA-RSI70-BM", "TA-RSI70-NM", "TA-SQZ-FP", "TA-SQZ-NF", "TA-BP-ONLY")

# Sensitivity (reported, never chosen from): name -> (overrides, the pair it is reported on).
VARIANTS = {
    "RSI <= 25": ({"rsi_low": 25.0}, PRIMARY),
    "RSI <= 35": ({"rsi_low": 35.0}, PRIMARY),
    "B+ = top quintile": ({"buckets": 5}, PRIMARY),
    "squeeze rank <= 0.10": ({"squeeze": 0.10}, SQUEEZE_PAIR),
}


# ---------------------------------------------------------------------------------------
# Pure: the technical state per stock-day
# ---------------------------------------------------------------------------------------

def squeeze_ranks(widths: list[float | None], lookback: int = technical.SQUEEZE_LOOKBACK,
                  min_defined: int = SQUEEZE_MIN_DEFINED) -> list[float | None]:
    """Rank of each day's Bollinger width among the defined widths of the `lookback` sessions ending that day (`technical._rank`), or None
    when fewer than `min_defined` of them are defined (the extra condition of the frozen text)."""
    out: list[float | None] = []
    for t in range(len(widths)):
        win = [w for w in widths[max(0, t - lookback + 1):t + 1] if w is not None]
        out.append(technical._rank(widths, t, lookback) if len(win) >= min_defined else None)    # noqa: SLF001 - the panel's own rule
    return out


def features(ticker: str, rows: Iterable[tuple], since: date = DATA_FROM, *, rsi_low: float = SEND_RSI_LOW,
             rsi_high: float = RSI_HIGH, squeeze: float = SEND_SQUEEZE) -> list[tuple]:
    """rows = [(date, open, high, low, close, volume)] of one ticker, oldest first, split-adjusted. -> [(date, ticker, rsi, rank)] for the
    traded sessions on or after `since` where RSI <= rsi_low or RSI >= rsi_high or rank <= squeeze. rsi / rank may be None."""
    bars = technical.traded(list(rows))
    if not bars:
        return []
    cl = [b[4] for b in bars]
    rsi = technical.rsi(cl)
    ranks = squeeze_ranks(technical.bollinger(cl)[3])
    out = []
    for b, r, k in zip(bars, rsi, ranks, strict=True):
        if b[0] < since:
            continue
        hit = (r is not None and (r <= rsi_low or r >= rsi_high)) or (k is not None and k <= squeeze)
        if hit:
            out.append((b[0], ticker, None if r is None else round(r, 4), None if k is None else round(k, 6)))
    return out


def by_ticker(rows: Iterable[tuple]) -> Iterator[tuple[str, list[tuple]]]:
    """Group (ticker, date, o, h, l, c, v) rows that arrive sorted by ticker, date into (ticker, [(date, o, h, l, c, v)])."""
    cur, buf = None, []
    for tk, *rest in rows:
        if tk != cur:
            if cur is not None:
                yield cur, buf
            cur, buf = tk, []
        buf.append(tuple(rest))
    if cur is not None:
        yield cur, buf


def values_sql(feats: list[tuple]) -> str:
    """The feature rows as a SQL VALUES list. Tickers are checked against the IDX code pattern (they come from price_bars, never a user);
    numbers are formatted from floats; nothing else is interpolated."""
    import re

    if not feats:
        return "SELECT NULL::date AS d, NULL::text AS ticker, NULL::numeric AS rsi, NULL::numeric AS sq WHERE false"
    parts = []
    for d, tk, r, k in feats:
        if not re.fullmatch(r"[A-Z0-9]{1,12}", tk):
            raise ValueError(f"unexpected ticker {tk!r}")
        parts.append(f"(DATE '{d.isoformat()}','{tk}',{'NULL' if r is None else repr(float(r))},{'NULL' if k is None else repr(float(k))})")
    return "SELECT * FROM (VALUES " + ",".join(parts) + ") v(d, ticker, rsi, sq)"


# ---------------------------------------------------------------------------------------
# The tag rows (SQL)
# ---------------------------------------------------------------------------------------

def signals_sql(feats_sql: str, *, horizon: int = 5, rsi_low: float = RSI_LOW, rsi_high: float = RSI_HIGH, squeeze: float = SQUEEZE_RANK,
                buckets: int = BUCKETS) -> str:
    """(session_date, ticker, tag) for every stock-day that carries a tag. Numbers come from code; `feats_sql` from `values_sql`."""
    if horizon not in research.HORIZONS:
        raise ValueError(f"horizon must be one of {sorted(research.HORIZONS)}")
    return f"""
WITH si AS (SELECT session_date, row_number() OVER (ORDER BY session_date) AS i FROM market_breadth2),
last_i AS (SELECT max(i) AS i FROM si WHERE session_date <= DATE '{LAST_EXIT.isoformat()}'),
ca AS (
  SELECT c.ticker, (SELECT min(s.i) FROM si s WHERE s.session_date >= c.ex_date) AS ci
  FROM corp_actions c WHERE c.type IN ('rights', 'share_count_change')),
b AS (
  SELECT p.session_date AS d, p.ticker, p.value, p.volume, p.foreign_buy_vol - p.foreign_sell_vol AS nf
  FROM price_bars p
  WHERE p.session_date >= DATE '{DATA_FROM.isoformat()}' - 60 AND p.high > 0 AND p.low > 0 AND p.close > 0 AND p.volume > 0),
w AS (
  SELECT *,
    avg(value) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS avg_val,
    count(*) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS n_val,
    sum(nf) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {sf.FLOW_DAYS - 1} PRECEDING AND CURRENT ROW) AS nf_w,
    sum(volume) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {sf.FLOW_DAYS - 1} PRECEDING AND CURRENT ROW) AS v_w,
    count(nf) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {sf.FLOW_DAYS - 1} PRECEDING AND CURRENT ROW) AS n_nf
  FROM b),
pop AS (
  SELECT w.d, w.ticker, sc.bpi3, CASE WHEN w.n_nf = {sf.FLOW_DAYS} AND w.v_w > 0 THEN w.nf_w / w.v_w END AS fr
  FROM w JOIN signal_components sc ON sc.session_date = w.d AND sc.ticker = w.ticker
  WHERE w.d >= DATE '{DATA_FROM.isoformat()}' AND w.n_val = 20 AND w.avg_val >= {research.LIQUID_VALUE_IDR} AND sc.bpi3 IS NOT NULL),
rk AS (
  SELECT pop.*,
    ntile({buckets}) OVER (PARTITION BY d ORDER BY bpi3, ticker) AS bb,
    CASE WHEN fr IS NOT NULL THEN ntile({buckets}) OVER (PARTITION BY d, fr IS NOT NULL ORDER BY fr, ticker) END AS fb
  FROM pop),
e AS (
  SELECT rk.d, rk.ticker, rk.bb, rk.fb, f.rsi, f.sq
  FROM rk JOIN si ON si.session_date = rk.d
  LEFT JOIN ({feats_sql}) f ON f.d = rk.d AND f.ticker = rk.ticker
  WHERE si.i + {horizon} <= (SELECT i FROM last_i)
    AND NOT EXISTS (SELECT 1 FROM ca WHERE ca.ticker = rk.ticker AND ca.ci BETWEEN si.i - {RIGHTS_BACK} AND si.i + {horizon})),
g AS (
  SELECT d, ticker,
    coalesce(rsi <= {rsi_low}, false) AS lo, coalesce(rsi >= {rsi_high}, false) AS hi, coalesce(sq <= {squeeze}, false) AS sqz,
    (bb = {buckets}) AS bp, (bb = 1) AS bm, coalesce(fb = {buckets}, false) AS fp
  FROM e)
SELECT g.d AS session_date, g.ticker, v.tag
FROM g CROSS JOIN LATERAL (VALUES
  ('TA-RSI30', lo), ('TA-RSI30-BP', lo AND bp), ('TA-RSI30-NB', lo AND NOT bp),
  ('TA-RSI70-BM', hi AND bm), ('TA-RSI70-NM', hi AND NOT bm),
  ('TA-SQZ-FP', sqz AND fp), ('TA-SQZ-NF', sqz AND NOT fp),
  ('TA-BP-ONLY', bp AND NOT lo)) v(tag, ok)
WHERE v.ok
"""


def source_sql(feats_sql: str, *, horizon: int = 5, **kw) -> str:
    """The rows research.py reads instead of the tag rows: (session_date, ticker, tag, ret2_h5) with ret2_h5 = the return over `horizon`."""
    col = research.HORIZONS[horizon]
    return f"""(
  SELECT g.session_date, g.ticker, g.tag, r.{col} AS ret2_h5
  FROM ({signals_sql(feats_sql, horizon=horizon, **kw)}) g JOIN ret2_daily r ON r.session_date = g.session_date AND r.ticker = g.ticker
  WHERE r.{col} IS NOT NULL
)"""


# ---------------------------------------------------------------------------------------
# Pure: verdict and secondary family (smc_research's rules, relabelled)
# ---------------------------------------------------------------------------------------

def primary_verdict(rep: dict | None) -> dict:
    """The frozen rule of the draft = smc_research.primary_verdict on the primary pair, with the measure named for this test."""
    v = smc_research.primary_verdict(rep)
    return {"bpi_adds_information": v["flow_adds_information"], "worth_discussing_as_signal": v["worth_discussing_as_signal"],
            "reasons": v["reasons"]}


def secondary_tests(h20: dict | None, mirror: dict | None, squeeze: dict | None, singles: dict[str, dict | None]) -> list[dict]:
    """S1-S5 with BH q-values over their one-sided p on the full window."""
    rows: list[dict] = []
    for name, rep in (("S1 primary pair, 20 sessions", h20), ("S2 mirror RSI >= 70 (D' = not B- minus B-)", mirror),
                      ("S3 Bollinger squeeze x foreign F+", squeeze)):
        rows.append({"name": name, "kind": "diff", "full": (rep or {}).get("full"), "dev": (rep or {}).get("dev"), "oos": (rep or {}).get("oos")})
    for name, iv in singles.items():
        rows.append({"name": name, "kind": "edge", "full": iv})
    ps = [(((r["full"] or {}).get("d") if r["kind"] == "diff" else r["full"]) or {}).get("p") for r in rows]
    for r, q in zip(rows, research.bh_qvalues(ps), strict=True):
        r["q"] = q
    return rows


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

BARS_SQL = """
SELECT p.ticker, p.session_date, p.open * COALESCE(a.split_factor, 1), p.high * COALESCE(a.split_factor, 1),
       p.low * COALESCE(a.split_factor, 1), p.close * COALESCE(a.split_factor, 1), p.volume / COALESCE(a.split_factor, 1)
FROM price_bars p LEFT JOIN price_adj a USING (session_date, ticker)
WHERE p.session_date <= %s
ORDER BY p.ticker, p.session_date"""


def load_features() -> list[tuple]:
    """Every candidate stock-day, streamed ticker by ticker through a server-side cursor (the whole price history does not fit in memory
    at once on the VPS)."""
    from .db import connect

    out: list[tuple] = []
    with connect() as conn, conn.cursor(name="ta_flow_bars") as cur:
        cur.itersize = 20_000
        cur.execute(BARS_SQL, (LAST_EXIT,))
        for tk, rows in by_ticker(cur):
            out += features(tk, rows)
    return out


def run(reps: int = research.REPS, *, sensitivity: bool = False) -> dict:
    """Primary at horizon 5 with research's per-tag analysis, S1 at horizon 20, S2-S5, and (optional) the sensitivity variants."""
    from .research import arrays, load_series

    feats = load_features()
    fsql = values_sql(feats)
    calendar, rows, index_close, pieces = load_series(source_sql(fsql, horizon=5), with_cluster=True, horizon=5)
    days, per = arrays(calendar, rows, scope="all")
    emb, blk = research.embargo_for(5), research.block_for(5)
    tags = research.analyze(days, per, index_close, reps=reps, cluster=pieces.get("all"), block=blk, embargo=emb)

    def pair(d, p, ab, **kw):
        return smc_research.diff_report(d, p, *ab, forward_since=FORWARD_SINCE, **{"embargo": emb, "block": blk, "reps": reps, **kw})

    primary = pair(days, per, PRIMARY)
    mirror = pair(days, per, MIRROR)
    squeeze = pair(days, per, SQUEEZE_PAIR)

    cal20, rows20, _ = load_series(source_sql(fsql, horizon=20), with_cluster=False, horizon=20)
    days20, per20 = arrays(cal20, rows20, scope="all")
    h20 = pair(days20, per20, PRIMARY, embargo=research.embargo_for(20), block=research.block_for(20))

    singles = {}
    for name, tag in (("S4 RSI 14 <= 30 alone (TA-RSI30)", "TA-RSI30"), ("S5 B+ without RSI <= 30 (TA-BP-ONLY)", "TA-BP-ONLY")):
        s = smc_research.net_series(per, tag)
        singles[name] = smc_research._arm(s[0], s[1], blk, reps) if s else None     # noqa: SLF001 - the same arm summary as the SMC test

    result = {
        "rules": {"file": RULES_FILE, "commit": RULES_COMMIT},
        "window": [days[0].isoformat(), days[-1].isoformat()] if days else None,
        "forward_since": FORWARD_SINCE.isoformat(), "last_exit": LAST_EXIT.isoformat(), "candidate_rows": len(feats),
        "params": {"reps": reps, "block": blk, "embargo": emb, "hurdle_net": research.HURDLE_NET, "min_eff_blocks": research.MIN_EFF_BLOCKS,
                   "alpha": research.ALPHA, "q_max": research.Q_MAX, "rsi_low": RSI_LOW, "rsi_high": RSI_HIGH, "squeeze": SQUEEZE_RANK,
                   "squeeze_min_defined": SQUEEZE_MIN_DEFINED, "buckets": BUCKETS},
        "primary": {"report": primary, "verdict": primary_verdict(primary)},
        "secondary": secondary_tests(h20, mirror, squeeze, singles), "tags": tags,
    }
    if sensitivity:
        result["sensitivity"] = {}
        for name, (kw, ab) in VARIANTS.items():
            cal, rws, _ = load_series(source_sql(fsql, horizon=5, **kw), with_cluster=False, horizon=5)
            d, p = arrays(cal, rws, scope="all")
            result["sensitivity"][name] = {"pair": list(ab), "report": pair(d, p, ab)}
    return result


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload, default=str)))


def format_text(result: dict) -> str:
    """Pure. The result as plain text; only numbers that are in `result`."""
    iv = smc_research._iv                                                            # noqa: SLF001 - same number format as the SMC test
    w = result["window"] or ["?", "?"]
    head = (f"Technical state x buyer concentration (rules {result['rules']['file']} @ {result['rules']['commit']}; window {w[0]}..{w[1]}; "
            f"out of sample from {result['forward_since']}; return windows end <= {result['last_exit']})")
    out = [head, ""]
    rep, v = result["primary"]["report"], result["primary"]["verdict"]
    out.append("PRIMARY: RSI 14 <= 30, 5 sessions, D = edge(B+) - edge(not B+), after sector + momentum controls and costs")
    if rep:
        for win in ("dev", "oos", "full"):
            x = rep[win]
            p = x["d"]["p"]
            out.append(f"  {win:4s} B+ n={x['a']['n']:>6} {iv(x['a'])} eff={x['a']['eff_blocks']} | not B+ n={x['b']['n']:>6} {iv(x['b'])} "
                       f"eff={x['b']['eff_blocks']} | D {iv(x['d'])}  p={'n/a' if p is None else round(p, 4)}")
    out.append(f"  BPI adds information: {v['bpi_adds_information']}; worth discussing as a signal: {v['worth_discussing_as_signal']}"
               + (f" ({'; '.join(v['reasons'])})" if v["reasons"] else ""))
    out += ["", "SECONDARY (exploratory; BH q over these five):"]
    for r in result["secondary"]:
        full = r.get("full") or {}
        body = iv(full.get("d")) if r["kind"] == "diff" else iv(full)
        out.append(f"  {r['name']:<46} {body}  q={'n/a' if r.get('q') is None else round(r['q'], 3)}")
    if result.get("sensitivity"):
        out += ["", "SENSITIVITY (full window; reported, never chosen from):"]
        for name, s in result["sensitivity"].items():
            out.append(f"  {name:<22} {s['pair'][0]} - {s['pair'][1]}: D {iv(((s['report'] or {}).get('full') or {}).get('d'))}")
    out += ["", "TAGS (research.py rows, sector + momentum adjusted, before cost / after cost):"]
    for tag, r in result["tags"].items():
        out.append(f"  {tag:<12} n={r['n']:>6} days={r['days']:>4} fac {iv(r.get('edge_fac'))}  net {iv(r.get('edge_net'))}  {r.get('strength', '')}")
    return "\n".join(out)
