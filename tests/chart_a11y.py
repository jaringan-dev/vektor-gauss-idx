"""Shared check for the interactive-chart host (`<div class="lwc">`) on a rendered page (27 Nov 2026 WCAG audit, 1.1.1).

CSS hides the SVG fallback once the chart is drawn, so the canvas must point (aria-describedby) at the `<desc>` of that SVG, which has to exist on the
same page exactly once, and say something (dates, range, last value), or a screen reader loses the data summary.
"""
from __future__ import annotations

import re


def assert_host_names_an_svg_description(html: str, host: str) -> str:
    ref = re.search(r'aria-describedby="([^"]+)"', host)
    assert ref, host
    found = re.findall(rf'<desc id="{re.escape(ref.group(1))}">(.*?)</desc>', html, re.DOTALL)
    assert len(found) == 1 and len(found[0].strip()) > 20, (ref.group(1), found)
    return found[0]
