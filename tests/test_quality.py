"""EOD quality gate (quality.py) — pure rules + the eod.sh wiring. Includes the real 14/15/25 Sep incident."""

import re
from datetime import date, timedelta
from pathlib import Path

from vg import quality
from vg.quality import BLOCK, WARN, Facts

ROOT = Path(__file__).resolve().parent.parent
DAY = date(2026, 10, 30)


def _days(n, end=DAY):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def _facts(price=962, **kw):
    ds = _days(70)
    p = {d: 962 for d in ds}
    p[DAY] = price
    return Facts(day=DAY, price_counts=p, index_rows=1, **kw)


def _keys(findings, level):
    return {f.key for f in findings if f.level == level}


def test_healthy_day_has_no_findings():
    assert quality.evaluate(_facts()) == []


def test_september_style_price_gap_blocks():
    f = quality.evaluate(_facts(price=5))
    assert "price_gap" in _keys(f, BLOCK) and quality.blocked(f)


def test_partial_price_day_warns_but_does_not_block():
    f = quality.evaluate(_facts(price=800))
    assert _keys(f, WARN) == {"price_partial"} and not quality.blocked(f)


def test_missing_price_rows_and_non_calendar_day_block():
    assert "price_missing" in _keys(quality.evaluate(_facts(price=0)), BLOCK)
    assert "calendar" in _keys(quality.evaluate(_facts(in_calendar=False)), BLOCK)


def test_integrity_violations_block_each_on_their_own():
    for field, key in (("ohlc_violations", "ohlc"), ("nonpositive_close", "close_nonpositive"),
                       ("negative_volume", "volume_negative")):
        f = quality.evaluate(_facts(**{field: 3}))
        assert key in _keys(f, BLOCK), key


def test_secondary_issues_only_warn():
    f = quality.evaluate(_facts(open_out_of_range=128, fallback_rows=17))
    assert not quality.blocked(f)
    assert _keys(f, WARN) == {"open_range", "fallback_source"}
    assert "index_missing" in _keys(quality.evaluate(Facts(day=DAY, price_counts=_facts().price_counts)), WARN)


def test_report_text_states_the_verdict():
    assert "DIBLOKIR" in quality.format_report(DAY, quality.evaluate(_facts(price=5)))
    assert "tanpa temuan" in quality.format_report(DAY, [])


def test_eod_runs_the_gate_before_compute_and_guards_both_compute_passes():
    lines = [ln.strip() for ln in (ROOT / "scripts" / "eod.sh").read_text(encoding="utf-8").splitlines()
             if not ln.strip().startswith("#")]
    text = "\n".join(lines)
    assert "vg quality-gate || GATE_OK=0" in text
    gate = text.index("vg quality-gate")
    first = text.index('run_or_alert "compute (pass 1)" vg compute --backfill "$BACK" "$TODAY"')
    assert gate < first
    # Both passes sit directly inside `if [ "$GATE_OK" -eq 1 ]; then` (16 Nov 2026: run_or_alert alerts on a failed compute).
    for i, ln in enumerate(lines):
        if re.search(r"\bvg compute(?![\w-])", ln):
            assert lines[i - 1] == 'if [ "$GATE_OK" -eq 1 ]; then', f"unguarded compute: {ln}"
    assert len(re.findall(r"\bvg compute(?![\w-])", text)) == 2                # no unguarded third compute (`vg compute-adj` is another command)


def test_pre_compute_gate_no_longer_judges_broker_rows():
    """12 Nov 2026: the gate ran before the broker collection, so "broker 0 saham" fired every night. It must not look at brokers at all."""
    assert not hasattr(Facts(day=DAY), "broker_counts")
    assert not any(f.key.startswith("broker") for f in quality.evaluate(_facts()))


def test_broker_check_compares_with_tonights_universe_not_a_median():
    assert quality.evaluate_broker(DAY, universe=340, stored=340) == []
    assert quality.evaluate_broker(DAY, universe=340, stored=310) == []        # 91 %: normal wobble (names with no trade / no data)
    assert quality.evaluate_broker(DAY, universe=200, stored=200) == []        # a shrunken universe is the rule working, not a gap
    part = quality.evaluate_broker(DAY, universe=340, stored=100)
    assert [(f.level, f.key) for f in part] == [(WARN, "broker_partial")]
    none = quality.evaluate_broker(DAY, universe=340, stored=0)
    assert [(f.level, f.key) for f in none] == [(WARN, "broker_missing")]
    assert quality.evaluate_broker(DAY, universe=0, stored=0) == []            # nothing planned, nothing to judge
    assert not quality.blocked(part + none)                                    # never stops the pipeline


def test_broker_report_is_titled_apart_from_the_gate():
    f = quality.evaluate_broker(DAY, universe=340, stored=0)
    text = quality.format_report(DAY, f, title="Cek broker")
    assert text.startswith("Cek broker ") and "Gerbang kualitas" not in text


def test_eod_checks_brokers_after_the_collection_and_only_when_the_feed_ran():
    lines = [ln.strip() for ln in (ROOT / "scripts" / "eod.sh").read_text(encoding="utf-8").splitlines()
             if not ln.strip().startswith("#")]
    text = "\n".join(lines)
    assert "feed vg quality-gate --broker || true" in text                     # `feed` = skipped in the shadow rehearsal
    assert text.index("feed vg collect-broker-summary --full") < text.index("feed vg quality-gate --broker")
    assert text.index("feed vg quality-gate --broker") < text.index('run_or_alert "compute (pass 2)" vg compute --backfill')
    assert "vg quality-gate || GATE_OK=0" in text                              # the pre-compute gate is unchanged
