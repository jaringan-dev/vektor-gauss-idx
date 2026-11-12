"""The broker list on /stalker must stay one pass over each table (12 Nov 2026: a correlated subquery made it ±200 s on the VPS)."""

from __future__ import annotations

import re

from vg.web import stalker


def _norm(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip().lower()


def test_broker_list_has_no_correlated_subquery_on_broker_levels():
    sql = _norm(stalker.BROKERS_SQL)
    # the old shape: a scalar subquery in the SELECT list that references the outer row, run once per broker code
    assert not re.search(r"select max\(\w+\.broker_name\) from broker_levels \w+ where \w+\.broker_code = \w+\.broker_code", sql)
    assert "where l.broker_code = f.broker_code" not in sql
    # the names are aggregated ONCE (GROUP BY inside a derived table) and joined on the code
    assert "from broker_levels group by broker_code" in sql and "left join" in sql and "using (broker_code)" in sql


def test_broker_list_keeps_every_code_house_flag_and_name_shape():
    sql = _norm(stalker.BROKERS_SQL)
    assert "bool_or(side_flag = 'f') as foreign_house" in sql          # the foreign-house flag still comes from broker_flows
    assert "from broker_flows group by broker_code" in sql             # every code in broker_flows, not a window of it
    assert sql.endswith("order by g.broker_code")


def test_load_brokers_uses_that_query_and_blanks_a_missing_name(monkeypatch):
    seen = {}

    class Cur:
        def execute(self, sql, params=None):
            seen["sql"] = sql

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
    assert seen["sql"] == stalker.BROKERS_SQL
    assert out == [{"code": "YP", "foreign": True, "name": "MIRAE ASSET"}, {"code": "MS", "foreign": False, "name": ""}]
