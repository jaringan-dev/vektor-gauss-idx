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
            return [("YP", True, "MIRAE ASSET"), ("MS", False, None)]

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
    assert out == [{"code": "YP", "foreign": True, "name": "MIRAE ASSET"}, {"code": "MS", "foreign": False, "name": ""}]
