"""Postgres helpers (psycopg 3). `vg.db.validated` adds schema-validated upserts (needs pydantic)."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg

from ..config import CONFIG


@contextmanager
def connect() -> Iterator[psycopg.Connection]:
    """Yield a connection; commit on success, rollback on error."""
    conn = psycopg.connect(CONFIG.database_url)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def run_sql_file(path: str | Path) -> None:
    sql = Path(path).read_text(encoding="utf-8")
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)


_CONCURRENT_INDEX = re.compile(r"^CREATE INDEX CONCURRENTLY IF NOT EXISTS (\w+) ON \w+ \([^;]+\)$", re.IGNORECASE)


def concurrent_index_statements(sql: str) -> list[tuple[str, str]]:
    """[(index name, statement)] from a file of CREATE INDEX CONCURRENTLY IF NOT EXISTS statements; anything else is refused."""
    body = "\n".join(line.split("--", 1)[0] for line in sql.splitlines())
    out = []
    for stmt in (" ".join(s.split()) for s in body.split(";")):
        if not stmt:
            continue
        m = _CONCURRENT_INDEX.match(stmt)
        if m is None:
            raise ValueError(f"not a CREATE INDEX CONCURRENTLY IF NOT EXISTS statement: {stmt[:80]!r}")
        out.append((m.group(1), stmt))
    return out


def run_concurrent_indexes(path: str | Path) -> list[str]:
    """Build the indexes in `path` one by one in autocommit. An INVALID leftover of an interrupted build is dropped first. Returns what it did."""
    done = []
    with psycopg.connect(CONFIG.database_url, autocommit=True) as conn, conn.cursor() as cur:
        for name, stmt in concurrent_index_statements(Path(path).read_text(encoding="utf-8")):
            cur.execute("SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relname = %s", (name,))
            row = cur.fetchone()
            if row is not None and row[0]:
                done.append(f"{name}: present")
                continue
            if row is not None:
                cur.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")      # name matched \w+ above
                done.append(f"{name}: invalid leftover dropped")
            cur.execute(stmt)
            done.append(f"{name}: built")
    return done


def upsert_many(
    cur: psycopg.Cursor,
    table: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    conflict: Sequence[str],
    update: Sequence[str] | None = None,
) -> int:
    """Bulk INSERT ... ON CONFLICT. Returns rows submitted (not net changed)."""
    if not rows:
        return 0
    col_list = ", ".join(columns)
    placeholders = "(" + ", ".join(["%s"] * len(columns)) + ")"
    conflict_list = ", ".join(conflict)
    if update:
        set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in update)
        action = f"DO UPDATE SET {set_clause}"
    else:
        action = "DO NOTHING"
    sql = (
        f"INSERT INTO {table} ({col_list}) VALUES {placeholders} "
        f"ON CONFLICT ({conflict_list}) {action}"
    )
    cur.executemany(sql, rows)
    return len(rows)
