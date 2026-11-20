"""Offline tests for the raw-artifact store: content-addressed, never overwrites (first restore test, 20 Nov 2026)."""

from __future__ import annotations

import inspect
from datetime import date
from pathlib import Path

from vg import artifacts, collect


def test_store_default_stem_is_iso_date_and_the_file_is_named_by_its_hash(monkeypatch, tmp_path):
    monkeypatch.setattr(artifacts.CONFIG, "artifact_dir", tmp_path)
    path, sha, n = artifacts.store("src", date(2026, 9, 3), b"hello", ext="json")
    assert path == tmp_path / "src" / "2026-09-03" / f"{sha[:16]}.json"
    assert path.read_bytes() == b"hello"
    assert n == 5 and len(sha) == 64


def test_store_stem_override_allows_many_per_date(monkeypatch, tmp_path):
    monkeypatch.setattr(artifacts.CONFIG, "artifact_dir", tmp_path)
    p1, _, _ = artifacts.store("pdf", date(2026, 9, 3), b"a", ext="pdf", stem="LK-1")
    p2, _, _ = artifacts.store("pdf", date(2026, 9, 3), b"b", ext="pdf", stem="LK-2")
    assert p1.parent == tmp_path / "pdf" / "LK-1" and p2.parent == tmp_path / "pdf" / "LK-2"
    assert p1.suffix == p2.suffix == ".pdf"


def test_a_second_fetch_of_the_same_day_never_overwrites_the_first(monkeypatch, tmp_path):
    """idx_disclosure / ksei_ca_schedule used to rewrite <source>/<date>.json; the older raw_artifacts row then pointed at bytes
    that were gone (restore test 20 Nov 2026: 842 such paths)."""
    monkeypatch.setattr(artifacts.CONFIG, "artifact_dir", tmp_path)
    a, sa, _ = artifacts.store("ksei_ca_schedule", date(2026, 12, 31), b"one")
    b, sb, _ = artifacts.store("ksei_ca_schedule", date(2026, 12, 31), b"two")
    c, sc, _ = artifacts.store("ksei_ca_schedule", date(2026, 12, 31), b"one")
    assert a != b and a == c and sa == sc != sb
    assert a.read_bytes() == b"one" and b.read_bytes() == b"two"


def test_there_is_no_overwriting_mode_left():
    assert "immutable" not in inspect.signature(artifacts.store).parameters
    assert "immutable=" not in inspect.getsource(collect)


def test_a_relative_archive_dir_is_anchored_at_the_checkout_not_the_current_directory(monkeypatch, tmp_path):
    """16-17 Nov 2026: a backfill run from ~ wrote 16,804 files to ~/data/artifacts (outside the app folder and the backup)."""
    checkout, elsewhere = tmp_path / "checkout", tmp_path / "home"
    checkout.mkdir()
    elsewhere.mkdir()
    monkeypatch.setattr(artifacts, "ROOT", checkout)
    monkeypatch.setattr(artifacts.CONFIG, "artifact_dir", Path("data/artifacts"))
    monkeypatch.chdir(elsewhere)
    path, sha, _ = artifacts.store("vektorgauss_full", date(2024, 4, 24), b"{}", stem="MAIN")
    assert path == Path("data/artifacts/vektorgauss_full/MAIN") / f"{sha[:16]}.json"     # recorded relative, as before
    assert (checkout / path).read_bytes() == b"{}" and not (elsewhere / "data").exists()
    assert artifacts.on_disk(path) == checkout / path and artifacts.on_disk(tmp_path) == tmp_path


def test_the_recorder_tape_is_anchored_too_and_recorded_relative(monkeypatch, tmp_path):
    from datetime import datetime

    from vg import tradeflow

    checkout, elsewhere = tmp_path / "checkout", tmp_path / "home"
    checkout.mkdir()
    elsewhere.mkdir()
    monkeypatch.setattr(artifacts, "ROOT", checkout)
    monkeypatch.setattr(artifacts.CONFIG, "artifact_dir", Path("data/artifacts"))
    monkeypatch.chdir(elsewhere)
    tape = tradeflow.RawTape(date(2026, 11, 20), clock=lambda: datetime(2026, 11, 20, 9, 0, 0, tzinfo=tradeflow.WIB))
    assert tape.path.is_relative_to(checkout) and not tape.rel.is_absolute() and tape.path == checkout / tape.rel
    assert not (elsewhere / "data").exists()
    tape._fh.close()


def test_the_disclosure_pdf_parser_reads_archive_paths_from_the_checkout():
    assert "artifacts.on_disk(Path(pdf_path))" in inspect.getsource(collect.parse_disclosure_pdfs)
