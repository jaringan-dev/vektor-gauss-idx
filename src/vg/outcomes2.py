"""Outcome v2: forward returns a holder could actually have earned (audit 2026-11-07, plan phase 1).

What v1 (`engine.backfill_outcomes`) gets wrong, and what this does instead:

  * v1 enters at the CLOSE of the signal day. The signal only exists after the close (EOD 19:15), so nobody can buy there.
    v2 enters at the VWAP of the next session (value / volume): buying through day t+1 is what an EOD signal allows. The
    `open` column cannot be used: IDX fills it on only 4-8% of bars before 2025 (user decision 2026-11-07).
  * v1 adjusts only for 'split:' records read straight from corp_actions; 64 of those 136 are placements IDX did not price
    as a split (+/-14% fake returns), and rights, bonus and stock dividends are not adjusted at all (FORU, rights on
    22-Sep-2026, theoretical price Rp131 after Rp2,560: v1 recorded -95.8% where holders gained).
    v2 takes the adjustment from IDX itself: on an ex-date IDX resets the reference price (`prev`) to the theoretical price,
    so prev_t / close_(t-1) is the factor for splits, reverse splits, bonus and rights alike (it differs from 1 by > 2% on
    corporate-action days only). Cash dividends are not in `prev`; their factor comes from `adj_factor` (kind 'dividend').
    Together that is a total-return basis.
  * v1's benchmark (`market_breadth`) is computed under other rules than the tag returns (it drops no-trade days at the
    exit, uses raw prices). v2's benchmark (`market_breadth2`) uses exactly the same formula as the tag returns.

Nothing in v1 is touched: v2 writes only `signal_log.ret2_*` and `market_breadth2`.

    adjusted return = exit close / (entry price x product of the day factors after the entry day up to the exit day) - 1

A missing price is a gap, never a guess: no trade on t+1 means no entry (ret2 stays NULL); after the stock's last bar there is
no exit; between bars the last close carries forward (a suspended stock is worth its last price, for tags and benchmark alike).
"""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

WIB = ZoneInfo("Asia/Jakarta")

REF_JUMP = 0.02                     # same threshold as `audit.REF_JUMP`: a larger prev-vs-close gap is a corporate action
VWAP_TOLERANCE = 0.02               # a VWAP more than 2% outside the day's low-high is a bad bar: no entry
LIQUID_VALUE_IDR = 5_000_000_000    # the engine's liquid cut (engine.LIQUID_VALUE_IDR)
HORIZONS = (1, 3, 5, 10)
# Locked limit-up entry (audit stage 1 #4, 20 Nov 2026): a t+1 session that traded at ONE price (high == low) at least this far above
# IDX's reference price is a queue at the upper limit (ARA, or the acceleration board's tighter limit); a buyer joining the queue
# is not filled, so there is no entry. 428 stock-days locked >= 18% averaged +33% over the next 5 sessions (13,372 single-price
# up days in all, +6.9%): counting them as filled credits returns nobody could buy. LOCK_UP_SENSITIVITY is the strict variant
# `lock_report` compares against (read-only).
LOCK_UP = 0.05
LOCK_UP_SENSITIVITY = 0.18


# ---- pure (mirrors the SQL below; unit-tested) ------------------------------------------------------------------

def day_factor(prev: float | None, prev_close: float | None, div_factor: float | None = None) -> float:
    """The day's adjustment factor: IDX's reference-price reset (corporate actions) times the cash-dividend factor."""
    f = 1.0
    if prev and prev_close and prev > 0 and prev_close > 0 and abs(prev / prev_close - 1) > REF_JUMP:
        f = prev / prev_close
    if div_factor and div_factor > 0:
        f *= div_factor
    return f


def locked_up(high: float | None, low: float | None, close: float | None, prev: float | None, lock: float = LOCK_UP) -> bool:
    """A single-price session (high == low) that closed at least `lock` above the reference price: a limit-up queue, not fillable."""
    return bool(high and low and high == low and prev and prev > 0 and close and close >= prev * (1 + lock))


def entry_vwap(value: float | None, volume: float | None, low: float | None, high: float | None,
               prev: float | None = None, close: float | None = None, lock: float = LOCK_UP) -> float | None:
    """VWAP of the entry day, or None when nobody traded, the bar is impossible, or (when `prev` and `close` are given) the day was
    locked limit-up. Callers that pass only the first four arguments (risk_eval, zones_research) keep their old behaviour."""
    if not value or not volume or volume <= 0 or value <= 0:
        return None
    v = value / volume
    if low and high and (v < low * (1 - VWAP_TOLERANCE) or v > high * (1 + VWAP_TOLERANCE)):
        return None
    if locked_up(high, low, close, prev, lock):
        return None
    return v


def adjusted_return(entry: float | None, exit_close: float | None, factors_after_entry: list[float]) -> float | None:
    """exit / (entry x product of the factors of the days after the entry day, up to and including the exit day) - 1."""
    if not entry or not exit_close or entry <= 0 or exit_close <= 0:
        return None
    return exit_close / (entry * math.prod(factors_after_entry)) - 1


# ---- database -----------------------------------------------------------------------------------------------------

# One row per (ticker, calendar day) between the stock's first and last bar: the close carried forward over gaps, and the
# running sum of ln(day factor). The factor product between two days is exp(cum[x] - cum[e]).
# The thresholds are module constants inlined with str.format (CREATE TABLE AS takes no bind parameters); never user input.
_GRID = """
CREATE TEMP TABLE o2_grid ON COMMIT DROP AS
WITH cal AS (SELECT session_date, row_number() OVER (ORDER BY session_date)::int AS rn FROM trading_calendar),
span AS (SELECT ticker, min(session_date) AS d0, max(session_date) AS d1 FROM price_bars GROUP BY ticker),
bars AS (
    SELECT ticker, session_date, close::float8 AS close, volume::float8 AS volume, value::float8 AS value,
           high::float8 AS high, low::float8 AS low, prev::float8 AS prev,
           -- IDX rows only (source_tier 0): the Tier-3 fallback bars (vektorgauss_history, 14/15/25-Sep-2026) carry a `prev`
           -- already adjusted for corporate actions that happened LATER (FORU 14-Sep prev 190.36 = 3,720 x the 22-Sep rights
           -- factor), which would read as a corporate action and blow a return up by thousands of percent.
           CASE WHEN source_tier = 0 AND pc > 0 AND prev > 0 AND abs(prev / pc - 1) > {ref}
                THEN (prev / pc)::float8 ELSE 1.0 END AS f_ref
    FROM (SELECT *, lag(close) OVER (PARTITION BY ticker ORDER BY session_date) AS pc FROM price_bars) x),
divs AS (
    SELECT ticker, ex_date, exp(sum(ln(factor::float8))) AS f_div FROM adj_factor
    WHERE kind = 'dividend' AND factor > 0 GROUP BY ticker, ex_date),
grid AS (
    SELECT s.ticker, c.session_date, c.rn, b.close, b.volume, b.value, b.high, b.low, b.prev,
           coalesce(b.f_ref, 1.0) * coalesce(d.f_div, 1.0) AS f
    FROM span s
    JOIN cal c ON c.session_date BETWEEN s.d0 AND s.d1
    LEFT JOIN bars b ON b.ticker = s.ticker AND b.session_date = c.session_date
    LEFT JOIN divs d ON d.ticker = s.ticker AND d.ex_date = c.session_date),
cum AS (
    SELECT *, sum(ln(f)) OVER (PARTITION BY ticker ORDER BY rn) AS cum,
              count(close) OVER (PARTITION BY ticker ORDER BY rn) AS grp
    FROM grid)
SELECT ticker, session_date, rn, volume, value, high, low, close, prev,
       first_value(close) OVER (PARTITION BY ticker, grp ORDER BY rn) AS close_ff, cum,
       CASE WHEN volume > 0 AND value > 0
                 AND value / volume BETWEEN low * (1 - {tol}) AND high * (1 + {tol})
                 AND NOT (high = low AND prev > 0 AND close >= prev * (1 + {lock}))
            THEN value / volume END AS vwap
FROM cum
"""
_GRID_INDEXES = ("CREATE INDEX ON o2_grid (ticker, rn)", "CREATE INDEX ON o2_grid (session_date)", "ANALYZE o2_grid")

# Shared by the tag returns and the benchmark, so both use exactly one formula. t0 = signal day, e = t+1 (entry), xN = t+N.
_RETURNS = """
    SELECT t0.ticker, t0.session_date, t0.value AS value0,
           x1.close_ff  / (e.vwap * exp(x1.cum  - e.cum)) - 1 AS r1,
           x3.close_ff  / (e.vwap * exp(x3.cum  - e.cum)) - 1 AS r3,
           x5.close_ff  / (e.vwap * exp(x5.cum  - e.cum)) - 1 AS r5,
           x10.close_ff / (e.vwap * exp(x10.cum - e.cum)) - 1 AS r10,
           x20.close_ff / (e.vwap * exp(x20.cum - e.cum)) - 1 AS r20,
           CASE WHEN t0.close > 0 THEN x5.close_ff / (t0.close * exp(x5.cum - t0.cum)) - 1 END AS rc5,
           COALESCE(x5.volume > 0, false) AS x5_traded
    FROM o2_grid t0
    JOIN o2_grid e        ON e.ticker   = t0.ticker AND e.rn   = t0.rn + 1
    LEFT JOIN o2_grid x1  ON x1.ticker  = t0.ticker AND x1.rn  = t0.rn + 1
    LEFT JOIN o2_grid x3  ON x3.ticker  = t0.ticker AND x3.rn  = t0.rn + 3
    LEFT JOIN o2_grid x5  ON x5.ticker  = t0.ticker AND x5.rn  = t0.rn + 5
    LEFT JOIN o2_grid x10 ON x10.ticker = t0.ticker AND x10.rn = t0.rn + 10
    LEFT JOIN o2_grid x20 ON x20.ticker = t0.ticker AND x20.rn = t0.rn + 20
    WHERE t0.rn + 10 <= (SELECT max(rn) FROM o2_grid)
"""


# When a row counts as done (audit stage 1 #5, 20 Nov 2026). It used to be "as soon as the t+10 session exists", so a row whose 10-day
# exit bar was missing at that moment kept ret2_h10 NULL forever, even if the bar arrived later. Now: done once the 10-day return
# exists, or when there is no entry at all (r1 is NULL only when t+1 has no usable VWAP, and that never changes). A row with an entry
# but no 10-day exit stays pending and is looked at again the next night. The 33 signal_log / 21 signal_snapshot rows found on 20 Nov
# are FREN (merged into EXCL, last bar 16-Apr-2025) and MFIN (last bar 1-Oct-2025): delisted, so they stay pending (cheap).
_DONE = "CASE WHEN r.r10 IS NOT NULL OR r.r1 IS NULL THEN now() END"


def _grid_sql(lock: float = LOCK_UP) -> str:
    return _GRID.format(ref=float(REF_JUMP), tol=float(VWAP_TOLERANCE), lock=float(lock))


def backfill(*, full: bool = False) -> dict:
    """Fill `signal_log.ret2_*` (rows not done yet, or every row with `full`) and rebuild `market_breadth2`.

    A row is done once its t+10 session exists, whether or not it got an entry (`ret2_at` is set either way), so a stock that
    did not trade on t+1 is not recomputed every night. Returns counts."""
    from .db import connect
    from .engine import _log

    params = {"liq": LIQUID_VALUE_IDR}
    pending = "" if full else "AND s.ret2_at IS NULL"
    with connect() as conn, conn.cursor() as cur:
        cur.execute(_grid_sql())
        for stmt in _GRID_INDEXES:
            cur.execute(stmt)
        cur.execute(
            f"""
            WITH r AS ({_RETURNS})
            UPDATE signal_log s
            SET ret2_h1 = r.r1, ret2_h3 = r.r3, ret2_h5 = r.r5, ret2_h10 = r.r10, ret2c_h5 = r.rc5, ret2_at = {_DONE}
            FROM r
            WHERE s.ticker = r.ticker AND s.session_date = r.session_date {pending}
            """,
            params,
        )
        rows = cur.rowcount
        # The frozen forward record (signal_snapshot, B13) gets the same outcome columns from the same query.
        cur.execute(
            f"""
            WITH r AS ({_RETURNS})
            UPDATE signal_snapshot s
            SET ret2_h1 = r.r1, ret2_h3 = r.r3, ret2_h5 = r.r5, ret2_h10 = r.r10, ret2c_h5 = r.rc5, ret2_at = {_DONE}
            FROM r
            WHERE s.ticker = r.ticker AND s.session_date = r.session_date {pending}
            """,
            params,
        )
        # Every stock-day that traded, same formula: the universe the benchmark AND research.py ("Is the edge real?") use.
        # Rebuilt whole (cheap, and it keeps everything consistent with the factors as they stand today).
        cur.execute("TRUNCATE ret2_daily")
        cur.execute(
            f"""
            INSERT INTO ret2_daily (session_date, ticker, value, r1, r3, r5, r10, rc5, r20, x5_traded)
            SELECT session_date, ticker, value0, r1, r3, r5, r10, rc5, r20, x5_traded
            FROM ({_RETURNS} AND t0.volume > 0 AND t0.close > 0) r
            """
        )
        # Equal-weight benchmark from those rows.
        cur.execute("TRUNCATE market_breadth2")
        cur.execute(
            """
            INSERT INTO market_breadth2 (session_date, n_all, ret2_h1_all, ret2_h3_all, ret2_h5_all, ret2_h10_all, hit2_h5_all,
                                         ret2c_h5_all, n_liquid, ret2_h5_liquid, hit2_h5_liquid)
            SELECT session_date, count(r5), avg(r1), avg(r3), avg(r5), avg(r10), avg((r5 > 0)::int)::float8, avg(rc5),
                   count(r5) FILTER (WHERE value > %(liq)s), avg(r5) FILTER (WHERE value > %(liq)s),
                   (avg((r5 > 0)::int) FILTER (WHERE value > %(liq)s))::float8
            FROM ret2_daily GROUP BY session_date
            """,
            params,
        )
        days = cur.rowcount
        cur.execute("SELECT count(*), count(ret2_h5) FROM signal_log WHERE ret2_at IS NOT NULL")
        done, with_entry = cur.fetchone()
        _log(cur, "backfill_outcomes2", datetime.now(WIB).date(), "ok", rows, None)
    return {"updated": rows, "breadth_days": days, "done": done, "with_entry": with_entry}


def lock_report(locks: tuple[float, ...] = (LOCK_UP, LOCK_UP_SENSITIVITY)) -> list[dict]:
    """READ-ONLY sensitivity of the locked limit-up rule: for each threshold, how many stock-days of the universe (every traded t0 with a
    t+1 entry before the rule) and of the evaluated tag rows lose their entry, and the universe's 5-day mean with and without them.
    Builds the grid with the rule switched off in a transaction that is rolled back: nothing is written."""
    from .db import connect
    from .engine import EVAL_SOURCE

    out: list[dict] = []
    with connect() as conn, conn.cursor() as cur:
        cur.execute(_grid_sql(lock=1e9))                     # rule off: every candidate entry still has its VWAP
        for stmt in _GRID_INDEXES:
            cur.execute(stmt)
        cur.execute(f"""CREATE TEMP TABLE o2_lk ON COMMIT DROP AS
            SELECT r.ticker, r.session_date, r.r5, e.high, e.low, e.close, e.prev FROM ({_RETURNS} AND t0.volume > 0 AND t0.close > 0) r
            JOIN o2_grid t ON t.ticker = r.ticker AND t.session_date = r.session_date
            JOIN o2_grid e ON e.ticker = r.ticker AND e.rn = t.rn + 1
            WHERE r.r5 IS NOT NULL""")
        for lock in locks:
            def hit(a: str = "") -> str:
                return f"({a}high = {a}low AND {a}prev > 0 AND {a}close >= {a}prev * (1 + %(lock)s))"

            cur.execute(f"""SELECT count(*), count(*) FILTER (WHERE {hit()}), avg(r5), avg(r5) FILTER (WHERE NOT {hit()}),
                                   avg(r5) FILTER (WHERE {hit()})
                            FROM o2_lk""", {"lock": lock})
            n, n_hit, m_all, m_keep, m_hit = cur.fetchone()
            cur.execute(f"""SELECT s.tag, count(*), count(*) FILTER (WHERE {hit('k.')})
                            FROM (SELECT DISTINCT tag, session_date, ticker FROM {EVAL_SOURCE} x) s
                            JOIN o2_lk k ON k.ticker = s.ticker AND k.session_date = s.session_date
                            GROUP BY s.tag ORDER BY 3 DESC""", {"lock": lock})
            tags = [{"tag": t, "n": int(a), "removed": int(b)} for t, a, b in cur.fetchall()]
            out.append({"lock": lock, "universe": int(n), "removed": int(n_hit), "mean_r5_all": _f(m_all), "mean_r5_kept": _f(m_keep),
                        "mean_r5_removed": _f(m_hit), "tags": tags})
        conn.rollback()
    return out


def _f(v):
    return None if v is None else float(v)


def compare(since: date | None = None) -> list[dict]:
    """Per tag, the v1 and v2 numbers side by side: edge at 5 sessions vs the equal-weight universe, hit rate, and v2 on the
    liquid subset. Only rows that have BOTH outcomes, so the two columns describe the same signals."""
    from .db import connect

    params: dict = {"liq": LIQUID_VALUE_IDR}
    since_clause = ""
    if since is not None:
        since_clause = " AND s.session_date >= %(since)s"
        params["since"] = since
    with connect() as conn, conn.cursor() as cur:
        conn.read_only = True
        cur.execute(
            f"""
            SELECT s.tag, count(*) AS n,
                   avg(s.ret_h5 - m.ret_h5_all)                        AS edge1_h5,
                   avg((s.ret_h5 > 0)::int)::float8                     AS hit1,
                   avg(s.ret2_h5 - m2.ret2_h5_all)                     AS edge2_h5,
                   avg((s.ret2_h5 > 0)::int)::float8                    AS hit2,
                   avg(s.ret2c_h5 - m2.ret2c_h5_all)                   AS edge2c_h5,
                   count(*) FILTER (WHERE p.value > %(liq)s)           AS n_liquid,
                   avg(s.ret2_h5 - m2.ret2_h5_liquid) FILTER (WHERE p.value > %(liq)s) AS edge2_h5_liquid,
                   count(*) FILTER (WHERE abs(s.ret_h5 - s.ret2c_h5) > 0.05) AS n_moved
            FROM signal_log s
            JOIN market_breadth m USING (session_date)
            JOIN market_breadth2 m2 USING (session_date)
            JOIN price_bars p ON p.session_date = s.session_date AND p.ticker = s.ticker
            WHERE s.ret_h5 IS NOT NULL AND s.ret2_h5 IS NOT NULL{since_clause}
            GROUP BY s.tag ORDER BY n DESC
            """,
            params,
        )
        cols = [d[0] for d in cur.description]
        return [{k: (float(v) if isinstance(v, Decimal) else v) for k, v in zip(cols, r, strict=True)} for r in cur.fetchall()]
