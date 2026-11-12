"""Distribution and de-duplicated view of the expectancy table (audit steps 1-2). No database needed."""

from __future__ import annotations

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

from vg.web import edge


class _Cur:
    def __init__(self, rows_by_call):
        self.rows_by_call, self.sqls, self.i = rows_by_call, [], -1

    def execute(self, sql, params=None):
        self.sqls.append(sql)
        self.i += 1

    def fetchall(self):
        return self.rows_by_call[self.i]


def _agg(n, win, mean, med, p5, worst, aw, al, sp, sl):
    return (n, win, mean, med, p5, worst, aw, al, sp, sl)


def test_derive_payoff_and_profit_factor_from_the_aggregates():
    d = edge.derive(_agg(100, 0.4, 0.002, -0.01, -0.08, -0.3, 0.06, -0.03, 2.4, -1.8))
    assert d["payoff"] == pytest.approx(2.0) and d["pf"] == pytest.approx(2.4 / 1.8)
    assert d["median"] == -0.01 and d["worst"] == -0.3 and d["n"] == 100


def test_ratios_without_a_loss_or_a_win_are_none_not_infinity():
    d = edge.derive(_agg(5, 1.0, 0.05, 0.05, 0.01, 0.01, 0.05, None, 0.25, None))
    assert d["payoff"] is None and d["pf"] is None
    d0 = edge.derive(_agg(0, None, None, None, None, None, None, None, None, None))
    assert d0["n"] == 0 and d0["mean"] is None


def test_load_stats_runs_all_signals_and_episodes_for_every_horizon():
    row_all = ("T",) + _agg(200, 0.4, 0.001, -0.005, -0.07, -0.2, 0.05, -0.03, 4.0, -3.6) * 4
    row_ep = ("T",) + _agg(50, 0.4, 0.002, -0.004, -0.07, -0.2, 0.05, -0.03, 1.0, -0.9) * 4
    row_fz = ("T",) + _agg(7, 0.5, 0.001, 0.0, -0.01, -0.02, 0.01, -0.01, 0.07, -0.07) * 4
    cur = _Cur([[row_all], [row_ep], [row_fz]])
    out = edge.load_stats_cur(cur, ["T"])
    assert set(out["T"]) == set(edge.HORIZONS)
    assert out["T"][5]["all"]["n"] == 200 and out["T"][5]["ep"]["n"] == 50 and out["T"][5]["frozen"]["n"] == 7
    assert "lag(rn)" in cur.sqls[1] and "market_breadth2" in cur.sqls[1] and "lag(rn)" not in cur.sqls[0]
    # in-sample slice for all/episodes, the frozen forward slice kept apart
    assert "z.session_date <" in cur.sqls[0] and "z.session_date <" in cur.sqls[1] and "z.session_date >=" in cur.sqls[2]
    assert "z.session_date >=" not in cur.sqls[0] and "z.session_date <" not in cur.sqls[2]
    assert "tag = ANY(%s)" in cur.sqls[0] and "percentile_cont(0.5)" in cur.sqls[0]


def test_stats_view_shows_repeat_factor_and_never_prints_none():
    stats = {"T": {h: {"all": edge.derive(_agg(200, 0.4, 0.001, -0.005, -0.07, -0.2, 0.05, -0.03, 4.0, -3.6)),
                       "ep": edge.derive(_agg(50, 0.4, 0.002, -0.004, -0.07, -0.2, 0.05, None, 1.0, None))}
                    for h in edge.HORIZONS}}
    cell = edge.stats_view(stats)[0]["cells"][0]
    assert cell["dup"] == "4.0x" and cell["all"]["payoff"] == "1.67" and cell["ep"]["payoff"] == "N/A"
    assert cell["all"]["median_c"] == "neg" and cell["ep"]["thin"] is False
    assert "None" not in repr(edge.stats_view(stats))
    assert cell["fz"]["n"] == 0                       # no frozen results yet: the page shows no third row
    stats["T"][1]["frozen"] = edge.derive(_agg(40, 0.5, 0.002, 0.0, -0.01, -0.02, 0.01, -0.01, 0.4, -0.4))
    assert edge.stats_view(stats)[0]["cells"][0]["fz"]["n"] == 40


def test_stats_view_handles_a_missing_horizon():
    rows = edge.stats_view({"T": {1: {}}})
    assert rows[0]["cells"][0]["all"]["n"] == 0 and rows[0]["cells"][0]["dup"] == "N/A"
