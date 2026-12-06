"""Gate-classification logic (vg.web.status). Pure, no DB, no web deps."""

import re
from datetime import date, timedelta
from pathlib import Path

from vg.web import status as gate

ROOT = Path(__file__).resolve().parents[1]
ENOUGH = 400          # signals, above the register's 300
AFTER_EVAL = date(2027, 3, 1)   # after the first forward evaluation (FORWARD-REGISTER.md §5: 15 Feb 2027)


def _row(n: int, edge: float | None, n_days: int = 90, span_days: int = 120) -> dict:
    first = date(2026, 1, 1)
    return {"n": n, "n_days": n_days, "edge_h5": edge, "first_date": first, "last_date": first + timedelta(days=span_days)}


def test_the_gate_uses_the_sample_minimum_of_the_forward_register():
    # FORWARD-REGISTER.md §5 is the pre-registered minimum; the page must not judge on a smaller sample than the register would.
    text = (ROOT / "FORWARD-REGISTER.md").read_text(encoding="utf-8")
    m = re.search(r"Per tag: \*\*≥ (\d+) sinyal dan ≥ (\d+) hari bersinyal\*\*", text)
    assert m, "FORWARD-REGISTER.md §5 no longer states the per-tag sample minimum in the expected words"
    assert (gate.MIN_SIGNALS, gate.MIN_SIGNAL_DAYS) == (int(m.group(1)), int(m.group(2)))


def test_probation_below_the_register_minimum_at_the_boundaries():
    edge = gate.ROUND_TRIP_COST + 0.01
    assert gate.classify(_row(gate.MIN_SIGNALS, edge, gate.MIN_SIGNAL_DAYS), today=AFTER_EVAL).code == gate.READY
    assert gate.classify(_row(gate.MIN_SIGNALS - 1, edge, gate.MIN_SIGNAL_DAYS)).code == gate.PROBATION
    assert gate.classify(_row(gate.MIN_SIGNALS, edge, gate.MIN_SIGNAL_DAYS - 1)).code == gate.PROBATION


def test_signal_days_decide_not_the_calendar_span():
    # 1,000 signals spread over a year of calendar span but on only 20 different days: too few independent days to judge.
    assert gate.classify(_row(1000, 0.05, n_days=20, span_days=365)).code == gate.PROBATION
    # a row without the n_days column is never judged
    row = _row(1000, 0.05)
    del row["n_days"]
    assert gate.classify(row).code == gate.PROBATION


def test_a_sample_the_old_bar_passed_is_now_probation():
    # n=100 over 90 calendar days cleared the old bar (n >= 50, span >= 60 days); the register calls it Inconclusive.
    assert gate.classify(_row(100, 0.05, n_days=45, span_days=90)).code == gate.PROBATION


def test_probation_when_too_few_signals():
    st = gate.classify(_row(10, 0.05))
    assert st.code == gate.PROBATION
    assert st.enough_data is False
    assert st.label == "Inconclusive"           # the register's word for a sample below the minimum (FORWARD-REGISTER.md §6)


def test_probation_when_too_few_signal_days():
    st = gate.classify(_row(ENOUGH, 0.05, n_days=10))
    assert st.code == gate.PROBATION


def test_ready_when_edge_beats_cost():
    st = gate.classify(_row(ENOUGH, gate.ROUND_TRIP_COST + 0.01), today=AFTER_EVAL)
    assert st.code == gate.READY and st.label == "Above cost (screen)"
    assert st.edge_after_cost is not None and st.edge_after_cost > 0


def test_no_pass_and_no_green_before_the_first_forward_evaluation():
    # Audit 6 Dec 2026: the screen printed "PASS" for mean edge > cost, the word of a verdict, while FORWARD-REGISTER.md §5 allows no
    # claim about the forward test before 15 Feb 2027 and §6 judges with other rules. Before that date: not READY, and never "PASS".
    assert gate.first_eval_date() == date(2027, 2, 15)
    for today in (date(2026, 12, 6), date(2027, 2, 14)):
        st = gate.classify(_row(ENOUGH, gate.ROUND_TRIP_COST + 0.05), today=today)
        assert st.code == gate.PROBATION and st.label == "Above cost (screen)" and st.enough_data
    assert gate.classify(_row(ENOUGH, gate.ROUND_TRIP_COST + 0.05), today=date(2027, 2, 15)).code == gate.READY
    labels = {gate.classify(_row(ENOUGH, e), today=d).label for e in (-0.02, 0.0, 0.05) for d in (date(2026, 12, 6), AFTER_EVAL)}
    assert labels == {"Above cost (screen)", "Below cost (screen)"} and not any("PASS" in x or "FAIL" in x for x in labels)


def test_failing_when_edge_below_cost():
    st = gate.classify(_row(ENOUGH, gate.ROUND_TRIP_COST - 0.005))
    assert st.code == gate.FAILING
    assert st.enough_data is True


def test_failing_when_edge_negative():
    assert gate.classify(_row(ENOUGH, -0.02)).code == gate.FAILING


def test_missing_edge_is_not_ready():
    st = gate.classify(_row(ENOUGH, None))
    assert st.code == gate.FAILING
    assert st.edge_after_cost is None


def test_is_small_n_boundary():
    assert gate.is_small_n(gate.MIN_SIGNALS - 1) is True
    assert gate.is_small_n(gate.MIN_SIGNALS) is False
    assert gate.is_small_n(None) is True
    assert gate.is_small_n(0) is True


def test_order_rows_puts_small_n_last_even_with_a_spectacular_edge():
    rows = [
        {"tag": "FLOAT-ASING-PADAT", "n": 34, "edge_h5": 0.0529},   # tiny sample, huge edge
        {"tag": "BROKER-ASING-AKUM", "n": 1320, "edge_h5": -0.0062},
        {"tag": "KSEI-KONFIRM", "n": 960, "edge_h5": -0.012},
        {"tag": "INSIDER-AKUM", "n": 49, "edge_h5": 0.0009},
    ]
    assert [r["tag"] for r in gate.order_rows(rows)] == [
        "BROKER-ASING-AKUM", "KSEI-KONFIRM",      # well-sampled, n descending
        "INSIDER-AKUM", "FLOAT-ASING-PADAT",       # small n, n descending, always below
    ]


def test_order_rows_does_not_mutate_input_and_is_stable_for_ties():
    rows = [{"tag": "A", "n": 100}, {"tag": "B", "n": 100}, {"tag": "C", "n": 200}]
    out = gate.order_rows(rows)
    assert [r["tag"] for r in out] == ["C", "A", "B"]
    assert [r["tag"] for r in rows] == ["A", "B", "C"]


def test_span_days_handles_missing_dates():
    assert gate.span_days(None, None) == 0
    assert gate.span_days(date(2026, 1, 1), date(2026, 3, 2)) == 60
