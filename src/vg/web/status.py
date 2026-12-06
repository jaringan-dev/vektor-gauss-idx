"""Promotion-gate classification for forward-test tags.

RENCANA-UI-UX §2.1 (rapor jujur) + RENCANA-FASE-2 §1.2.A (the promotion bar).

Turns one raw per-tag row from `engine.eval_tags()` into an honest verdict. The
product's whole promise is an honest track record: a tag that has been tested and
does NOT work must read as loudly as one that does (§2.1). So the verdict is one
of three *distinct* states — never a soft 0-100 score:

  READY      the bar is cleared: enough signals on enough different days, and a clear
             edge that survives a realistic round-trip cost. ONLY this state earns
             "trusted" visuals downstream (§2.3). No tag has cleared it yet.
  FAILING    tested enough to judge, but no edge survives cost (or it is negative).
             Shown in full, never buried.
  PROBATION  not enough data to judge either way; labelled "Inconclusive", the register's word for it (FORWARD-REGISTER.md §6).
             Neutral; never dressed up to look like a working signal (§2.3).

Sample minimum (FORWARD-REGISTER.md §5, aligned 5 Dec 2026): n >= 300 signals on >= 60 different signal days; below that the
pattern is not judged. It replaced the older bar (RENCANA-FASE-2 §1.2.A: n >= 50, span >= ~2 calendar months), which let a pattern
be called on a sample the register would report as Inconclusive. Pass still means edge clearly positive after a ~150-190bp
round-trip cost.

Pass/Fail here is a SCREEN, not the register's verdict: the register (§3, §4, §6) judges against a matched benchmark (B2) in a liquid
universe, with a block bootstrap per day and a Benjamini-Hochberg correction over its 17 patterns, once, at the first forward evaluation.
The pages say so next to every Pass/Fail rule. Since 6 Dec 2026 the labels read "Above cost (screen)" / "Below cost (screen)", and the
READY state is not given before the register's first evaluation date.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

# --- policy knobs: the sample minimum is FORWARD-REGISTER.md §5; change it there first, then here -----
MIN_SIGNALS = 300         # ">= 300 sinyal"
MIN_SIGNAL_DAYS = 60      # ">= 60 hari bersinyal": distinct sessions with at least one signal (engine.eval_tags n_days)
ROUND_TRIP_COST = 0.017   # ~170bp, middle of the stated 150-190bp band

READY = "ready"
FAILING = "failing"
PROBATION = "probation"


@dataclass(frozen=True)
class TagStatus:
    code: str                       # READY | FAILING | PROBATION
    label: str                      # short human label
    edge_after_cost: float | None   # edge_h5 minus cost — the number the verdict turns on
    enough_data: bool               # has it been tested enough to judge at all?


def span_days(first: date | None, last: date | None) -> int:
    """Calendar days spanned by a tag's signals (0 if either bound is unknown)."""
    if first is None or last is None:
        return 0
    return (last - first).days


def is_small_n(n: int | None) -> bool:
    """True when a tag has too few signals to be judged (below the promotion bar's n)."""
    return (n or 0) < MIN_SIGNALS


def order_rows(rows: list[dict]) -> list[dict]:
    """Display order: well-sampled tags first (largest n first), small-n tags always last.

    A tiny sample can show a spectacular edge (FLOAT-ASING-PADAT, n=34, +6.6%) purely by
    chance; it must never sit above a tag with thousands of observations by default
    (checklist E2). Stable for equal n.
    """
    return sorted(rows, key=lambda r: (is_small_n(r.get("n")), -(r.get("n") or 0)))


# Labels (audit 6 Dec 2026): this screen used to print "PASS" / "FAIL — no edge", the words of a verdict, although it is not the
# register's verdict (FORWARD-REGISTER.md §6 uses Supported / Promising but unproven / No robust evidence / Inconclusive) and the
# register allows no claim about the forward test before the first evaluation (§5). The labels now say what the screen measured.
LABEL_ABOVE = "Above cost (screen)"
LABEL_BELOW = "Below cost (screen)"
LABEL_INCONCLUSIVE = "Inconclusive"


def first_eval_date() -> date:
    """FORWARD-REGISTER.md §5: the earliest first forward evaluation (15 Feb 2027), counted by `forward_eval`."""
    from ..forward_eval import first_eval_date as _first
    return _first()


def classify(row: dict, today: date | None = None) -> TagStatus:
    """Verdict for one `engine.eval_tags()` row. See the module docstring for the bar.

    Before the first forward evaluation (`today` < first_eval_date(), default: today) a pattern that clears the screen is NOT given the
    READY state: no green, no "passed" count, so no page can suggest the forward test passed before the register's date (§5). It still
    reads "Above cost (screen)", with `enough_data` True."""
    n = row.get("n") or 0
    edge = row.get("edge_h5")
    enough = n >= MIN_SIGNALS and (row.get("n_days") or 0) >= MIN_SIGNAL_DAYS
    edge_after_cost = (edge - ROUND_TRIP_COST) if edge is not None else None

    if not enough:
        return TagStatus(PROBATION, LABEL_INCONCLUSIVE, edge_after_cost, False)
    if edge_after_cost is not None and edge_after_cost > 0:
        early = (today or date.today()) < first_eval_date()
        return TagStatus(PROBATION if early else READY, LABEL_ABOVE, edge_after_cost, True)
    return TagStatus(FAILING, LABEL_BELOW, edge_after_cost, True)
