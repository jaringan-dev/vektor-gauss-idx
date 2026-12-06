"""The broker list on /stalker must stay one pass over each table (12 Nov 2026: a correlated subquery made it ±200 s on the VPS)."""

from __future__ import annotations

import re

from vg.web import stalker


def _norm(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip().lower()


def test_broker_list_has_no_correlated_subquery_on_broker_levels():
    sql = _norm(stalker.BROKERS_SQL)
    # the 12 Nov shape: a scalar subquery on broker_levels referencing the outer row, run once per broker code (±200 s)
    assert not re.search(r"select max\(\w+\.broker_name\) from broker_levels \w+ where \w+\.broker_code = \w+\.broker_code", sql)
    assert "where l.broker_code = f.broker_code" not in sql
    # names are aggregated ONCE (GROUP BY in a CTE) and joined on the code
    assert "from broker_levels where session_date >=" in sql and "group by broker_code" in sql and "left join n on n.broker_code = c.code" in sql


def test_broker_list_reads_no_table_in_full():
    """21 Nov 2026: the one-pass aggregates over all of broker_flows (6M rows) and broker_levels (13.9M) took 14.5 s on the VPS."""
    sql = _norm(stalker.BROKERS_SQL)
    assert "from broker_flows group by" not in sql and "from broker_levels group by" not in sql
    # codes: a loose index scan over broker_flows_full (the table the page reads), one probe per code
    assert "with recursive c as" in sql and "select min(broker_code) from broker_flows_full where broker_code > c.code" in sql
    # names: a bounded date range of broker_levels (primary key on session_date)
    assert "from broker_levels where session_date >= %s group by broker_code" in sql and stalker.NAME_DAYS == 14
    assert "(select max(session_date) from broker_levels)" not in sql      # a subquery there hides the date from the planner: full scan, 10 s


def test_broker_list_keeps_every_code_house_flag_and_name_shape():
    sql = _norm(stalker.BROKERS_SQL)
    assert "bool_or(z.side_flag = 'f')" in sql and "as foreign_house" in sql      # the foreign-house flag still comes from the stored rows
    assert sql.endswith("order by c.code")


def test_the_window_days_come_from_a_loose_index_scan():
    sql = _norm(stalker.DAYS_SQL)
    assert "with recursive d as" in sql and "where session_date < d.s" in sql and sql.endswith("limit %s")
    assert "select distinct session_date" not in sql


def test_load_brokers_uses_that_query_and_blanks_a_missing_name(monkeypatch):
    from datetime import date

    seen = []

    class Cur:
        def execute(self, sql, params=None):
            seen.append((sql, params))

        def fetchone(self):
            return (date(2026, 11, 20),)

        def fetchall(self):
            return [("YP", True, "MIRAE ASSET", date(2026, 12, 3)), ("MS", False, None, None)]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Conn:
        def cursor(self):
            return Cur()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    import vg.db as db

    monkeypatch.setattr(db, "connect", lambda *a, **k: Conn())
    out = stalker.load_brokers()
    assert seen[0] == (stalker.NAMES_FROM_SQL, None)
    assert seen[1] == (stalker.BROKERS_SQL, (date(2026, 11, 6),))                # the cut-off goes in as a value: 20 Nov - 14 days
    # "foreign" is the shared FOREIGN_BROKERS list (audit 6 Dec 2026), not the row's side_flag: YP (Korean-owned, retail flow) is left out
    # of that list on purpose, MS is in it, whatever the stored flag says.
    assert out == [{"code": "YP", "foreign": False, "name": "MIRAE ASSET", "last": date(2026, 12, 3)}, {"code": "MS", "foreign": True, "name": "", "last": None}]


def test_the_last_trade_per_code_is_one_index_probe_not_a_scan():
    sql = _norm(stalker.BROKERS_SQL)
    assert "(select max(f.session_date) from broker_flows_full f where f.broker_code = c.code) as last_traded" in sql
    assert "from broker_flows_full group by" not in sql


def test_codes_without_a_recent_name_take_the_exchange_name_and_inactive_ones_say_why():
    from datetime import date
    brokers = [
        {"code": "CS", "foreign": True, "name": "CS", "last": date(2023, 10, 10)},           # feed sent the code as the name
        {"code": "AN", "foreign": False, "name": "", "last": date(2026, 2, 20)},
        {"code": "DM", "foreign": False, "name": "", "last": date(2025, 1, 3)},              # no name anywhere: code alone, never guessed
        {"code": "JB", "foreign": False, "name": "JB", "last": date(2026, 12, 3)},           # still trading, no name: no note
        {"code": "YP", "foreign": True, "name": "MIRAE ASSET SEKURITAS INDONESIA", "last": date(2026, 12, 3)},
        {"code": "AP", "foreign": False, "name": "", "last": date(2026, 12, 2)},
    ]
    v = stalker.build_view({"days": [], "rows": []}, brokers, "CS", 5, False)
    assert [b["label"] for b in v["brokers"]] == [
        "CS · CREDIT SUISSE SEKURITAS INDONESIA (membership revoked 2023-12-08)",
        "AN · WANTEG SEKURITAS (no trades since 2026-02-20)",
        "DM (no trades since 2025-01-03)",
        "JB",
        "YP · MIRAE ASSET SEKURITAS INDONESIA",
        "AP · PACIFIC SEKURITAS INDONESIA",
    ]
    assert v["broker_name"] == "CREDIT SUISSE SEKURITAS INDONESIA" and v["broker_note"] == "membership revoked 2023-12-08"
    # a name the 14-day window does carry wins over the fixed list
    assert stalker.describe([{"code": "AP", "foreign": False, "name": "PACIFIC 2", "last": date(2026, 12, 2)}])[0]["name"] == "PACIFIC 2"


def test_the_stalker_header_shows_the_inactive_note():
    from vg.web import app as webapp
    html = webapp._TEMPLATES.env.get_template("stalker.html").render(
        active_page="stalker", error=None, v={**stalker.build_view({"days": [__import__("datetime").date(2026, 12, 3)], "rows": [], "n_pairs": 10, "n_complete": 10}, [
            {"code": "MK", "foreign": False, "name": "", "last": __import__("datetime").date(2023, 10, 11)}], "MK", 5, False)})
    assert "MK · EKUATOR SWARNA SEKURITAS" in html and '<span class="badge warn">membership revoked 2024-02-27</span>' in html
