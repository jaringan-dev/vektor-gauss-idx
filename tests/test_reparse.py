"""`vg reparse`: reading the raw archive back and comparing it with the stored rows (pure parts)."""

from __future__ import annotations

import json

from vg import reparse


def _raw(*brokers) -> bytes:
    return json.dumps({"stock_code": "BBCA", "brokers": [
        {"broker_code": c, "broker_name": c, "bval": b, "bvol": b / 100, "bfrq": 1, "sval": s, "svol": s / 100, "sfrq": 1,
         "nval": b - s, "nvol": (b - s) / 100} for c, b, s in brokers]}).encode()


def test_parsed_rows_key_by_broker_with_rounded_numbers():
    rows = reparse.parsed_rows(_raw(("YU", 1000, 400), ("NI", 50, 0)))
    assert rows["YU"] == (1000.0, 400.0, 10.0, 4.0) and set(rows) == {"YU", "NI"}


def test_the_full_table_must_equal_the_file_exactly():
    a = reparse.parsed_rows(_raw(("YU", 1000, 400), ("NI", 50, 650)))
    assert reparse.compare(a, dict(a), full=True)[0] == "match"
    assert reparse.compare(a, {"YU": a["YU"]}, full=True)[0] == "differ"           # a broker of the file missing from the table
    changed = dict(a, YU=(999.0, 400.0, 10.0, 4.0))
    assert reparse.compare(a, changed, full=True)[0] == "differ"


def test_the_top20_table_is_a_subset_of_the_file():
    a = reparse.parsed_rows(_raw(("YU", 1000, 400), ("NI", 50, 650)))
    assert reparse.compare(a, {"YU": a["YU"]}, full=False)[0] == "match"         # the net seller NI is not kept there by design
    assert reparse.compare(a, {"YU": (1.0, 2.0, 3.0, 4.0)}, full=False)[0] == "differ"


def test_no_rows_is_not_stored_not_an_error():
    a = reparse.parsed_rows(_raw(("YU", 1000, 400)))
    outcome, _ = reparse.compare(a, {}, full=True)
    rep = reparse.Report("vektorgauss_full")
    rep.note(outcome, "BBCA 2026-11-10: incomplete")
    assert outcome == "not_stored" and rep.ok


def test_the_report_fails_on_damage_and_shows_examples():
    rep = reparse.Report("vektorgauss")
    rep.files = 3
    rep.note("match")
    rep.note("corrupt", "BBCA 2026-11-10: data/artifacts/x.json")
    rep.note("missing", "TLKM 2026-11-10: data/artifacts/y.json")
    assert not rep.ok
    text = rep.text()
    assert "3 archived responses" in text and "corrupt: BBCA" in text and "missing: TLKM" in text
