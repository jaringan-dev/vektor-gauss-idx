"""Does foreign flow add information over SMC-style price patterns? (`vg research-smc`; rules frozen in PRAREGISTRASI-UJI-SMC-DRAF.md, commit 4ee08ba)

The question is not "does the pattern work" but "when a pattern shows up, do the events that come with strong foreign net buying beat
the events that do not?". The measuring is `research.py`: entry at the next session's VWAP, total return over the horizon, size x
liquidity leave-out benchmark, sector + momentum adjusted (`fac`), winsorized, per-signal costs, block bootstrap, half-year folds. This
module adds (a) the tags, written in SQL from the constants of `smc_features.py`, and (b) the difference D between two tags, which
`research.analyze` does not give: a PAIRED block bootstrap over days (both arms resampled with the same blocks).

Tags (a stock-day carries every tag whose condition it meets; each tag is compared with the stocks that do NOT carry it that day):

    SMC-BULL        P1 or P2 or P3 (one event per stock-day)
    SMC-BULL-FP     ... and F+ (top bucket of the day's foreign flow ratio among liquid stocks)
    SMC-BULL-NF     ... and not F+
    SMC-P1/2/3-FP, SMC-P1/2/3-NF   the same for each pattern alone
    SMC-BEAR-FM / SMC-BEAR-NF      mirror patterns with F- (bottom bucket) / without
    SMC-FP-ONLY     F+ and no bullish pattern (is it the flow alone?)

Implementation notes, so the frozen text and the code can be compared (none changes a rule):
  * "net of costs and after the controls" is `fac - cost`: research's sector + momentum adjusted edge minus the per-signal cost.
  * Scope is research's 'all': the population is already the liquid stocks (average value of the 20 sessions before t >= Rp5B).
  * D uses a paired block bootstrap by day. The two-way (stock x day-block) clustering of `research.two_way` is shown for each ARM
    (`tags[...]["cl"]`) but not for the difference, which needs the covariance of the two arms' cells that research's SQL does not produce.
  * Stored rows only: temp tables dropped at commit, no feed call.
"""

from __future__ import annotations

import math
import random
from datetime import date

from . import research, smc_features as sf

RULES_COMMIT = "4ee08ba"
RULES_FILE = "PRAREGISTRASI-UJI-SMC-DRAF.md"
FORWARD_SINCE = date(2026, 1, 2)       # first session of the out-of-sample period (development: 2023-01-02 .. 2025-12-31)
DATA_FROM = date(2023, 1, 2)           # first session with broker/foreign history the test uses
LOOKBACK_FROM = date(2022, 10, 1)      # bars needed before DATA_FROM for the 20-session windows
RIGHTS_BACK = 20                       # sessions before t that an ex-date of rights / share_count_change excludes the event
SNAPSHOT_NAME = "smc_flow_research_v1"

PRIMARY = ("SMC-BULL-FP", "SMC-BULL-NF")
PATTERN_PAIRS = {"S1 P1 FVG": ("SMC-P1-FP", "SMC-P1-NF"), "S2 P2 sweep": ("SMC-P2-FP", "SMC-P2-NF"), "S3 P3 BOS": ("SMC-P3-FP", "SMC-P3-NF")}
BEAR_PAIR = ("SMC-BEAR-NF", "SMC-BEAR-FM")      # D' = edge(without selling flow) - edge(with selling flow): positive = flow adds information
TAGS = ("SMC-BULL", "SMC-BULL-FP", "SMC-BULL-NF", "SMC-P1-FP", "SMC-P1-NF", "SMC-P2-FP", "SMC-P2-NF", "SMC-P3-FP", "SMC-P3-NF",
        "SMC-BEAR", "SMC-BEAR-FM", "SMC-BEAR-NF", "SMC-FP-ONLY")

# Sensitivity (reported, never chosen from): name -> overrides of the frozen constants.
VARIANTS = {"window 10": {"window": 10}, "window 40": {"window": 40}, "gap 0.25 ATR": {"gap": 0.25}, "gap 1.0 ATR": {"gap": 1.0},
            "flow: top quintile": {"buckets": 5}}


# ---------------------------------------------------------------------------------------
# The tag rows (SQL)
# ---------------------------------------------------------------------------------------

def signals_sql(*, horizon: int = 5, window: int = sf.WINDOW, gap: float = sf.GAP_ATR, buckets: int = sf.BUCKETS) -> str:
    """(session_date, ticker, tag) for every stock-day that carries a tag. Every number comes from code (smf constants or the arguments),
    never user input. `horizon` only decides which ex-dates of rights / share-count changes exclude an event: [t - RIGHTS_BACK, t + horizon] sessions."""
    if horizon not in research.HORIZONS:
        raise ValueError(f"horizon must be one of {sorted(research.HORIZONS)}")
    return f"""
WITH si AS (SELECT session_date, row_number() OVER (ORDER BY session_date) AS i FROM market_breadth2),
ca AS (
  SELECT c.ticker, (SELECT min(s.i) FROM si s WHERE s.session_date >= c.ex_date) AS ci
  FROM corp_actions c WHERE c.type IN ('rights', 'share_count_change')),
b AS (
  SELECT p.session_date AS d, p.ticker,
         p.high * COALESCE(a.split_factor, 1) AS hi, p.low * COALESCE(a.split_factor, 1) AS lo, p.close * COALESCE(a.split_factor, 1) AS cl,
         p.value, p.volume, p.foreign_buy_vol - p.foreign_sell_vol AS nf
  FROM price_bars p LEFT JOIN price_adj a ON a.session_date = p.session_date AND a.ticker = p.ticker
  WHERE p.session_date >= DATE '{LOOKBACK_FROM.isoformat()}' AND p.high > 0 AND p.low > 0 AND p.close > 0),
t AS (
  SELECT *, lag(hi, 2) OVER tw AS hi2, lag(lo, 2) OVER tw AS lo2, lag(cl) OVER tw AS cl1 FROM b WINDOW tw AS (PARTITION BY ticker ORDER BY d)),
r AS (
  SELECT *, greatest(hi - lo, abs(hi - cl1), abs(lo - cl1)) AS tr FROM t),
w AS (
  SELECT *,
    avg(tr) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {sf.ATR_N - 1} PRECEDING AND CURRENT ROW) AS atr,
    count(tr) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {sf.ATR_N - 1} PRECEDING AND CURRENT ROW) AS n_tr,
    min(lo) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {window} PRECEDING AND 1 PRECEDING) AS min_lo,
    max(hi) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {window} PRECEDING AND 1 PRECEDING) AS max_hi,
    count(*) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {window} PRECEDING AND 1 PRECEDING) AS n_win,
    avg(value) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS avg_val,
    count(*) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS n_val,
    sum(nf) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {sf.FLOW_DAYS - 1} PRECEDING AND CURRENT ROW) AS nf_w,
    sum(volume) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {sf.FLOW_DAYS - 1} PRECEDING AND CURRENT ROW) AS v_w,
    count(nf) OVER (PARTITION BY ticker ORDER BY d ROWS BETWEEN {sf.FLOW_DAYS - 1} PRECEDING AND CURRENT ROW) AS n_nf
  FROM r),
l AS (
  SELECT *, ntile({buckets}) OVER (PARTITION BY d ORDER BY nf_w / v_w, ticker) AS bk
  FROM w
  WHERE d >= DATE '{DATA_FROM.isoformat()}' AND n_val = 20 AND avg_val >= {research.LIQUID_VALUE_IDR} AND n_nf = {sf.FLOW_DAYS} AND v_w > 0),
e AS (
  SELECT l.d, l.ticker, si.i, l.bk,
    (l.n_tr = {sf.ATR_N} AND l.lo > l.hi2 AND (l.lo - l.hi2) >= {gap} * l.atr) AS p1,
    (l.n_win = {window} AND l.lo < l.min_lo AND l.cl > l.min_lo) AS p2,
    (l.n_win = {window} AND l.cl > l.max_hi) AS p3,
    (l.n_tr = {sf.ATR_N} AND l.hi < l.lo2 AND (l.lo2 - l.hi) >= {gap} * l.atr) AS q1,
    (l.n_win = {window} AND l.hi > l.max_hi AND l.cl < l.max_hi) AS q2,
    (l.n_win = {window} AND l.cl < l.min_lo) AS q3
  FROM l JOIN si ON si.session_date = l.d
  WHERE NOT EXISTS (SELECT 1 FROM ca WHERE ca.ticker = l.ticker AND ca.ci BETWEEN si.i - {RIGHTS_BACK} AND si.i + {horizon})),
f AS (
  SELECT d, ticker, (p1 OR p2 OR p3) AS bull, (q1 OR q2 OR q3) AS bear, p1, p2, p3, (bk = {buckets}) AS fp, (bk = 1) AS fm FROM e)
SELECT f.d AS session_date, f.ticker, v.tag
FROM f CROSS JOIN LATERAL (VALUES
  ('SMC-BULL', bull), ('SMC-BULL-FP', bull AND fp), ('SMC-BULL-NF', bull AND NOT fp),
  ('SMC-P1-FP', p1 AND fp), ('SMC-P1-NF', p1 AND NOT fp), ('SMC-P2-FP', p2 AND fp), ('SMC-P2-NF', p2 AND NOT fp),
  ('SMC-P3-FP', p3 AND fp), ('SMC-P3-NF', p3 AND NOT fp),
  ('SMC-BEAR', bear), ('SMC-BEAR-FM', bear AND fm), ('SMC-BEAR-NF', bear AND NOT fm),
  ('SMC-FP-ONLY', fp AND NOT bull)) v(tag, ok)
WHERE v.ok
"""


def source_sql(*, horizon: int = 5, **kw) -> str:
    """The rows research.py reads instead of the tag rows: (session_date, ticker, tag, ret2_h5), where ret2_h5 is the return over `horizon`."""
    col = research.HORIZONS[horizon]
    return f"""(
  SELECT g.session_date, g.ticker, g.tag, r.{col} AS ret2_h5
  FROM ({signals_sql(horizon=horizon, **kw)}) g JOIN ret2_daily r ON r.session_date = g.session_date AND r.ticker = g.ticker
  WHERE r.{col} IS NOT NULL
)"""


# ---------------------------------------------------------------------------------------
# Pure statistics
# ---------------------------------------------------------------------------------------

def net_series(per: dict, tag: str) -> tuple[list[float], list[float]] | None:
    """(daily sums of fac - cost, daily counts) of a tag, or None when the tag has no rows."""
    a = per.get(tag)
    if not a:
        return None
    return [f - c for f, c in zip(a["fac"], a["cost"])], list(a["n"])


def paired_diff(sa: list[float], na: list[float], sb: list[float], nb: list[float], *, block: int = research.BLOCK,
                reps: int = research.REPS, seed: int = research.SEED) -> dict:
    """D = mean(A) - mean(B) with a circular block bootstrap by day in which BOTH arms are resampled with the same blocks (the arms'
    days are the same days, so their noise is correlated). p: H0 D <= 0 (one-sided); p_neg: H0 D >= 0."""
    T = len(sa)
    if not (T == len(na) == len(sb) == len(nb)) or sum(na) <= 0 or sum(nb) <= 0:
        return {"point": None, "lo": None, "hi": None, "p": None, "p_neg": None}
    point = sum(sa) / sum(na) - sum(sb) / sum(nb)
    block = max(1, min(block, T))
    pa, pna, pb, pnb = (research._prefix(x) for x in (sa, na, sb, nb))      # noqa: SLF001 - the same prefix-sum helper the bootstrap uses
    k = math.ceil(T / block)
    rng = random.Random(seed)
    boot = []
    for _ in range(reps):
        s1 = n1 = s2 = n2 = 0.0
        for _b in range(k):
            a = rng.randrange(T)
            e = a + block
            if e <= T:
                s1 += pa[e] - pa[a]; n1 += pna[e] - pna[a]; s2 += pb[e] - pb[a]; n2 += pnb[e] - pnb[a]
            else:
                s1 += pa[T] - pa[a] + pa[e - T]; n1 += pna[T] - pna[a] + pna[e - T]
                s2 += pb[T] - pb[a] + pb[e - T]; n2 += pnb[T] - pnb[a] + pnb[e - T]
        if n1 > 0 and n2 > 0:
            boot.append(s1 / n1 - s2 / n2)
    if not boot:
        return {"point": point, "lo": None, "hi": None, "p": None, "p_neg": None}
    boot.sort()
    below = sum(1 for x in boot if x <= 0)
    above = sum(1 for x in boot if x >= 0)
    return {"point": point, "lo": research.percentile(boot, research.ALPHA / 2), "hi": research.percentile(boot, 1 - research.ALPHA / 2),
            "p": (below + 1) / (len(boot) + 1), "p_neg": (above + 1) / (len(boot) + 1)}


def window_slices(days: list[date], forward_since: date, embargo: int) -> dict[str, tuple[int, int]]:
    """Index ranges [lo, hi) of the development window (days before `forward_since`, minus the last `embargo` sessions whose forward
    returns reach into the out-of-sample period), the out-of-sample window, and the full series."""
    cut = next((i for i, d in enumerate(days) if d >= forward_since), len(days))
    return {"dev": (0, max(0, cut - embargo)), "oos": (cut, len(days)), "full": (0, len(days))}


def _arm(s: list[float], n: list[float], block: int, reps: int) -> dict:
    iv = research.interval(s, n, block=block, reps=reps)
    return {"n": int(sum(n)), "days": sum(1 for x in n if x > 0), "eff_blocks": round(research.effective_blocks(n, block), 1), **iv}


def diff_report(days: list[date], per: dict, a_tag: str, b_tag: str, *, forward_since: date = FORWARD_SINCE, embargo: int = research.EMBARGO,
                block: int = research.BLOCK, reps: int = research.REPS) -> dict | None:
    """For one pair of tags and each window (dev / oos / full): both arms' mean of fac - cost with intervals, and D = A - B (paired bootstrap)."""
    a, b = net_series(per, a_tag), net_series(per, b_tag)
    if a is None or b is None:
        return None
    out: dict = {"a": a_tag, "b": b_tag}
    for name, (lo, hi) in window_slices(days, forward_since, embargo).items():
        sa, na, sb, nb = a[0][lo:hi], a[1][lo:hi], b[0][lo:hi], b[1][lo:hi]
        out[name] = {"a": _arm(sa, na, block, reps), "b": _arm(sb, nb, block, reps), "d": paired_diff(sa, na, sb, nb, block=block, reps=reps)}
    return out


def primary_verdict(rep: dict | None) -> dict:
    """The frozen decision rule. `rep` is diff_report of SMC-BULL-FP vs SMC-BULL-NF at horizon 5.

    flow_adds_information  'supported'      dev interval of D above 0, out-of-sample D > 0 with one-sided p < 0.05, and every arm in both
                                            windows has >= MIN_EFF_BLOCKS effective blocks
                           'not supported'  the dev interval of D contains 0 (or lies below it)
                           'partial'        anything else
                           'no data'        a window has no events
    worth_discussing_as_signal  only when flow_adds_information is 'supported' AND the lower bound of the F+ arm's net edge in dev > HURDLE_NET
                                AND its out-of-sample point estimate is > 0."""
    if not rep or any(rep[w]["d"]["lo"] is None for w in ("dev", "oos")):
        return {"flow_adds_information": "no data", "worth_discussing_as_signal": False, "reasons": ["a window has no events"]}
    dev, oos = rep["dev"], rep["oos"]
    reasons = []
    eff_ok = all(rep[w][arm]["eff_blocks"] >= research.MIN_EFF_BLOCKS for w in ("dev", "oos") for arm in ("a", "b"))
    if not eff_ok:
        reasons.append("too few effective blocks in an arm")
    if dev["d"]["lo"] <= 0:
        verdict = "not supported"
        reasons.append("development interval of D contains 0" if dev["d"]["hi"] >= 0 else "D is negative in development")
    elif oos["d"]["point"] > 0 and oos["d"]["p"] < research.ALPHA and eff_ok:
        verdict = "supported"
    else:
        verdict = "partial"
        if not oos["d"]["point"] > 0:
            reasons.append("D is not positive out of sample")
        elif not oos["d"]["p"] < research.ALPHA:
            reasons.append("out-of-sample one-sided p >= 0.05")
    pays = (verdict == "supported" and dev["a"]["lo"] is not None and dev["a"]["lo"] > research.HURDLE_NET
            and oos["a"]["point"] is not None and oos["a"]["point"] > 0)
    return {"flow_adds_information": verdict, "worth_discussing_as_signal": pays, "reasons": reasons}


def secondary_tests(pairs: dict[str, dict | None], h20: dict | None, singles: dict[str, dict | None]) -> list[dict]:
    """The seven secondary tests with BH q-values over their one-sided p on the full window. `pairs`: name -> diff_report (S1-S3, S5);
    `h20`: diff_report of the primary pair at horizon 20 (S4); `singles`: name -> interval of one tag's fac - cost (S6, S7)."""
    rows: list[dict] = []
    for name, rep in {**pairs, "S4 primary pair, 20 sessions": h20}.items():
        rows.append({"name": name, "kind": "diff", "full": (rep or {}).get("full"), "dev": (rep or {}).get("dev"), "oos": (rep or {}).get("oos")})
    for name, iv in singles.items():
        rows.append({"name": name, "kind": "edge", "full": iv})
    ps = []
    for r in rows:
        measure = ((r["full"] or {}).get("d") if r["kind"] == "diff" else r["full"]) or {}
        ps.append(measure.get("p"))
    for r, q in zip(rows, research.bh_qvalues(ps)):
        r["q"] = q
    return rows


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

def run(reps: int = research.REPS, *, sensitivity: bool = False) -> dict:
    """Primary at horizon 5 with research's full per-tag analysis, S4 at horizon 20, and (optional) the sensitivity variants. Reads stored rows only."""
    from .research import arrays, load_series

    calendar, rows, index_close, pieces = load_series(source_sql(horizon=5), with_cluster=True, horizon=5)
    days, per = arrays(calendar, rows, scope="all")
    emb = research.embargo_for(5)
    blk = research.block_for(5)
    tags = research.analyze(days, per, index_close, reps=reps, cluster=pieces.get("all"), block=blk, embargo=emb)
    primary = diff_report(days, per, *PRIMARY, embargo=emb, block=blk, reps=reps)
    pairs = {name: diff_report(days, per, *pair, embargo=emb, block=blk, reps=reps) for name, pair in PATTERN_PAIRS.items()}
    pairs["S5 bearish mirror (D' = no-selling - selling)"] = diff_report(days, per, *BEAR_PAIR, embargo=emb, block=blk, reps=reps)

    cal20, rows20, _ = load_series(source_sql(horizon=20), with_cluster=False, horizon=20)
    days20, per20 = arrays(cal20, rows20, scope="all")
    h20 = diff_report(days20, per20, *PRIMARY, embargo=research.embargo_for(20), block=research.block_for(20), reps=reps)

    singles = {}
    for name, tag in (("S6 pattern alone (SMC-BULL)", "SMC-BULL"), ("S7 flow alone (SMC-FP-ONLY)", "SMC-FP-ONLY")):
        s = net_series(per, tag)
        singles[name] = _arm(s[0], s[1], blk, reps) if s else None
    sec = secondary_tests(pairs, h20, singles)

    result = {"rules": {"file": RULES_FILE, "commit": RULES_COMMIT}, "window": [days[0].isoformat(), days[-1].isoformat()] if days else None,
              "forward_since": FORWARD_SINCE.isoformat(), "params": {"reps": reps, "block": blk, "embargo": emb, "hurdle_net": research.HURDLE_NET,
                                                                      "min_eff_blocks": research.MIN_EFF_BLOCKS, "alpha": research.ALPHA,
                                                                      "q_max": research.Q_MAX, "window": sf.WINDOW, "gap_atr": sf.GAP_ATR,
                                                                      "buckets": sf.BUCKETS},
              "primary": {"report": primary, "verdict": primary_verdict(primary)}, "secondary": sec, "tags": tags}
    if sensitivity:
        result["sensitivity"] = {}
        for name, kw in VARIANTS.items():
            cal, rws, _ = load_series(source_sql(horizon=5, **kw), with_cluster=False, horizon=5)
            d, p = arrays(cal, rws, scope="all")
            result["sensitivity"][name] = diff_report(d, p, *PRIMARY, embargo=emb, block=blk, reps=reps)
    return result


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload, default=str)))


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:+.2f}%"


def _iv(e: dict | None) -> str:
    if not e or e.get("point") is None:
        return "n/a"
    lo, hi = e.get("lo"), e.get("hi")
    return f"{_pct(e['point'])}" + ("" if lo is None else f" [{_pct(lo)}, {_pct(hi)}]")


def format_text(result: dict) -> str:
    """Pure. The result as plain text; only numbers that are in `result`."""
    out = [f"SMC patterns x foreign flow (rules {result['rules']['file']} @ {result['rules']['commit']}; "
           f"window {result['window'][0]}..{result['window'][1]}; out of sample from {result['forward_since']})", ""]
    rep = result["primary"]["report"]
    v = result["primary"]["verdict"]
    out.append("PRIMARY: pooled bullish events, 5 sessions, D = edge(F+) - edge(not F+), after sector + momentum controls and costs")
    if rep:
        for w in ("dev", "oos", "full"):
            x = rep[w]
            out.append(f"  {w:4s} F+ n={x['a']['n']:>6} {_iv(x['a'])} | not F+ n={x['b']['n']:>6} {_iv(x['b'])} | D {_iv(x['d'])}"
                       f"  p={x['d']['p'] if x['d']['p'] is None else round(x['d']['p'], 4)}")
    out.append(f"  flow adds information: {v['flow_adds_information']}; worth discussing as a signal: {v['worth_discussing_as_signal']}"
               + (f" ({'; '.join(v['reasons'])})" if v["reasons"] else ""))
    out += ["", "SECONDARY (exploratory; BH q over these seven):"]
    for r in result["secondary"]:
        full = r.get("full") or {}
        body = _iv(full.get("d")) if r["kind"] == "diff" else _iv(full)
        out.append(f"  {r['name']:<48} {body}  q={'n/a' if r.get('q') is None else round(r['q'], 3)}")
    if result.get("sensitivity"):
        out += ["", "SENSITIVITY (primary pair, full window; reported, never chosen from):"]
        for name, rep2 in result["sensitivity"].items():
            out.append(f"  {name:<20} D {_iv(((rep2 or {}).get('full') or {}).get('d'))}")
    out += ["", "TAGS (research.py rows, adjusted for sector + momentum, before cost / after cost):"]
    for tag, r in result["tags"].items():
        out.append(f"  {tag:<14} n={r['n']:>6} days={r['days']:>4} fac {_iv(r.get('edge_fac'))}  net {_iv(r.get('edge_net'))}  {r.get('strength', '')}")
    return "\n".join(out)
