"""Shared check for the filter-chip rows (`<p class="chips">` of `<a class="fchip">` links), run on a rendered page (27 Nov 2026 WCAG audit).

A chip is a link, so it is not a toggle button: `aria-pressed` is not valid on it (4.1.2); the active one is `aria-current="true"` (as the
sidebar's current page is `aria-current="page"`). And `aria-label` on a bare `<p>` is ignored by screen readers, so the row is a `role="group"`.
"""
from __future__ import annotations

import re

_ROW = re.compile(r'<p class="chips[^"]*"([^>]*)>(.*?)</p>', re.DOTALL)
_CHIP = re.compile(r'<a class="(fchip[^"]*)"([^>]*)>')


def assert_chip_rows_are_accessible(html: str, *, rows: int, labels: tuple[str, ...] = ()) -> int:
    """Check every chip row of `html`; return how many chips are on (the page must have at least one that is announced as current)."""
    found = _ROW.findall(html)
    assert len(found) == rows, f"expected {rows} chip rows, found {len(found)}"
    on_total = 0
    for row_attrs, body in found:
        assert 'role="group"' in row_attrs and "aria-label=" in row_attrs, row_attrs
        for cls, attrs in _CHIP.findall(body):
            assert "aria-pressed" not in attrs, (cls, attrs)
            is_on = "on" in cls.split()
            assert ('aria-current="true"' in attrs) == is_on, (cls, attrs)
            on_total += is_on
    for label in labels:
        assert f'aria-label="{label}"' in html, label
    assert "aria-pressed" not in "".join(m.group(0) for m in re.finditer(r'<a [^>]*class="fchip[^>]*>', html)), "a chip link still carries aria-pressed"
    return on_total
