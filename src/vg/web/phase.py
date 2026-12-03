"""The quadrant bands behind the candles (`/stock`, `/transaction-chart`): Accumulation, Markup, Distribution, Markdown.

Nothing is computed here from prices or flows. The engine already stores one quadrant per stock per session (`signal_components.quadrant`, rule in
`engine._classify`, frozen by `ruleset.py`): the direction of the last 5 sessions' price (flat band +-2%) crossed with the sign of the net foreign flow of
the 5 sessions before the day. This module only reads those stored words and smooths them so the chart does not flicker: a quadrant is drawn only where
it held for at least MIN_RUN sessions in a row. A shorter run, a NETRAL day and a day without a stored quadrant are left uncoloured; they are never filled
in from the neighbouring days (that would draw a phase the data does not say).

It describes two numbers. It is not a Wyckoff phase and it is not a forecast; the page says so and labels it Not tested.
"""

from __future__ import annotations

from datetime import date
from itertools import groupby

from .glossary import QUADRANTS, quad_word

MIN_RUN = 3                                       # sessions in a row before a quadrant is drawn
PHASES = ("AKUMULASI", "MARKUP", "DISTRIBUSI", "MARKDOWN")        # NETRAL is not a band


def smooth(rows: list[tuple[date, str | None]], min_run: int = MIN_RUN) -> tuple[list[dict], list[dict]]:
    """rows = (session_date, quadrant), any order, one per day (a repeated date keeps the last). Returns (days, runs): `days` = one
    {"time", "phase"} per drawn day, `runs` = one {"from", "to", "phase", "word", "n"} per drawn run, oldest first. A run counts consecutive STORED
    sessions (a session without a row ends it): the chart's own days are the sessions, not calendar days."""
    by_day = {d: q for d, q in rows}
    ordered = sorted(by_day.items())
    days: list[dict] = []
    runs: list[dict] = []
    for q, grp in groupby(ordered, key=lambda r: r[1]):
        block = list(grp)
        if q not in PHASES or len(block) < min_run:
            continue
        for d, _ in block:
            days.append({"time": d.isoformat(), "phase": q})
        runs.append({"from": block[0][0].isoformat(), "to": block[-1][0].isoformat(), "phase": q, "word": quad_word(q), "n": len(block)})
    return days, runs


def words() -> dict[str, str]:
    """Phase key -> the English word the rest of the app uses (glossary.QUADRANTS), for the legend and the key under the chart."""
    return {q: QUADRANTS[q][1] for q in PHASES}
