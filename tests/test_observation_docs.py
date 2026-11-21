"""Observation mode (21 Nov 2026): the checklist names the ruleset in force and the status checks it tells the owner to read; the phase-2
research drafts stay drafts (not frozen, Not tested) while the observation lasts."""

from __future__ import annotations

from pathlib import Path

from vg import ruleset

ROOT = Path(__file__).resolve().parents[1]


def test_the_checklist_names_the_ruleset_in_force():
    text = (ROOT / "OBSERVATION-CHECKLIST.md").read_text(encoding="utf-8")
    version, fp, _d, _w = ruleset.RULESET_HISTORY[-1]
    assert version in text and fp in text
    for path in ("src/vg/ruleset.py", "src/vg/outcomes2.py", "tests/test_ruleset_frozen.py", "FORWARD-REGISTER.md"):
        assert path in text and (ROOT / path).exists(), path


def test_every_status_check_the_checklist_names_exists_in_the_code():
    text = (ROOT / "OBSERVATION-CHECKLIST.md").read_text(encoding="utf-8")
    code = "".join((ROOT / "src" / "vg" / f).read_text(encoding="utf-8") for f in ("status.py", "watch.py"))
    for name in ("Collectors", "Broker history (K7)", "Edge inference (nightly)", "Quality gate", "Backup", "backup restore check", "KSEI lag",
                 "Stop/target test", "Edge analysis", "Disk", "App folder"):
        assert f"`{name}`" in text or f"`Collector: {name}`" in text, name
        assert f'"{name}"' in code, name


def test_the_phase_two_drafts_are_drafts():
    for name in ("PRAREGISTRASI-INTRADAY-FLOW-DRAF.md", "PRAREGISTRASI-EVENT-KSEI-DRAF.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "**DRAF, belum beku. Not tested.**" in text and "OBSERVATION-CHECKLIST.md" in text, name
        assert "MIN_EFF_BLOCKS" in text, name
