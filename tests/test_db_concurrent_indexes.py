"""db/indexes_concurrent.sql: only CREATE INDEX CONCURRENTLY IF NOT EXISTS, run one by one outside a transaction by `vg init-db`."""

from pathlib import Path

import pytest

pytest.importorskip("psycopg")

from vg import db

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "db" / "indexes_concurrent.sql"


def test_the_file_holds_the_signal_log_ticker_index():
    stmts = db.concurrent_index_statements(FILE.read_text(encoding="utf-8"))
    assert ("idx_signal_log_ticker_date",
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_signal_log_ticker_date ON signal_log (ticker, session_date)") in stmts


@pytest.mark.parametrize("sql", ["CREATE INDEX idx_x ON t (a);", "DROP TABLE signal_log;",
                                 "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_x ON t (a); DELETE FROM t;"])
def test_anything_else_is_refused(sql):
    with pytest.raises(ValueError):
        db.concurrent_index_statements(sql)


def test_comments_and_blank_lines_are_ignored():
    assert db.concurrent_index_statements("-- note; with a semicolon\n\n") == []


def test_init_db_builds_them_after_the_schema():
    src = (ROOT / "src" / "vg" / "__main__.py").read_text(encoding="utf-8")
    i = src.index('if args.cmd == "init-db":')
    block = src[i:i + 400]
    assert block.index("run_sql_file(_SCHEMA)") < block.index("run_concurrent_indexes(_CONCURRENT_INDEXES)")


def test_the_index_is_not_in_the_transactional_schema():
    assert "idx_signal_log_ticker_date" not in (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")


def test_the_read_only_role_hardening_is_written_down_and_provisioned():
    sql = (ROOT / "db" / "vg_ro_hardening.sql").read_text(encoding="utf-8")
    assert "ALTER ROLE vg_ro SET temp_file_limit = '512MB';" in sql
    assert "REVOKE TEMP ON DATABASE vektorgauss FROM PUBLIC;" in sql
    assert "GRANT TEMP ON DATABASE vektorgauss TO vg;" in sql            # research.run (role vg) builds temp tables
    assert "db/vg_ro_hardening.sql" in (ROOT / "scripts" / "provision_vps.sh").read_text(encoding="utf-8")
