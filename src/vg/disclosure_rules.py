"""Which ownership-filing rows are NOT a market buy or sell (shared by the engine's v2 insider tags and the stock page).

Found 8 Nov 2026 (Stockbit shows the filing's purpose, "Tujuan"; VG's v1 tags ignored it): 6-8% of `disclosure_holdings` rows change
a holding without anyone buying or selling in the market: shares placed in or taken back from a repo (financing), a pledge executed by
the lender, a gift, a move inside the same group, options exercised. v1 tags (INSIDER-/SUBSTANTIAL-AKUM/DIST) counted them as
accumulation / distribution; the v2 tags skip them. v1 stays frozen (its forward test keeps running unchanged).

Pure; matched on the free-text purpose and the transaction type, lower-cased. Deliberately NOT excluded: buyback programmes (the
issuer really buys in the market), "trading", "investasi", "divestasi".
"""

from __future__ import annotations

import re

# (reason shown on the page, pattern on purpose + transaction type)
_RULES: tuple[tuple[str, re.Pattern], ...] = (
    ("repo / financing", re.compile(r"\brepo\b|reverse repo|repurchase|gadai|jaminan|pinjam(an)? saham|margin call")),
    ("pledge executed", re.compile(r"eksekusi")),
    ("gift / inheritance", re.compile(r"hibah|warisan|waris\b")),
    ("internal group transfer", re.compile(r"restrukturisasi|penyederhanaan struktur|kelompok usaha|reorganisasi|internal grup|inbreng")),
    ("options exercised", re.compile(r"\bm?esop\b|exercise|pelaksanaan")),
)


def non_market_reason(purpose: str | None, transaction_type: str | None = None) -> str | None:
    """A short reason when the row is not a market buy/sell, else None."""
    text = f"{purpose or ''} | {transaction_type or ''}".lower()
    for reason, pat in _RULES:
        if pat.search(text):
            return reason
    return None


def row_direction(direction: str | None, shares_before, shares_after) -> str | None:
    """'akum' | 'dist' | None for a market row: the parsed transaction direction first, the header's before/after as fallback."""
    if direction == "buy":
        return "akum"
    if direction == "sell":
        return "dist"
    if shares_before is not None and shares_after is not None:
        if shares_after > shares_before:
            return "akum"
        if shares_after < shares_before:
            return "dist"
    return None
