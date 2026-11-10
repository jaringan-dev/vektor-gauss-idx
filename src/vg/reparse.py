"""Re-parse the raw archive (`vg reparse`): proof that what we keep can be used again, with zero feed calls.

The raw archive (`artifacts.py`, table `raw_artifacts`) keeps the exact bytes of every API response so research never depends on
asking the feed again (user directive 10 Nov 2026; the feed's quota shrinks ≈ 6 Dec 2026). An archive nobody ever reads back is a
hope, so this command reads it back: for each archived response of a source it

  1. checks the file is there and still has the sha256 recorded when it was stored,
  2. parses it with TODAY's parser,
  3. compares the result with the rows in the database that came from exactly those bytes (`raw_sha`).

Read-only: it never writes. A parser fix can later use the same loop to rebuild a table from the archive instead of the feed.

Outcome per file: match / differ (rows disagree: an old parser or a hand edit) / not_stored (the collector deliberately kept no
rows, e.g. an incomplete full table or a stale day) / missing / corrupt (sha256 changed) / unparsable.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .db import connect
from .sources.vektorgauss import VgBrokerSummarySource

ROOT = Path(__file__).resolve().parents[2]            # the checkout: raw_artifacts.path is stored relative to it

# source -> (table, how its rows are matched to the archive). Both broker tables carry raw_sha since 10 Nov / early Nov 2026.
SOURCES = {
    "vektorgauss": "broker_flows",
    "vektorgauss_full": "broker_flows_full",
}
_EXAMPLES = 5


@dataclass
class Report:
    source: str
    files: int = 0
    outcomes: Counter = field(default_factory=Counter)
    examples: dict = field(default_factory=dict)       # outcome -> a few "TICKER date: detail" lines

    def note(self, outcome: str, line: str | None = None) -> None:
        self.outcomes[outcome] += 1
        if line and outcome != "match":
            self.examples.setdefault(outcome, [])
            if len(self.examples[outcome]) < _EXAMPLES:
                self.examples[outcome].append(line)

    def text(self) -> str:
        parts = ", ".join(f"{k} {v:,}" for k, v in self.outcomes.most_common())
        out = [f"{self.source}: {self.files:,} archived responses -> {parts or 'nothing to check'}"]
        for k, lines in self.examples.items():
            out += [f"  {k}: {ln}" for ln in lines]
        return "\n".join(out)

    @property
    def ok(self) -> bool:
        return not any(self.outcomes.get(k) for k in ("differ", "missing", "corrupt", "unparsable"))


def _resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


def parsed_rows(raw: bytes) -> dict[str, tuple]:
    """broker_code -> (buy_val, sell_val, buy_vol, sell_vol), rounded so NUMERIC vs Decimal never differ by representation."""
    return {r.broker_code: _key(r.buy_val, r.sell_val, r.buy_vol, r.sell_vol) for r in VgBrokerSummarySource._parse(raw)}


def _key(*vals) -> tuple:
    return tuple(None if v is None else round(float(v), 2) for v in vals)


def compare(archived: dict[str, tuple], stored: dict[str, tuple], full: bool) -> tuple[str, str]:
    """(outcome, detail). The full table must equal the parse exactly. The top-20 table keeps a SUBSET of what the response lists
    (the net buyers it stores), so every stored broker must appear in the parse with the same numbers."""
    if not stored:
        return "not_stored", f"{len(archived)} brokers in the file, none in the table"
    wrong = sorted(b for b, v in stored.items() if archived.get(b) != v)
    extra = sorted(set(archived) - set(stored)) if full else []
    if wrong or extra:
        return "differ", f"{len(wrong)} brokers disagree {wrong[:3]}" + (f", {len(extra)} not in table {extra[:3]}" if extra else "")
    return "match", ""


def verify(source: str, since: date | None = None, until: date | None = None, limit: int | None = None) -> Report:
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}; known: {', '.join(SOURCES)}")
    table, full = SOURCES[source], source == "vektorgauss_full"
    rep = Report(source)
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT logical_date, path, sha256 FROM raw_artifacts WHERE source = %s "
            "AND (%s::date IS NULL OR logical_date >= %s) AND (%s::date IS NULL OR logical_date <= %s) "
            "ORDER BY logical_date, path" + (" LIMIT %s" % int(limit) if limit else ""),
            (source, since, since, until, until),
        )
        arts = cur.fetchall()
        for day, path, sha in arts:
            rep.files += 1
            f = _resolve(path)
            ticker = f.parent.name                     # immutable layout: <source>/<TICKER>/<sha16>.json
            where = f"{ticker} {day}"
            if not f.is_file():
                rep.note("missing", f"{where}: {path}")
                continue
            raw = f.read_bytes()
            if hashlib.sha256(raw).hexdigest() != sha:
                rep.note("corrupt", f"{where}: {path}")
                continue
            try:
                archived = parsed_rows(raw)
            except Exception as exc:  # noqa: BLE001
                rep.note("unparsable", f"{where}: {type(exc).__name__}: {exc}"[:160])
                continue
            cur.execute(f"SELECT broker_code, buy_val, sell_val, buy_vol, sell_vol FROM {table} "  # noqa: S608 - table from SOURCES
                        "WHERE raw_sha = %s AND ticker = %s AND session_date = %s", (sha, ticker, day))
            stored = {b: _key(bv, sv, bvo, svo) for b, bv, sv, bvo, svo in cur.fetchall()}
            outcome, detail = compare(archived, stored, full)
            rep.note(outcome, f"{where}: {detail}" if detail else None)
    return rep
