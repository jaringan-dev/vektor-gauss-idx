"""The signal ruleset is frozen (audit BL-01, 12 Nov 2026).

If `test_the_registered_fingerprint_is_the_current_one` fails, a threshold, a window or the code that produces tags changed. The forward test
(FORWARD-REGISTER.md) is only valid if the rules do not move underneath it. Do NOT just paste the new fingerprint in. A new rule is a NEW TAG
with its own start date; then bump RULESET_VERSION, append a line to RULESET_HISTORY (date + reason) and describe it in FORWARD-REGISTER.md.
The only other way is an amendment in place that the owner approves in writing (FORWARD-REGISTER.md A1, 21 Nov 2026): the changed tags then
go into ruleset.FORWARD_RESTARTS and their forward clock starts again at the new version.
"""

from __future__ import annotations

import re
from pathlib import Path

from vg import engine, ruleset

ROOT = Path(__file__).resolve().parents[1]


def test_the_registered_fingerprint_is_the_current_one():
    version, registered, _day, _why = ruleset.RULESET_HISTORY[-1]
    assert version == ruleset.RULESET_VERSION
    now = ruleset.fingerprint()
    assert now == registered, (
        f"The signal ruleset changed without a new version.\n  registered for {version}: {registered}\n  current code gives:       {now}\n"
        "A change to a tag rule must be a NEW TAG with its own start date: bump ruleset.RULESET_VERSION, append to RULESET_HISTORY "
        "and describe it in FORWARD-REGISTER.md (Amendments)."
    )


def test_the_history_is_well_formed():
    versions = [h[0] for h in ruleset.RULESET_HISTORY]
    assert versions == sorted(set(versions)) and versions                     # unique, ascending, not empty
    days = [h[2] for h in ruleset.RULESET_HISTORY]
    assert days == sorted(days)
    for v, fp, d, why in ruleset.RULESET_HISTORY:
        assert re.fullmatch(r"[0-9a-f]{64}", fp), (v, fp)
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and why.strip()


def test_current_pairs_the_version_with_the_fingerprint():
    # current() is cached per process; a test that monkeypatches engine._components/_classify and runs compute_day (test_v2_clock)
    # can fill that cache with the patched sources when it runs first. Start from an empty cache so the order of tests does not matter.
    ruleset.current.cache_clear()
    assert ruleset.current() == (ruleset.RULESET_VERSION, ruleset.fingerprint())


def test_the_fingerprint_is_deterministic():
    assert ruleset.fingerprint() == ruleset.fingerprint()


def test_a_changed_threshold_changes_the_fingerprint(monkeypatch):
    base = ruleset.fingerprint()
    monkeypatch.setattr(engine, "CONSISTENCY_ACC", engine.CONSISTENCY_ACC + 1)
    assert ruleset.fingerprint() != base


def test_a_changed_tag_family_changes_the_fingerprint(monkeypatch):
    base = ruleset.fingerprint()
    monkeypatch.setattr(engine, "V2_TAGS", frozenset(engine.V2_TAGS | {"NEW-TAG"}))
    assert ruleset.fingerprint() != base


def test_the_constants_include_the_thresholds_that_define_tags():
    c = ruleset.constants()
    for name in ("PRICE_FLAT_BAND", "CONSISTENCY_ACC", "CONSISTENCY_DIST", "NONREG_HIGH", "TICKET_Z_HIGH", "FLOAT_ACCUM_BAND",
                 "BPI_HIGH", "LIQUID_VALUE_IDR", "FREEZE_SINCE", "V2_TAGS"):
        assert f"vg.engine.{name}" in c, name
    assert "vg.sources.vektorgauss.FOREIGN_BROKERS" in c
    assert not any(k.endswith("EVAL_SOURCE") for k in c)            # SQL text is not a threshold


def test_the_tag_producing_code_is_covered():
    srcs = ruleset.code_sources()
    for key in ("vg.engine._components", "vg.engine._classify", "vg.engine.is_wash", "vg.engine.scoring", "vg.disclosure_rules"):
        assert key in srcs and srcs[key], key


def test_comments_and_blank_lines_are_not_rule_changes_but_code_is():
    a = "def f(x):\n    y = x + 1  # one\n\n    return y\n"
    b = "def f(x):\n    # note\n    y = x + 1\n    return y   \n"
    c = "def f(x):\n    y = x + 2\n    return y\n"
    d = "def f(x):\n    y = x + 1\n        \n    return y if x else 0\n"
    assert ruleset.normalise_source(a) == ruleset.normalise_source(b)
    assert ruleset.normalise_source(a) != ruleset.normalise_source(c)
    assert ruleset.normalise_source(a) != ruleset.normalise_source(d)
    assert "#x" in ruleset.normalise_source("s = '#x'  # real comment\n")       # a # inside a string is code, not a comment


def test_indentation_counts_as_code():
    in_block = "def f(x):\n    if x:\n        y = 1\n    return 2\n"
    out_block = "def f(x):\n    if x:\n        pass\n    y = 1\n    return 2\n"
    assert ruleset.normalise_source(in_block) != ruleset.normalise_source(out_block)


def test_the_snapshot_schema_records_the_ruleset():
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    assert "ALTER TABLE signal_snapshot ADD COLUMN IF NOT EXISTS ruleset_version TEXT" in schema
    assert "ALTER TABLE signal_snapshot ADD COLUMN IF NOT EXISTS ruleset_hash    TEXT" in schema


def test_the_forward_register_names_the_current_ruleset():
    """FORWARD-REGISTER.md and the code must not drift apart: the register has to mention the version and fingerprint in force."""
    text = (ROOT / "FORWARD-REGISTER.md").read_text(encoding="utf-8")
    version, fp, _day, _why = ruleset.RULESET_HISTORY[-1]
    assert version in text and fp in text, "FORWARD-REGISTER.md must name the current RULESET_VERSION and its fingerprint (header or Amendments)"
    assert "Amandemen" in text and "FREEZE_SINCE" in text
