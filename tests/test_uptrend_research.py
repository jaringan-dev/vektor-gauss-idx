"""vg.uptrend_research: the uptrend x accumulation-signs test (rules frozen in PRAREGISTRASI-UJI-AKUMULASI-UPTREND-DRAF.md, 1a5d8a8).

No database here: these tests pin the frozen definitions (uptrend, signs, warnings, arms), that the signs match the screener's own
`evidence.read`, that nothing read for day t comes from after t, the rights exclusion, the decision rule and the SQL that feeds research.py."""
from __future__ import annotations

from datetime import date, timedelta
from itertools import product

import pytest

from vg import research
from vg import uptrend_research as ur
from vg.web import bpi_window, evidence, patterns


def _win(bpi3, top_days=0):
    return bpi_window.WindowScore(5, 5, bpi3, 0, 0, "AA" if bpi3 is not None else None, top_days)


def _net(days=0, days_ok=5, net_val=1.0, share=0.2, broker="AA"):
    return patterns.NetBuyer(broker, days, days_ok, net_val, 5, share)


# --- frozen constants --------------------------------------------------------------------

def test_the_rules_are_the_frozen_ones():
    assert ur.RULES_COMMIT == "1a5d8a8" and ur.RULES_FILE == "PRAREGISTRASI-UJI-AKUMULASI-UPTREND-DRAF.md"
    assert ur.HORIZONS == (5, 20) and ur.ACC_MIN == 2 and ur.ALPHA_FAMILY == 0.05
    p = ur.VARIANTS[ur.PRIMARY]
    assert p.ma == (20, 50) and p.ret_cond and p.bpi_pts == evidence.BPI_PTS == 0.10 and p.window == bpi_window.WINDOW == 5 and not p.full
    assert ur.FORWARD_SINCE == date(2026, 1, 2) and ur.DATA_FROM == date(2023, 1, 2) and ur.DATA_UNTIL == date(2026, 11, 20)
    assert set(ur.SENSITIVITY) < set(ur.VARIANTS) and ur.PRIMARY not in ur.SENSITIVITY and ur.FULL_VARIANT not in ur.SENSITIVITY


# --- uptrend pieces ----------------------------------------------------------------------

def test_ma_condition():
    rising = [float(x) for x in range(1, 61)]
    assert ur.ma_condition(rising, 20, 50) is True
    assert ur.ma_condition(list(reversed(rising)), 20, 50) is False
    assert ur.ma_condition(rising[:49], 20, 50) is None                     # fewer than 50 bars: unknown
    flat_then_dip = [10.0] * 59 + [9.0]
    assert ur.ma_condition(flat_then_dip, 20, 50) is False                  # close below MA50


def test_ret20_and_liquidity():
    closes = [100.0] * 20 + [110.0]
    assert ur.ret20(closes) == pytest.approx(0.10) and ur.ret20(closes[1:]) is None
    line = research.LIQUID_VALUE_IDR
    assert ur.liquid([line] * 20 + [0.0])                                   # the day's own value does not count
    assert not ur.liquid([line] * 19 + [line - 1, 1e15])                    # the mean of the 20 BEFORE t
    assert not ur.liquid([line] * 20)                                       # only 19 bars before t


# --- signs: the same as the screener -----------------------------------------------------

@pytest.mark.parametrize("bpi3, top_days, net_days, days_ok, share, wash, crossing", list(product(
    (None, -0.2, 0.0, 0.1, 0.3), (0, 3), (3, 4), (0, 3, 5), (0.05, 0.2), (False, True), (None, 0.2, 0.6))))
def test_the_default_reading_matches_evidence_read(bpi3, top_days, net_days, days_ok, share, wash, crossing):
    win, net = _win(bpi3, top_days), _net(days=net_days, days_ok=days_ok, share=share)
    mine = ur.reading(win, net, wash, crossing)
    theirs = evidence.read(win, net, tags=(evidence.WASH_TAG,) if wash else (), crossing=crossing)
    assert mine["signs"] == {"bpi": theirs["signs"]["bpi5"], "buyer": theirs["signs"]["buyer"], "net": theirs["signs"]["net"]}
    assert mine["warnings"] == theirs["warnings"]
    if mine["known"] and not mine["warnings"]:                              # with the 3 historical signs, agree = the screen's count
        assert mine["n"] == theirs["agree"]


def test_the_ten_session_sensitivity_scales_the_session_counts():
    win, net = _win(0.2, top_days=5), _net(days=7, days_ok=10)
    r = ur.reading(win, net, False, None, scale=2)
    assert r["signs"] == {"bpi": True, "buyer": False, "net": False}       # 5 < 6 top-buyer days, 7 < 8 net days
    assert ur.reading(_win(0.2, top_days=6), _net(days=8, days_ok=10), False, None, scale=2)["signs"] == {"bpi": True, "buyer": True, "net": True}


def test_tags_for_the_arms():
    def c(n, warn=False, known=True, signs=(False, False, False)):
        return (known and not warn, n, *signs)

    assert ur.tags_for(c(2, signs=(True, True, False)), True) == ["ALL-ACC", "UP-BASE", "UP-ACC", "UP-S-BPI", "UP-S-BUYER"]
    assert ur.tags_for(c(0), True) == ["ALL-NONE", "UP-BASE", "UP-NONE"]
    assert ur.tags_for(c(1, signs=(False, False, True)), True) == ["UP-BASE", "UP-ONE", "UP-S-NET"]
    assert ur.tags_for(c(3, signs=(True, True, True)), True) == ["ALL-ACC", "UP-BASE", "UP-ACC", "UP-THREE", "UP-S-BPI", "UP-S-BUYER", "UP-S-NET"]
    assert ur.tags_for(c(2, signs=(True, True, False)), False) == ["ALL-ACC"]          # not in an uptrend: only the S4 arm
    assert ur.tags_for(c(0), None) == ["ALL-NONE"]                                      # uptrend unknown: no UP-* tag
    assert ur.tags_for(c(2, warn=True), True) == [] and ur.tags_for(c(2, known=False), True) == []


def test_compact_carries_usable_count_and_signs():
    r = ur.reading(_win(0.2, 3), _net(days=4), False, None)
    assert ur.compact(r) == (True, 3, True, True, True)
    assert ur.compact(ur.reading(_win(0.2, 3), _net(days=4), True, None))[0] is False     # wash: not usable
    assert ur.compact(ur.reading(_win(None), _net(days=4), False, None))[0] is False      # BPI unknown: not usable


def test_rights_exclusion_window():
    assert ur.excluded(100, [80], 5) and ur.excluded(100, [105], 5)
    assert not ur.excluded(100, [79], 5) and not ur.excluded(100, [106], 5)
    assert ur.excluded(100, [115], 20) and not ur.excluded(100, [121], 20)


# --- per-stock days: no look-ahead ---------------------------------------------------------

def _calendar(n=140, start=date(2022, 9, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _stock(cal, value=6e9):
    bars = [(d, 100.0 + i, value, 0.0) for i, d in enumerate(cal)]
    ladders = {d: ([("AA", 3e9), ("BB", 1e9), ("CC", 5e8)], [("XX", 1e9), ("YY", 9e8), ("ZZ", 8e8)]) for d in cal}
    flows = {d: {"AA": 2e9, "XX": -2e9} for d in cal}
    return bars, ladders, flows


def test_stock_days_reads_nothing_after_the_day():
    cal = _calendar()
    bars, ladders, flows = _stock(cal)
    base = list(ur.stock_days(cal, bars, ladders, flows, ur.VARIANTS))
    assert base and all(ur.DATA_FROM <= d <= ur.DATA_UNTIL for d, *_ in base)
    k = len(cal) - 10
    bars2 = bars[:k] + [(d, 1.0, 1.0, 1.0) for d, *_ in bars[k:]]                       # rewrite the future
    lad2 = {d: (ladders[d] if i < k else ([("QQ", 9e9)], [("AA", 9e9)])) for i, d in enumerate(cal)}
    fl2 = {d: (flows[d] if i < k else {"AA": -9e9}) for i, d in enumerate(cal)}
    again = list(ur.stock_days(cal, bars2, lad2, fl2, ur.VARIANTS))
    cut = cal[k - 1]
    assert [x for x in base if x[0] <= cut] == [x for x in again if x[0] <= cut]


def test_stock_days_reads_the_signs_and_skips_illiquid_days():
    cal = _calendar()
    bars, ladders, flows = _stock(cal)
    days = list(ur.stock_days(cal, bars, ladders, flows, {ur.PRIMARY: ur.VARIANTS[ur.PRIMARY]}))
    d, i, r, per = days[-1]
    ma_ok, c = per[ur.PRIMARY]
    assert ma_ok is True and r == pytest.approx(bars[-1][1] / bars[-21][1] - 1) and cal[i] == d
    assert c[0] is True and c[2] is True and c[3] is True and c[4] is True                 # concentrated buying by AA every day
    poor = [(dd, cl, 1e6, nr) for dd, cl, _v, nr in bars]
    assert list(ur.stock_days(cal, poor, ladders, flows, ur.VARIANTS)) == []


def test_event_rows_use_the_day_median_and_the_horizon_exclusion():
    d = date(2024, 5, 2)
    c_acc = (True, 2, True, True, False)
    feats = [(d, 300, 0.05, {ur.PRIMARY: (True, c_acc), "uptrend without the return condition": (True, c_acc)})]
    rows = list(ur.event_rows("TEST", feats, {d: 0.10}, [], ur.VARIANTS))               # return below the median: no UP-* in primary
    prim = {r[4] for r in rows if r[0] == ur.PRIMARY}
    assert prim == {"ALL-ACC"} and "UP-ACC" in {r[4] for r in rows if r[0] == "uptrend without the return condition"}
    rows = list(ur.event_rows("TEST", feats, {d: 0.01}, [310], ur.VARIANTS))            # ex-date 10 sessions ahead: only h=5 survives
    assert {r[1] for r in rows} == {5}


# --- decision rule -------------------------------------------------------------------------

def _rep(dev_lo, oos_point, oos_p, blocks=40.0, a_lo=0.01):
    arm = {"n": 1000, "eff_blocks": blocks, "point": 0.01, "lo": a_lo, "hi": 0.02}
    return {"dev": {"a": arm, "b": arm, "d": {"point": 0.01, "lo": dev_lo, "hi": 0.02, "p": 0.001}},
            "oos": {"a": arm, "b": arm, "d": {"point": oos_point, "lo": -0.01, "hi": 0.03, "p": oos_p}},
            "full": {"a": arm, "b": arm, "d": {"point": 0.01, "lo": 0.0, "hi": 0.02, "p": 0.01}}}


def test_primary_family_holm_and_verdicts():
    fam = ur.primary_family({5: _rep(0.002, 0.01, 0.01), 20: _rep(0.002, 0.01, 0.04)})
    assert fam[5]["p_adj"] == pytest.approx(0.02) and fam[20]["p_adj"] == pytest.approx(0.04)
    assert fam[5]["verdict"]["signs_add"] == "supported" and fam[5]["verdict"]["worth_citing"] is True
    assert ur.primary_family({5: _rep(-0.001, 0.01, 0.01), 20: None})[5]["verdict"]["signs_add"] == "not supported"
    assert ur.primary_family({5: _rep(0.002, -0.01, 0.9), 20: None})[5]["verdict"]["signs_add"] == "partial"
    short = ur.primary_family({5: None, 20: _rep(0.002, 0.01, 0.001, blocks=10.0)})[20]["verdict"]   # 20-session blocks out of sample
    assert short["signs_add"] == "partial" and "too few effective blocks in an arm" in short["reasons"]
    assert ur.primary_family({5: _rep(0.002, 0.01, 0.001, a_lo=0.001), 20: None})[5]["verdict"]["worth_citing"] is False   # arm below 0.5%


def test_evidence_note():
    assert ur.evidence_note(None) == {"known": False, "passed": False}
    payload = {"rules": {"commit": "1a5d8a8"}, "primary": {"5": {"report": _rep(0.002, 0.01, 0.01), "verdict": {"signs_add": "not supported", "worth_citing": False}}}}
    note = ur.evidence_note(payload, "2026-11-20 01:00")
    assert note["known"] and not note["passed"] and note["tested_on"] == "2026-11-20" and note["detail"]["5"]["d_dev"] == "+1.00%"


# --- SQL fed to research.py ------------------------------------------------------------------

@pytest.mark.parametrize("h, col", [(5, "r5"), (20, "r20")])
def test_source_reads_the_variant_horizon_and_return(h, col):
    src = ur.source(h)
    assert f"r.{col} AS ret2_h5" in src and f"e.h = {h}" in src and "e.variant = 'primary'" in src
    assert "JOIN ret2_daily r ON r.session_date = e.session_date AND r.ticker = e.ticker" in src
    sql = research._sql(src, horizon=h)
    assert "CREATE TEMP TABLE r_sb" in sql
    with pytest.raises(ValueError):
        ur.source(10)
    with pytest.raises(ValueError):
        ur.source(5, "made up")


def test_group_source_joins_the_main_buyer_tags_and_keeps_up_none():
    src = ur.group_source(5)
    assert "'UP-GROUP' AS tag" in src and "g.tag IN ('F-MAIN', 'L-MAIN')" in src and "tag = 'UP-NONE'" in src
    assert "%" not in ur.source(5) and "%" not in ur.CREATE_EVENTS


def test_text_reports_only_numbers_in_the_result():
    arm = {"n": 10, "eff_blocks": 31.0, "point": 0.001, "lo": -0.001, "hi": 0.003}
    rep = {w: {"a": arm, "b": arm, "d": {"point": 0.0005, "lo": -0.002, "hi": 0.003, "p": 0.4}} for w in ("dev", "oos", "full")}
    res = {"rules": {"file": ur.RULES_FILE, "commit": ur.RULES_COMMIT}, "window": ["2023-01-02", "2026-11-20"], "forward_since": "2026-01-02",
           "data_until": "2026-11-20", "primary": {"5": {"report": rep, "p_adj": 0.8, "verdict": {"signs_add": "not supported", "worth_citing": False, "reasons": []}},
                                                   "20": {"report": None, "p_adj": None, "verdict": {"signs_add": "no data", "worth_citing": False, "reasons": []}}},
           "secondary": [{"name": "S1 x", "kind": "diff", "full": rep["full"], "q": 0.9}]}
    txt = ur.format_text(res)
    assert "signs add: not supported" in txt and "horizon 20 sessions" in txt and "S1 x" in txt
    assert "Rows per arm" in ur.format_counts({"primary": {5: {"UP-ACC": 3}}})


def test_the_cli_command_exists():
    from vg import __main__ as cli

    with pytest.raises(SystemExit):
        cli.main(["research-uptrend", "--help"])


def test_the_streams_are_ordered_by_ticker_in_byte_order_without_positional_collate():
    import inspect

    src = inspect.getsource(ur.build)
    assert src.count('COLLATE \\"C\\"') == 4 and "ORDER BY 1 COLLATE" not in src      # Postgres refuses COLLATE on a column number
