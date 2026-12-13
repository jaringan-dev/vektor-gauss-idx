"""The volume breakout x buyer-concentration test (breakout_flow_research.py; rules frozen in PRAREGISTRASI-UJI-BREAKOUT-FLOW-DRAF.md @ 4291406).

Pure parts on synthetic bars, and the SQL as text (tests never open a database: conftest._no_live_database). The SQL's behaviour on fixture
rows (tags, rights exclusion, the 6 Nov cut, the first-breakout and volume rules, NULL volume ratio) was checked once against a local
Postgres; see the daily note of 13 Dec 2026."""

from __future__ import annotations

import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from vg import breakout_flow_research as bf
from vg import research, smc_research, technical
from vg import smc_features as sf
from vg import ta_flow_research as tf

ROOT = Path(__file__).resolve().parents[1]
START = date(2022, 6, 1)


def _bars(highs, closes=None, volumes=None):
    closes = closes or [h - 1 for h in highs]
    volumes = volumes or [1000.0] * len(highs)
    return [(START + timedelta(days=i), c, h, c - 2, c, v) for i, (h, c, v) in enumerate(zip(highs, closes, volumes, strict=True))]


def _flat(n=25, level=100.0):
    return [level] * n


# ---- pure ---------------------------------------------------------------------------------------------------------

def test_a_breakout_is_a_close_above_the_high_of_the_twenty_sessions_before():
    highs = _flat(20) + [100.0, 106.0]
    closes = [99.0] * 20 + [100.0, 105.0]                      # day 20 closes AT the old high (not above); day 21 above
    got = bf.features("ABC", _bars(highs, closes), since=date(2000, 1, 1))
    assert [d for d, *_ in got] == [START + timedelta(days=21)]
    assert got[0][1] == "ABC"


def test_the_first_twenty_sessions_have_no_breakout_and_today_is_not_in_its_own_high():
    highs = [100.0 + i for i in range(30)]                     # each day's high is a new high; close = high - 1 (below today's high)
    closes = [h - 0.5 for h in highs]                          # close above yesterday's high (h - 1) on every day
    got = bf.features("ABC", _bars(highs, closes), since=date(2000, 1, 1))
    assert [d for d, *_ in got] == [START + timedelta(days=i) for i in range(20, 30)]
    hi, _ = technical.swing(highs, [c - 2 for c in closes])
    assert all(closes[t] > hi[t] for t in range(20, 30)) and hi[19] is None


def test_volume_ratio_is_vg_technicals_and_may_be_missing():
    highs = _flat(20) + [110.0]
    closes = [99.0] * 20 + [109.0]
    vols = [1000.0] * 20 + [1700.0]
    (_d, _tk, vr, first), = bf.features("ABC", _bars(highs, closes, vols), since=date(2000, 1, 1))
    assert vr == pytest.approx(technical.volume_ratio(vols)[20]) == pytest.approx(1.7) and first is True


def test_first_means_no_breakout_in_the_five_sessions_before():
    highs = _flat(20) + [110.0, 100.0, 100.0, 100.0, 100.0, 100.0, 120.0, 100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 130.0]
    closes = [99.0] * 20 + [109.0] + [99.0] * 5 + [119.0] + [99.0] * 6 + [129.0]
    got = {d: first for d, _tk, _vr, first in bf.features("ABC", _bars(highs, closes), since=date(2000, 1, 1))}
    # day 26 looks at days 21..25 and day 33 at 28..32: no breakout there, so both are first (6 and 7 sessions after the one before)
    assert got == {START + timedelta(days=20): True, START + timedelta(days=26): True, START + timedelta(days=33): True}
    near = _flat(20) + [110.0, 100.0, 100.0, 100.0, 120.0]     # a second breakout 4 sessions after the first
    near_c = [99.0] * 20 + [109.0, 99.0, 99.0, 99.0, 119.0]
    got2 = {d: first for d, _tk, _vr, first in bf.features("ABC", _bars(near, near_c), since=date(2000, 1, 1))}
    assert got2 == {START + timedelta(days=20): True, START + timedelta(days=24): False}


def test_first_looks_before_since_and_since_only_cuts_the_output():
    highs = _flat(20) + [110.0, 100.0, 120.0]
    closes = [99.0] * 20 + [109.0, 99.0, 119.0]
    rows = _bars(highs, closes)
    got = bf.features("ABC", rows, since=START + timedelta(days=21))
    assert [(d, first) for d, _tk, _vr, first in got] == [(START + timedelta(days=22), False)]


def test_no_look_ahead_later_bars_never_change_earlier_rows():
    highs = _flat(20) + [110.0, 100.0, 120.0, 100.0]
    closes = [99.0] * 20 + [109.0, 99.0, 119.0, 99.0]
    rows = _bars(highs, closes, [1000.0] * 21 + [5000.0, 900.0, 100.0])
    full = bf.features("ABC", rows, since=date(2000, 1, 1))
    for cut in range(21, len(rows)):
        part = bf.features("ABC", rows[:cut], since=date(2000, 1, 1))
        assert part == [r for r in full if r[0] < rows[cut][0]]


def test_sessions_without_trades_are_skipped():
    highs = _flat(20) + [110.0]
    closes = [99.0] * 20 + [109.0]
    rows = _bars(highs, closes)
    holes = list(rows)
    holes.insert(5, (START + timedelta(days=5, hours=1), 0, 0, 0, 0, 0))
    assert bf.features("ABC", holes, since=date(2000, 1, 1)) == bf.features("ABC", rows, since=date(2000, 1, 1))
    assert bf.features("ABC", [], since=date(2000, 1, 1)) == []


def test_values_sql_is_typed_and_rejects_anything_but_an_idx_code():
    sql = bf.values_sql([(date(2024, 1, 2), "BBCA", 1.75, True), (date(2024, 1, 3), "BBCA", None, False)])
    assert "(DATE '2024-01-02','BBCA',1.75,true)" in sql and "(DATE '2024-01-03','BBCA',NULL,false)" in sql
    assert "vr::numeric" in sql and "fst::boolean" in sql             # an all-NULL column would otherwise be typed text
    with pytest.raises(ValueError):
        bf.values_sql([(date(2024, 1, 2), "X'; DROP TABLE price_bars;--", 1.0, True)])
    assert "WHERE false" in bf.values_sql([])


def test_verdict_is_the_frozen_smc_rule_relabelled():
    rep = {w: {"a": {"eff_blocks": 99, "lo": 0.01, "point": 0.02}, "b": {"eff_blocks": 99},
               "d": {"lo": 0.001, "hi": 0.02, "point": 0.01, "p": 0.01}} for w in ("dev", "oos")}
    v = bf.primary_verdict(rep)
    s = smc_research.primary_verdict(rep)
    assert v["bpi_distinguishes_breakouts"] == s["flow_adds_information"] == "supported"
    assert v["worth_discussing_as_signal"] == s["worth_discussing_as_signal"]
    rep["oos"]["a"]["eff_blocks"] = 21                                # the out-of-sample B+ arm of the frequency audit: under 30
    assert bf.primary_verdict(rep)["bpi_distinguishes_breakouts"] == "partial"
    assert bf.primary_verdict(None)["bpi_distinguishes_breakouts"] == "no data"


def test_secondary_family_is_five_with_bh_q():
    d = {"full": {"d": {"point": 0.01, "lo": 0.0, "hi": 0.02, "p": 0.04}}}
    rows = bf.secondary_tests(d, d, None, {"point": 0.0, "p": 0.5}, d)
    assert [r["name"][:2] for r in rows] == ["S1", "S2", "S3", "S4", "S5"]
    assert [r["kind"] for r in rows] == ["diff", "diff", "diff", "edge", "diff"]
    assert [r["q"] for r in rows] == research.bh_qvalues([0.04, 0.04, None, 0.5, 0.04])
    assert rows[2]["q"] is None


def test_constants_match_the_frozen_text_and_the_freeze_commit_holds_the_rules():
    text = (ROOT / bf.RULES_FILE).read_text(encoding="utf-8")
    assert "≥ **1,5**" in text and "5 sesi bertransaksi sebelum t" in text and "`SWING_N` = 20" in text and "≤ 2026-11-06" in text
    assert (bf.SWING_N, bf.VOL_MIN, bf.FIRST_GAP, bf.BUCKETS) == (20, 1.5, 5, 3)
    assert bf.LAST_EXIT == date(2026, 11, 6) and bf.FORWARD_SINCE == date(2026, 1, 2) and bf.DATA_FROM == date(2023, 1, 2)
    assert bf.LAST_EXIT < date(2026, 11, 9)                                  # engine.FREEZE_SINCE: observation mode
    try:
        frozen = subprocess.run(["git", "show", f"{bf.RULES_COMMIT}:{bf.RULES_FILE}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("no git history here")
    # the rules (definitions .. limitations) are byte-identical to the frozen commit (only the status line may be edited later)
    sec = lambda t: t[t.index("## Definisi"):t.index("## Keterbatasan")]  # noqa: E731
    assert sec(frozen) == sec(text)


def test_format_text_reads_the_result():
    arm = {"n": 10, "eff_blocks": 31.0, "point": 0.01, "lo": -0.01, "hi": 0.02}
    rep = {w: {"a": arm, "b": arm, "d": {"point": 0.0, "lo": -0.01, "hi": 0.01, "p": 0.5}} for w in ("dev", "oos", "full")}
    res = {"rules": {"file": bf.RULES_FILE, "commit": bf.RULES_COMMIT}, "window": ["2023-01-02", "2026-10-30"], "forward_since": "2026-01-02",
           "last_exit": "2026-11-06", "primary": {"report": rep, "verdict": bf.primary_verdict(None)},
           "secondary": bf.secondary_tests(None, None, None, None, None), "tags": {},
           "sensitivity": {"volume >= 1.2": {"pair": list(bf.PRIMARY), "report": None}}}
    t = bf.format_text(res)
    assert "PRIMARY: first volume breakout" in t and "BPI distinguishes breakouts: no data" in t and "4291406" in t
    assert "volume >= 1.2" in t and "D n/a" in t


# ---- SQL text (the behaviour on fixture rows was checked once against a local Postgres; tests never open a database) -----

FEATS = bf.values_sql([(date(2024, 1, 2), "BBCA", 1.7, True)])


def test_population_is_ta_flows():
    for buckets in (3, 5):
        pop = bf.population_sql(buckets)
        assert pop.startswith("WITH si AS") and pop.rstrip().endswith("FROM pop)")
        assert pop in tf.signals_sql(tf.values_sql([]), buckets=buckets)
        assert pop in bf.signals_sql(FEATS, buckets=buckets)


def test_sql_uses_the_frozen_constants():
    sql = bf.signals_sql(FEATS)
    assert f"avg_val >= {research.LIQUID_VALUE_IDR}" in sql and "n_val = 20" in sql
    assert "ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING" in sql
    assert "sc.bpi3 IS NOT NULL" in sql and "ntile(3) OVER (PARTITION BY d ORDER BY bpi3, ticker)" in sql
    assert "coalesce(fst AND vr >= 1.5, false) AS brk" in sql and "coalesce(fst, false) AS brk0" in sql
    assert f"ROWS BETWEEN {sf.FLOW_DAYS - 1} PRECEDING AND CURRENT ROW" in sql
    assert "'rights', 'share_count_change'" in sql and f"si.i - {bf.RIGHTS_BACK}" in sql
    assert "DATE '2026-11-06'" in sql and "si.i + 5 <= (SELECT i FROM last_i)" in sql
    assert "JOIN (" + FEATS + ") f" in sql and "LEFT JOIN" not in sql.split("e AS (")[1]      # a day without a breakout row carries no tag


def test_sql_tags_match_the_tag_list():
    assert set(re.findall(r"'(BRK[A-Z0-9-]*)'", bf.signals_sql(FEATS))) == set(bf.TAGS)


def test_sql_horizon_moves_the_cut_the_rights_window_and_the_return_column():
    assert "si.i + 20 <= (SELECT i FROM last_i)" in bf.signals_sql(FEATS, horizon=20) and "si.i + 20)" in bf.signals_sql(FEATS, horizon=20)
    assert "r.r5 AS ret2_h5" in bf.source_sql(FEATS, horizon=5) and "r.r20 AS ret2_h5" in bf.source_sql(FEATS, horizon=20)
    with pytest.raises(ValueError):
        bf.signals_sql(FEATS, horizon=10)


def test_sql_uses_only_stored_tables_and_never_the_forward_record():
    sql = bf.source_sql(FEATS)
    for table in ("price_bars", "signal_components", "corp_actions", "market_breadth2", "ret2_daily"):
        assert table in sql
    assert "signal_snapshot" not in sql and "signal_log" not in sql


def test_sql_variants_change_only_their_own_constant():
    base = bf.signals_sql(FEATS)
    assert bf.signals_sql(FEATS, vol_min=2.0) == base.replace("vr >= 1.5", "vr >= 2.0")
    assert bf.signals_sql(FEATS, first_only=False) == base.replace("coalesce(fst AND vr", "coalesce(true AND vr")
    assert "ntile(5)" in bf.signals_sql(FEATS, buckets=5) and "(bb = 5) AS bp" in bf.signals_sql(FEATS, buckets=5)
    assert set(bf.VARIANTS) == {"volume >= 1.2", "volume >= 2.0", "without the first-breakout rule", "B+ = top quintile"}
    for kw in bf.VARIANTS.values():
        bf.signals_sql(FEATS, **kw)
