"""Display data for the Stop & target test page beyond the headline table (audit stage 2).

Pure functions over the saved `risk_eval_v1` payload; every one of them tolerates a payload saved before the new blocks existed
(no `exits`, `path` or `inference` keys) and then returns None, so the page can say how to produce them instead of breaking.
"""

from __future__ import annotations

from . import fmt
from .edge import _spark

R_KEYS = ("1", "2", "3")
KINDS = ("stop", "target", "time")
NA = "n/a"
MIN_BIG = 200                     # patterns with fewer signals are not summarised in sentences

_VERDICT_CLS = {"Positive after costs": "pos", "Beats the market before costs, not after": "warn",
                "Looks good alone, not after correcting for all tests": "warn"}


def pick_r(r: str | None) -> str:
    return r if r in R_KEYS else "2"


def _rr(x: float | None) -> str:
    return NA if x is None else f"{fmt.signed(x)}R"


def _pct(x: float | None, dp: int = 1) -> str:
    return NA if x is None else fmt.pct(x, dp)


def _rows(payload: dict | None, scope: str) -> list[dict]:
    return ((payload or {}).get("scopes") or {}).get(scope) or []


def has_detail(payload: dict | None, scope: str) -> bool:
    rows = _rows(payload, scope)
    return bool(rows) and all("exits" in (row.get("r", {}).get("2") or {}) and "path" in row for row in rows)


def exit_rows(payload: dict | None, scope: str, r: str) -> list[dict] | None:
    """Per pattern at target `r`: the share, average net and MAE/MFE of each exit kind, and the net in R. None without the new data."""
    if not has_detail(payload, scope):
        return None
    out = []
    for row in _rows(payload, scope):
        s = row["r"][r]
        kinds = {}
        for k in KINDS:
            e = s["exits"][k]
            kinds[k] = {"share": fmt.pct_plain(e["share"], 0),
                        "net": fmt.cell(e["net"], 1) if e["net"] is not None else {"t": NA, "c": ""},
                        "mae": _rr(e["mae_r"]), "mfe": _rr(e["mfe_r"]), "n": e["n"]}
        out.append({"tag": row["tag"], "is_baseline": row["tag"] == payload["baseline"], "n": row["n"], "net": fmt.cell(s["net"]),
                    "net_r": {"t": _rr(s.get("net_r")), "c": fmt.signcls(s.get("net_r"))}, "kinds": kinds})
    return out


def ambiguity(payload: dict | None, scope: str, r: str) -> dict | None:
    """How often the daily candle could not say which level came first, and how much that could change the result."""
    if not has_detail(payload, scope):
        return None
    rows = _rows(payload, scope)
    base = next((x for x in rows if x["tag"] == payload["baseline"]), None)
    big = [x for x in rows if x["tag"] != payload["baseline"] and x["n"] >= MIN_BIG]
    if base is None or not big:
        return None

    def gap(x: dict) -> float:
        return x["r"][r]["net_target_first"] - x["r"][r]["net"]

    worst = max(big, key=lambda x: x["r"][r]["ambiguous_pct"])
    widest = max(big, key=gap)
    flips = [x["tag"] for x in big if (x["r"][r]["net"] > 0) != (x["r"][r]["net_target_first"] > 0)]
    return {"base_pct": fmt.pct_plain(base["r"][r]["ambiguous_pct"], 2), "base_stop": fmt.pct(base["r"][r]["net"]),
            "base_target": fmt.pct(base["r"][r]["net_target_first"]), "max_pct": fmt.pct_plain(worst["r"][r]["ambiguous_pct"], 2),
            "max_tag": worst["tag"], "max_gap": f"{gap(widest) * 100:.2f}", "max_gap_tag": widest["tag"], "n_big": len(big),
            "flips": flips, "any_positive_target_first": any(x["r"][r]["net_target_first"] > 0 for x in big)}


def path_rows(payload: dict | None, scope: str) -> list[dict] | None:
    """What the price did over the whole horizon if simply left alone, per pattern (share touching +1R/+2R/+3R and the stop)."""
    if not has_detail(payload, scope):
        return None
    out = []
    for row in _rows(payload, scope):
        p = row["path"]
        out.append({"tag": row["tag"], "is_baseline": row["tag"] == payload["baseline"], "n": row["n"],
                    "r1": fmt.pct_plain(p["reach_1r"], 0), "r2": fmt.pct_plain(p["reach_2r"], 0), "r3": fmt.pct_plain(p["reach_3r"], 0),
                    "stop": fmt.pct_plain(p["touch_stop"], 0), "mfe": _rr(p["mfe_r"]), "mae": _rr(p["mae_r"])})
    return out


def inference_view(payload: dict | None, scope: str) -> dict | None:
    """{family, n_positive, n_beats, keys, rows: [{tag, n, cells: [per key hold/1R/2R/3R]}]} from the saved inference block, or None."""
    inf = ((payload or {}).get("inference") or {}).get(scope)
    if not inf:
        return None
    keys = ("hold", *R_KEYS)
    rows, n_pos, n_beats, family = [], 0, 0, 0
    for tag, by_k in sorted(inf.items(), key=lambda kv: -max(v["n"] for v in kv[1].values())):
        cells = []
        for k in keys:
            c = by_k.get(k)
            if not c:
                cells.append({"ok": False})
                continue
            net, exc = c["net"], c["excess"]
            tested = net["p"] is not None
            family += tested
            n_pos += c["verdict"] == "Positive after costs"
            n_beats += c["verdict"] == "Beats the market before costs, not after"
            cells.append({"ok": True, "tested": tested, "n": c["n"], "net": _pct(net["point"], 2), "net_c": fmt.signcls(net["point"]),
                          "net_ci": "" if net["lo"] is None else f"[{fmt.signed(net['lo'] * 100)}, {fmt.signed(net['hi'] * 100)}]",
                          "net_q": NA if net["q"] is None else f"{net['q']:.3f}",
                          "exc": _pct(exc["point"], 2), "exc_c": fmt.signcls(exc["point"]),
                          "exc_ci": "" if exc["lo"] is None else f"[{fmt.signed(exc['lo'] * 100)}, {fmt.signed(exc['hi'] * 100)}]",
                          "exc_q": NA if exc["q"] is None else f"{exc['q']:.3f}", "verdict": c["verdict"],
                          "cls": _VERDICT_CLS.get(c["verdict"], "")})
        rows.append({"tag": tag, "n": max(v["n"] for v in by_k.values()), "cells": cells})
    return {"family": family, "n_positive": n_pos, "n_beats": n_beats, "rows": rows, "cols": keys}


def grid_view(payload: dict | None, scope: str) -> dict | None:
    """The sensitivity grid of `scope` as a matrix: {rows: [{k, cells: [{h, n, hold, targets: [{key, net, c}]}]}], n_cells, n_pos, best}, or None."""
    grid = (payload or {}).get("grid")
    rows = [r for r in (grid or {}).get("rows", []) if r["scope"] == scope]
    if not rows:
        return None
    by_k: dict = {}
    flat = []
    for r in sorted(rows, key=lambda r: (r["k"], r["horizon"])):
        cells = [{"key": "hold", "label": "hold", "net": r["hold"]}] + [{"key": k, "label": f"{k}R", "net": r["r"][k]["net"]} for k in ("1", "2", "3")]
        flat += [(r["k"], r["horizon"], c["label"], c["net"]) for c in cells]
        by_k.setdefault(r["k"], []).append({"h": r["horizon"], "n": r["n"], "cells": [{"label": c["label"], "t": fmt.pct(c["net"], 2), "c": fmt.signcls(c["net"])}
                                                                                         for c in cells]})
    best = max(flat, key=lambda c: c[3])
    return {"rows": [{"k": f"{k:g}", "cells": v} for k, v in by_k.items()], "n_cells": len(flat), "n_pos": sum(1 for c in flat if c[3] > 0),
            "best": {"k": f"{best[0]:g}", "h": best[1], "label": best[2], "t": fmt.pct(best[3], 2)}, "sample": grid.get("sample_every"),
            "n_signals": grid.get("n_signals"), "cost": fmt.pct_plain(grid.get("cost"), 1), "labels": ["hold", "1R", "2R", "3R"]}


def portfolio_rp_view(payload: dict | None, scope: str) -> dict | None:
    """The Rupiah risk-parity portfolios of `scope`: {capital, rows: [{tag, n, thin, illiquid, cells: [hold, 2R]}]} with the baseline first, or None."""
    port = ((payload or {}).get("portfolio") or {}).get(scope)
    if not port:
        return None
    base = (payload or {}).get("baseline")
    rows = []
    for tag, e in sorted(port.items(), key=lambda kv: (kv[0] != base, -kv[1]["n"])):
        cells = []
        for key, label in (("hold", "Hold 10d"), ("2", "Target 2R")):
            c = e.get(key)
            if not c:
                cells.append({"label": label, "ok": False})
                continue
            rp, ew = c["rp"], c["ew"]
            fi = c.get("final_idr")
            cells.append({"label": label, "ok": True, "total": _pct(rp.get("total"), 1), "total_c": fmt.signcls(rp.get("total")), "max_dd": _pct(rp.get("max_dd"), 1),
                          "dd_days": rp.get("dd_days") if rp.get("dd_days") is not None else NA, "ew_total": _pct(ew.get("total"), 1),
                          "final": NA if fi is None else f"Rp{fi / 1e6:,.0f} jt", "spark": _spark(c.get("curve") or [])})
        rows.append({"tag": tag, "is_baseline": tag == base, "n": e["n"], "thin": e.get("thin", False),
                     "illiquid": NA if e.get("illiquid_share") is None else fmt.pct_plain(e["illiquid_share"], 0), "cells": cells})
    return {"capital": f"Rp{(payload.get('capital_idr') or 0) / 1e6:,.0f} jt", "rows": rows}
