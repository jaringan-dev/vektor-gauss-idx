"""Audit stage 1 #2 (20 Nov 2026): recomputing an in-sample session (before FREEZE_SINCE) REPLACES its signal_log tags and never adds
a row to signal_snapshot; a forward session keeps its resolved rows and records first sightings, insert-only. The cursor keeps the two
tables in memory and applies exactly the statements engine._write_tags sends (no DB)."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

pytest.importorskip("psycopg")

from vg import engine

OLD = date(2026, 10, 16)                       # in-sample (before FREEZE_SINCE / V2_TAGS_SINCE)
FWD = engine.FREEZE_SINCE + timedelta(days=3)  # forward


class _Tables:
    def __init__(self):
        self.log: dict[tuple, dict] = {}       # (session_date, ticker, tag) -> row
        self.snap: dict[tuple, dict] = {}
        self.sql: list[str] = []

    # -- what the code sends -------------------------------------------------------------------------------------------------------
    def execute(self, sql, params=None):
        self.sql.append(sql)
        if not sql.startswith("DELETE FROM signal_log"):
            raise AssertionError(f"unexpected statement: {sql}")
        day = params[0]
        spare = set(params[1]) if "NOT (tag = ANY(%s))" in sql else set()
        only_unresolved = "ret_h5 IS NULL" in sql
        for k in [k for k, r in self.log.items()
                  if k[0] == day and r["layer"] == "probation" and k[2] not in spare and (not only_unresolved or r["ret_h5"] is None)]:
            del self.log[k]

    def executemany(self, sql, rows):
        self.sql.append(sql)
        m = re.match(r"INSERT INTO (\w+) \(([^)]*)\)", sql)
        table, cols = m.group(1), [c.strip() for c in m.group(2).split(",")]
        target = {"signal_log": self.log, "signal_snapshot": self.snap}[table]
        for r in rows:
            row = dict(zip(cols, r, strict=True))
            key = (row["session_date"], row["ticker"], row["tag"])
            if key in target:
                if "DO UPDATE SET close = EXCLUDED.close" in sql:
                    target[key]["close"] = row["close"]
                continue
            target[key] = {**row, "ret_h5": None}

    # -- helpers ------------------------------------------------------------------------------------------------------------------
    def seed_log(self, day, ticker, tag, *, resolved=True):
        self.log[(day, ticker, tag)] = {"session_date": day, "ticker": ticker, "tag": tag, "layer": "probation", "close": 100,
                                        "ret_h5": 0.01 if resolved else None}

    def tags(self, day):
        return sorted((k[1], k[2]) for k in self.log if k[0] == day)


def _rows(day, *pairs):
    return [(day, t, tag, "probation", 100) for t, tag in pairs]


def test_an_in_sample_recompute_replaces_resolved_tags_cleanly():
    t = _Tables()
    t.seed_log(OLD, "PWON", "BROKER-ASING-AKUM")            # built from the stale broker rows; resolved long ago
    t.seed_log(OLD, "PWON", "MARKUP")
    t.seed_log(OLD, "BBCA", "MARKDOWN", resolved=False)
    engine._write_tags(t, OLD, _rows(OLD, ("PWON", "MARKUP"), ("BBCA", "MARKDOWN"), ("TLKM", "AKUM-ASING")))
    assert t.tags(OLD) == [("BBCA", "MARKDOWN"), ("PWON", "MARKUP"), ("TLKM", "AKUM-ASING")]   # BROKER-ASING-AKUM is gone
    assert all(r["ret_h5"] is None for r in t.log.values())                                     # outcomes refilled by the next EOD


def test_an_in_sample_recompute_writes_nothing_to_signal_snapshot():
    t = _Tables()
    t.snap[(OLD, "AAAA", "MARKUP")] = {"session_date": OLD, "ticker": "AAAA", "tag": "MARKUP"}
    engine._write_tags(t, OLD, _rows(OLD, ("AAAA", "MARKUP"), ("BBBB", "MARKDOWN")))
    assert list(t.snap) == [(OLD, "AAAA", "MARKUP")]                    # not one row added, the old one untouched
    assert not any("signal_snapshot" in s for s in t.sql)


def test_an_in_sample_recompute_spares_the_backfilled_v2_history():
    t = _Tables()
    t.seed_log(OLD, "AAAA", "FOREIGN-INST2")                            # written by backfill_tags_v2; compute never emits v2 here
    t.seed_log(OLD, "AAAA", "MARKUP")
    engine._write_tags(t, OLD, _rows(OLD, ("AAAA", "MARKDOWN")))
    assert t.tags(OLD) == [("AAAA", "FOREIGN-INST2"), ("AAAA", "MARKDOWN")]


def test_running_the_same_recompute_twice_gives_the_same_table():
    t = _Tables()
    rows = _rows(OLD, ("AAAA", "MARKUP"), ("BBBB", "MARKDOWN"))
    engine._write_tags(t, OLD, rows)
    first = t.tags(OLD)
    engine._write_tags(t, OLD, rows)
    assert t.tags(OLD) == first


def test_other_days_are_not_touched():
    t = _Tables()
    t.seed_log(OLD - timedelta(days=1), "AAAA", "MARKUP")
    engine._write_tags(t, OLD, _rows(OLD, ("BBBB", "MARKDOWN")))
    assert t.tags(OLD - timedelta(days=1)) == [("AAAA", "MARKUP")]


def test_a_forward_recompute_keeps_resolved_rows_and_records_first_sightings_only():
    t = _Tables()
    t.seed_log(FWD, "AAAA", "MARKUP")                                    # resolved: stays even if the tag no longer fires
    t.seed_log(FWD, "BBBB", "MARKDOWN", resolved=False)                  # unresolved: replaced
    t.snap[(FWD, "AAAA", "MARKUP")] = {"session_date": FWD, "ticker": "AAAA", "tag": "MARKUP", "captured": "first"}
    engine._write_tags(t, FWD, _rows(FWD, ("CCCC", "AKUM-ASING"), ("AAAA", "MARKUP")))
    assert t.tags(FWD) == [("AAAA", "MARKUP"), ("CCCC", "AKUM-ASING")]
    assert t.snap[(FWD, "AAAA", "MARKUP")]["captured"] == "first"       # never overwritten
    assert (FWD, "CCCC", "AKUM-ASING") in t.snap and len(t.snap) == 2
    assert {(r["ruleset_version"], r["ruleset_hash"]) for k, r in t.snap.items() if k[1] == "CCCC"} == {engine.ruleset.current()}


def test_the_boundary_is_freeze_since_itself():
    t = _Tables()
    engine._write_tags(t, engine.FREEZE_SINCE, _rows(engine.FREEZE_SINCE, ("AAAA", "MARKUP")))
    assert (engine.FREEZE_SINCE, "AAAA", "MARKUP") in t.snap
    t2 = _Tables()
    day = engine.FREEZE_SINCE - timedelta(days=1)
    engine._write_tags(t2, day, _rows(day, ("AAAA", "MARKUP")))
    assert t2.snap == {}
