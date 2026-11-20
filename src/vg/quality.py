"""EOD quality gate (ARSITEKTUR-DATA-v1 K4).

`compute` turns whatever is in the tables into signals. If the day's inputs are broken (the 14/15/25 Sep price
gap: 5 rows instead of ~962), the signals are silently wrong and — worse — get scored by `eval` later. The gate
runs between collection and compute: any BLOCK finding stops `compute` for that run and alerts; WARN findings
are reported but never stop the pipeline (secondary sources legitimately wobble).

Rules are pure functions of plain numbers (unit-tested); `load_facts` is the only DB-touching part. They reuse
the thresholds of the dashboard's freshness strip so the strip and the gate can never disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .web import freshness as fr

BLOCK, WARN = "BLOCK", "WARN"


@dataclass(frozen=True)
class Finding:
    level: str
    key: str
    text: str


@dataclass
class Facts:
    day: date
    price_counts: dict = field(default_factory=dict)        # date -> rows (recent window incl. `day`)
    ohlc_violations: int = 0                                 # high<low, close outside [low,high] on traded rows
    nonpositive_close: int = 0
    negative_volume: int = 0
    open_out_of_range: int = 0
    index_rows: int = 0                                      # COMPOSITE row present for `day` (0/1)
    fallback_rows: int = 0                                   # rows on `day` from a non-primary source
    in_calendar: bool = True


def evaluate(f: Facts) -> list[Finding]:
    out: list[Finding] = []
    n = f.price_counts.get(f.day, 0)
    base = fr.baseline(f.price_counts, f.day)
    if not f.in_calendar:
        out.append(Finding(BLOCK, "calendar", f"{fr.fmt_date(f.day)} bukan hari bursa terkonfirmasi"))
    if n == 0:
        out.append(Finding(BLOCK, "price_missing", f"tidak ada baris harga untuk {fr.fmt_date(f.day)}"))
    elif base and n / base < fr.GAP_RATIO:
        out.append(Finding(BLOCK, "price_gap", f"harga bolong: {n} saham vs normal ≈ {round(base)}"))
    elif base and n / base < fr.PARTIAL_RATIO:
        out.append(Finding(WARN, "price_partial", f"harga parsial: {n} saham vs normal ≈ {round(base)}"))
    if f.ohlc_violations:
        out.append(Finding(BLOCK, "ohlc", f"{f.ohlc_violations} baris melanggar high≥low / close dalam rentang"))
    if f.nonpositive_close:
        out.append(Finding(BLOCK, "close_nonpositive", f"{f.nonpositive_close} baris close ≤ 0"))
    if f.negative_volume:
        out.append(Finding(BLOCK, "volume_negative", f"{f.negative_volume} baris volume/nilai negatif"))
    if f.open_out_of_range:
        out.append(Finding(WARN, "open_range", f"{f.open_out_of_range} baris `open` di luar [low, high]"))
    if not f.index_rows:
        out.append(Finding(WARN, "index_missing", "indeks COMPOSITE belum ada → RS vs IHSG akan kosong"))
    if f.fallback_rows:
        out.append(Finding(WARN, "fallback_source", f"{f.fallback_rows} baris dari sumber cadangan (harga mungkin disesuaikan)"))
    return out


def evaluate_broker(day: date, universe: int, stored: int) -> list[Finding]:
    """The broker check, run AFTER `collect-broker-summary --full` (never before it: the pre-compute gate used to count the day's
    broker rows before they were fetched, so it said "broker 0 saham vs normal ≈ 285" every night from 2 to 12 Nov 2026 and could not
    tell a failed collection from a normal one). Compares what is stored with the universe THAT run selected tonight, not with a
    median of earlier days: the universe shrinks and grows with the market's liquidity (410 -> 343 names, 29 Oct - 12 Nov) and
    that is the rule working. WARN only: a Tier-3 outage must never stop the pipeline."""
    if universe <= 0:
        return []
    when = fr.fmt_date(day)
    if stored <= 0:
        return [Finding(WARN, "broker_missing",
                        f"tidak ada broker tersimpan untuk {when}: 0 dari {universe} saham universe malam ini "
                        "(feed belum terbit / kuota / error?) — jalankan `vg collect-broker-summary --full` lagi")]
    if stored / universe < fr.PARTIAL_RATIO:
        return [Finding(WARN, "broker_partial",
                        f"broker {stored} dari {universe} saham universe malam ini ({universe - stored} belum tersimpan)")]
    return []


# Broker snapshot check (audit stage 2 #2, 20 Nov 2026). The gross ladder (`broker_levels`, top-25 buyers and sellers) and the complete
# table (`broker_flows_full`) come from separate feed calls for the same day; they must agree rung by rung. On 2 Nov 2026 the ladder
# fetched at 19:19 and the full table fetched on 6 Nov disagreed on 980 rungs of 121 stocks (up to 3% of the day's value in the cohort
# bounds), and which call was final is not known. A ticker-day is a mismatch when any rung differs from the full table's value for that
# broker and side by more than SNAPSHOT_TOLERANCE of the rung (a broker missing from the full table counts as 0). Only ticker-days that
# have BOTH tables are judged. flags.py marks the broker-based signals of those ticker-days (`broker_snapshot_mismatch`).
SNAPSHOT_TOLERANCE = 0.01


def snapshot_mismatch_sql(day_filter: str) -> str:
    """(session_date, ticker, rungs, mismatched) for every judged ticker-day with at least one mismatched rung. `day_filter` is SQL from
    code only (a date bind or a join), applied to the full-table day list."""
    return f"""
        SELECT l.session_date, l.ticker, count(*) AS rungs,
               count(*) FILTER (WHERE abs(l.val - COALESCE(CASE WHEN l.side = 'B' THEN f.buy_val ELSE f.sell_val END, 0))
                                      > {SNAPSHOT_TOLERANCE} * l.val) AS mismatched
        FROM broker_levels l
        JOIN (SELECT DISTINCT session_date, ticker FROM broker_flows_full WHERE {day_filter}) h USING (session_date, ticker)
        LEFT JOIN broker_flows_full f ON f.session_date = l.session_date AND f.ticker = l.ticker AND f.broker_code = l.broker_code
        WHERE l.val > 0
        GROUP BY l.session_date, l.ticker
        HAVING count(*) FILTER (WHERE abs(l.val - COALESCE(CASE WHEN l.side = 'B' THEN f.buy_val ELSE f.sell_val END, 0))
                                      > {SNAPSHOT_TOLERANCE} * l.val) > 0"""


def rung_mismatch(ladder_val: float | None, full_val: float | None, tol: float = SNAPSHOT_TOLERANCE) -> bool:
    """The rule above for one rung, in Python (mirrors the SQL; unit-tested)."""
    if not ladder_val or ladder_val <= 0:
        return False
    return abs(ladder_val - (full_val or 0.0)) > tol * ladder_val


def evaluate_snapshot(day: date, mismatched: list[tuple[str, int, int]]) -> list[Finding]:
    """`mismatched`: (ticker, rungs, mismatched rungs) of the day. WARN only: the feed's two calls disagree, nothing is blocked."""
    if not mismatched:
        return []
    worst = sorted(mismatched, key=lambda r: -r[2])[:5]
    shown = ", ".join(f"{t} {m}/{n}" for t, n, m in worst)
    return [Finding(WARN, "broker_snapshot", f"ladder broker ≠ tabel lengkap untuk {len(mismatched)} saham pada {fr.fmt_date(day)} "
                                             f"(rung beda > {SNAPSHOT_TOLERANCE:.0%}: {shown}); sinyal broker hari itu ditandai "
                                             "`broker_snapshot_mismatch` saat `vg flag-signals`")]


def load_snapshot_mismatch(day: date) -> list[tuple[str, int, int]]:
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(snapshot_mismatch_sql("session_date = %(d)s") + " ORDER BY 4 DESC", {"d": day})
        return [(t, int(n), int(m)) for _d, t, n, m in cur.fetchall()]


def blocked(findings: list[Finding]) -> bool:
    return any(x.level == BLOCK for x in findings)


def format_report(day: date, findings: list[Finding], title: str = "Gerbang kualitas") -> str:
    if not findings:
        return f"{title} {fr.fmt_date(day)}: lolos, tanpa temuan."
    head = "DIBLOKIR" if blocked(findings) else "lolos dengan peringatan"
    lines = [f"{title} {fr.fmt_date(day)}: {head}"]
    lines += [f"  [{x.level}] {x.key}: {x.text}" for x in findings]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

def load_facts(day: date | None = None) -> Facts:
    from datetime import timedelta

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        if day is None:
            cur.execute("SELECT max(session_date) FROM trading_calendar")
            day = cur.fetchone()[0]
        since = day - timedelta(days=int(fr.BASELINE_DAYS * 1.6) + 7)
        cur.execute("SELECT session_date, count(*) FROM price_bars WHERE session_date BETWEEN %s AND %s GROUP BY 1", (since, day))
        price = {d: int(n) for d, n in cur.fetchall()}
        cur.execute("SELECT count(*) FROM trading_calendar WHERE session_date = %s", (day,))
        in_cal = cur.fetchone()[0] > 0
        cur.execute(
            """
            SELECT count(*) FILTER (WHERE volume > 0 AND low > 0 AND (high < low OR close < low OR close > high)),
                   count(*) FILTER (WHERE close <= 0),
                   count(*) FILTER (WHERE volume < 0 OR value < 0),
                   count(*) FILTER (WHERE volume > 0 AND open > 0 AND low > 0 AND (open < low OR open > high)),
                   count(*) FILTER (WHERE source <> 'idx_stock_summary')
            FROM price_bars WHERE session_date = %s
            """,
            (day,),
        )
        ohlc, nonpos, negv, openr, fb = (int(x or 0) for x in cur.fetchone())
        cur.execute("SELECT count(*) FROM index_bars WHERE session_date = %s AND index_code = 'COMPOSITE'", (day,))
        idx = int(cur.fetchone()[0])
    return Facts(day=day, price_counts=price, ohlc_violations=ohlc, nonpositive_close=nonpos,
                 negative_volume=negv, open_out_of_range=openr, index_rows=idx, fallback_rows=fb, in_calendar=in_cal)


def load_broker_facts(day: date | None = None) -> tuple[date | None, int, int]:
    """(day, names in tonight's broker universe, how many of them have broker rows stored). Read-only: it asks the collector for the
    plan it WOULD run, so the universe is the one the collector itself selected (watchlist + holdings + liquid + radar)."""
    from .collect import plan_broker_full

    plan = plan_broker_full(session_date=day)
    return plan["latest"], len(plan["universe"]), len(plan["have"])
