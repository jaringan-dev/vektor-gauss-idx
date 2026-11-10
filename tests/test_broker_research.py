"""Pre-registered broker test (vg.broker_research): the pure event logic, no database."""

from datetime import date, timedelta

from vg import broker_research as R
from vg import research
from vg.web import patterns as P

CAL = [date(2025, 1, 1) + timedelta(days=i) for i in range(20)]
WIN = R.windows(CAL)
B = 1e9


def test_window_is_the_last_five_calendar_sessions():
    assert WIN[CAL[10]] == CAL[6:11]
    assert WIN[CAL[1]] == CAL[0:2]


def test_netbuy_agrees_with_the_badge_functions():
    """The research must measure exactly what the screen draws."""
    flows = {d: {"AK": 3 * B if i % 6 else -1 * B, "YP": -3 * B} for i, d in enumerate(CAL)}
    values = {d: 10 * B for d in CAL}
    got = set(R.netbuy_days(flows, values, CAL, WIN))
    for d in CAL:
        w = WIN[d]
        badge = P.is_persistent(P.persistent_net_buyer({s: flows[s] for s in w}, len(w), values))
        assert (d in got) == badge
    assert got                                           # the fixture does produce badges


def test_netbuy_uses_only_sessions_up_to_that_day():
    flows = {d: {"AK": 3 * B} for d in CAL}
    values = {d: 10 * B for d in CAL}
    before = R.netbuy_days(flows, values, [CAL[10]], WIN)
    flows[CAL[12]] = {"AK": -100 * B}
    assert R.netbuy_days(flows, values, [CAL[10]], WIN) == before


def test_bpi_mean_needs_four_sessions():
    bpi = {CAL[7]: 0.2, CAL[8]: 0.4, CAL[9]: 0.6}
    assert CAL[9] not in R.bpi_means(bpi, [CAL[9]], WIN)
    bpi[CAL[6]] = 0.0
    assert abs(R.bpi_means(bpi, [CAL[9]], WIN)[CAL[9]] - 0.3) < 1e-12


def test_quintiles_and_labels():
    scores = {f"T{i:02d}": float(i) for i in range(10)}
    q = R.quintiles(scores)
    assert q["T00"] == q["T01"] == 1 and q["T08"] == q["T09"] == 5
    d = CAL[5]
    ev = set(R.quintile_events({d: scores}, {(d, "T09"), (d, "T00")}))
    assert (d, "T09", "B-BPI-TOP") in ev and (d, "T09", "B-NETBUY+BPI-TOP") in ev
    assert (d, "T00", "B-BPI-BOTTOM") in ev and (d, "T00", "B-NETBUY+BPI-TOP") not in ev
    assert not list(R.quintile_events({d: {"A": 1.0, "B": 2.0}}, set()))     # too few stocks for a quintile


def test_the_source_has_the_columns_research_reads():
    src = R._source()
    sql = research._sql(src)
    assert "broker_test_events" in sql and "BROKER-%%" in src
    for col in ("session_date", "ticker", "tag", "ret2_h5"):
        assert col in src
