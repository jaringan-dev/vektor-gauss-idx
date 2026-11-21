"""Backtest of the mechanical stop/target rule in `risk.py`, per pattern (RENCANA-ROMBAK-UI-v3 §9).

The UI shows a stop at (reference − 2 x ATR14) and targets at 1R/2R/3R. Those are arithmetic until measured. This module
replays the rule on every historical pattern signal and asks the only question that matters: after costs, did entering at
the reference price and exiting on whichever comes first — stop, target, or a 10-trading-day time exit — beat doing
nothing special? The same rule is also applied to ALL stocks on the same days, because a rule can look good simply
because the market went up.

Replay rules (all conservative):
  * entry = the signal day's close (the same reference price the UI uses); bars after it are replayed one by one. The
    alternative entry_mode 'vwap' enters at the VWAP of the NEXT session instead (what an end-of-day signal allows; see load_inputs)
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

from . import research, risk, ruleset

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
    cost: float | None = None        # round-trip cost of THIS signal (cost model); None = the flat ROUND_TRIP_COST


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
    net_r_sum: float = 0.0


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
    net_r_sum: float = 0.0           # net result in units of R: (exit/entry - 1 - cost) / ((entry - stop) / entry)
    by_kind: dict = field(default_factory=lambda: {k: KindStats() for k in KINDS})

    def add(self, trade: Trade, entry: float, stop_price: float, cost: float, optimistic: Trade | None = None) -> None:
        """`optimistic` = the same trade replayed with target-first ties; None when the trade had no ambiguous bar (it is then identical)."""
        risk_px = entry - stop_price
        kind, exit_price = trade.kind, trade.price
        self.n += 1
        setattr(self, kind, getattr(self, kind) + 1)
        net = exit_price / entry - 1 - cost
        net_r = net * entry / risk_px
        self.net_sum += net
        self.net_r_sum += net_r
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
        k.net_r_sum += net_r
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
                           "net_r": k.net_r_sum / m if k.n else None,
                           "mae_r": k.mae_r_sum / m if k.n else None, "mfe_r": k.mfe_r_sum / m if k.n else None,
                           "mae": k.mae_sum / m if k.n else None, "mfe": k.mfe_sum / m if k.n else None}
        return {"n": self.n, "stop_pct": self.stop / n, "target_pct": self.target / n, "time_pct": self.time / n,
                "net": self.net_sum / n, "net_r": self.net_r_sum / n, "win": self.wins / n, "exp_r": self.gross_r_sum / n,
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
class DayAcc:
    """One group's signals of ONE session: what the block bootstrap needs to resample whole days."""
    n: int = 0
    hold: float = 0.0                # sum of net (after cost) ten-day hold returns
    net: dict = field(default_factory=lambda: {r: 0.0 for r in TARGET_R})
    hold_gross: float = 0.0          # the same BEFORE cost: the excess is built from these, so a cost difference between a
    gross: dict = field(default_factory=lambda: {r: 0.0 for r in TARGET_R})      # pattern and the market is never mistaken for skill
    w: float = 0.0                   # RISK-PARITY weights: each trade weighs 1 / (stop distance as a share of the entry), so every
    whold: float = 0.0               # trade risks the same share of the book; sums of w, of w * hold and of w * net per target
    wnet: dict = field(default_factory=lambda: {r: 0.0 for r in TARGET_R})


@dataclass
class Group:
    n: int = 0
    hold_net_sum: float = 0.0
    hold_r_sum: float = 0.0
    by_r: dict = field(default_factory=lambda: {r: Stats() for r in TARGET_R})
    path: PathStats = field(default_factory=PathStats)
    days: dict = field(default_factory=dict)             # session date -> DayAcc


def evaluate(signals, *, k: float = risk.STOP_ATR_MULT, cost: float = ROUND_TRIP_COST, into: dict | None = None,
             horizon: int = HORIZON) -> dict:
    """signals: (signal, entry, atr, following bars [HORIZON]), any iterable. Returns {(group, scope): Group}. With `into`, the
    signals are ADDED to that existing result (batches of stocks evaluated one after the other give the same totals as one big call).

    A signal with a tag feeds (tag, 'all') and, when liquid, (tag, 'liquid'). Baseline signals use the tag BASELINE.
    Signals without a valid plan (no ATR, stop at or below zero) are skipped, never guessed."""
    out: dict[tuple[str, str], Group] = {} if into is None else into
    for sig, entry, atr, bars in signals:
        if len(bars) < horizon:
            continue
        plan = risk.build_plan(entry, atr, k=k, r_multiples=TARGET_R)
        if plan is None:
            continue
        scopes = ("all", "liquid") if sig.liquid else ("all",)
        c = cost if sig.cost is None else sig.cost
        hold = bars[horizon - 1].c / entry - 1 - c
        hold_r = hold * entry / (entry - plan.stop)
        window = bars[:horizon]
        weight = entry / (entry - plan.stop)                  # risk parity: 1 / stop distance as a share of the entry price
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
            g.hold_r_sum += hold_r
            g.path.add(entry, plan.stop, hi, lo)
            day = g.days.setdefault(sig.day, DayAcc())
            day.n += 1
            day.hold += hold
            day.hold_gross += hold + c
            day.w += weight
            day.whold += weight * hold
            for r, tr, opt in trades:
                g.by_r[r].add(tr, entry, plan.stop, c, opt)
                day.net[r] += tr.price / entry - 1 - c
                day.gross[r] += tr.price / entry - 1
                day.wnet[r] += weight * (tr.price / entry - 1 - c)
    return out


def table(groups: dict, scope: str = "all", min_n: int = 1) -> list[dict]:
    """Flat display rows, baseline first then patterns by descending n."""
    rows = []
    for (tag, sc), g in groups.items():
        if sc != scope or g.n < min_n:
            continue
        rows.append({"tag": tag, "n": g.n, "hold": g.hold_net_sum / g.n, "hold_r": g.hold_r_sum / g.n,
                     "r": {r: s.row() for r, s in g.by_r.items()}, "path": g.path.row()})
    rows.sort(key=lambda r: (r["tag"] != BASELINE, -r["n"]))
    return rows


# ---------------------------------------------------------------------------------------
# Inference: does a pattern beat the whole market under the same rule, and is its own net above zero? (audit stage 2)
# ---------------------------------------------------------------------------------------

MIN_N = research.MIN_N           # trades; below this (or MIN_DAYS signal days) a pattern is reported, not tested
MIN_DAYS = research.MIN_DAYS     # = research.MIN_EFF_BLOCKS independent blocks of 5 days (13 Nov 2026; was 40 days = 8 blocks)
Q_MAX = 0.10
KEYS = ("hold", *(f"{r:g}" for r in TARGET_R))          # the ten-day hold and the three targets

POSITIVE = "Positive after costs"
BEATS_ONLY = "Beats the market before costs, not after"
LUCK = "Looks good alone, not after correcting for all tests"
NONE_ = "No evidence of an edge"
THIN = "Too little data"


def _verdict(r: dict) -> str:
    net, exc = r["net"], r["excess"]
    if net["p"] is None:
        return THIN
    if net["lo"] is not None and net["lo"] > 0 and net["q"] is not None and net["q"] < Q_MAX:
        return POSITIVE
    if exc["lo"] is not None and exc["lo"] > 0 and exc["q"] is not None and exc["q"] < Q_MAX:
        return BEATS_ONLY
    if min(x for x in (net["p"], exc["p"]) if x is not None) < research.ALPHA:
        return LUCK
    return NONE_


def inference(groups: dict, scope: str = "all", *, reps: int = research.REPS, block: int = research.BLOCK) -> dict:
    """{tag: {key: {"n", "days", "net": iv, "excess": iv, "verdict"}}} for the patterns of `scope`, key in KEYS.

    Per trade the NET result is exit/entry - 1 - cost (percent of the entry price). The EXCESS is the BEFORE-COST return minus the
    average before-cost return of ALL STOCKS on the same session under the same rule: "did the rule work on this pattern better
    than on any stock that day". It is taken before costs on purpose: with per-signal costs a pattern that happens to flag
    large, liquid stocks would otherwise look skilful merely because it is cheaper to trade. It is NOT size- or
    liquidity-matched (that is `research.py` / `edge_inference.py`): a pattern that flags large caps can differ from the market
    for that reason alone.
    Both come with a 95% interval and a one-sided p (H0: mean <= 0) from the circular block bootstrap over trading days used by
    `research.py` (trades on one session, and trades on neighbouring sessions, are not independent), and a Benjamini-Hochberg
    q-value over EVERY test of that kind in the scope (patterns x 4 keys). A pattern with fewer than MIN_N trades or MIN_DAYS
    sessions is reported, not tested, and is not counted in the family."""
    base = groups.get((BASELINE, scope))
    if base is None or not base.days:
        return {}
    cal = sorted(base.days)
    pos = {d: i for i, d in enumerate(cal)}
    base_gross = {k: {d: (a.hold_gross if k == "hold" else a.gross[float(k)]) / a.n for d, a in base.days.items()} for k in KEYS}
    out: dict[str, dict] = {}
    for (tag, sc), g in groups.items():
        if sc != scope or tag == BASELINE:
            continue
        for k in KEYS:
            n = [0.0] * len(cal)
            net = [0.0] * len(cal)
            exc = [0.0] * len(cal)
            for d, a in g.days.items():
                i = pos.get(d)
                if i is None:
                    continue
                s_net = a.hold if k == "hold" else a.net[float(k)]
                s_gross = a.hold_gross if k == "hold" else a.gross[float(k)]
                n[i], net[i], exc[i] = a.n, s_net, s_gross - a.n * base_gross[k][d]
            total, ndays = sum(n), sum(1 for x in n if x > 0)
            blank = {"point": None, "lo": None, "hi": None, "p": None, "q": None}
            r = {"n": int(total), "days": ndays, "net": dict(blank), "excess": dict(blank)}
            if total >= MIN_N and ndays >= MIN_DAYS:
                r["net"].update(research.interval(net, n, block=block, reps=reps))
                r["excess"].update(research.interval(exc, n, block=block, reps=reps))
            elif total:
                r["net"]["point"], r["excess"]["point"] = sum(net) / total, sum(exc) / total
            out.setdefault(tag, {})[k] = r
    keys = [(t, k) for t, by_k in out.items() for k in by_k]
    for kind in ("net", "excess"):
        for (t, k), q in zip(keys, research.bh_qvalues([out[t][k][kind]["p"] for t, k in keys])):
            out[t][k][kind]["q"] = q
    for by_k in out.values():
        for r in by_k.values():
            r["verdict"] = _verdict(r)
    return out


def format_inference(inf: dict, scope: str = "all") -> str:
    """Plain-text table of `inference` for the CLI: one line per pattern and key."""
    f = lambda x: "     n/a" if x is None else f"{x * 100:+7.2f}%"  # noqa: E731
    g = lambda x: "  n/a" if x is None else f"{x:5.3f}"  # noqa: E731
    fam = sum(1 for by_k in inf.values() for r in by_k.values() if r["net"]["p"] is not None)
    lines = [f"Inference [{scope}]: {fam} tests per kind (patterns x hold/1R/2R/3R), BH over all of them; net = after cost, "
             f"excess = before-cost return minus ALL STOCKS the same day under the same rule (not size/liquidity matched)",
             f"{'tag':26} {'key':>4} {'n':>8} {'days':>5} {'net':>8} {'low':>8} {'high':>8} {'q':>5} | {'excess':>8} {'low':>8} {'high':>8} {'q':>5}  verdict"]
    for tag, by_k in sorted(inf.items(), key=lambda kv: -max(r["n"] for r in kv[1].values())):
        for k in KEYS:
            r = by_k[k]
            n, e = r["net"], r["excess"]
            lines.append(f"{tag:26} {k:>4} {r['n']:8d} {r['days']:5d} {f(n['point'])} {f(n['lo'])} {f(n['hi'])} {g(n['q'])} | "
                         f"{f(e['point'])} {f(e['lo'])} {f(e['hi'])} {g(e['q'])}  {r['verdict']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

ENTRY_MODES = ("close", "vwap")


def entry_and_path(rows: list, vwap: list | None, i: int, mode: str = "close", horizon: int = HORIZON) -> tuple[float, int, list[Bar]] | None:
    """For the signal on bar `i` of one stock's (date, Bar) list `rows`: (entry price, index of the entry bar, the HORIZON bars
    replayed after the entry), or None when there is no honest trade. `vwap` = the stock's split-adjusted VWAP per bar (only
    read in 'vwap' mode).

    'close': enter at the signal day's close (bar i) and replay the next HORIZON bars; needs i + HORIZON bars to exist.
    'vwap': enter at the VWAP of the next session (bar i + 1) and replay the HORIZON bars AFTER that session; needs the entry
    session plus HORIZON later ones, and a usable VWAP on the entry session. Never judged on partial data, never guessed."""
    if mode == "vwap":
        if i + 1 + horizon >= len(rows) or vwap is None:
            return None
        entry = vwap[i + 1]
        if entry is None:
            return None
        return entry, i + 1, [b for _d, b in rows[i + 2:i + 2 + horizon]]
    if i + horizon >= len(rows):
        return None
    return rows[i][1].c, i, [b for _d, b in rows[i + 1:i + 1 + horizon]]


BATCH_TICKERS = 80            # stocks loaded at a time: memory is bounded by one batch, not by the whole history (see iter_inputs)


def iter_inputs(since: date | None = None, *, with_baseline: bool = True, cost_mode: str = "flat", entry_mode: str = "close",
                batch: int = BATCH_TICKERS, horizon: int = HORIZON, patterns: bool = True, sample: int = 1):
    """Generator of (signals, window), one item per batch of stocks, where signals feed `evaluate`. Window = (first_day, last_day)
    of the signals in that batch, or None. The arguments are validated when this is CALLED, before any database access.

    cost_mode 'flat' = ROUND_TRIP_COST for every trade; 'model' = each signal's own cost from `research.round_trip_cost`
    (commission and tax + the tick spread + square-root impact for an order of QTY_IDR, from that day's price, traded value and ATR).
    entry_mode 'close' = the signal day's close (the reference price the UI shows; not a price anyone could have traded at when the
    signal appeared); 'vwap' = the average price of the NEXT session (value / volume, the same rule as outcome v2 in `outcomes2.py`),
    which is what an end-of-day signal allows. With 'vwap' the stop and targets are built from that entry price (with the signal
    day's ATR), the replay starts on the session AFTER the entry day (what happens inside the entry day after the fill is not
    modelled, which understates early stops), and a signal with no usable VWAP on the next session has no trade.

    BATCHED (13 Nov 2026): every stock's bars and signals are independent of every other stock's, so they are loaded `batch`
    stocks at a time and handed to `evaluate` one batch at a time. Loading the whole history first (1.4M bars, 1.1M signals with
    their ten following bars each) needed more than 2 GB and was killed on the 3.6 GB production server; a batch needs a few tens
    of MB, and the result is identical.

    `horizon` = how many later bars each signal carries (a sensitivity grid loads the longest horizon once and slices it);
    `patterns=False` leaves out the tagged signals (the baseline only); `sample=N` keeps every N-th session of each stock
    (deterministic, no random draw), which is what makes a many-combination grid affordable."""
    if entry_mode not in ENTRY_MODES:
        raise ValueError(f"entry_mode must be one of {ENTRY_MODES}")
    return _iter_inputs(since, with_baseline, cost_mode, entry_mode, max(1, batch), max(1, horizon), patterns, max(1, sample))


def _iter_inputs(since, with_baseline, cost_mode, entry_mode, batch, horizon, patterns, sample):
    # Retrospective = in-sample: signals (and the baseline's entries) only from sessions BEFORE engine.FREEZE_SINCE, like research.py and
    # edge_inference.py. From that day on the tags live in signal_snapshot (the forward record); signal_log is the nightly recompute and
    # must not slip into this verdict (audit stage 3 #4, 21 Nov 2026). Price bars still load without an upper bound: a signal of 6 Nov
    # needs the sessions after it to reach its stop or target.
    from . import outcomes2
    from .db import connect
    from .engine import FREEZE_SINCE

    with connect() as conn, conn.cursor() as cur:
        if since is None:
            cur.execute("SELECT min(session_date) FROM signal_log")
            since = cur.fetchone()[0]
        if since is None:
            return
        if with_baseline:
            cur.execute("SELECT DISTINCT ticker FROM signal_components WHERE session_date >= %s AND atr14 IS NOT NULL ORDER BY ticker", (since,))
        elif not patterns:
            return
        else:
            cur.execute("SELECT DISTINCT ticker FROM signal_log WHERE session_date >= %s ORDER BY ticker", (since,))
        tickers = [r[0] for r in cur.fetchall()]
        for k0 in range(0, len(tickers), batch):
            chunk = tickers[k0:k0 + batch]
            cur.execute(
                "SELECT b.ticker, b.session_date, b.open, b.high, b.low, b.close, COALESCE(a.split_factor, 1), b.value, b.volume, b.prev "
                "FROM price_bars b LEFT JOIN price_adj a USING (session_date, ticker) "
                "WHERE b.session_date >= %s AND b.ticker = ANY(%s) AND b.close > 0 AND b.high > 0 AND b.low > 0 "
                "ORDER BY b.ticker, b.session_date", (since, chunk))
            bars: dict[str, list[tuple[date, Bar]]] = {}
            fac: dict[str, list[float]] = {}                              # split factor of each bar
            vwap: dict[str, list[float | None]] = {}                      # split-adjusted VWAP of each bar (entry_mode 'vwap')
            for tk, d, o, h, l, c, f, value, volume, prev in cur.fetchall():
                f = float(f)
                bars.setdefault(tk, []).append((d, Bar(float(o) * f if o else None, float(h) * f, float(l) * f, float(c) * f)))
                fac.setdefault(tk, []).append(f)
                if entry_mode == "vwap":
                    # same entry rule as outcomes2, incl. no entry on a session locked limit-up (raw prices, before the split factor)
                    v = outcomes2.entry_vwap(float(value) if value else None, float(volume) if volume else None, float(l), float(h),
                                             prev=float(prev) if prev else None, close=float(c))
                    vwap.setdefault(tk, []).append(v * f if v is not None else None)
            index = {tk: {d: i for i, (d, _b) in enumerate(rows)} for tk, rows in bars.items()}
            raw = []
            if patterns:
                cur.execute(
                    "SELECT sl.session_date, sl.ticker, sl.tag, sc.atr14, pb.value FROM signal_log sl "
                    "JOIN signal_components sc ON sc.session_date = sl.session_date AND sc.ticker = sl.ticker "
                    "JOIN price_bars pb ON pb.session_date = sl.session_date AND pb.ticker = sl.ticker "
                    f"WHERE sl.session_date >= %s AND sl.session_date < %s AND sl.ticker = ANY(%s) AND sc.atr14 IS NOT NULL "
                    f"AND {ruleset.verdict_retired_sql('sl.tag')}",
                    (since, FREEZE_SINCE, chunk))
                raw = [(d, tk, tag, float(atr), float(val or 0)) for d, tk, tag, atr, val in cur.fetchall()]
            if with_baseline:
                cur.execute(
                    "SELECT sc.session_date, sc.ticker, sc.atr14, pb.value FROM signal_components sc "
                    "JOIN price_bars pb ON pb.session_date = sc.session_date AND pb.ticker = sc.ticker "
                    "WHERE sc.session_date >= %s AND sc.session_date < %s AND sc.ticker = ANY(%s) AND sc.atr14 IS NOT NULL",
                    (since, FREEZE_SINCE, chunk))
                raw += [(d, tk, BASELINE, float(atr), float(val or 0)) for d, tk, atr, val in cur.fetchall()]

            sigs = []
            first = last = None
            for d, tk, tag, atr, val in raw:
                i = index.get(tk, {}).get(d)
                if i is None or (sample > 1 and i % sample):
                    continue
                rows = bars[tk]
                picked = entry_and_path(rows, vwap.get(tk), i, entry_mode, horizon)
                if picked is None:
                    continue
                entry, j, later = picked
                cost = research.round_trip_cost(entry / fac[tk][j], val, atr) if cost_mode == "model" else None   # raw (unadjusted) price and ATR
                sigs.append((Sig(d, tk, tag, val >= LIQUID_VALUE_IDR, cost), entry, atr * fac[tk][i], later))
                first = d if first is None or d < first else first
                last = d if last is None or d > last else last
            yield sigs, ((first, last) if first else None)


def load_inputs(since: date | None = None, *, with_baseline: bool = True, cost_mode: str = "flat", entry_mode: str = "close"):
    """(signals, window) with EVERY signal in one list. Convenient for small ranges and tests; `run` does not use it, because the
    whole history in memory is too much for the production server (see `iter_inputs`)."""
    sigs: list = []
    first = last = None
    for batch_sigs, window in iter_inputs(since, with_baseline=with_baseline, cost_mode=cost_mode, entry_mode=entry_mode):
        sigs.extend(batch_sigs)
        if window:
            first = window[0] if first is None or window[0] < first else first
            last = window[1] if last is None or window[1] > last else last
    return sigs, ((first, last) if first else None)


def run(since: date | None = None, cost_mode: str = "flat", entry_mode: str = "close") -> tuple[dict, tuple | None]:
    """Replay every signal, one batch of stocks at a time, accumulating into one result. Same numbers as loading everything first."""
    groups: dict = {}
    first = last = None
    for sigs, window in iter_inputs(since, cost_mode=cost_mode, entry_mode=entry_mode):
        evaluate(sigs, into=groups)
        if window:
            first = window[0] if first is None or window[0] < first else first
            last = window[1] if last is None or window[1] > last else last
    return groups, ((first, last) if first else None)


def format_text(rows: list[dict], window: tuple | None, entry_mode: str = "close") -> str:
    """Plain-text table for the CLI."""
    lines = []
    if window:
        entry = "entry = next session's VWAP" if entry_mode == "vwap" else "entry = signal-day close"
        lines.append(f"signals {window[0]} .. {window[1]} (matured: {HORIZON} later trading days); {entry}; "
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
# Sensitivity grid: does ANY stop / target / holding period rescue a signal-free universe? (audit stage 2, 13 Nov 2026)
# ---------------------------------------------------------------------------------------

GRID_K = (1.0, 1.5, 2.0, 3.0)      # stop = entry - k x ATR14
GRID_HORIZONS = (5, 10, 20)        # sessions a trade may stay open
GRID_SAMPLE = 10                   # every 10th session of each stock: 12 combinations over the whole history stay affordable


def grid_run(since: date | None = None, cost_mode: str = "flat", entry_mode: str = "close", ks: tuple = GRID_K,
             horizons: tuple = GRID_HORIZONS, sample: int = GRID_SAMPLE) -> dict:
    """The stop / target / horizon rule replayed on EVERY stock (the baseline, no pattern) for each stop distance k and each holding
    period, with targets 1R / 2R / 3R, on every `sample`-th session of each stock. A rule cannot make money out of a universe with no
    edge, so if no cell is positive after costs, tuning the exit is not the problem. Signals are loaded once with the longest horizon
    and sliced (a trade of horizon 5 uses the first 5 later bars), so every cell sees the same signals; a stop that would be more than
    25% away is skipped (risk.build_plan), which is why `n` differs between stop distances."""
    longest = max(horizons)
    combos: dict[tuple[float, int], dict] = {(k, h): {} for k in ks for h in horizons}
    first = last = None
    n_signals = 0
    for sigs, window in iter_inputs(since, with_baseline=True, cost_mode=cost_mode, entry_mode=entry_mode, horizon=longest,
                                    patterns=False, sample=sample):
        n_signals += len(sigs)
        for (k, h), groups in combos.items():
            evaluate(sigs, k=k, horizon=h, into=groups)
        if window:
            first = window[0] if first is None or window[0] < first else first
            last = window[1] if last is None or window[1] > last else last
    rows = []
    for (k, h), groups in combos.items():
        for scope in ("all", "liquid"):
            g = groups.get((BASELINE, scope))
            if g is None or not g.n:
                continue
            cells = {}
            for r, st in g.by_r.items():
                row = st.row()
                cells[f"{r:g}"] = {"net": row["net"], "net_r": row["net_r"], "win": row["win"], "stop_pct": row["stop_pct"],
                                   "target_pct": row["target_pct"], "time_pct": row["time_pct"]}
            rows.append({"scope": scope, "k": k, "horizon": h, "n": g.n, "hold": g.hold_net_sum / g.n, "r": cells})
    return {"sample_every": sample, "horizons": list(horizons), "stops_atr": list(ks), "n_signals": n_signals, "cost": ROUND_TRIP_COST,
            "window": [first.isoformat(), last.isoformat()] if first else None, "entry_mode": entry_mode, "rows": rows}


def grid_cells(grid: dict | None, scope: str = "all") -> list[tuple[float, int, str, float]]:
    """Every (k, horizon, 'hold' | '1' | '2' | '3', net) of `scope`, flat, so the best cell and the share of positive cells are one line each."""
    out = []
    for row in (grid or {}).get("rows", []):
        if row["scope"] != scope:
            continue
        out.append((row["k"], row["horizon"], "hold", row["hold"]))
        out += [(row["k"], row["horizon"], key, c["net"]) for key, c in row["r"].items()]
    return out


def format_grid(grid: dict | None, scope: str = "all") -> str:
    """Plain-text grid: one line per stop distance and holding period, the average net after costs of the hold and of each target."""
    if not grid or not grid.get("rows"):
        return "no grid"
    lines = [f"Sensitivity grid [{scope}] (the rule on EVERY stock, every {grid['sample_every']}th session, cost {grid['cost'] * 100:.1f}%; "
             f"average net after costs per trade)", f"{'stop':>8} {'hold d':>7} {'n':>8} | {'hold':>8} {'1R':>8} {'2R':>8} {'3R':>8}"]
    for row in sorted((r for r in grid["rows"] if r["scope"] == scope), key=lambda r: (r["k"], r["horizon"])):
        c = row["r"]
        lines.append(f"{row['k']:>5g}ATR {row['horizon']:>7} {row['n']:>8} | {row['hold'] * 100:+7.2f}% "
                     + " ".join(f"{c[k]['net'] * 100:+7.2f}%" for k in ("1", "2", "3")))
    cells = grid_cells(grid, scope)
    pos = [c for c in cells if c[3] > 0]
    best = max(cells, key=lambda c: c[3])
    lines.append(f"cells above zero after costs: {len(pos)} of {len(cells)}; best: {best[0]:g} ATR, {best[1]} sessions, {best[2]} = {best[3] * 100:+.2f}%")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------
# Risk-parity portfolio in Rupiah: what the exits look like when every trade risks the same share of the book
# ---------------------------------------------------------------------------------------

CAPITAL_IDR = 100_000_000          # the starting book of the illustration
PORTFOLIO_KEYS = ("hold", 2.0)     # the ten-day hold and the 2R target


def _key_name(key) -> str:
    return key if isinstance(key, str) else f"{key:g}"


def risk_parity_portfolios(groups: dict, scope: str = "all", horizon: int = HORIZON, capital: float = CAPITAL_IDR) -> dict:
    """{tag: {'hold' | '2': {...}, 'n', 'days', 'illiquid_share'}} for one scope.

    The percent-per-trade tables weigh a trade with a wide stop and one with a narrow stop equally, so they overstate how much of
    the book the wide-stop trades move. Here each session's new trades form a cohort in which every trade weighs 1 / (stop
    distance as a share of its entry price): all of them risk the same share of the book (risk parity). Capital is split into
    `horizon` slots, one cohort per session, equity compounding on exit days exactly as in `edge_portfolio` (which says what that
    simplification hides: losses inside a holding period, position limits, fills). `rp` = risk parity, `ew` = the same cohorts with
    equal weights, `final_idr` = what `capital` Rupiah would have become under risk parity. `illiquid_share` = the share of the
    pattern's trades in stocks trading under Rp5 billion that day (the capacity the book would need)."""
    from . import edge_portfolio

    base = groups.get((BASELINE, scope))
    if base is None or not base.days:
        return {}
    cal = sorted(base.days)
    out: dict[str, dict] = {}
    for (tag, sc), g in groups.items():
        if sc != scope:
            continue
        all_n = groups.get((tag, "all"))
        entry: dict = {"n": g.n, "days": len(g.days), "thin": g.n < MIN_N or len(g.days) < MIN_DAYS, "illiquid_share": None}
        if all_n is not None and all_n.n and groups.get((tag, "liquid")) is not None:
            entry["illiquid_share"] = 1 - groups[(tag, "liquid")].n / all_n.n
        for key in PORTFOLIO_KEYS:
            rp, ew = [], []
            for d in cal:
                a = g.days.get(d)
                if a is None or a.n <= 0 or a.w <= 0:
                    rp.append(None)
                    ew.append(None)
                    continue
                rp.append((a.whold if key == "hold" else a.wnet[key]) / a.w)
                ew.append((a.hold if key == "hold" else a.net[key]) / a.n)
            eq_rp, eq_ew = edge_portfolio.equity_curve(rp, horizon), edge_portfolio.equity_curve(ew, horizon)
            s_rp, s_ew = edge_portfolio.summarize(eq_rp), edge_portfolio.summarize(eq_ew)
            entry[_key_name(key)] = {"rp": s_rp, "ew": s_ew, "final_idr": capital * eq_rp[-1] if len(eq_rp) > 1 else None,
                                     "curve": edge_portfolio.downsample(eq_rp)}
        out[tag] = entry
    return out


# ---------------------------------------------------------------------------------------
# Snapshot: computed offline (`vg risk-eval --save`), read by the dashboard
# ---------------------------------------------------------------------------------------

SNAPSHOT_NAME = "risk_eval_v1"


def snapshot_payload(groups: dict, window: tuple | None, *, min_n: int = 30, cost_mode: str = "flat",
                     reps: int | None = 1000, entry_mode: str = "close", grid: dict | None = None) -> dict:
    """JSON-safe, self-describing result for both scopes (float R keys become '1', '2', '3'). `reps` = bootstrap replicates for
    the inference block (None = skip it); `cost_mode` is recorded so the page says which cost the numbers carry."""
    def rows(scope: str) -> list[dict]:
        return [{"tag": r["tag"], "n": r["n"], "hold": r["hold"], "hold_r": r["hold_r"], "r": {f"{k:g}": v for k, v in r["r"].items()},
                 "path": r["path"]} for r in table(groups, scope, min_n)]

    return {
        "window": [window[0].isoformat(), window[1].isoformat()] if window else None,
        "horizon": HORIZON, "cost": ROUND_TRIP_COST, "stop_atr": risk.STOP_ATR_MULT,
        "targets": [f"{r:g}" for r in TARGET_R], "baseline": BASELINE, "min_n": min_n,
        "scopes": {"all": rows("all"), "liquid": rows("liquid")},
        "cost_mode": cost_mode, "entry_mode": entry_mode,
        "capital_idr": CAPITAL_IDR, "grid": grid,
        "portfolio": {sc: risk_parity_portfolios(groups, sc) for sc in ("all", "liquid")},
        "inference": ({sc: inference(groups, sc, reps=reps) for sc in ("all", "liquid")} if reps else {}),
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
