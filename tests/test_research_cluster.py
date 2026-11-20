"""Two-way clustering and the unclipped matched edge in vg.research (audit stage 3, 13 Nov 2026). Pure, synthetic data."""

from __future__ import annotations

import math
import random

import pytest

from vg import research as rs

from .test_research import _days, _res, _tag


def _cgm_by_hand(obs):
    """Direct Cameron-Gelbach-Miller on individual observations (stock, block, x): the reference the cell-sum version must match."""
    n = len(obs)
    mean = sum(x for _, _, x in obs) / n
    e = [(s, b, x - mean) for s, b, x in obs]

    def vsum(key):
        groups = {}
        for o in e:
            groups[key(o)] = groups.get(key(o), 0.0) + o[2]
        return len(groups), sum(v * v for v in groups.values())

    gs, vs = vsum(lambda o: o[0])
    gb, vb = vsum(lambda o: o[1])
    gc, vc = vsum(lambda o: (o[0], o[1]))
    g = min(gs, gb)
    v = max(gs / (gs - 1) * vs + gb / (gb - 1) * vb - g / (g - 1) * vc, gs / (gs - 1) * vs, gb / (gb - 1) * vb)
    return mean, math.sqrt(v) / n, {"mean": mean, "vs": vs, "vb": vb, "vc": vc}, gs, gb


def _obs(rng, stocks=40, blocks=60, per_cell=2, stock_sd=0.0, block_sd=0.0, noise=1.0, mean=0.0):
    se = [rng.gauss(0, stock_sd) for _ in range(stocks)]
    be = [rng.gauss(0, block_sd) for _ in range(blocks)]
    out = []
    for s in range(stocks):
        for b in range(blocks):
            if rng.random() < 0.3:
                for _ in range(per_cell):
                    out.append((s, b, mean + se[s] + be[b] + rng.gauss(0, noise)))
    return out


def test_two_way_matches_a_direct_cameron_gelbach_miller_computation():
    rng = random.Random(51)
    obs = _obs(rng, stock_sd=0.5, block_sd=0.5)
    mean, se_ref, m, gs, gb = _cgm_by_hand(obs)
    got = rs.two_way(m, len(obs), gs, gb)
    assert got["point"] == pytest.approx(mean) and got["se"] == pytest.approx(se_ref)
    assert got["lo"] == pytest.approx(mean - rs.Z95 * se_ref) and got["hi"] == pytest.approx(mean + rs.Z95 * se_ref)
    assert got["t"] == pytest.approx(mean / se_ref)


def test_persistent_stock_noise_widens_the_two_way_interval_and_pure_noise_does_not():
    rng = random.Random(52)
    iid = _cgm_by_hand(_obs(rng, noise=1.0))
    persistent = _cgm_by_hand(_obs(rng, stock_sd=1.0, noise=1.0))
    assert persistent[1] > 1.6 * iid[1]                 # the same stocks flagged again and again carry their own shock


def test_two_way_gives_no_standard_error_with_fewer_than_two_clusters():
    m = {"mean": 0.1, "vs": 1.0, "vb": 1.0, "vc": 1.0}
    for gs, gb, n in ((1, 10, 5.0), (10, 1, 5.0), (10, 10, 0.0)):
        r = rs.two_way(m, n, gs, gb)
        assert r["se"] is None and r["lo"] is None and r["hi"] is None and r["point"] == 0.1


def test_the_variance_is_floored_at_the_larger_one_way_variance_when_the_subtraction_goes_negative():
    m = {"mean": 0.0, "vs": 4.0, "vb": 9.0, "vc": 1000.0}          # intersection term far too large: V would be negative
    r = rs.two_way(m, 10.0, 5, 5)
    assert r["se"] == pytest.approx(math.sqrt((5 / 4) * 9.0) / 10.0)


def _cl(lo, hi=None, point=0.001):
    return {"point": point, "se": 0.001, "lo": lo, "hi": hi if hi is not None else point + 0.002, "t": 1.0}


def test_cluster_ok_is_none_without_the_block_and_follows_the_interval_with_it():
    assert rs.cluster_ok(_res(), "neut") is None
    assert rs.cluster_ok(_res(cl={"neut": _cl(0.0005)}), "neut") is True
    assert rs.cluster_ok(_res(cl={"neut": _cl(-0.0005)}), "neut") is False


def test_a_pattern_real_only_if_flags_were_independent_is_not_a_signal():
    base = dict(edge_neut={"lo": 0.001}, q_neut=0.02)
    fine = _res(cl={"neut": _cl(0.0004)}, **base)
    repeated = _res(cl={"neut": _cl(-0.0004)}, **base)
    assert rs.strength(fine) == "Real but too small to pay the costs" and rs.signal_exists(fine) is True
    assert rs.strength(repeated) == "Weak: not robust to the same stocks being flagged repeatedly" and rs.signal_exists(repeated) is False
    assert rs.layers(repeated)[0].startswith("No: real if every flag were independent")


def test_the_cluster_interval_must_also_clear_for_the_factor_adjusted_edge_and_for_pays():
    ok = dict(edge_neut={"lo": 0.001}, q_neut=0.02, edge_fac={"lo": 0.001}, q_fac=0.02)
    assert rs.factor_ok(_res(cl={"fac": _cl(0.0003)}, **ok)) is True
    assert rs.factor_ok(_res(cl={"fac": _cl(-0.0003)}, **ok)) is False
    assert rs.strength(_res(cl={"neut": _cl(0.0003), "fac": _cl(-0.0003)}, **ok)) == "Fades after sector and momentum controls"
    good_net = dict(edge_neut={"lo": 0.001}, q_neut=0.02, edge_net={"lo": 0.002, "point": 0.01}, q_net=0.01, folds_pos=0.9)
    assert rs.pays(_res(cl={"net": _cl(0.001)}, **good_net)) is True
    assert rs.pays(_res(cl={"net": _cl(-0.001)}, **good_net)) is False


def test_a_pattern_that_is_real_only_because_returns_were_clipped_depends_on_the_clipping():
    base = dict(edge_neut={"lo": 0.001}, q_neut=0.02)
    assert rs.clip_ok(_res(**base)) is None                                                     # no unclipped edge: nothing to hold against it
    clipped_only = _res(edge_unc={"lo": -0.002}, q_unc=0.4, **base)
    assert rs.clip_ok(clipped_only) is False and rs.signal_exists(clipped_only) is False
    assert rs.strength(clipped_only) == "Depends on clipping extreme returns"
    assert rs.layers(clipped_only)[0].startswith("No: real only with extreme returns clipped")
    robust = _res(edge_unc={"lo": 0.0004}, q_unc=0.03, **base)
    assert rs.clip_ok(robust) is True and rs.strength(robust) == "Real but too small to pay the costs"
    assert rs.clip_ok(_res(edge_unc={"lo": 0.001}, q_unc=None, **base)) is False               # a missing q is never a pass


def test_an_avoid_signal_must_also_be_below_zero_in_the_two_way_interval():
    base = dict(edge_neut={"hi": -0.001, "point": -0.003}, q_neg=0.02, folds_neg_neut=0.9)
    assert rs.avoid_signal(_res(cl={"neut": _cl(-0.005, hi=-0.0005)}, **base)) is True
    assert rs.avoid_signal(_res(cl={"neut": _cl(-0.005, hi=0.0004)}, **base)) is False
    fac = dict(edge_fac={"hi": -0.001}, q_neg_fac=0.02, folds_neg_fac=0.9)
    assert rs.avoid_signal(_res(cl={"neut": _cl(-0.005, hi=-0.0005), "fac": _cl(-0.005, hi=0.001)}, **base, **fac)) is False


def _piece(obs):
    _mean, _se, m, gs, gb = _cgm_by_hand(obs)
    return {"n": float(len(obs)), "gs": gs, "gb": gb, "neut": m, "fac": m, "unc": m, "net": m}


def test_analyze_attaches_the_cluster_intervals_the_unclipped_edge_and_its_own_q():
    rng = random.Random(61)
    days = _days(700)
    a, b = _tag(rng, 0.03, 0.005), _tag(rng, 0.0, 0.005)
    per = {"A": dict(a, unc=[x * 0.9 for x in a["raw"]]), "B": dict(b, unc=list(b["raw"]))}
    cluster = {"A": _piece(_obs(rng, mean=0.03, noise=0.5)), "B": _piece(_obs(rng, noise=0.5))}
    out = rs.analyze(days, per, {}, reps=100, cluster=cluster)
    for t in ("A", "B"):
        assert set(out[t]["cl"]) == {"neut", "fac", "unc", "net"} and out[t]["n_stocks"] == cluster[t]["gs"] and out[t]["n_blocks"] == cluster[t]["gb"]
        assert out[t]["edge_unc"]["lo"] is not None and out[t]["q_unc"] >= out[t]["p_unc"]
    assert out["A"]["cl"]["neut"]["lo"] > 0 and not out["B"]["cl"]["neut"]["lo"] > 0.01
    out_plain = rs.analyze(days, per, {}, reps=100)
    assert "cl" not in out_plain["A"] and "edge_unc" in out_plain["A"]                           # the cluster block only when asked for


def test_run_gives_the_cluster_pieces_to_the_full_window_only(monkeypatch):
    seen = []
    days = _days(300)
    monkeypatch.setattr(rs, "load_series", lambda source=None, with_cluster=False, data_since=None, horizon=5, **kw: (days, [], {}, {"all": {"A": "PIECE"}, "liquid": {}}))
    monkeypatch.setattr(rs, "arrays", lambda cal, rows, scope, since=None: (cal, {}))
    monkeypatch.setattr(rs, "analyze", lambda d, p, i, reps=0, cluster=None, **kw: seen.append(cluster) or {})
    rs.run(days[100], reps=10)
    assert seen == [{"A": "PIECE"}, None, {}, None]          # all/full has the pieces, all/forward none, liquid/full {}, liquid/forward none


def test_the_data_since_diagnostic_restricts_the_stock_days_and_reaches_the_query(monkeypatch):
    import datetime as dt

    import vg.db

    seen = []

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            seen.append((sql, params))

        def fetchall(self):
            return []

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def cursor(self):
            return Cur()

    monkeypatch.setattr(vg.db, "connect", lambda: Conn())
    assert "r.session_date >= %(since)s" in rs._sql()
    rs.load_series(data_since=dt.date(2026, 6, 1))
    dicts = [p for q, p in seen if isinstance(p, dict)]
    assert dicts and all(p["since"] == dt.date(2026, 6, 1) for p in dicts)
    seen.clear()
    rs.load_series()
    assert [p["since"] for q, p in seen if isinstance(p, dict)][0] == dt.date(1900, 1, 1)           # no restriction by default


def test_run_gives_analyze_the_block_and_embargo_of_the_horizon_and_records_them(monkeypatch):
    days = _days(300)
    got = []
    monkeypatch.setattr(rs, "load_series", lambda source=None, with_cluster=False, data_since=None, horizon=5, **kw: (days, [], {}, {}))
    monkeypatch.setattr(rs, "arrays", lambda cal, rows, scope, since=None: (cal, {}))
    monkeypatch.setattr(rs, "analyze", lambda d, p, i, reps=0, cluster=None, **kw: got.append(kw) or {})
    out5 = rs.run(None, reps=10)
    out20 = rs.run(None, reps=10, horizon=20)
    assert got[0] == {"block": 5, "embargo": 10} and got[-1] == {"block": 20, "embargo": 20}
    assert out5["params"]["horizon"] == 5 and out5["params"]["block"] == 5 and out5["params"]["embargo"] == 10
    assert out20["params"]["horizon"] == 20 and out20["params"]["block"] == 20 and out20["params"]["embargo"] == 20


def test_load_series_passes_the_horizon_and_its_block_to_the_query(monkeypatch):
    seen = {}

    def fake_statements(source, with_cluster, horizon, **kw):
        seen["horizon"] = horizon
        return [], "DAILY", None

    class Cur:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, params=None):
            if sql == "DAILY":
                seen["params"] = params
        def fetchall(self): return []

    class Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def cursor(self): return Cur()

    import vg.db
    monkeypatch.setattr(vg.db, "connect", lambda: Conn())
    monkeypatch.setattr(rs, "_statements", fake_statements)
    rs.load_series(horizon=20)
    assert seen["horizon"] == 20 and seen["params"]["block"] == 20
