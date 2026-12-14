"""The "Technical × transactions" panel on /stock (RENCANA tahap 5b, 13 Dec 2026): the classic chart readings of `vg.technical` next to
what the broker and foreign flow did in the same sessions. Descriptive only, labelled Not tested on the page: no combination below has
been tested as a signal, and none is a tag (observation mode, OBSERVATION-CHECKLIST.md §1).

Every sentence comes from a fixed template filled with numbers; there is no free text, and the page test checks the result against
`narrative.FORBIDDEN`. A reading that lacks data is left out (or N/A), never guessed. Pure: rows in, a dict out; no database.

Two foreign measures appear and they can point in opposite directions (BBCA 11 Dec 2026: IDX foreign flow +53.3B, foreign-based brokers'
net -45.6B): IDX counts the INVESTOR's domicile, the broker table counts where the BROKER is based. The panel names both and says so
when they disagree.
"""

from __future__ import annotations

from .. import technical
from ..config import CONFIG
from ..engine import LIQUID_VALUE_IDR
from . import fmt

RSI_HIGH, RSI_LOW = 70.0, 30.0       # the conventional RSI bands, used here only to name the range a value is in
SQUEEZE_RANK = 0.20                  # Bollinger width among the narrowest 20% of the last 120 sessions
VOLUME_HIGH, VOLUME_LOW = 1.5, 0.5   # today's volume against the 20-session average: named "high" / "low" outside these
RECENT = 5                           # sessions of BPI counted in the transaction column
NA = "N/A"
# Data coverage (14 Dec 2026, owner's question "are all stocks compatible with the formulas?"). On 11 Dec 2026: 826 of 967 stocks had the 200
# traded sessions every reading needs, 55 had 50-199, 86 fewer than 50; 43 traded on fewer than 60% of the sessions; broker tables existed for 344
# of the 834 stocks that traded (the evening broker pass covers stocks that cleared engine.LIQUID_VALUE_IDR on one of the last
# CONFIG.broker_liquid_lookback sessions). The panel says which case a stock is in, instead of leaving N/A to explain itself.
FREQ_WINDOW = 120                    # market sessions over which the share of sessions with trades is counted
THIN_SHARE = 0.60                    # traded on fewer than this share of those sessions: "thin trading"
IDLE_SESSIONS = 10                   # this many price sessions in a row without trades: "no recent trades" (suspended or untraded), not "thin"
FULL_HISTORY = max(technical.MA_PERIODS)


def _f(v) -> float | None:
    return None if v is None else float(v)


def ta_rows(chart_rows) -> list[tuple]:
    """[(date, open, high, low, close, volume, split_factor)] oldest first -> split-adjusted rows for `technical.snapshot`. Prices are
    multiplied by the split factor and the volume divided by it, so a split does not read as a price jump or a volume surge."""
    out = []
    for d, o, h, lo, c, v, f in chart_rows or []:
        f = _f(f) or 1.0
        out.append((d, None if o is None else _f(o) * f, None if h is None else _f(h) * f, None if lo is None else _f(lo) * f,
                    None if c is None else _f(c) * f, None if v is None else _f(v) / f))
    return out


def _idr(x: float | None) -> str:
    """`fmt.idr`, but an amount under Rp1 million is shown in millions too (-0.46M), not as a bare -463714 (DUTI, 11 Dec 2026).
    Local on purpose: `fmt.idr` is shared by every page."""
    if x is None:
        return NA
    return fmt.idr(x) if abs(x) >= 1e6 else f"{fmt.signed(x / 1e6, 2)}M"


def _num(x: float | None) -> str:
    """An indicator in price units: whole rupiah for most stocks, two decimals below Rp10 (MACD of a Rp25 stock is a fraction)."""
    if x is None:
        return NA
    return f"{x:,.2f}" if abs(x) < 10 else f"{x:,.0f}"


def _vs(close: float, ref: float | None) -> dict:
    return {"t": NA, "c": ""} if ref is None else fmt.cell(close / ref - 1, 1)


def rsi_range(r: float | None) -> str | None:
    if r is None:
        return None
    return "high range (70 or above)" if r >= RSI_HIGH else "low range (30 or below)" if r <= RSI_LOW else "middle range"


def band_position(pos: float) -> str:
    """Where the close sits in the Bollinger band; outside the band it says so instead of printing -10% or 130%."""
    if pos < 0:
        return "close below the lower band"
    if pos > 1:
        return "close above the upper band"
    return f"close at {pos * 100:.0f}% of the band (0% = lower, 100% = upper)"


def _sign_word(lo: float | None, hi: float | None) -> str | None:
    """'bought' / 'sold' when the whole range sits on one side of zero, else None (the sign is not certain)."""
    if lo is None or hi is None:
        return None
    return "bought" if lo > 0 else "sold" if hi < 0 else None


def technical_rows(s: dict) -> list[dict]:
    """The left column: one row per reading, each with the figure and a short description."""
    c = s["close"]
    rows = []
    for n in technical.MA_PERIODS:
        m = s.get(f"sma{n}")
        rows.append({"k": f"SMA {n}", "term": "sma", "v": _num(m), "d": _vs(c, m), "note": "close vs the average" if m is not None
                     else f"needs {n} traded sessions ({s['sessions']} available)"})
    slope = s.get("sma50_slope")
    rows.append({"k": "SMA 50 slope", "term": "sma", "v": NA if slope is None else fmt.pct(slope, 1), "d": None,
                 "note": f"change of the 50-session average over the last {technical.SLOPE_LAG} sessions"})
    r = s.get("rsi14")
    rows.append({"k": "RSI 14", "term": "rsi", "v": NA if r is None else f"{r:.0f}", "d": None, "note": rsi_range(r) or "not enough history"})
    m, sig, h = s.get("macd"), s.get("macd_signal"), s.get("macd_hist")
    rows.append({"k": "MACD 12/26/9", "term": "macd", "v": _num(m), "d": None,
                 "note": "not enough history" if sig is None
                 else f"{'above' if h >= 0 else 'below'} its signal line ({_num(sig)}); histogram {_num(h) if h < 0 else '+' + _num(h)}"})
    pos, rank = s.get("bb_pos"), s.get("bb_width_rank")
    note = "not enough history"
    if pos is not None:
        note = band_position(pos)
        if rank is not None and rank <= SQUEEZE_RANK:
            note += f"; width among the narrowest {SQUEEZE_RANK * 100:.0f}% of the last {technical.SQUEEZE_LOOKBACK} sessions"
    rows.append({"k": "Bollinger 20/2", "term": "bollinger", "v": NA if s.get("bb_width") is None else f"width {fmt.pct_plain(s['bb_width'], 1)}",
                 "d": None, "note": note})
    a = s.get("atr14")
    rows.append({"k": "ATR 14", "term": "atr", "v": _num(a), "d": None,
                 "note": "not enough history" if a is None else f"{fmt.pct_plain(s['atr_pct'], 1)} of the close: a typical day's range"})
    vr = s.get("volume_ratio20")
    vnote = "not enough history"
    if vr is not None:
        vnote = "high" if vr >= VOLUME_HIGH else "low" if vr <= VOLUME_LOW else "ordinary"
        vnote = f"{vnote} against the 20-session average"
    ob = s.get("obv_change20")
    if ob is not None:
        vnote += f"; on-balance volume {'rose' if ob > 0 else 'fell' if ob < 0 else 'was unchanged'} over 20 sessions"
    rows.append({"k": "Volume", "term": "volume_ratio", "v": NA if vr is None else f"{vr:.2f}×", "d": None, "note": vnote})
    lo, hi = s.get("swing_low20"), s.get("swing_high20")
    rows.append({"k": "20-session range", "term": None, "v": NA if lo is None else f"{_num(lo)} – {_num(hi)}", "d": None,
                 "note": "not enough history" if lo is None else
                 f"close {fmt.pct(s['vs_swing_low20'], 1)} from the low, {fmt.pct(s['vs_swing_high20'], 1)} from the high (sessions before today)"})
    return rows


def _bpi_recent(scoring) -> tuple[float | None, int, int]:
    """(latest top-3 BPI, sessions with a positive BPI, sessions with a BPI) over the newest RECENT scored rows (newest first)."""
    vals = [_f(r[1]) for r in (scoring or [])[:RECENT]]
    have = [v for v in vals if v is not None]
    latest = vals[0] if vals else None
    return latest, sum(v > 0 for v in have), len(have)


def flow_inputs(raw: dict) -> dict:
    """The transaction figures of the latest session, from rows the page already loads (no new query)."""
    comp = (raw.get("comps") or [None])[0]
    if comp is not None and comp[0] != raw.get("latest"):
        comp = None
    bpi, pos, n = _bpi_recent(raw.get("scoring"))
    srow = (raw.get("scoring") or [None])[0]
    return {
        "nff_d0": _f(comp[1]) if comp else None, "nff_w1": _f(comp[2]) if comp else None,
        "fb_lo": _f(comp[8]) if comp else None, "fb_hi": _f(comp[9]) if comp else None,
        "bpi": bpi, "bpi_pos": pos, "bpi_n": n,
        "retail_lo": _f(srow[7]) if srow and srow[0] == raw.get("latest") else None,
        "retail_hi": _f(srow[8]) if srow and srow[0] == raw.get("latest") else None,
    }


def _range_text(lo: float | None, hi: float | None) -> str:
    if lo is None or hi is None:
        return NA
    a, b = _idr(lo), _idr(hi)
    return a if a == b else f"{a} to {b}"


def flow_rows(fl: dict, cost: float | None, close: float) -> list[dict]:
    """The right column."""
    fb = _sign_word(fl["fb_lo"], fl["fb_hi"])
    rt = _sign_word(fl["retail_lo"], fl["retail_hi"])
    bpi = fl["bpi"]
    return [
        {"k": "Foreign flow (IDX), today", "term": "foreign_today", "v": _idr(fl["nff_d0"]),
         "c": fmt.signcls(fl["nff_d0"]), "note": "by the investor's domicile"},
        {"k": "Foreign flow (IDX), 5 sessions", "term": "foreign_today", "v": _idr(fl["nff_w1"]),
         "c": fmt.signcls(fl["nff_w1"]), "note": "sum of the last 5 sessions"},
        {"k": "Foreign-based brokers' net, today", "term": "certain_bounds", "v": _range_text(fl["fb_lo"], fl["fb_hi"]),
         "c": "pos" if fb == "bought" else "neg" if fb == "sold" else "", "note": "by where the broker is based; a range certain to hold the net"},
        {"k": "BPI (top 3), today", "term": "bpi", "v": NA if bpi is None else f"{fmt.signed(bpi * 100, 1)} pts", "c": fmt.signcls(bpi),
         "note": f"positive on {fl['bpi_pos']} of the last {fl['bpi_n']} scored sessions" if fl["bpi_n"] else "no scored session"},
        {"k": "Retail brokers' net, today", "term": "certain_bounds", "v": _range_text(fl["retail_lo"], fl["retail_hi"]),
         "c": "pos" if rt == "bought" else "neg" if rt == "sold" else "", "note": "a range certain to hold the retail brokers' net"},
        {"k": "Biggest buyers' average price, 10 sessions", "term": "broker_cost", "v": NA if not cost else fmt.price(cost),
         "c": "", "note": "close vs that price: " + (fmt.pct(close / cost - 1, 1) if cost else NA)},
    ]


def sentences(s: dict, fl: dict, cost: float | None) -> list[str]:
    """Side-by-side lines, each built only when both of its halves have data."""
    out: list[str] = []
    trend = technical.trend_state(s)
    if trend and fl["nff_w1"] is not None:
        where = {"above both": "above both its 50- and 200-session averages", "below both": "below both its 50- and 200-session averages",
                 "between": "between its 50- and 200-session averages"}[trend]
        side = "net bought" if fl["nff_w1"] > 0 else "net sold" if fl["nff_w1"] < 0 else "were flat on"
        out.append(f"The close is {where}; over the last 5 sessions foreign investors (IDX) {side} {_idr(abs(fl['nff_w1'])).lstrip('+')}.")
    fb = _sign_word(fl["fb_lo"], fl["fb_hi"])
    if fl["nff_d0"] is not None and fb and ((fl["nff_d0"] > 0) != (fb == "bought")):
        out.append(f"Today the two foreign measures disagree: IDX's foreign-investor flow was {_idr(fl['nff_d0'])} while foreign-based "
                   f"brokers {fb} on balance ({_range_text(fl['fb_lo'], fl['fb_hi'])}). They count different things: who the investor is, "
                   "and where the broker is based.")
    rt = _sign_word(fl["retail_lo"], fl["retail_hi"])
    r = s.get("rsi14")
    if r is not None and rt:
        out.append(f"RSI 14 is {r:.0f}, in the {rsi_range(r)}; retail brokers {rt} on balance today "
                   f"({_range_text(fl['retail_lo'], fl['retail_hi'])}).")
    vr = s.get("volume_ratio20")
    if vr is not None and fl["bpi"] is not None:
        out.append(f"Volume was {vr:.2f}× its 20-session average; the top-3 buyers' concentration (BPI) was "
                   f"{fmt.signed(fl['bpi'] * 100, 1)} points.")
    if cost:
        gap = s["close"] / cost - 1
        out.append(f"The close is {fmt.pct_plain(abs(gap), 1)} {'above' if gap >= 0 else 'below'} the biggest buyers' 10-session "
                   f"average price ({fmt.price(cost)}).")
    return out


def coverage(sessions: int, freq: tuple | None, scoring, latest, last_traded=None, *, liquid_idr: float, lookback: int) -> dict:
    """How complete the readings of one stock can be, in words. `sessions` = traded sessions loaded for the readings; `freq` = (sessions, sessions
    with trades, sessions after the last trade) over the stock's last FREQ_WINDOW price sessions, None when unknown; `scoring` = the stock's scored
    rows (session_date, bpi3, ...) newest first; `latest` = the newest price session; `last_traded` = the newest session with trades. Pure.

    Checked on the VPS data of 11 Dec 2026: a stock that stopped trading (ADHI: zero-volume bars every day after 21 Aug) is not "thin", it has no
    recent trades, and a broker table from two weeks earlier (LPPF: 27 Nov) does not fill today's broker rows. Both are named as such."""
    notes: list[str] = []
    missing = [f"SMA {n}" for n in technical.MA_PERIODS if sessions < n]
    if missing:
        notes.append(f"History: {sessions} traded sessions, so {', '.join(missing)} cannot be computed yet (each needs that many traded sessions).")
    idle = thin = False
    if freq and freq[0]:
        idle = len(freq) > 2 and freq[2] >= IDLE_SESSIONS
        if idle:
            since = f"since {last_traded}" if last_traded else f"in the last {freq[0]} sessions"
            notes.append(f"No recent trades: no trades {since} ({freq[2]} price sessions without trades, which happens when a stock is suspended or "
                         "nobody trades it). The readings stop at the last session with trades.")
        else:
            share = freq[1] / freq[0]
            thin = share < THIN_SHARE
            if thin:
                weeks = round(technical.VOL_N / max(share, 1e-9) / 5)
                notes.append(f"Thin trading: traded on {share * 100:.0f}% of the last {freq[0]} market sessions. The readings count traded sessions only, "
                             f"so 20 sessions here cover about {weeks} weeks rather than 4.")
    rows = [r for r in (scoring or []) if r[1] is not None]
    broker = bool(rows) and rows[0][0] == latest
    if not broker:
        newest = f"the newest broker table for this stock is from {rows[0][0]}" if rows else "this stock has no broker table"
        notes.append(f"Broker data: the evening broker pass covers stocks that traded more than Rp{liquid_idr / 1e9:g}B on at least one of the last "
                     f"{lookback} sessions; {newest}, so the BPI, foreign-based and retail rows for the latest session are empty. "
                     "IDX foreign flow comes from another source and is shown when IDX publishes it.")
    level = "No recent trades" if idle else "Thin trading" if thin else "Full data" if not notes else "Partial data"
    return {"level": level, "notes": notes, "broker": broker, "thin": thin, "idle": idle, "history_ok": not missing}


def view(chart_rows, raw: dict, cost: float | None) -> dict | None:
    """The panel, or None when the stock has no traded session in the rows."""
    s = technical.snapshot(ta_rows(chart_rows))
    if s is None:
        return None
    fl = flow_inputs(raw)
    latest = raw.get("latest")
    return {
        "asof": s["asof"].isoformat() if hasattr(s["asof"], "isoformat") else str(s["asof"]),
        "stale": bool(latest and s["asof"] != latest), "sessions": s["sessions"], "close": fmt.price(s["close"]),
        "trend": technical.trend_state(s), "tech": technical_rows(s), "flow": flow_rows(fl, cost, s["close"]),
        "lines": sentences(s, fl, cost),
        "coverage": coverage(s["sessions"], raw.get("ta_freq"), raw.get("scoring"), raw.get("latest"), s["asof"], liquid_idr=LIQUID_VALUE_IDR,
                             lookback=CONFIG.broker_liquid_lookback),
    }
