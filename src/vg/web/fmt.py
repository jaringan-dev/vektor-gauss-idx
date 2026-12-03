"""Number formatting shared by the dashboard pages and the plain-language summaries (English UI, comma thousands,
dot decimals). Money magnitudes use T / B / M (trillion / billion / million rupiah), which matches how Indonesian
market data is usually abbreviated (T / B / Jt)."""

from __future__ import annotations

import re


def signed(v: float, dp: int = 2) -> str:
    """A number with its sign, '+1.23' / '-1.23', but a value that rounds to zero is printed bare: '0.00', never '-0.00' (a tiny
    negative value) or '+0.00' (it reads as a rise when nothing moved)."""
    s = f"{v:+.{dp}f}"
    return s[1:] if float(s) == 0 else s


def pct(x: float | None, dp: int = 2) -> str:
    """Signed percent: +1.23%; zero (after rounding) is 0.00%."""
    return f"{signed(x * 100, dp)}%" if x is not None else "n/a"


def pct_plain(x: float | None, dp: int = 1) -> str:
    """Unsigned percent: 12.3%."""
    return f"{x * 100:.{dp}f}%" if x is not None else "n/a"


def signcls(x: float | None) -> str:
    return "" if x is None else ("pos" if x >= 0 else "neg")


def cell(x: float | None, dp: int = 2) -> dict:
    """A numeric cell: formatted text + a sign class for green/red (never colour-only — a +/− sign is always printed)."""
    return {"t": pct(x, dp), "c": signcls(x)}


def hit(x: float | None) -> str:
    return f"{x * 100:.0f}%" if x is not None else "-"


def price(v) -> str:
    return f"{float(v):,.0f}" if v is not None else "?"


def idr(x: float | None) -> str:
    """Rupiah magnitude with sign: +486.6B, -24.4B, +45M."""
    if x is None:
        return "n/a"
    a = abs(x)
    if a >= 1e12:
        return f"{signed(x / 1e12, 1)}T"
    if a >= 1e9:
        return f"{signed(x / 1e9, 1)}B"
    if a >= 1e6:
        return f"{signed(x / 1e6, 0)}M"
    return signed(x, 0)


def money_words(x: float | None) -> str:
    """Unsigned rupiah in words, for sentences: 'Rp24.4 billion'."""
    if x is None:
        return "an unknown amount"
    a = abs(x)
    if a >= 1e12:
        return f"Rp{a / 1e12:.1f} trillion"
    if a >= 1e9:
        return f"Rp{a / 1e9:.1f} billion"
    if a >= 1e6:
        return f"Rp{a / 1e6:.0f} million"
    return f"Rp{a:,.0f}"


_PLAIN_NUMBER = re.compile(r"\d[\d.,]*")


CORP_TYPE_WORDS = {"cash_dividend": "Cash dividend", "stock_dividend": "Stock dividend", "rights": "Rights issue", "merger": "Merger",
                   "share_count_change": "Share count change", "stock_split": "Stock split", "reverse_split": "Reverse split", "warrant": "Warrant"}


def corp_type_word(ca_type) -> str:
    """Reader-facing name of a corporate-action type (the stored code is snake_case)."""
    return CORP_TYPE_WORDS.get(ca_type, str(ca_type).replace("_", " ").capitalize())


def corp_detail(ca_type: str, exercise_ratio: str | None, proceed_ratio: str | None) -> str:
    """The detail cell of a corporate-action row. KSEI gives a cash dividend as a bare number in the proceed column (BBCA interim
    2026: "55", instrument IDR), so a plain number on a cash dividend is shown as rupiah per share; anything else (ratios such as
    "5 : 1") is shown as KSEI wrote it."""
    detail = (proceed_ratio or exercise_ratio or "").strip()
    if ca_type == "cash_dividend" and _PLAIN_NUMBER.fullmatch(detail):
        if float(detail.replace(",", "")) == 0:  # KSEI lists some dividends with 0 (AADI/ADRO ex Dec 2026): not a dividend of Rp 0
            return "No rupiah amount in the schedule"
        return f"Rp {detail} per share"        # the unit spells out that the point is a decimal point, not a thousands separator
    return detail
