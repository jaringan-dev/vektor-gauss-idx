"""Forward test: does price under the average buy price of the foreign houses mark a better entry area at 20 sessions? (`vg research-foreign20`;
rules frozen in PRAREGISTRASI-UJI-ASING-20HARI-DRAF.md, commit b3be7c0)

Same definitions as `group_research.py` (the broker-group test, rules frozen in 8139ff3) for the foreign group, horizon 20, with ONE change that
is the whole point: only signal days on or after SINCE (2026-11-20, the first session after the freeze) are counted, so the sample is new data.
`research.load_series` runs over the full history exactly as in the group test (its size x liquidity benchmark and controls are same-day cross-sections),
and `research.arrays(..., since=SINCE)` then keeps the later days only.

Decision rule (frozen): a verdict exists only when BOTH arms have >= research.MIN_EFF_BLOCKS effective blocks (days with signals / the 20-session block,
about 600 sessions); until then the report is "interim: not a decision" and never draws anything. Supported when the lower bound of D = edge(F-AT) - edge(F-ABOVE)
is above 0 and the one-sided p < 0.05; worth displaying when supported AND the lower bound of the F-AT arm's own net edge clears research.HURDLE_NET.
Interim reports carry no stopping rule.
"""

from __future__ import annotations

from datetime import date

from . import group_research, research, smc_research

SINCE = date(2026, 11, 20)
RULES_COMMIT = "b3be7c0"
RULES_FILE = "PRAREGISTRASI-UJI-ASING-20HARI-DRAF.md"
SNAPSHOT_NAME = "foreign20_forward_v1"
HORIZON = 20
ARMS = ("F-AT", "F-ABOVE")


def evaluate(days: list[date], per: dict, *, reps: int = research.REPS) -> dict:
    """Pure over the arrays `research.arrays` returns (already restricted to the days on or after SINCE)."""
    blk = research.block_for(HORIZON)
    a, b = smc_research.net_series(per, ARMS[0]), smc_research.net_series(per, ARMS[1])
    out = {"rules": {"file": RULES_FILE, "commit": RULES_COMMIT}, "since": SINCE.isoformat(), "horizon": HORIZON,
           "window": [days[0].isoformat(), days[-1].isoformat()] if days else None, "block": blk}
    if a is None or b is None or not days:
        return {**out, "status": "no data", "decision": None, "worth_displaying": False, "reasons": ["no events yet"]}
    arm_a, arm_b = smc_research._arm(a[0], a[1], blk, reps), smc_research._arm(b[0], b[1], blk, reps)    # noqa: SLF001
    d = smc_research.paired_diff(a[0], a[1], b[0], b[1], block=blk, reps=reps)
    eff = min(arm_a["eff_blocks"], arm_b["eff_blocks"])
    out.update({"a": arm_a, "b": arm_b, "d": d, "eff_blocks": eff, "needed_blocks": research.MIN_EFF_BLOCKS})
    if eff < research.MIN_EFF_BLOCKS or d["lo"] is None:
        return {**out, "status": "interim", "decision": None, "worth_displaying": False,
                "reasons": [f"interim: {eff} of {research.MIN_EFF_BLOCKS} effective blocks, not a decision"]}
    if d["lo"] > 0 and d["p"] is not None and d["p"] < research.ALPHA:
        decision = "supported"
    else:
        decision = "not supported"
    pays = decision == "supported" and arm_a.get("lo") is not None and arm_a["lo"] > research.HURDLE_NET
    return {**out, "status": "final", "decision": decision, "worth_displaying": pays, "reasons": []}


def run(reps: int = research.REPS) -> dict:
    """Reads stored rows only (no feed call)."""
    from .research import arrays, load_series

    calendar, rows, _index = load_series(group_research.source_sql(horizon=HORIZON), with_cluster=False, horizon=HORIZON)
    days, per = arrays(calendar, rows, scope="all", since=SINCE)
    return evaluate(days, per, reps=reps)


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload, default=str)))


def load_snapshot() -> tuple[dict, object] | None:
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT payload, computed_at FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
    return (row[0], row[1]) if row else None


def evidence(payload: dict | None = None, computed=None) -> dict:
    """For the stock page: the forward test always exists (it started on SINCE); the snapshot adds how far it has got. Only a FINAL, supported and
    worth-displaying result could ever let an area onto the chart (`passed`)."""
    base = {"since": SINCE.isoformat(), "commit": RULES_COMMIT, "needed_blocks": research.MIN_EFF_BLOCKS, "known": False, "passed": False}
    if not payload:
        return base
    when = computed.date().isoformat() if hasattr(computed, "date") else (str(computed)[:10] if computed else None)
    return {**base, "known": True, "status": payload.get("status"), "eff_blocks": payload.get("eff_blocks"), "updated_on": when,
            "passed": payload.get("status") == "final" and payload.get("decision") == "supported" and payload.get("worth_displaying") is True}


def format_text(res: dict) -> str:
    """Pure. The result as plain text; only numbers that are in `res`."""
    _iv = smc_research._iv      # noqa: SLF001
    out = [f"Foreign houses, entry area at {res['horizon']} sessions: FORWARD test from {res['since']} (rules {res['rules']['file']} @ {res['rules']['commit']})"]
    if res["status"] == "no data":
        return "\n".join(out + [f"  no data yet ({'; '.join(res['reasons'])})"])
    out.append(f"  days {res['window'][0]}..{res['window'][1]}; block {res['block']} sessions")
    out.append(f"  AT    n={res['a']['n']:>7} {_iv(res['a'])}")
    out.append(f"  ABOVE n={res['b']['n']:>7} {_iv(res['b'])}")
    out.append(f"  D = AT - ABOVE {_iv(res['d'])}  p={res['d']['p'] if res['d']['p'] is None else round(res['d']['p'], 4)}")
    out.append(f"  effective blocks {res['eff_blocks']} of {res['needed_blocks']} needed for a decision")
    if res["status"] == "interim":
        out.append("  INTERIM: not a decision, no stopping rule; nothing is drawn on any chart.")
    else:
        out.append(f"  DECISION: {res['decision']}; worth displaying: {res['worth_displaying']}")
    out.append("Prospective (new data only); says nothing about the future.")
    return "\n".join(out)
