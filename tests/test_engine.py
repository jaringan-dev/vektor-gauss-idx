"""Offline tests for the v0 engine — pure functions only (no DB)."""

from __future__ import annotations

from datetime import date, timedelta

from vg.engine import (
    CONSISTENCY_ACC,
    FLOAT_ACCUM_BAND,
    TICKET_Z_HIGH,
    TICKET_Z_LOW,
    Components,
    _Bar,
    _classify,
    _components,
    _ksei_shares,
    _split_factor,
)


def _bar(
    d: date, close: float, fnet: float, volume: float = 1_000_000,
    *, frequency: float = 1_000.0, bid_volume: float | None = None,
    offer_volume: float | None = None, tradable_shares: float | None = None,
    listed_shares: float | None = None, value: float | None = None,
) -> _Bar:
    # value chosen so VWAP == close  ->  nff_idr == fnet * close
    return _Bar(
        d=d, close=close, prev=close, high=close * 1.01, low=close * 0.99,
        volume=volume, value=close * volume if value is None else value,
        fbuy=max(fnet, 0.0) + 100.0, fsell=max(-fnet, 0.0) + 100.0, nonreg_value=0.0,
        frequency=frequency, bid_volume=bid_volume, offer_volume=offer_volume,
        tradable_shares=tradable_shares, listed_shares=listed_shares,
    )


def test_bar_nff_idr():
    b = _bar(date(2026, 1, 5), close=1000.0, fnet=5000.0)
    assert b.nff_idr == 5000.0 * 1000.0
    assert b.foreign_net_shares == 5000.0


def test_split_factor():
    ev = [(date(2026, 3, 10), 10.0), (date(2026, 6, 1), 0.5)]
    assert _split_factor(ev, date(2026, 1, 1), date(2026, 12, 31)) == 5.0
    assert _split_factor(ev, date(2026, 3, 10), date(2026, 5, 1)) == 1.0  # exclusive lo
    assert _split_factor(ev, date(2026, 2, 1), date(2026, 4, 1)) == 10.0


def _calendar(n: int, end: date) -> list[date]:
    # n consecutive weekdays ending at `end`
    days: list[date] = []
    d = end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return days[::-1]


def test_components_accumulation_shape():
    cal = _calendar(21, date(2026, 9, 1))
    d0 = cal[-1]
    # price flat (~1000 throughout), foreign net-buying every day
    bars = {d: _bar(d, close=1000.0, fnet=4000.0) for d in cal}
    ihsg = {d: 100.0 for d in cal}

    c = _components("BBRI", cal, bars, ihsg)
    assert c is not None
    assert c.nff_d0 == 4000.0 * 1000.0
    assert c.nff_w1 == 5 * 4000.0 * 1000.0
    assert c.nff_w4 == 5 * 4000.0 * 1000.0
    assert c.foreign_consistency_10d == 10
    assert abs(c.vol_surge - 1.0) < 1e-9
    assert abs(c.price_chg_5d) < 1e-9          # flat
    assert abs(c.rs_ihsg_5d) < 1e-9            # both flat
    assert abs(c.atr14 - 20.0) < 1e-6          # high/low span 2% of 1000


def _no_trade_bar(d: date, price: float = 1000.0) -> _Bar:
    """A session with no trade as IDX stores it: close/prev carry the price, but open == high == low == 0 and volume 0."""
    return _Bar(
        d=d, close=price, prev=price, high=0.0, low=0.0, volume=0.0, value=0.0, fbuy=0.0, fsell=0.0, nonreg_value=0.0,
        frequency=0.0, bid_volume=None, offer_volume=None, tradable_shares=None, listed_shares=None,
    )


def test_atr_skips_days_without_trades():
    """BL-14: a no-trade day (high = low = 0 in IDX's data) used to count as a true range equal to the whole price and inflated the ATR of an
    illiquid stock (12 Nov 2026: DUTI 1,476 vs 129). The same stock trading every other session must have the same ATR as one trading every day."""
    cal = _calendar(40, date(2026, 9, 1))
    ihsg = {d: 100.0 for d in cal}
    active = {d: _bar(d, close=1000.0, fnet=100.0) for d in cal}                   # 2% high-low span every day
    # the same stock trading only every other session, the last session included
    sparse = {d: (_bar(d, close=1000.0, fnet=100.0) if (len(cal) - 1 - i) % 2 == 0 else _no_trade_bar(d)) for i, d in enumerate(cal)}
    ca = _components("AAAA", cal, active, ihsg)
    cs = _components("SSSS", cal, sparse, ihsg)
    assert abs(ca.atr14 - 20.0) < 1e-6
    assert abs(cs.atr14 - ca.atr14) < 1e-6          # the old code counted |0 - 1000| = 1000 for every no-trade day: an ATR near 500 here


def test_atr_needs_ten_traded_days_not_ten_sessions():
    cal = _calendar(40, date(2026, 9, 1))
    ihsg = {d: 100.0 for d in cal}
    # one traded session in four: only 7 traded days fall inside the 28-session window -> no ATR rather than a made-up one
    rare = {d: (_bar(d, close=1000.0, fnet=100.0) if (len(cal) - 1 - i) % 4 == 0 else _no_trade_bar(d)) for i, d in enumerate(cal)}
    assert _components("RARE", cal, rare, ihsg).atr14 is None


def _split_bars(cal, ex_i, old=10000.0, new=1000.0, tier=0):
    """Close `old` before session index `ex_i`, `new` from it on; on the ex session IDX resets the reference price `prev` to `new`."""
    bars = {}
    for i, d in enumerate(cal):
        b = _bar(d, close=old if i < ex_i else new, fnet=0.0)
        if i == ex_i:
            b.source_tier = tier
        bars[d] = b
    return bars


def test_components_return_adjusted_by_idx_reference_reset():
    """Audit stage 1 #1: a 10:1 split with NO corp_actions note (136 of 208 resets had none; MEGA 2:1, 10 Apr 2026) is read from IDX's
    reference price on the ex session, so the 5-day change is ~0%, not -90%."""
    cal = _calendar(25, date(2026, 9, 1))
    bars = _split_bars(cal, ex_i=len(cal) - 3)
    c = _components("X", cal, bars, {d: 1.0 for d in cal})
    assert c is not None
    assert abs(c.price_chg_5d) < 1e-9
    assert abs(c.rs_ihsg_20d) < 1e-9


def test_reference_reset_outside_the_window_is_not_applied():
    cal = _calendar(25, date(2026, 9, 1))
    bars = _split_bars(cal, ex_i=len(cal) - 8)          # 7 sessions back: inside 10d/20d, outside 5d
    c = _components("X", cal, bars, {d: 1.0 for d in cal})
    assert abs(c.price_chg_5d) < 1e-9                    # both closes already post-split
    assert abs(c.rs_ihsg_10d) < 1e-9 and abs(c.rs_ihsg_20d) < 1e-9


def test_reference_reset_on_a_fallback_bar_is_ignored():
    """Only an IDX (Tier-0) `prev` is the exchange's reference price; a Tier-3 fallback bar's `prev` is not trusted (outcomes2 does the same)."""
    cal = _calendar(25, date(2026, 9, 1))
    bars = _split_bars(cal, ex_i=len(cal) - 3, tier=3)
    c = _components("X", cal, bars, {d: 1.0 for d in cal})
    assert abs(c.price_chg_5d - (1000.0 / 10000.0 - 1)) < 1e-9


def test_small_reference_gap_is_a_price_move_not_a_reset():
    """A prev within REF_JUMP (2%) of the previous close is ordinary rounding/auction noise: no adjustment."""
    cal = _calendar(25, date(2026, 9, 1))
    bars = {d: _bar(d, close=1000.0, fnet=0.0) for d in cal}
    bars[cal[-1]] = _bar(cal[-1], close=1050.0, fnet=0.0)
    bars[cal[-1]].prev = 1015.0                          # 1.5% above yesterday's close
    c = _components("X", cal, bars, {d: 1.0 for d in cal})
    assert abs(c.price_chg_5d - 0.05) < 1e-9


def test_reference_reset_matches_outcomes2_day_factor():
    """The engine and the outcome calculation must read a corporate action the same way."""
    from vg.outcomes2 import day_factor

    cal = _calendar(25, date(2026, 9, 1))
    bars = _split_bars(cal, ex_i=len(cal) - 2, old=5050.0, new=2950.0)
    bars[cal[-2]].prev = 2525.0                          # MEGA-like 2:1: reference 5050 / 2
    c = _components("X", cal, bars, {d: 1.0 for d in cal})
    f = day_factor(2525.0, 5050.0)
    assert abs(c.price_chg_5d - (2950.0 / (5050.0 * f) - 1)) < 1e-9


def test_bar_avg_ticket():
    assert _bar(date(2026, 1, 5), 1000.0, 0.0, volume=1_000_000, frequency=2_000).avg_ticket == \
        1000.0 * 1_000_000 / 2_000
    assert _bar(date(2026, 1, 5), 1000.0, 0.0, frequency=0).avg_ticket is None


def test_components_phase125_fields():
    cal = _calendar(22, date(2026, 9, 1))
    d0 = cal[-1]
    # 21 history days at a steady ~1M avg ticket (small cyclic noise), today a spike.
    bars = {}
    for i, d in enumerate(cal[:-1]):
        freq = 900 + (i % 5) * 50            # 900..1100 -> some variance
        bars[d] = _bar(d, 1000.0, fnet=1000.0, volume=1_000_000, value=1e9,
                       frequency=freq, tradable_shares=100_000.0, listed_shares=125_000.0)
    bars[d0] = _bar(d0, 1000.0, fnet=1000.0, volume=1_000_000, value=1e9,
                    frequency=200, tradable_shares=100_000.0, listed_shares=125_000.0)
    c = _components("X", cal, bars, {d: 1.0 for d in cal})
    assert c is not None
    assert abs(c.avg_ticket - 1e9 / 200) < 1e-6           # 5M today
    assert c.avg_ticket_z is not None and c.avg_ticket_z > TICKET_Z_HIGH
    assert abs(c.float_ratio - 0.8) < 1e-9                 # 100k / 125k
    assert abs(c.foreign_float_5d - 5 * 1000.0 / 100_000.0) < 1e-9  # 5d fnet / float = 0.05


def test_classify_tiket_and_float_tags():
    # big ticket into weakness
    c = Components(ticker="X", close=100.0, price_chg_5d=-0.01, nff_w1=0.0,
                   avg_ticket_z=TICKET_Z_HIGH + 0.5)
    assert "TIKET-BESAR-AKUM" in _classify(c)
    # small ticket chasing price up
    c = Components(ticker="X", close=100.0, price_chg_5d=0.06, nff_w1=0.0,
                   avg_ticket_z=TICKET_Z_LOW - 0.5)
    assert "TIKET-KECIL-MARKUP" in _classify(c)
    # foreign took a slice of thin float — fires with no price history
    c = Components(ticker="X", foreign_float_5d=FLOAT_ACCUM_BAND + 0.02)
    assert _classify(c) == ["FLOAT-ASING-PADAT"]


def test_classify_broker_foreign_akum_and_konfirm():
    # foreign-broker net-buy = 10% of the day's value into flat price, and the
    # domicile measure (nff_d0) agrees in sign -> AKUM + KONFIRM.
    c = Components(
        ticker="BBCA", close=8000.0, price_chg_5d=0.0, nff_w1=0.0,
        day_value=1_000_000_000.0, bkr_foreign_net_d0=100_000_000.0,
        nff_d0=50_000_000.0,
    )
    tags = _classify(c)
    assert "BROKER-ASING-AKUM" in tags
    assert "BROKER-DOMISILI-KONFIRM" in tags
    assert "BROKER-DOMISILI-DIVERGEN" not in tags


def test_classify_broker_domicile_divergen():
    # foreign-BROKER net-buy but account-domicile foreign net-sell -> the two
    # foreign measures disagree; annotate DIVERGEN (never sum them).
    c = Components(
        ticker="BBCA", close=8000.0, price_chg_5d=0.0, nff_w1=0.0,
        day_value=1_000_000_000.0, bkr_foreign_net_d0=80_000_000.0,
        nff_d0=-60_000_000.0,
    )
    tags = _classify(c)
    assert "BROKER-DOMISILI-DIVERGEN" in tags
    assert "BROKER-DOMISILI-DIVERGEN" in c.data_flags


def test_classify_no_broker_tag_below_band():
    # net-buy only 1% of value (< BROKER_FOREIGN_BAND) -> no AKUM tag
    c = Components(
        ticker="BBCA", close=8000.0, price_chg_5d=0.0, nff_w1=0.0,
        day_value=1_000_000_000.0, bkr_foreign_net_d0=10_000_000.0, nff_d0=0.0,
    )
    assert "BROKER-ASING-AKUM" not in _classify(c)


def test_classify_akum_asing():
    c = Components(
        ticker="BBRI", close=1000.0, price_chg_5d=-0.01,   # down/flat
        nff_w1=1e9, nff_w2=1e9, foreign_consistency_10d=CONSISTENCY_ACC,
        ksei_foreign_trend_3m="up",
    )
    tags = _classify(c)
    assert "AKUM-ASING" in tags
    assert "KSEI-KONFIRM" in tags
    assert c.quadrant == "MARKDOWN" or c.quadrant == "AKUMULASI"


def test_classify_distribusi_with_ksei_divergen():
    c = Components(
        ticker="ADRO", close=2000.0, price_chg_5d=0.06,     # up
        nff_w1=-5e8, foreign_consistency_10d=2,
        ksei_foreign_trend_3m="up",                          # foreign ownership rising -> divergent
    )
    tags = _classify(c)
    assert "DISTRIBUSI-ASING" in tags
    assert "KSEI-DIVERGEN" in tags
    assert "KSEI-DIVERGEN" in c.data_flags


def test_classify_lapor_kepemilikan_ramai():
    # surge: 3 filings in 5td vs a baseline rate of 4/20td (=1/5td). No price history needed.
    assert "LAPOR-KEPEMILIKAN-RAMAI" in _classify(
        Components(ticker="X", disclosure_5d=3, disclosure_20d=4)
    )
    # below the absolute cluster floor
    assert "LAPOR-KEPEMILIKAN-RAMAI" not in _classify(
        Components(ticker="X", disclosure_5d=2, disclosure_20d=2)
    )
    # elevated but in line with a busy baseline (16/20td = 4/5td) -> not a surge
    assert "LAPOR-KEPEMILIKAN-RAMAI" not in _classify(
        Components(ticker="X", disclosure_5d=4, disclosure_20d=16)
    )


def test_classify_disclosure_direction():
    # Phase B tags fire independently of each other and of the surge-count proxy.
    assert _classify(Components(ticker="X", insider_akum=True)) == ["INSIDER-AKUM"]
    assert _classify(Components(ticker="X", insider_dist=True)) == ["INSIDER-DIST"]
    assert _classify(Components(ticker="X", substantial_akum=True)) == ["SUBSTANTIAL-AKUM"]
    assert _classify(Components(ticker="X", substantial_dist=True)) == ["SUBSTANTIAL-DIST"]
    # a ticker can have both an insider and a substantial-holder filing the same day
    tags = _classify(Components(ticker="X", insider_akum=True, substantial_dist=True))
    assert set(tags) == {"INSIDER-AKUM", "SUBSTANTIAL-DIST"}
    # False/None must not fire
    assert _classify(Components(ticker="X", insider_akum=False, insider_dist=None)) == []


def test_classify_needs_history():
    assert _classify(Components(ticker="X")) == []          # no price_chg_5d / nff_w1


def test_ksei_shares_from_detail():
    detail = {"local": {"ID": 20.0, "TOTAL": 50.0}, "foreign": {"TOTAL": 50.0}}
    fgn, inst, indiv = _ksei_shares(detail, None, None, None)
    assert abs(fgn - 0.5) < 1e-9
    assert abs(indiv - 0.2) < 1e-9          # 20 / 100
    assert abs(inst - 0.3) < 1e-9           # (50 - 20) / 100


def test_ksei_shares_fallback_to_columns():
    fgn, inst, indiv = _ksei_shares(None, 30.0, 20.0, 50.0)   # li, lin, ft
    assert abs(fgn - 0.5) < 1e-9
    assert abs(indiv - 0.3) < 1e-9
    assert abs(inst - 0.2) < 1e-9                             # (50 - 30) / 100
    assert _ksei_shares(None, 0, 0, 0) is None


def test_classify_ksei_standalone_tags():
    c = Components(
        ticker="X", close=100.0, price_chg_5d=0.0, nff_w1=0.0,
        ksei_inst_d3m=0.02, ksei_indiv_d3m=-0.03,
    )
    tags = _classify(c)
    assert "KSEI-INST-AKUM" in tags
    assert "KSEI-RITEL-EXIT" in tags


def test_comp_columns_align():
    from dataclasses import fields

    from vg.engine import _COMP_COLS

    attrs = {f.name for f in fields(Components)}
    for col in _COMP_COLS:
        if col in ("session_date",):
            continue
        assert col in attrs, f"signal_components column {col!r} missing on Components"


def test_classify_participant_heuristics():
    from vg.engine import Components, _classify, BANDAR_TICKET_MIN
    # foreign-institution net-buy = 8% of value, domestic retail also crowding = 6%
    c = Components(
        ticker="X", close=1000.0, price_chg_5d=0.0, nff_w1=0.0, day_value=1_000_000_000.0,
        bkr_foreign_inst_net=80_000_000.0, bkr_dom_retail_net=60_000_000.0,
        bkr_cr1=0.5, bkr_top_buyer="YU", bkr_top_buyer_ticket=BANDAR_TICKET_MIN + 1,
        bkr_top_buyer_inv_rising=True,
    )
    tags = _classify(c)
    assert "FOREIGN-INST" in tags
    assert "DOM-RETAIL" in tags
    assert "BANDAR-CANDIDATE" in tags


def test_bandar_needs_concentration_and_ticket():
    from vg.engine import Components, _classify
    # concentrated (cr1 high) but tiny ticket -> NOT a bandar
    c = Components(ticker="X", close=100.0, price_chg_5d=0.0, nff_w1=0.0,
                   day_value=1_000_000_000.0, bkr_cr1=0.8, bkr_top_buyer="XL",
                   bkr_top_buyer_ticket=1_000_000, bkr_top_buyer_inv_rising=True)
    assert "BANDAR-CANDIDATE" not in _classify(c)


def test_classify_broker2_fires_only_when_the_whole_interval_clears_the_band():
    from vg.engine import BROKER_FOREIGN_BAND
    v = 1_000.0
    band = BROKER_FOREIGN_BAND

    def comp(lo, hi, chg):
        return Components(ticker="X", close=100.0, price_chg_5d=chg, nff_w1=0.0, day_value=v,
                          bkr_foreign_net_lo=lo, bkr_foreign_net_hi=hi)

    assert "BROKER2-ASING-AKUM" in _classify(comp(v * (band + 0.01), v * 0.5, 0.0))      # whole interval above, flat price
    assert "BROKER2-ASING-DIST" in _classify(comp(-v * 0.5, -v * (band + 0.01), 0.06))   # whole interval below, rising price
    both = {"BROKER2-ASING-AKUM", "BROKER2-ASING-DIST"}
    assert not both & set(_classify(comp(-v * 0.02, v * 0.2, 0.0)))                      # interval straddles the band: silent
    assert not both & set(_classify(comp(v * (band + 0.01), v * 0.5, 0.06)))             # right measure, wrong price context
    assert not both & set(_classify(Components(ticker="X", close=100.0, price_chg_5d=0.0,
                                               nff_w1=0.0, day_value=v)))                # no ladder -> silent
