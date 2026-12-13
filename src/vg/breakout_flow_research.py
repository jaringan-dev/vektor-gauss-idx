"""Does buyer concentration (BPI) tell a volume breakout that follows through from one that fails? (`vg research-breakout-flow`; rules
frozen in PRAREGISTRASI-UJI-BREAKOUT-FLOW-DRAF.md, commit 4291406)

The question: on first volume breakouts (close above the highest high of the 20 traded sessions before t, volume >= 1.5 x the mean volume of
those 20 sessions, no breakout in the 5 traded sessions before t), do the days whose top-3 buyer concentration (`signal_components.bpi3`) is in
the day's top tertile beat the days that are not? The measuring is `research.py` unchanged; the difference D between two tags and the frozen
verdict rule are `smc_research`'s (paired block bootstrap by day), reused, not rewritten. The population, tertiles, rights exclusion and the
6 Nov cut are the SQL of `ta_flow_research` (the frozen text says "sama dengan ta_flow_research"); a parity test holds them equal.

Tags (a stock-day carries every tag whose condition it meets):

    BRK         first volume breakout                                   (S4: the state alone)
    BRK-BP      ... and B+ (bpi3 in the day's top tertile)               primary arm A
    BRK-NB      ... and not B+                                           primary arm B
    BRK-NM      ... and not B- (bottom tertile)                          S2: D' = NM - BM ("markup for distribution")
    BRK-BM      ... and B-
    BRK-FP      ... and F+ (5-session foreign flow, top tertile)         S3
    BRK-NF      ... and not F+
    BRK0-BP     first breakout, no volume rule, and B+                   S5
    BRK0-NB     first breakout, no volume rule, and not B+

How the frozen text is implemented (none of this changes a rule):
  * Breakout, volume ratio and "first" are computed in Python with `vg.technical` (`swing`, `volume_ratio`) over every stored traded session
    of the ticker, split-adjusted. Only breakout days are sent to SQL, as a VALUES list (date, ticker, volume ratio, first); a day without a
    row is "no breakout". A NULL volume ratio (no 20-session base; with `technical.traded` this cannot coincide with a breakout, which needs
    the same 20 sessions) would count only where no volume rule applies (S5).
  * Everything else is SQL in one subquery, copied from `ta_flow_research.signals_sql` (population, BPI and foreign tertiles, rights exclusion
    over [t - 20, t + H], the observation-mode cut t + H <= 2026-11-06).
  * "Net of costs and after the controls" is `fac - cost`, as in smc_research. Scope 'all' (the population is already liquid).
Stored rows only; no feed call; signal_snapshot is never read.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from . import research, smc_research, technical
from . import ta_flow_research as tf

RULES_COMMIT = "4291406"
RULES_FILE = "PRAREGISTRASI-UJI-BREAKOUT-FLOW-DRAF.md"
FORWARD_SINCE = tf.FORWARD_SINCE        # out of sample from 2026-01-02 (development 2023-01-02 .. 2025-12-31)
DATA_FROM = tf.DATA_FROM                # first session with bpi3
LAST_EXIT = tf.LAST_EXIT                # observation mode: t + H on or before 2026-11-06
RIGHTS_BACK = smc_research.RIGHTS_BACK
SNAPSHOT_NAME = "breakout_flow_research_v1"

SWING_N = technical.SWING_N             # 20: the high of the 20 traded sessions before t
VOL_MIN = 1.5                           # volume_t / mean volume of the 20 traded sessions before t
FIRST_GAP = 5                           # no breakout (with or without volume) in the 5 traded sessions before t
BUCKETS = 3

PRIMARY = ("BRK-BP", "BRK-NB")
MIRROR = ("BRK-NM", "BRK-BM")           # D' = edge(not B-) - edge(B-): positive = selling concentration on a breakout is worse
FOREIGN_PAIR = ("BRK-FP", "BRK-NF")
NO_VOLUME_PAIR = ("BRK0-BP", "BRK0-NB")
TAGS = ("BRK", "BRK-BP", "BRK-NB", "BRK-NM", "BRK-BM", "BRK-FP", "BRK-NF", "BRK0-BP", "BRK0-NB")

# Sensitivity (reported, never chosen from): name -> overrides of signals_sql, reported on the primary pair.
VARIANTS = {
    "volume >= 1.2": {"vol_min": 1.2},
    "volume >= 2.0": {"vol_min": 2.0},
    "without the first-breakout rule": {"first_only": False},
    "B+ = top quintile": {"buckets": 5},
}


# ---------------------------------------------------------------------------------------
# Pure: the breakout days of one ticker
# ---------------------------------------------------------------------------------------

def features(ticker: str, rows: Iterable[tuple], since: date = DATA_FROM) -> list[tuple]:
    """rows = [(date, open, high, low, close, volume)] of one ticker, oldest first, split-adjusted. -> [(date, ticker, volume ratio, first)]
    for every traded session on or after `since` whose close is above the highest high of the SWING_N traded sessions before it. The volume
    ratio may be None; `first` = no breakout in the FIRST_GAP traded sessions before (those may lie before `since`)."""
    bars = technical.traded(list(rows))
    if not bars:
        return []
    hi, _lo = technical.swing([b[2] for b in bars], [b[3] for b in bars], SWING_N)
    vr = technical.volume_ratio([b[5] for b in bars])
    brk = [h is not None and b[4] > h for b, h in zip(bars, hi, strict=True)]
    out = []
    for t, b in enumerate(bars):
        if brk[t] and b[0] >= since:
            out.append((b[0], ticker, None if vr[t] is None else round(vr[t], 6), not any(brk[max(0, t - FIRST_GAP):t])))
    return out


def values_sql(feats: list[tuple]) -> str:
    """The breakout rows as a SQL VALUES list with typed columns. Tickers are checked against the IDX code pattern (they come from
    price_bars, never a user); numbers are formatted from floats; nothing else is interpolated."""
    if not feats:
        return "SELECT NULL::date AS d, NULL::text AS ticker, NULL::numeric AS vr, NULL::boolean AS fst WHERE false"
    parts = []
    for d, tk, v, first in feats:
        if not re.fullmatch(r"[A-Z0-9]{1,12}", tk):
            raise ValueError(f"unexpected ticker {tk!r}")
        parts.append(f"(DATE '{d.isoformat()}','{tk}',{'NULL' if v is None else repr(float(v))},{'true' if first else 'false'})")
    return "SELECT d, ticker, vr::numeric AS vr, fst::boolean AS fst FROM (VALUES " + ",".join(parts) + ") v(d, ticker, vr, fst)"


# ---------------------------------------------------------------------------------------
# The tag rows (SQL)
# ---------------------------------------------------------------------------------------

def population_sql(buckets: int = BUCKETS) -> str:
    """The CTEs si .. rk of `ta_flow_research.signals_sql`, verbatim (the frozen text names that population); test_population_is_ta_flows
    holds them equal."""
    src = tf.signals_sql(tf.values_sql([]), buckets=buckets)
    return src[src.index("WITH si AS"):src.index("\ne AS (")].rstrip().rstrip(",")


def signals_sql(feats_sql: str, *, horizon: int = 5, vol_min: float = VOL_MIN, first_only: bool = True, buckets: int = BUCKETS) -> str:
    """(session_date, ticker, tag) for every stock-day that carries a tag. Numbers come from code; `feats_sql` from `values_sql`."""
    if horizon not in research.HORIZONS:
        raise ValueError(f"horizon must be one of {sorted(research.HORIZONS)}")
    first = "fst" if first_only else "true"
    return f"""
{population_sql(buckets)},
e AS (
  SELECT rk.d, rk.ticker, rk.bb, rk.fb, f.vr, f.fst
  FROM rk JOIN si ON si.session_date = rk.d
  JOIN ({feats_sql}) f ON f.d = rk.d AND f.ticker = rk.ticker
  WHERE si.i + {horizon} <= (SELECT i FROM last_i)
    AND NOT EXISTS (SELECT 1 FROM ca WHERE ca.ticker = rk.ticker AND ca.ci BETWEEN si.i - {RIGHTS_BACK} AND si.i + {horizon})),
g AS (
  SELECT d, ticker,
    coalesce({first} AND vr >= {float(vol_min)}, false) AS brk, coalesce(fst, false) AS brk0,
    (bb = {buckets}) AS bp, (bb = 1) AS bm, coalesce(fb = {buckets}, false) AS fp
  FROM e)
SELECT g.d AS session_date, g.ticker, v.tag
FROM g CROSS JOIN LATERAL (VALUES
  ('BRK', brk), ('BRK-BP', brk AND bp), ('BRK-NB', brk AND NOT bp),
  ('BRK-NM', brk AND NOT bm), ('BRK-BM', brk AND bm),
  ('BRK-FP', brk AND fp), ('BRK-NF', brk AND NOT fp),
  ('BRK0-BP', brk0 AND bp), ('BRK0-NB', brk0 AND NOT bp)) v(tag, ok)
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
    return {"bpi_distinguishes_breakouts": v["flow_adds_information"], "worth_discussing_as_signal": v["worth_discussing_as_signal"],
            "reasons": v["reasons"]}


def secondary_tests(h20: dict | None, mirror: dict | None, foreign: dict | None, state: dict | None, no_volume: dict | None) -> list[dict]:
    """S1-S5 with BH q-values over their one-sided p on the full window."""
    rows: list[dict] = []
    for name, rep in (("S1 primary pair, 20 sessions", h20), ("S2 markup for distribution (D' = not B- minus B-)", mirror),
                      ("S3 foreign F+ on BRK", foreign)):
        rows.append({"name": name, "kind": "diff", "full": (rep or {}).get("full"), "dev": (rep or {}).get("dev"), "oos": (rep or {}).get("oos")})
    rows.append({"name": "S4 BRK alone (state, no flow rule)", "kind": "edge", "full": state})
    rows.append({"name": "S5 first breakout without volume rule, B+ vs not", "kind": "diff", "full": (no_volume or {}).get("full"),
                 "dev": (no_volume or {}).get("dev"), "oos": (no_volume or {}).get("oos")})
    ps = [(((r["full"] or {}).get("d") if r["kind"] == "diff" else r["full"]) or {}).get("p") for r in rows]
    for r, q in zip(rows, research.bh_qvalues(ps), strict=True):
        r["q"] = q
    return rows


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

def load_features() -> list[tuple]:
    """Every breakout day, streamed ticker by ticker through a server-side cursor (`ta_flow_research.BARS_SQL`, split-adjusted)."""
    from .db import connect

    out: list[tuple] = []
    with connect() as conn, conn.cursor(name="breakout_flow_bars") as cur:
        cur.itersize = 20_000
        cur.execute(tf.BARS_SQL, (LAST_EXIT,))
        for tk, rows in tf.by_ticker(cur):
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
    foreign = pair(days, per, FOREIGN_PAIR)
    no_volume = pair(days, per, NO_VOLUME_PAIR)

    cal20, rows20, _ = load_series(source_sql(fsql, horizon=20), with_cluster=False, horizon=20)
    days20, per20 = arrays(cal20, rows20, scope="all")
    h20 = pair(days20, per20, PRIMARY, embargo=research.embargo_for(20), block=research.block_for(20))

    s = smc_research.net_series(per, "BRK")
    state = smc_research._arm(s[0], s[1], blk, reps) if s else None             # noqa: SLF001 - the same arm summary as the SMC test

    result = {
        "rules": {"file": RULES_FILE, "commit": RULES_COMMIT},
        "window": [days[0].isoformat(), days[-1].isoformat()] if days else None,
        "forward_since": FORWARD_SINCE.isoformat(), "last_exit": LAST_EXIT.isoformat(), "candidate_rows": len(feats),
        "params": {"reps": reps, "block": blk, "embargo": emb, "hurdle_net": research.HURDLE_NET, "min_eff_blocks": research.MIN_EFF_BLOCKS,
                   "alpha": research.ALPHA, "q_max": research.Q_MAX, "swing_n": SWING_N, "vol_min": VOL_MIN, "first_gap": FIRST_GAP,
                   "buckets": BUCKETS},
        "primary": {"report": primary, "verdict": primary_verdict(primary)},
        "secondary": secondary_tests(h20, mirror, foreign, state, no_volume), "tags": tags,
    }
    if sensitivity:
        result["sensitivity"] = {}
        for name, kw in VARIANTS.items():
            cal, rws, _ = load_series(source_sql(fsql, horizon=5, **kw), with_cluster=False, horizon=5)
            d, p = arrays(cal, rws, scope="all")
            result["sensitivity"][name] = {"pair": list(PRIMARY), "report": pair(d, p, PRIMARY)}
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
    head = (f"Volume breakout x buyer concentration (rules {result['rules']['file']} @ {result['rules']['commit']}; window {w[0]}..{w[1]}; "
            f"out of sample from {result['forward_since']}; return windows end <= {result['last_exit']})")
    out = [head, ""]
    rep, v = result["primary"]["report"], result["primary"]["verdict"]
    out.append("PRIMARY: first volume breakout, 5 sessions, D = edge(B+) - edge(not B+), after sector + momentum controls and costs")
    if rep:
        for win in ("dev", "oos", "full"):
            x = rep[win]
            p = x["d"]["p"]
            out.append(f"  {win:4s} B+ n={x['a']['n']:>6} {iv(x['a'])} eff={x['a']['eff_blocks']} | not B+ n={x['b']['n']:>6} {iv(x['b'])} "
                       f"eff={x['b']['eff_blocks']} | D {iv(x['d'])}  p={'n/a' if p is None else round(p, 4)}")
    out.append(f"  BPI distinguishes breakouts: {v['bpi_distinguishes_breakouts']}; worth discussing as a signal: {v['worth_discussing_as_signal']}"
               + (f" ({'; '.join(v['reasons'])})" if v["reasons"] else ""))
    out += ["", "SECONDARY (exploratory; BH q over these five):"]
    for r in result["secondary"]:
        full = r.get("full") or {}
        body = iv(full.get("d")) if r["kind"] == "diff" else iv(full)
        out.append(f"  {r['name']:<50} {body}  q={'n/a' if r.get('q') is None else round(r['q'], 3)}")
    if result.get("sensitivity"):
        out += ["", "SENSITIVITY (full window; reported, never chosen from):"]
        for name, s in result["sensitivity"].items():
            out.append(f"  {name:<32} {s['pair'][0]} - {s['pair'][1]}: D {iv(((s['report'] or {}).get('full') or {}).get('d'))}")
    out += ["", "TAGS (research.py rows, sector + momentum adjusted, before cost / after cost):"]
    for tag, r in result["tags"].items():
        out.append(f"  {tag:<10} n={r['n']:>6} days={r['days']:>4} fac {iv(r.get('edge_fac'))}  net {iv(r.get('edge_net'))}  {r.get('strength', '')}")
    return "\n".join(out)

