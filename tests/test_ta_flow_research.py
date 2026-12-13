"""The technical x buyer-concentration test (ta_flow_research.py; rules frozen in PRAREGISTRASI-UJI-TEKNIKAL-FLOW-DRAF.md @ 9b3a9d4).

Pure parts on synthetic bars, and the SQL as text (tests never open a database: conftest._no_live_database). The SQL's behaviour on
fixture rows (tertiles, liquidity, rights exclusion, the 6 Nov cut) was checked once against a local Postgres; see the daily note of
13 Dec 2026."""

from __future__ import annotations

import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from vg import research, smc_research, technical
from vg import smc_features as sf
from vg import ta_flow_research as tf

ROOT = Path(__file__).resolve().parents[1]


# ---- pure ---------------------------------------------------------------------------------------------------------

def _bars(closes, start=date(2022, 6, 1), volume=1000.0):
    return [(start + timedelta(days=i), c, c + 1, c - 1, c, volume) for i, c in enumerate(closes)]


def test_features_pick_the_rsi_extremes_from_vg_technical():
    closes = [100.0 - i for i in range(40)] + [60.0 + 2 * i for i in range(40)]     # a fall, then a rise
    rows = _bars(closes)
    rsi = technical.rsi(closes)
    got = tf.features("ABC", rows, since=date(2000, 1, 1))
    want = [(rows[t][0], round(rsi[t], 4)) for t in range(len(closes)) if rsi[t] is not None and (rsi[t] <= 35 or rsi[t] >= 70)]
    assert [(d, r) for d, _tk, r, _k in got if r is not None and (r <= 35 or r >= 70)] == want
    assert want and {tk for _d, tk, _r, _k in got} == {"ABC"}
    assert all(d >= date(2022, 7, 1) for d, *_ in tf.features("ABC", rows, since=date(2022, 7, 1)))


def test_features_skip_sessions_without_trades_and_start_rsi_at_the_first_stored_bar():
    closes = [100.0 - i for i in range(30)]
    rows = _bars(closes)
    holes = list(rows)
    holes.insert(5, (date(2022, 6, 5) + timedelta(hours=1), 0, 0, 0, 0, 0))     # a no-trade row (high = low = volume = 0)
    assert tf.features("ABC", holes, since=date(2000, 1, 1)) == tf.features("ABC", rows, since=date(2000, 1, 1))
    assert tf.features("ABC", [], since=date(2000, 1, 1)) == []


def test_squeeze_rank_needs_sixty_defined_widths():
    widths = [None] * 19 + [0.1 + 0.001 * i for i in range(100)]
    ranks = tf.squeeze_ranks(widths)
    first = next(i for i, r in enumerate(ranks) if r is not None)
    assert first == 19 + 59                                           # the 60th defined width
    assert ranks[first] == technical._rank(widths, first, technical.SQUEEZE_LOOKBACK)   # noqa: SLF001
    flat_then_narrow = [0.2] * 80 + [0.05]
    assert tf.squeeze_ranks(flat_then_narrow)[-1] == pytest.approx(1 / 81)              # the narrowest of the window


def test_by_ticker_groups_sorted_rows():
    rows = [("A", 1, 2), ("A", 3, 4), ("B", 5, 6)]
    assert list(tf.by_ticker(rows)) == [("A", [(1, 2), (3, 4)]), ("B", [(5, 6)])]
    assert list(tf.by_ticker([])) == []


def test_values_sql_rejects_anything_but_an_idx_code():
    sql = tf.values_sql([(date(2024, 1, 2), "BBCA", 25.5, None)])
    assert "(DATE '2024-01-02','BBCA',25.5,NULL)" in sql
    with pytest.raises(ValueError):
        tf.values_sql([(date(2024, 1, 2), "X'; DROP TABLE price_bars;--", 1.0, None)])
    assert "WHERE false" in tf.values_sql([])


def test_verdict_is_the_frozen_smc_rule_relabelled():
    rep = {w: {"a": {"eff_blocks": 99, "lo": 0.01, "point": 0.02}, "b": {"eff_blocks": 99},
               "d": {"lo": 0.001, "hi": 0.02, "point": 0.01, "p": 0.01}} for w in ("dev", "oos")}
    v = tf.primary_verdict(rep)
    s = smc_research.primary_verdict(rep)
    assert v["bpi_adds_information"] == s["flow_adds_information"] == "supported"
    assert v["worth_discussing_as_signal"] == s["worth_discussing_as_signal"]
    assert tf.primary_verdict(None)["bpi_adds_information"] == "no data"


def test_secondary_family_is_five_with_bh_q():
    d = {"full": {"d": {"point": 0.01, "lo": 0.0, "hi": 0.02, "p": 0.04}}}
    rows = tf.secondary_tests(d, d, None, {"S4": {"point": 0.0, "p": 0.5}, "S5": None})
    assert [r["name"][:2] for r in rows] == ["S1", "S2", "S3", "S4", "S5"]
    assert rows[0]["q"] == pytest.approx(research.bh_qvalues([0.04, 0.04, None, 0.5, None])[0])
    assert rows[2]["q"] is None


def test_constants_match_the_frozen_text_and_the_freeze_commit_holds_the_rules():
    text = (ROOT / tf.RULES_FILE).read_text(encoding="utf-8")
    assert "RSI 14 ≤ 30" in text and "≤ 2026-11-06" in text and "minimal 60 lebar terdefinisi" in text
    assert (tf.RSI_LOW, tf.RSI_HIGH, tf.SQUEEZE_RANK, tf.SQUEEZE_MIN_DEFINED, tf.BUCKETS) == (30.0, 70.0, 0.20, 60, 3)
    assert tf.LAST_EXIT == date(2026, 11, 6) and tf.FORWARD_SINCE == date(2026, 1, 2) and tf.DATA_FROM == date(2023, 1, 2)
    assert tf.LAST_EXIT < date(2026, 11, 9)                                  # engine.FREEZE_SINCE: observation mode
    try:
        frozen = subprocess.run(["git", "show", f"{tf.RULES_COMMIT}:{tf.RULES_FILE}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("no git history here")
    # the definitions section is byte-identical to the frozen commit (only the status line may be edited later)
    sec = lambda t: t[t.index("## Definisi"):t.index("## Keterbatasan")]  # noqa: E731
    assert sec(frozen) == sec(text)


def test_format_text_reads_the_result():
    arm = {"n": 10, "eff_blocks": 31.0, "point": 0.01, "lo": -0.01, "hi": 0.02}
    rep = {w: {"a": arm, "b": arm, "d": {"point": 0.0, "lo": -0.01, "hi": 0.01, "p": 0.5}} for w in ("dev", "oos", "full")}
    res = {"rules": {"file": tf.RULES_FILE, "commit": tf.RULES_COMMIT}, "window": ["2023-01-02", "2026-10-30"], "forward_since": "2026-01-02",
           "last_exit": "2026-11-06", "primary": {"report": rep, "verdict": tf.primary_verdict(None)},
           "secondary": tf.secondary_tests(None, None, None, {}), "tags": {}}
    t = tf.format_text(res)
    assert "PRIMARY: RSI 14 <= 30" in t and "BPI adds information: no data" in t and "9b3a9d4" in t


# ---- SQL text (the behaviour on fixture rows was checked once against a local Postgres; tests never open a database) -----

FEATS = tf.values_sql([(date(2024, 1, 2), "BBCA", 25.0, 0.1)])


def test_sql_uses_the_frozen_constants():
    sql = tf.signals_sql(FEATS)
    assert f"avg_val >= {research.LIQUID_VALUE_IDR}" in sql and "n_val = 20" in sql      # research's liquid population, 20 traded sessions
    assert "ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING" in sql                              # today is not in its own average
    assert "p.volume > 0" in sql                                                           # traded sessions only
    assert "sc.bpi3 IS NOT NULL" in sql and "ntile(3) OVER (PARTITION BY d ORDER BY bpi3, ticker)" in sql
    assert "rsi <= 30.0" in sql and "rsi >= 70.0" in sql and "sq <= 0.2" in sql
    assert f"ROWS BETWEEN {sf.FLOW_DAYS - 1} PRECEDING AND CURRENT ROW" in sql and "foreign_buy_vol - p.foreign_sell_vol" in sql
    assert "'rights', 'share_count_change'" in sql and f"si.i - {tf.RIGHTS_BACK}" in sql
    assert "DATE '2026-11-06'" in sql and "si.i + 5 <= (SELECT i FROM last_i)" in sql      # observation mode: t + H on or before 6 Nov


def test_sql_tags_match_the_tag_list():
    assert set(re.findall(r"'(TA-[A-Z0-9-]+)'", tf.signals_sql(FEATS))) == set(tf.TAGS)


def test_sql_horizon_moves_the_cut_the_rights_window_and_the_return_column():
    assert "si.i + 20 <= (SELECT i FROM last_i)" in tf.signals_sql(FEATS, horizon=20)
    assert "r.r5 AS ret2_h5" in tf.source_sql(FEATS, horizon=5) and "r.r20 AS ret2_h5" in tf.source_sql(FEATS, horizon=20)
    with pytest.raises(ValueError):
        tf.signals_sql(FEATS, horizon=7)


def test_sql_uses_only_stored_tables_and_never_the_forward_record():
    sql = tf.source_sql(FEATS)
    for table in ("price_bars", "signal_components", "corp_actions", "market_breadth2", "ret2_daily"):
        assert table in sql
    assert "signal_snapshot" not in sql and "signal_log" not in sql


def test_sql_variants_change_only_their_own_constant():
    assert "rsi <= 25.0" in tf.signals_sql(FEATS, rsi_low=25.0)
    assert "ntile(5)" in tf.signals_sql(FEATS, buckets=5) and "(bb = 5) AS bp" in tf.signals_sql(FEATS, buckets=5)
    assert "sq <= 0.1" in tf.signals_sql(FEATS, squeeze=0.10)
    assert set(tf.VARIANTS) == {"RSI <= 25", "RSI <= 35", "B+ = top quintile", "squeeze rank <= 0.10"}
