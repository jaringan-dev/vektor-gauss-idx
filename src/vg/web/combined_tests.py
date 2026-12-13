"""The "Combined tests: technical × transactions" section of /research (13 Dec 2026): the pre-registered tests that asked whether a flow
measure adds information to a chart pattern, one row each, read from their saved snapshots in `analysis_snapshot`.

Each row shows the question, the frozen rules (file and commit), the frozen verdict, and the primary difference D with its 95% interval in the
development and the out-of-sample window, as the test saved them. Nothing is recomputed here and nothing is chosen: a test without a snapshot
says it has no saved result (a run without `--save`, like the SMC test of 19 Nov 2026, leaves none). Descriptive only; the page keeps the Not tested label, and no test result changes a tag (observation mode).
`view` is pure (snapshots in, rows out); `load` is the only database part.
"""

from __future__ import annotations

from .. import breakout_flow_research, smc_research, ta_flow_research
from . import fmt

# (snapshot name, question, the key of the frozen verdict in the payload, the arms' names, results document)
TESTS = (
    (smc_research.SNAPSHOT_NAME, "Do chart-structure events (fair value gap, liquidity sweep, break of structure) do better when the 5-day "
     "foreign flow is in the day's top third?", "flow_adds_information", ("foreign top third", "rest"), "ANALISIS-SMC-FLOW.md"),
    (ta_flow_research.SNAPSHOT_NAME, "On days with RSI 14 at or below 30, do the stocks whose three biggest buyers dominate the day (top third "
     "of buyer concentration) do better?", "bpi_adds_information", ("buyer concentration top third", "rest"), "ANALISIS-TEKNIKAL-FLOW.md"),
    (breakout_flow_research.SNAPSHOT_NAME, "On a first breakout above the 20-session high with volume at least 1.5 times its average, do the "
     "breakouts with buyer concentration in the top third do better?", "bpi_distinguishes_breakouts", ("buyer concentration top third", "rest"),
     "ANALISIS-BREAKOUT-FLOW.md"),
)
VERDICT_WORDS = {"supported": "Supported", "not supported": "Not supported", "partial": "Partial", "no data": "No data"}


def _iv(e: dict | None) -> dict:
    """{'t': point, 'ci': '[lo, hi]', 'c': sign class} of an interval; n/a when missing."""
    if not e or e.get("point") is None:
        return {"t": "n/a", "ci": "", "c": ""}
    lo, hi = e.get("lo"), e.get("hi")
    return {"t": fmt.pct(e["point"]), "ci": "" if lo is None or hi is None else f"[{fmt.pct(lo)}, {fmt.pct(hi)}]", "c": fmt.signcls(e["point"])}


def _window(rep: dict | None, win: str) -> dict:
    x = (rep or {}).get(win) or {}
    d = x.get("d") or {}
    p = d.get("p")
    return {"d": _iv(d), "p": "n/a" if p is None else f"{p:.3f}",
            "eff": [None if (x.get(arm) or {}).get("eff_blocks") is None else round(float(x[arm]["eff_blocks"])) for arm in ("a", "b")],
            "n": [(x.get(arm) or {}).get("n") for arm in ("a", "b")]}


def view(snapshots: dict) -> list[dict]:
    """snapshots = {name: (payload, computed_at)} -> one row per test in TESTS, in that order."""
    rows = []
    for name, question, key, arms, doc in TESTS:
        payload, computed = snapshots.get(name) or (None, None)
        row = {"name": name, "question": question, "arms": arms, "doc": doc, "run": payload is not None}
        if payload:
            prim = payload.get("primary") or {}
            v = prim.get("verdict") or {}
            rules = payload.get("rules") or {}
            rep = prim.get("report")
            row.update(
                rules_file=rules.get("file"), rules_commit=rules.get("commit"),
                verdict=VERDICT_WORDS.get(v.get(key), v.get(key) or "No data"),
                worth=bool(v.get("worth_discussing_as_signal")), reasons=list(v.get("reasons") or []),
                dev=_window(rep, "dev"), oos=_window(rep, "oos"),
                window=payload.get("window"), forward_since=payload.get("forward_since"), last_exit=payload.get("last_exit"),
                reps=(payload.get("params") or {}).get("reps"),
                computed_at=computed.strftime("%d %b %Y") if hasattr(computed, "strftime") else None)
        rows.append(row)
    return rows


def load() -> dict:
    """{name: (payload, computed_at)} for the tests in TESTS that have a saved snapshot. One query."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT name, payload, computed_at FROM analysis_snapshot WHERE name = ANY(%s)", ([t[0] for t in TESTS],))
        return {name: (payload, computed) for name, payload, computed in cur.fetchall()}
