"""Test of the number-of-shareholders idea (`vg research-holders`), pre-registered in CHECKPOINT.md BEFORE any return is looked at.

Hypothesis (approved 8 Nov 2026): the number of holders falls, the price is flat, and the stock then does better than its peers.
The signal is the change in the holder count between the two months of ONE monthly registry report (LBRE), `chg = holders /
holders_prev - 1` (`free_float_monthly`), so the two numbers share one definition (the report's template changed between Jan and
Jun 2026; levels are never compared across reports).

Tags (one flag per report, on the report's flag day):

    HOLD-DOWN       chg at or below the 20th percentile of the reference            (the holder count fell the most)
    HOLD-DOWN-FLAT  the same AND the 20-session price change in the middle three quintiles   (the stated hypothesis)
    HOLD-UP         chg at or above the 80th percentile of the reference            (the mirror: should do worse if the story is true)

No look-ahead: the flag day is the first session on or after the announcement date, entry is the VWAP of the next session
(`ret2_daily`), and the 20th/80th percentiles come from the liquid stocks' reports ANNOUNCED BEFORE the flag day, in the previous
REF_DAYS calendar days, same template basis, with at least MIN_REF of them. (Ranking a report against the others of the same month
would use reports that are not public yet when the early ones come out: the first draft said that; corrected before the freeze.)
The price-change cut-offs are the 20th/80th percentiles of the 20-session change (to the close before the flag day) of the LIQUID
stocks on that day; a stock is "flat" when its change lies above the 20th and up to the 80th. The cut-offs come from liquid stocks
and are applied to every stock, so the 'all stocks' scope uses the same rule.

Reports with a missing or non-positive count, no trading session after the announcement, or |chg| >= MAX_ABS_CHG (a probable corporate
action, merge of registers or change of definition) are left out of every group; `coverage` reports how many.

The measuring is `research.py` unchanged, at horizons 5 and 20 sessions (`research.run(horizon=...)`): size x liquidity leave-out
benchmark, sector + momentum controls, per-signal costs, block bootstrap, two-way clustering, half-year folds, BH q-values. Passing needs
q_net below Q_PASS (0.05: the 0.10 line split over the two horizons, owner's decision 20 Nov 2026) on top of research.strength(). At
horizon 20 a pass also needs at least MIN_BLOCKS_H20 (25) distinct 20-session blocks that contain a signal (owner's decision 20 Nov
2026): research's MIN_DAYS (150 signal days) is only ~7.5 blocks of 20, and LBRE flags bunch on 10-20 sessions a month. Fewer = "too
little data", never a pass.

In-sample data = reports whose flag day is on or before IN_SAMPLE_UNTIL (the freeze date). `run` may only be used after the LBRE
backfill is finished (or its failed months are written down) and `coverage` has been reported (CHECKPOINT.md, 20 Nov 2026).

PROCESS GUARD: `run` refuses until `PREREGISTRATION_FROZEN` is set (by the commit that freezes the rules in CHECKPOINT.md). `coverage`
reads no returns (it counts reports and flags) and may be used any time. Stored rows only, no feed call.
"""

from __future__ import annotations

from datetime import date

from . import research

TAGS = ("HOLD-DOWN", "HOLD-DOWN-FLAT", "HOLD-UP")
HORIZONS = (5, 20)
Q_PASS = research.Q_MAX / len(HORIZONS)        # 0.05
SNAPSHOT_NAME = "holders_research_v1"

# Rules fixed in the pre-registration (see the module text). Each is a constant from code, never user input.
QUANTILE_LO = 0.2
QUANTILE_HI = 0.8
MAX_ABS_CHG = 0.5          # |holders / holders_prev - 1| at or above this: left out
REF_DAYS = 90              # calendar days of earlier flag days that make the reference for the percentiles of chg
MIN_REF = 100              # reports the reference needs (else no flag that day)
PRICE_WINDOW = 20          # sessions of price change, measured to the close BEFORE the flag day

MIN_BLOCKS_H20 = 25         # horizon 20: distinct 20-session blocks with a signal a pass needs (owner's decision 20 Nov 2026)

# The freeze (CHECKPOINT.md, 2026-11-20; the freezing commit is the one that set this line: `git log -S PREREGISTRATION_FROZEN`).
# While None, `run` refuses.
PREREGISTRATION_FROZEN: str | None = "CHECKPOINT.md 2026-11-20"
IN_SAMPLE_UNTIL = date(2026, 11, 20)   # in-sample = flag days on or before the freeze date
FORWARD_SINCE = date(2026, 11, 23)     # forward test = flag days from the first session after the freeze (reports announced later)

_LIQ = research.LIQUID_VALUE_IDR

_CTES = f"""
WITH si AS (SELECT session_date, row_number() OVER (ORDER BY session_date)::int AS i FROM market_breadth2),
rep AS (
  SELECT f.ticker, f.month_end, f.holders::float8 / f.holders_prev - 1 AS chg, f.holders_basis AS basis,
         (SELECT min(s.session_date) FROM si s WHERE s.session_date >= f.announced_at::date) AS t
  FROM free_float_monthly f
  WHERE f.holders > 0 AND f.holders_prev > 0 AND f.holders_basis IS NOT NULL
),
ok AS (SELECT * FROM rep WHERE t IS NOT NULL AND abs(chg) < {MAX_ABS_CHG!r}),
px AS (
  SELECT o.ticker, o.month_end, o.chg, o.basis, o.t, (p.value >= {_LIQ!r}) AS liq
  FROM ok o JOIN price_bars p ON p.session_date = o.t AND p.ticker = o.ticker
),
cut AS (
  SELECT d.t, d.basis,
         percentile_cont({QUANTILE_LO!r}) WITHIN GROUP (ORDER BY r.chg) AS lo,
         percentile_cont({QUANTILE_HI!r}) WITHIN GROUP (ORDER BY r.chg) AS hi, count(*) AS n_ref
  FROM (SELECT DISTINCT t, basis FROM px) d
  JOIN px r ON r.liq AND r.basis = d.basis AND r.t < d.t AND r.t >= d.t - {REF_DAYS}
  GROUP BY d.t, d.basis HAVING count(*) >= {MIN_REF}
),
fdi AS (SELECT s.session_date AS t, s.i FROM si s WHERE s.session_date IN (SELECT t FROM px)),
cs AS (
  SELECT fdi.t, a1.ticker, a1.close_adj / a21.close_adj - 1 AS pchg, (p.value >= {_LIQ!r}) AS liq
  FROM fdi
  JOIN si s1 ON s1.i = fdi.i - 1
  JOIN si s21 ON s21.i = fdi.i - {PRICE_WINDOW + 1}
  JOIN price_bars_adj a1 ON a1.session_date = s1.session_date
  JOIN price_bars_adj a21 ON a21.session_date = s21.session_date AND a21.ticker = a1.ticker AND a21.close_adj > 0
  JOIN price_bars p ON p.session_date = fdi.t AND p.ticker = a1.ticker
),
pq AS (
  SELECT t, percentile_cont({QUANTILE_LO!r}) WITHIN GROUP (ORDER BY pchg) FILTER (WHERE liq) AS plo,
            percentile_cont({QUANTILE_HI!r}) WITHIN GROUP (ORDER BY pchg) FILTER (WHERE liq) AS phi
  FROM cs GROUP BY t
),
sig AS (
  SELECT x.t, x.ticker, x.liq, x.basis, x.chg, c.lo, c.hi, cs.pchg, pq.plo, pq.phi
  FROM px x
  JOIN cut c ON c.t = x.t AND c.basis = x.basis
  LEFT JOIN cs ON cs.t = x.t AND cs.ticker = x.ticker
  LEFT JOIN pq ON pq.t = x.t
),
tg AS (
  SELECT t, ticker, liq, 'HOLD-DOWN' AS tag FROM sig WHERE chg <= lo
  UNION ALL SELECT t, ticker, liq, 'HOLD-DOWN-FLAT' FROM sig WHERE chg <= lo AND pchg > plo AND pchg <= phi
  UNION ALL SELECT t, ticker, liq, 'HOLD-UP' FROM sig WHERE chg >= hi
)
"""

SIGNALS = _CTES + "SELECT t AS session_date, ticker, tag FROM tg"

# What `coverage` counts: reports and flags only. It must never read a return (the pre-registration allows it before the freeze).
COVERAGE = _CTES + f"""
SELECT (SELECT count(*) FROM free_float_monthly) AS reports_total,
       (SELECT count(*) FROM rep) AS holders_usable,
       (SELECT count(*) FROM rep WHERE t IS NULL) AS no_session,
       (SELECT count(*) FROM rep WHERE t IS NOT NULL AND abs(chg) >= {MAX_ABS_CHG!r}) AS extreme_left_out,
       (SELECT count(*) FROM px) AS with_price_bar,
       (SELECT count(*) FROM px WHERE liq) AS liquid_reports,
       (SELECT count(*) FROM sig) AS with_reference,
       (SELECT min(t) FROM sig) AS first_flag_day, (SELECT max(t) FROM sig) AS last_flag_day,
       (SELECT count(*) FROM tg WHERE tag = 'HOLD-DOWN') AS hold_down,
       (SELECT count(*) FROM tg WHERE tag = 'HOLD-DOWN' AND liq) AS hold_down_liquid,
       (SELECT count(*) FROM tg WHERE tag = 'HOLD-DOWN-FLAT') AS hold_down_flat,
       (SELECT count(*) FROM tg WHERE tag = 'HOLD-DOWN-FLAT' AND liq) AS hold_down_flat_liquid,
       (SELECT count(*) FROM tg WHERE tag = 'HOLD-UP') AS hold_up,
       (SELECT count(*) FROM tg WHERE tag = 'HOLD-UP' AND liq) AS hold_up_liquid,
       (SELECT count(DISTINCT t) FROM tg WHERE tag = 'HOLD-DOWN-FLAT' AND liq) AS flag_days_down_flat_liquid
"""


def source(horizon: int, until: date | None = None) -> str:
    """The rows research.py reads instead of the tag rows: (session_date, ticker, tag, ret2_h5). The return is the stock's own
    return over `horizon` sessions from the next session's VWAP (`ret2_daily`), supplied under the query's historical name `ret2_h5`.
    `until` keeps only flag days on or before that date (the in-sample cut at the freeze)."""
    if horizon not in research.HORIZONS:
        raise ValueError(f"horizon must be one of {sorted(research.HORIZONS)}")
    col = research.HORIZONS[horizon]
    cut = f" AND g.session_date <= DATE '{until.isoformat()}'" if until is not None else ""
    return f"""(
  SELECT g.session_date, g.ticker, g.tag, r.{col} AS ret2_h5
  FROM ({SIGNALS}) g JOIN ret2_daily r ON r.session_date = g.session_date AND r.ticker = g.ticker
  WHERE r.{col} IS NOT NULL{cut}
)"""


def coverage() -> dict:
    """Counts of reports and flags (no returns): the cover check the pre-registration asks for before the return data is opened."""
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(COVERAGE)
        cols = [d.name for d in cur.description]
        return dict(zip(cols, cur.fetchone(), strict=True))


def run(*, backfill_complete: bool = False, reps: int = research.REPS, horizons: tuple[int, ...] = HORIZONS) -> dict:
    """The pre-registered in-sample measuring: research.run at each horizon on flag days up to IN_SAMPLE_UNTIL, with the distinct
    distinct signal blocks per tag in research's `signal_blocks`. {"horizons": {5: payload, 20: payload}, "frozen": ..., "q_pass": ...}. Refuses before the freeze."""
    if PREREGISTRATION_FROZEN is None:
        raise RuntimeError("the holders test is not frozen (PREREGISTRATION_FROZEN is None): its rules must be committed in CHECKPOINT.md "
                           "before any return is looked at. `coverage()` is allowed; `run()` is not.")
    if not backfill_complete:
        raise RuntimeError("the holders test runs only after the LBRE backfill is finished (or its failed months are written down) and "
                           "`coverage` has been reported (CHECKPOINT.md, 20 Nov 2026); confirm with backfill_complete=True "
                           "(CLI: --backfill-complete).")
    out = {h: research.run(None, reps=reps, source=source(h, until=IN_SAMPLE_UNTIL), horizon=h) for h in horizons}
    return {"frozen": PREREGISTRATION_FROZEN, "in_sample_until": IN_SAMPLE_UNTIL.isoformat(), "forward_since": FORWARD_SINCE.isoformat(),
            "q_pass": Q_PASS, "min_blocks_h20": MIN_BLOCKS_H20, "tags": list(TAGS), "horizons": out}


def passes(result: dict, horizon: int = 5) -> bool:
    """Pure. The pre-registered pass rule for ONE tag result of research.analyze: research's own `strength` says Candidate and
    q_net is below Q_PASS (the 0.10 line split over the two horizons); at horizon 20 also >= MIN_BLOCKS_H20 blocks with a signal
    (research's `signal_blocks`; missing counts as too little data)."""
    q = result.get("q_net")
    ok = str(result.get("strength", "")).startswith("Candidate") and q is not None and q < Q_PASS
    if horizon == 20:
        ok = ok and (result.get("signal_blocks") or 0) >= MIN_BLOCKS_H20
    return ok


def data_verdict(result: dict, horizon: int) -> str | None:
    """Pure. "too little data" when horizon 20 has fewer than MIN_BLOCKS_H20 blocks with a signal, else None."""
    if horizon == 20 and (result.get("signal_blocks") or 0) < MIN_BLOCKS_H20:
        return "too little data"
    return None


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload, default=str)))
