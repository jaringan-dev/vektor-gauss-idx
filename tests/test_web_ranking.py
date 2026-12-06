"""/ranking broker panels from the complete broker table (audit 6 Dec 2026) and the sidebar's "Superadmin" label."""

from datetime import date, timedelta

import pytest

from vg.sources.vektorgauss import FOREIGN_BROKERS, RETAIL_BROKERS
from vg.web import ranking

SD = date(2026, 12, 4)
DAYS = [date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)]


def _net(t, n, f, r):
    return {"ticker": t, "n": n, "foreign_net": f, "retail_net": r}


def test_selling_list_keeps_net_sellers_largest_sale_first():
    # The 4 Dec 2026 case: BBCA retail -47.4B must lead, a small illiquid seller (MBAP -305M) comes after it.
    nets = [_net("MBAP", 1, 23e6, -305e6), _net("BBCA", 1, 235.1e9, -47.4e9), _net("BBRI", 1, 0, -44.4e9), _net("GOTO", 1, 0, 3.3e9)]
    total, rows = ranking.rank(nets, "retail_net", buying=False, n_days=1)
    assert total == 4
    assert [r["ticker"] for r in rows] == ["BBCA", "BBRI", "MBAP"]          # GOTO bought on balance: not a seller
    assert rows[0]["val"] == -47.4e9


def test_buying_list_keeps_net_buyers_and_skips_stocks_missing_a_day():
    nets = [_net("BBCA", 5, 18.7e9, 0), _net("ASII", 5, 40e9, 0), _net("GOTO", 4, 90e9, 0), _net("BRPT", 5, -10e9, 0)]
    total, rows = ranking.rank(nets, "foreign_net", buying=True, n_days=5)
    assert total == 3                                                          # GOTO has a table on 4 of 5 days: not ranked
    assert [r["ticker"] for r in rows] == ["ASII", "BBCA"]


def test_ties_break_by_ticker_and_the_limit_holds():
    nets = [_net(t, 1, 1e9, 0) for t in ("CCCC", "AAAA", "BBBB")]
    _total, rows = ranking.rank(nets, "foreign_net", buying=True, n_days=1, limit=2)
    assert [r["ticker"] for r in rows] == ["AAAA", "BBBB"]


class _Cur:
    """Answers the three queries of ranking.load by their text; records what was asked."""

    def __init__(self, nets, context):
        self.nets, self.context, self.calls, self._rows = nets, context, [], []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if "FROM trading_calendar" in sql:
            assert params == (SD, ranking.WINDOW)
            self._rows = [(d,) for d in reversed(DAYS)]
        elif "FROM broker_flows_full" in sql:
            self._rows = self.nets
        else:
            self._rows = self.context

    def fetchall(self):
        return self._rows


def test_load_reads_the_complete_table_with_the_shared_house_lists_over_the_5_sessions_before():
    cur = _Cur(nets=[("BBCA", 5, 18.7e9, -100e9), ("ASII", 5, 40e9, 5e9)],
               context=[("BBCA", 6100, 5950, "AKUMULASI", "X"), ("ASII", 5700, 5575, "AKUMULASI", None)])
    out = ranking.load(cur, SD, "5d")
    assert out["days"] == DAYS and SD not in out["days"]                       # the same days as nff_w1: the session itself is not counted
    nets_sql, params = next(c for c in cur.calls if "broker_flows_full" in c[0])
    assert "broker_flows " not in nets_sql.replace("broker_flows_full", "")    # never the top-20 table
    assert set(params["foreign"]) == FOREIGN_BROKERS and set(params["retail"]) == RETAIL_BROKERS and params["days"] == DAYS
    total_f, foreign = out["foreign"]
    assert total_f == 2 and [r["ticker"] for r in foreign] == ["ASII", "BBCA"] and foreign[1]["close"] == 6100
    _total_r, retail = out["retail"]
    assert [r["ticker"] for r in retail] == ["BBCA"] and retail[0]["quadrant"] == "AKUMULASI"


def test_one_day_is_the_session_itself():
    cur = _Cur(nets=[], context=[])
    assert ranking.load(cur, SD, "1d")["days"] == [SD]
    assert not any("trading_calendar" in c[0] for c in cur.calls)


# --- the page ---------------------------------------------------------------------------------------------------------------------

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from vg.web import app as webapp
from vg.web import freshness


class _Conn:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self


@pytest.fixture()
def client(monkeypatch):
    days = [SD - timedelta(days=i) for i in range(30) if (SD - timedelta(days=i)).weekday() < 5]
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=SD, eod_date=SD, price_counts={d: 900 for d in days}, broker_counts={d: 300 for d in days}, ksei_month_end=date(2026, 11, 30)))
    asked = []

    def rank_components(column, *, desc=True, limit=15, session_date=None):
        asked.append(column)
        return SD, 826, [{"ticker": "BBCA", "val": 454.0e9, "close": 6100.0, "prev": 5950.0, "quadrant": "AKUMULASI", "tags": None}]

    monkeypatch.setattr(webapp.engine, "rank_components", rank_components)
    monkeypatch.setattr(webapp, "connect", lambda: _Conn())
    stub = type("RankingStub", (), {"load": staticmethod(lambda cur, sd, h: {
        "days": DAYS if h == "5d" else [sd],
        "foreign": (300, [{"ticker": "ASII", "val": 40e9, "close": 5700.0, "prev": 5575.0, "quadrant": "AKUMULASI", "tags": None}]),
        "retail": (300, [{"ticker": "BBCA", "val": -47.4e9, "close": 6100.0, "prev": 5950.0, "quadrant": "AKUMULASI", "tags": None}])})})
    monkeypatch.setattr(webapp, "rankingmod", stub, raising=False)     # raising=False: the test runs (and fails) on the old app too
    webapp._STRIP_CACHE.clear()
    c = TestClient(webapp.app)
    c.asked = asked
    return c


def test_broker_panels_no_longer_rank_the_top20_columns(client):
    r = client.get("/ranking?h=5d")
    assert r.status_code == 200
    assert client.asked == ["nff_w1", "nff_w1"]                               # foreign flow only; no bkr_* column from broker_flows
    html = r.text
    retail = html[html.index("Retail brokers selling most"):]
    assert "BBCA" in retail[:3000] and "-47.4B" in retail[:3000]
    assert "complete broker table" in html
    assert "2026-11-27 to 2026-12-03" in html and "the session itself is not counted" in html


def test_one_day_window_names_the_session(client):
    html = client.get("/ranking?h=1d").text
    assert client.asked == ["nff_d0", "nff_d0"]
    assert "the session itself is not counted" not in html and "complete table that session" in html


def test_public_visitors_do_not_see_the_superadmin_label(client, monkeypatch):
    monkeypatch.setattr(webapp.CONFIG, "web_public", True, raising=False)
    assert "Superadmin" not in client.get("/ranking").text
    monkeypatch.setattr(webapp.CONFIG, "web_public", False, raising=False)
    monkeypatch.setattr(webapp.CONFIG, "web_password", "", raising=False)    # local use, no login: everything is the admin's
    assert "Superadmin" in client.get("/ranking").text
