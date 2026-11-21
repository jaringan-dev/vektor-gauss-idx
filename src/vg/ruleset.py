"""The frozen signal ruleset (audit BL-01, 12 Nov 2026).

The forward test only means something if the rules that produce the signals do not move underneath it. This module gives the rules an
identity: a VERSION and a sha256 FINGERPRINT of everything that decides a tag.

What the fingerprint covers
  * every threshold, window and band: the module-level constants of `vg.engine` (PRICE_FLAT_BAND, CONSISTENCY_ACC, BPI_HIGH, the tag
    families, ...), of `vg.engine.scoring` and of `vg.disclosure_rules`, plus the broker classification sets (foreign / retail houses);
  * the SOURCE TEXT of the code that turns data into tags: `engine._components`, `engine._classify`, `engine.is_wash`, and the whole of
    `vg.engine.scoring` and `vg.disclosure_rules`. Comments are stripped first (a comment edit is not a rule change); everything else,
    including indentation, counts.

What it does not cover: the data sources, the outcome (return) calculation, the dashboard, or anything that does not change which tag a
stock gets on a day. Those have their own tests.

How to change a rule (the only way)
  1. A new rule is a NEW TAG with its own start date, never an edit of a tag that is already in the forward record.
  2. Bump RULESET_VERSION, run the test `tests/test_ruleset_frozen.py` (it prints the new fingerprint) and append one line to
     RULESET_HISTORY with the date and the reason.
  3. Describe the change in FORWARD-REGISTER.md ("Amendments").
`compute` writes the version and the fingerprint into every NEW `signal_snapshot` row, so each captured tag says which rules made it.
"""

from __future__ import annotations

import functools
import hashlib
import importlib
import inspect
import io
import re
import tokenize
from datetime import date

RULESET_VERSION = "2026-11-21.1"

# (version, sha256 fingerprint, date, reason). The LAST entry must equal RULESET_VERSION and fingerprint(): tests/test_ruleset_frozen.py.
RULESET_HISTORY: tuple[tuple[str, str, str, str], ...] = (
    ("2026-11-12.1", "e8eecae4fae9a0161e71433e68ccce08e045b7c5f6b2c01ede1c50e39e7d820a", "2026-11-12",
     "Baseline recorded by BL-01: the rules of commit b7e5025 (the 11 Nov 2026 rules of e70a0ab plus BL-14: ATR skips untraded days). "
     "Snapshot rows captured before this version carry no ruleset id."),
    ("2026-11-21.1", "cc77e07df648af68ca3a2353f5ac85049282317d41182250299370318cb2921c", "2026-11-21",
     "Audit batch 3, an amendment in place (owner's decision 21 Nov 2026): price_chg_5d / rs_ihsg_* adjusted by IDX reference-price resets "
     "instead of the corp_actions 'split:' notes; dormant foreign houses (ML, DB, MS, CG; CS from 11 Oct 2023) no longer padded in the "
     "certain foreign bounds. The tags in FORWARD_RESTARTS restart their forward clock at this version."),
)

# Tags whose rule changed IN PLACE at a version (an amendment, FORWARD-REGISTER.md "Amendments", instead of the usual new tag). In
# the forward record (signal_snapshot from engine.FREEZE_SINCE) such a tag counts only on rows stamped with that version or a later
# one: its forward clock starts again (engine.EVAL_SOURCE). Versions compare as text ("YYYY-MM-DD.n").
FORWARD_RESTARTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("2026-11-21.1", (
        # read the 5-session price direction (price_chg_5d)
        "AKUM-ASING", "DISTRIBUSI-ASING", "MARKUP", "MARKDOWN", "KSEI-KONFIRM", "KSEI-DIVERGEN", "KSEI2-KONFIRM", "KSEI2-DIVERGEN",
        "TIKET-BESAR-AKUM", "TIKET-KECIL-MARKUP", "BROKER-ASING-AKUM", "BROKER-ASING-DIST",
        # read the certain foreign bounds (and, for BROKER2-ASING-*, the direction too)
        "BROKER2-ASING-AKUM", "BROKER2-ASING-DIST", "BROKER2-DOMISILI-KONFIRM", "BROKER2-DOMISILI-DIVERGEN", "FOREIGN-INST2",
    )),
)


# Tags left out of every verdict (engine.EVAL_SOURCE and risk_eval read no row of them): still computed and stored, so their history does not
# break, but no longer judged anywhere. KSEI-* v1 (audit stage 1 #3, retired 21 Nov 2026): they could read a monthly KSEI file before it was
# published (18.5-24.9% of their rows) and jump when old shares are deposited at KSEI; the KSEI2-* tags replaced them on 7 Nov 2026.
VERDICT_RETIRED: tuple[str, ...] = ("KSEI-INST-AKUM", "KSEI-RITEL-EXIT", "KSEI-KONFIRM", "KSEI-DIVERGEN")


def verdict_retired_sql(column: str = "tag") -> str:
    """SQL condition (no user input) that keeps the retired tags out of a verdict query."""
    return f"{column} NOT IN ({', '.join(repr(t) for t in VERDICT_RETIRED)})" if VERDICT_RETIRED else "TRUE"


def forward_restart_sql(alias: str = "ss") -> str:
    """SQL condition (no user input) that drops forward rows of a restarted tag stamped before its restart version."""
    parts = []
    for version, tags in FORWARD_RESTARTS:
        names = ", ".join(f"'{t}'" for t in tags)
        parts.append(f"NOT ({alias}.tag IN ({names}) AND COALESCE({alias}.ruleset_version, '') < '{version}')")
    return " AND ".join(parts) or "TRUE"

# Modules whose module-level constants are part of the ruleset ("*" = all of them), and the exceptions that are not rules.
_CONSTANT_MODULES: dict[str, tuple[str, ...] | None] = {
    "vg.engine": None,
    "vg.engine.scoring": None,
    "vg.disclosure_rules": None,
    "vg.sources.vektorgauss": ("FOREIGN_BROKERS", "RETAIL_BROKERS", "FOREIGN_DORMANT_FROM"),
}
# Long strings (SQL text) and the like are not thresholds.
_MAX_STR = 120
_NAME = re.compile(r"^_?[A-Z][A-Z0-9_]*$")

# Code that decides tags. (module, function names) - `None` = the whole module.
_CODE: tuple[tuple[str, tuple[str, ...] | None], ...] = (
    ("vg.engine", ("_components", "_classify", "is_wash")),
    ("vg.engine.scoring", None),
    ("vg.disclosure_rules", None),
    ("vg.sources.vektorgauss", ("foreign_bound_cohort",)),
)


def _plain(v: object) -> bool:
    if isinstance(v, bool | int | float | date):
        return True
    if isinstance(v, str):
        return len(v) <= _MAX_STR
    if isinstance(v, tuple | frozenset | list):
        return all(_plain(x) for x in v)
    return False


def _canon(v: object) -> str:
    if isinstance(v, frozenset):
        return "frozenset(" + ",".join(sorted(_canon(x) for x in v)) + ")"
    if isinstance(v, tuple | list):
        return "(" + ",".join(_canon(x) for x in v) + ")"
    if isinstance(v, date):
        return v.isoformat()
    return repr(v)


def constants() -> dict[str, str]:
    """{'module.NAME': canonical value} for every threshold-like constant in the ruleset modules."""
    out: dict[str, str] = {}
    for modname, only in _CONSTANT_MODULES.items():
        mod = importlib.import_module(modname)
        for name, value in vars(mod).items():
            if not _NAME.match(name) or (only is not None and name not in only):
                continue
            if _plain(value):
                out[f"{modname}.{name}"] = _canon(value)
    return out


def normalise_source(src: str) -> str:
    """Source text without comments, trailing blanks and blank lines. Indentation and every statement are kept."""
    comments: list[tuple[int, int, int]] = []        # (row, start col, end col)
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            comments.append((tok.start[0], tok.start[1], tok.end[1]))
    lines = src.split("\n")
    for row, c0, c1 in sorted(comments, reverse=True):
        line = lines[row - 1]
        lines[row - 1] = line[:c0] + line[c1:]
    kept = [ln.rstrip() for ln in lines if ln.strip()]
    return "\n".join(kept)


def _function_source(mod: object, name: str) -> str:
    return inspect.getsource(getattr(mod, name))


def code_sources() -> dict[str, str]:
    """{'module.function' or 'module': normalised source} of the tag-producing code."""
    out: dict[str, str] = {}
    for modname, names in _CODE:
        mod = importlib.import_module(modname)
        if names is None:
            out[modname] = normalise_source(inspect.getsource(mod))
        else:
            for n in names:
                out[f"{modname}.{n}"] = normalise_source(_function_source(mod, n))
    return out


def fingerprint() -> str:
    """sha256 (hex) over the constants and the normalised sources, in a fixed order."""
    h = hashlib.sha256()
    for k, v in sorted(constants().items()):
        h.update(f"C|{k}={v}\n".encode())
    for k, v in sorted(code_sources().items()):
        h.update(f"S|{k}\n{v}\n".encode())
    return h.hexdigest()


@functools.lru_cache(maxsize=1)
def current() -> tuple[str, str]:
    """(version, fingerprint) to store with a captured tag. Computed once per process (the source files do not change while it runs)."""
    return RULESET_VERSION, fingerprint()
