"""Backtest of the mechanical stop/target rule in `risk.py`, per pattern (RENCANA-ROMBAK-UI-v3 §9).

The UI shows a stop at (reference − 2 x ATR14) and targets at 1R/2R/3R. Those are arithmetic until measured. This module
replays the rule on every historical pattern signal and asks the only question that matters: after costs, did entering at
the reference price and exiting on whichever comes first — stop, target, or a 10-trading-day time exit — beat doing
nothing special? The same rule is also applied to ALL stocks on the same days, because a rule can look good simply
because the market went up.

Replay rules (all conservative):
  * entry = the signal day's close (the same reference price the UI uses); bars after it are replayed one by one
  * a gap through the stop exits at the open (worse than planned); a gap through the target exits at the open
  * if stop and target are both inside one bar's range, the STOP is assumed to hit first
  * no hit within HORIZON trading days -> exit at that day's close
  * prices are adjusted for splits/bonus issues (price_adj); cash dividends are not (a small, real price drop)
  * round-trip trading cost ROUND_TRIP_COST is subtracted from every trade
  * only signals with HORIZON later bars are used (matured), so nothing is judged on partial information

What the daily candle cannot say, and what is measured instead of assumed (audit 2026-11-12):
  * AMBIGUOUS bars: when one bar's range holds both levels, the order is unknown. Every trade is also replayed with the TARGET
    assumed first on those bars; the share of such trades and both results are reported (`ambiguous_pct`, `net`,
    `net_target_first`). If the sign does not change between the two, the ambiguity does not matter.
  * MAE / MFE: how far the price went against (MAE) and for (MFE) a trade before it closed, in units of R (R = entry - stop),
    averaged per exit kind (stop / target / time). Plus, independent of any exit, how often the price merely LEFT ALONE touched
    +1R, +2R, +3R or the stop level within the horizon (`path`). They tell a wrong signal from a badly placed exit.

Pure functions (`simulate`, `evaluate`) are unit-tested with synthetic bars; `load_inputs` is the only DB part.
Retrospective by construction: it replays history, it is not a forward test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from . import risk

HORIZON = 10                  # trading days a trade may stay open
ROUND_TRIP_COST = 0.017       # same assumption as the forward-test gate (web/status.py)
TARGET_R = (1.0, 2.0, 3.0)
LIQUID_VALUE_IDR = 5_000_000_000
BASELINE = "ALL STOCKS"       # the same rule applied to every stock with an ATR on those days


@dataclass(frozen=True)
class Bar:
    o: float | None
    h: float
    l: float
    c: float


@dataclass(frozen=True)
class Sig:
    day: date
    ticker: str
    tag: str
    liquid: bool


KINDS = ("stop", "target", "time")


@dataclass(frozen=True)
class Trade:
    """One replayed trade. `hi` / `lo` are the best and worst PRICES reached while the trade was open (for MFE and MAE).

    They are measured over every bar BEFORE the exit bar plus the exit bar's open and the exit fill itself, never over the
    exit bar's own high/low: inside that bar the order of the high and the low is unknown, so counting them would credit a
    stopped-out trade with an excursion it may never have had. A time exit has no such bar (it closes at the last close), so
    its last bar counts in full. `ambiguous` = the exit bar's range held BOTH the stop and the target (no gap), the case where
    the daily candle cannot say which came first."""
    kind: str
    price: float
    hi: float
    lo: float
    ambiguous: bool = False


def trace(entry: float, stop: float, target: float, bars: list[Bar], tie: str = "stop") -> Trade:
    """Replay `bars` after entry. `tie` decides the order when stop and target are both inside one bar's range:
    'stop' (the default, the pessimistic bound) or 'target' (the optimistic bound). See the module docstring for the rules."""
    hi = lo = entry
    for b in bars:
        if b.o is not None:
            if b.o <= stop:
                return Trade("stop", b.o, hi, min(lo, b.o))
            if b.o >= target:
                return Trade("target", b.o, max(hi, b.o), lo)
        hit_stop, hit_target = b.l <= stop, b.h >= target
        if hit_stop or hit_target:
            o = b.o if b.o is not None else entry
            if hit_stop and hit_target:
                if tie == "target":
                    return Trade("target", target, max(hi, o, target), min(lo, o), True)
                return Trade("stop", stop, max(hi, o), min(lo, o, stop), True)
            if hit_stop:
                return Trade("stop", stop, max(hi, o), min(lo, o, stop))
            return Trade("target", target, max(hi, o, target), min(lo, o))
        hi, lo = max(hi, b.h), min(lo, b.l)
    return Trade("time", bars[-1].c, hi, lo)


def simulate(entry: float, stop: float, target: float, bars: list[Bar], tie: str = "stop") -> tuple[str, float]:
    """(kind, exit_price) where kind is 'stop' | 'target' | 'time'. See the module docstring for the replay rules."""
    t = trace(entry, stop, target, bars, tie)
    return t.kind, t.price


def excursion(entry: float, bars: list[Bar]) -> tuple[float, float]:
    """(highest high, lowest low) over every bar of the horizon, ignoring any stop or target: what the price did if left alone."""
    return max(b.h for b in bars), min(b.l for b in bars)


@dataclass
class KindStats:
    """The trades of one exit kind (stop / target / time): how many, and what they earned and went through."""
    n: int = 0
    net_sum: float = 0.0
    mae_r_sum: float = 0.0
    mfe_r_sum: float = 0.0
    mae_sum: float = 0.0
    mfe_sum: float = 0.0


@dataclass
class Stats:
    n: int = 0
    stop: int = 0
    target: int = 0
    time: int = 0
    net_sum: float = 0.0
    gross_r_sum: float = 0.0
    wins: int = 0
    ambiguous: int = 0               # trades whose exit bar held both levels (the stop was assumed first)
    opt_net_sum: float = 0.0         # the same trades with the TARGET assumed first on those bars (the optimistic bound)
    opt_wins: int = 0
    mae_r_sum: float = 0.0
    mfe_r_sum: float = 0.0
    by_kind: dict = field(default_factory=lambda: {k: KindStats() for k in KINDS})

    def add(self, trade: Trade, entry: float, stop_price: float, cost: float, optimistic: Trade | None = None) -> None:
        """`optimistic` = the same trade replayed with target-first ties; None when the trade had no ambiguous bar (it is then identical)."""
        risk_px = entry - stop_price
        kind, exit_price = trade.kind, trade.price
        self.n += 1
        setattr(self, kind, getattr(self, kind) + 1)
        net = exit_price / entry - 1 - cost
        self.net_sum += net
        self.gross_r_sum += (exit_price - entry) / risk_px
        self.wins += net > 0
        opt = optimistic or trade
        opt_net = opt.price / entry - 1 - cost
        self.opt_net_sum += opt_net
        self.opt_wins += opt_net > 0
        self.ambiguous += trade.ambiguous
        mae_r, mfe_r = (trade.lo - entry) / risk_px, (trade.hi - entry) / risk_px
        self.mae_r_sum += mae_r
        self.mfe_r_sum += mfe_r
        k = self.by_kind[kind]
        k.n += 1
        k.net_sum += net
        k.mae_r_sum += mae_r
        k.mfe_r_sum += mfe_r
        k.mae_sum += trade.lo / entry - 1
        k.mfe_sum += trade.hi / entry - 1

    def row(self) -> dict:
        n = self.n or 1
        exits = {}
        for kind, k in self.by_kind.items():
            m = k.n or 1
            exits[kind] = {"n": k.n, "share": k.n / n, "net": k.net_sum / m if k.n else None,
                           "mae_r": k.mae_r_sum / m if k.n else None, "mfe_r": k.mfe_r_sum / m if k.n else None,
                           "mae": k.mae_sum / m if k.n else None, "mfe": k.mfe_sum / m if k.n else None}
        return {"n": self.n, "stop_pct": self.stop / n, "target_pct": self.target / n, "time_pct": self.time / n,
                "net": self.net_sum / n, "win": self.wins / n, "exp_r": self.gross_r_sum / n,
                "ambiguous_pct": self.ambiguous / n, "net_target_first": self.opt_net_sum / n, "win_target_first": self.opt_wins / n,
                "mae_r": self.mae_r_sum / n, "mfe_r": self.mfe_r_sum / n, "exits": exits}


@dataclass
class PathStats:
    """What the price did over the whole horizon if left alone, in units of R (R = entry - stop): independent of any exit."""
    n: int = 0
    mfe_r_sum: float = 0.0
    mae_r_sum: float = 0.0
    reach: dict = field(default_factory=lambda: {r: 0 for r in TARGET_R})     # share that touched +1R / +2R / +3R at any point
    touched_stop: int = 0                                                   # share whose low reached the stop level (-1R)

    def add(self, entry: float, stop_price: float, hi: float, lo: float) -> None:
        risk_px = entry - stop_price
        mfe_r, mae_r = (hi - entry) / risk_px, (lo - entry) / risk_px
        self.n += 1
        self.mfe_r_sum += mfe_r
        self.mae_r_sum += mae_r
        for r in TARGET_R:
            self.reach[r] += mfe_r >= r
        self.touched_stop += lo <= stop_price

    def row(self) -> dict:
        n = self.n or 1
        return {"n": self.n, "mfe_r": self.mfe_r_sum / n, "mae_r": self.mae_r_sum / n,
                "touch_stop": self.touched_stop / n, **{f"reach_{r:g}r": c / n for r, c in self.reach.items()}}


@dataclass
class Group:
    n: int = 0
    hold_net_sum: float = 0.0
    by_r: dict = field(default_factory=lambda: {r: Stats() for r in TARGET_R})
    path: PathStats = field(default_factory=PathStats)


def evaluate(signals: list[tuple[Sig, float, float, list[Bar]]], *, k: float = risk.STOP_ATR_MULT,
             cost: float = ROUND_TRIP_COST) -> dict:
    """signals: (signal, entry, atr, following bars [HORIZON]). Returns {(group, scope): Group}.

    A signal with a tag feeds (tag, 'all') and, when liquid, (tag, 'liquid'). Baseline signals use the tag BASELINE.
    Signals without a valid plan (no ATR, stop at or below zero) are skipped, never guessed."""
    out: dict[tuple[str, str], Group] = {}
    for sig, entry, atr, bars in signals:
        if len(bars) < HORIZON:
            continue
        plan = risk.build_plan(entry, atr, k=k, r_multiples=TARGET_R)
        if plan is None:
            continue
        scopes = ("all", "liquid") if sig.liquid else ("all",)
        hold = bars[HORIZON - 1].c / entry - 1 - cost
        window = bars[:HORIZON]
        hi, lo = excursion(entry, window)
        trades = []
        for t in plan.targets:
            tr = trace(entry, plan.stop, t.price, window)
            # Only a bar that held both levels can change under the other tie rule, so replay again just for those.
            trades.append((t.r, tr, trace(entry, plan.stop, t.price, window, tie="target") if tr.ambiguous else None))
        for scope in scopes:
            g = out.setdefault((sig.tag, scope), Group())
            g.n += 1
            g.hold_net_sum += hold
            g.path.add(entry, plan.stop, hi, lo)
            for r, tr, opt in trades:
                g.by_r[r].add(tr, entry, plan.stop, cost, opt)
    return out


def table(groups: dict, scope: str = "all", min_n: int = 1) -> list[dict]:
    """Flat display rows, baseline first then patterns by descending n."""
    rows = []
    for (tag, sc), g in groups.items():
        if sc != scope or g.n < min_n:
            continue
        rows.append({"tag": tag, "n": g.n, "hold": g.hold_net_sum / g.n,
                     "r": {r: s.row() for r, s in g.by_r.items()}, "path": g.path.row()})
    rows.sort(key=lambda r: (r["tag"] != BASELINE, -r["n"]))
    return rows


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

def load_inputs(since: date | None = None, *, with_baseline: bool = True):
    """(signals, window) where signals feed `evaluate`. Window = (first_day, last_day) actually used."""
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        if since is None:
            cur.execute("SELECT min(session_date) FROM signal_log")
            since = cur.fetchone()[0]
        if since is None:
            return [], None
        cur.execute(
            "SELECT b.ticker, b.session_date, b.open, b.high, b.low, b.close, COALESCE(a.split_factor, 1) "
            "FROM price_bars b LEFT JOIN price_adj a USING (session_date, ticker) "
            "WHERE b.session_date >= %s AND b.close > 0 AND b.high > 0 AND b.low > 0 ORDER BY b.ticker, b.session_date",
            (since,))
        bars: dict[str, list[tuple[date, Bar]]] = {}
        for tk, d, o, h, l, c, f in cur.fetchall():
            f = float(f)
            bars.setdefault(tk, []).append((d, Bar(float(o) * f if o else None, float(h) * f, float(l) * f, float(c) * f)))
        index = {tk: {d: i for i, (d, _b) in enumerate(rows)} for tk, rows in bars.items()}
        factor: dict[tuple[str, date], float] = {}
        cur.execute("SELECT ticker, session_date, split_factor FROM price_adj WHERE session_date >= %s", (since,))
        for tk, d, f in cur.fetchall():
            factor[(tk, d)] = float(f)
        cur.execute(
            "SELECT sl.session_date, sl.ticker, sl.tag, sc.atr14, pb.value FROM signal_log sl "
            "JOIN signal_components sc ON sc.session_date = sl.session_date AND sc.ticker = sl.ticker "
            "JOIN price_bars pb ON pb.session_date = sl.session_date AND pb.ticker = sl.ticker "
            "WHERE sl.session_date >= %s AND sc.atr14 IS NOT NULL", (since,))
        raw = [(d, tk, tag, float(atr), float(val or 0)) for d, tk, tag, atr, val in cur.fetchall()]
        if with_baseline:
            cur.execute(
                "SELECT sc.session_date, sc.ticker, sc.atr14, pb.value FROM signal_components sc "
                "JOIN price_bars pb ON pb.session_date = sc.session_date AND pb.ticker = sc.ticker "
                "WHERE sc.session_date >= %s AND sc.atr14 IS NOT NULL", (since,))
            raw += [(d, tk, BASELINE, float(atr), float(val or 0)) for d, tk, atr, val in cur.fetchall()]

    sigs = []
    first = last = None
    for d, tk, tag, atr, val in raw:
        i = index.get(tk, {}).get(d)
        if i is None:
            continue
        rows = bars[tk]
        if i + HORIZON >= len(rows):
            continue                                                   # not matured: never judged on partial data
        f = factor.get((tk, d), 1.0)
        entry = rows[i][1].c
        sigs.append((Sig(d, tk, tag, val >= LIQUID_VALUE_IDR), entry, atr * f, [b for _d, b in rows[i + 1:i + 1 + HORIZON]]))
        first = d if first is None or d < first else first
        last = d if last is None or d > last else last
    return sigs, ((first, last) if first else None)


def run(since: date | None = None) -> tuple[dict, tuple | None]:
    sigs, window = load_inputs(since)
    return evaluate(sigs), window


def format_text(rows: list[dict], window: tuple | None) -> str:
    """Plain-text table for the CLI."""
    lines = []
    if window:
        lines.append(f"signals {window[0]} .. {window[1]} (matured: {HORIZON} later trading days); "
                     f"cost {ROUND_TRIP_COST * 100:.1f}% round trip; stop = entry - {risk.STOP_ATR_MULT:g} x ATR14")
    lines.append(f"{'group':26} {'n':>7} {'hold10':>8} | " + " | ".join(f"{f'{r:g}R: stop/tgt/time  net  win' :>34}" for r in TARGET_R))
    for r in rows:
        cells = []
        for t in TARGET_R:
            s = r["r"][t]
            cells.append(f"{s['stop_pct'] * 100:3.0f}%/{s['target_pct'] * 100:3.0f}%/{s['time_pct'] * 100:3.0f}%  {s['net'] * 100:+6.2f}%  {s['win'] * 100:3.0f}%")
        lines.append(f"{r['tag']:26} {r['n']:7d} {r['hold'] * 100:+7.2f}% | " + " | ".join(f"{c:>34}" for c in cells))
    return "\n".join(lines)


def format_detail(rows: list[dict], r: float = 2.0) -> str:
    """What the headline table hides, at target `r`: the average net, MAE and MFE (in R) of each exit kind, how many trades sat
    on an ambiguous bar and what they would have earned with the target first, and what the price did if simply left alone."""
    p = lambda x: "    n/a" if x is None else f"{x * 100:+6.2f}%"  # noqa: E731
    q = lambda x: "  n/a" if x is None else f"{x:+5.2f}"  # noqa: E731
    lines = [f"Exit kinds at {r:g}R (share of trades; avg net after cost; avg MAE / MFE in R, R = entry - stop; "
             f"MAE/MFE stop at the bar before the exit)",
             f"{'group':26} {'n':>7} | {'kind':6} {'share':>5} {'net':>8} {'MAE_R':>6} {'MFE_R':>6} | "
             f"{'ambig':>5} {'net stop-1st':>12} {'net tgt-1st':>11} | {'left alone: +1R':>15} {'+2R':>5} {'+3R':>5} {'stop':>5} {'MFE_R':>6} {'MAE_R':>6}"]
    for row in rows:
        s, path = row["r"][r], row["path"]
        for i, kind in enumerate(KINDS):
            e = s["exits"][kind]
            head = f"{row['tag']:26} {row['n']:7d}" if i == 0 else f"{'':26} {'':7}"
            tail = ""
            if i == 0:
                tail = (f" | {s['ambiguous_pct'] * 100:4.1f}% {p(s['net']):>12} {p(s['net_target_first']):>11} | "
                        f"{path['reach_1r'] * 100:14.0f}% {path['reach_2r'] * 100:4.0f}% {path['reach_3r'] * 100:4.0f}% "
                        f"{path['touch_stop'] * 100:4.0f}% {q(path['mfe_r']):>6} {q(path['mae_r']):>6}")
            lines.append(f"{head} | {kind:6} {e['share'] * 100:4.0f}% {p(e['net']):>8} {q(e['mae_r']):>6} {q(e['mfe_r']):>6}{tail}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------
# Snapshot: computed offline (`vg risk-eval --save`), read by the dashboard
# ---------------------------------------------------------------------------------------

SNAPSHOT_NAME = "risk_eval_v1"


def snapshot_payload(groups: dict, window: tuple | None, *, min_n: int = 30) -> dict:
    """JSON-safe, self-describing result for both scopes (float R keys become '1', '2', '3')."""
    def rows(scope: str) -> list[dict]:
        return [{"tag": r["tag"], "n": r["n"], "hold": r["hold"], "r": {f"{k:g}": v for k, v in r["r"].items()},
                 "path": r["path"]} for r in table(groups, scope, min_n)]

    return {
        "window": [window[0].isoformat(), window[1].isoformat()] if window else None,
        "horizon": HORIZON, "cost": ROUND_TRIP_COST, "stop_atr": risk.STOP_ATR_MULT,
        "targets": [f"{r:g}" for r in TARGET_R], "baseline": BASELINE, "min_n": min_n,
        "scopes": {"all": rows("all"), "liquid": rows("liquid")},
    }


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload)))


def load_snapshot() -> tuple[dict, object] | None:
    """(payload, computed_at) or None when `vg risk-eval --save` has never been run."""
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT payload, computed_at FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
    return (row[0], row[1]) if row else None
