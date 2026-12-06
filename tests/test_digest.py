"""Offline tests for digest / telegram formatting (no DB, no network)."""

from __future__ import annotations

import ast
import re
from datetime import date
from pathlib import Path

from vg import digest
from vg.telegram import _split


def test_split_short():
    assert _split("hello") == ["hello"]


def test_split_on_blank_lines():
    para = "x" * 2000
    chunks = _split(f"{para}\n\n{para}\n\n{para}", limit=2500)
    assert len(chunks) == 3
    assert all(len(c) <= 2500 for c in chunks)


def test_split_hard_split_long_paragraph():
    lines = "\n".join("line" + str(i) for i in range(2000))
    chunks = _split(lines, limit=500)
    assert len(chunks) > 1
    assert all(len(c) <= 500 for c in chunks)


def test_idr():
    assert digest._idr(45_200_000_000) == "+45,2B"
    assert digest._idr(-1_300_000_000_000) == "-1,3T"
    assert digest._idr(None) == "n/a"


def test_pct():
    assert digest._pct(0.003) == "+0,3%"
    assert digest._pct(-0.052, 2) == "-5,20%"
    assert digest._pct(None) == "n/a"


def test_price_indonesian_thousands():
    assert digest._price(3390) == "3.390"
    assert digest._price(10650) == "10.650"


def test_primary_tag_priority():
    assert digest._primary({"AKUM-ASING", "CROSSING-TINGGI"}) == "AKUM-ASING"
    assert digest._primary({"MARKUP", "MARKDOWN"}) == "MARKUP"
    assert digest._primary({"CROSSING-TINGGI"}) is None


def test_annot_markers():
    assert digest._annot("KSEI-KONFIRM") == "✅ KSEI-KONFIRM"
    assert digest._annot("KSEI-DIVERGEN") == "⚠️ KSEI-DIVERGEN"
    assert digest._annot("CROSSING-TINGGI") == "⚠️ CROSSING-TINGGI"
    assert digest._annot("LAPOR-KEPEMILIKAN-RAMAI") == "LAPOR-KEPEMILIKAN-RAMAI"


def test_hr_is_balanced_bold():
    out = digest._hr("WATCHLIST")
    assert out.startswith("<b>") and out.endswith("</b>") and "WATCHLIST" in out


def test_weekly_eval_empty(monkeypatch):
    monkeypatch.setattr(digest.CONFIG, "forward_since", None)
    monkeypatch.setattr(digest.engine, "eval_tags", lambda since=None: [])
    out = digest.build_weekly_eval()
    assert "EVAL MINGGUAN" in out
    assert "Belum ada" in out


def test_reading_describes_the_flow_and_stays_quiet_otherwise():
    assert digest._reading("AKUM-ASING", set()) == "bacaan data: arus asing masuk bersih"
    assert digest._reading("MARKUP", set()) == "bacaan data: harga naik bersama arus asing"
    assert digest._reading("DISTRIBUSI-ASING", set()) == "bacaan data: arus asing keluar bersih"
    assert digest._reading("MARKDOWN", set()) == "bacaan data: harga turun bersama arus asing keluar"
    assert digest._reading(None, {"KSEI-DIVERGEN"}) == "bacaan data: arus harian dan kepemilikan KSEI bertentangan"
    assert digest._reading(None, set()) is None


# Words that turn a description into an instruction or a trade plan (audit BL-03).
# 6 Dec 2026: this line held raw backspace characters (0x08) where `\b` was meant, so it never matched anything and the scan below
# could not fail. Word boundaries keep "WATCHLIST" / "Watchlist" (a section name) and "sell" inside a word out of it.
_ADVICE = re.compile(r"\b(BUY|SELL|ADD|REDUCE|AVOID|HOLD|WATCH|SL|AKSI)\b|stop-?loss|\btarget\b|\blots?\b|trailing", re.IGNORECASE)
# Dictionary keys of the dashboard's flow boxes (web.foreignflow / web.retailflow: "buy" / "sell" sides). The digest reads them, never prints
# them: the printed labels are "Asing beli bersih" / "Asing jual bersih" (test_digest_summary checks the rendered text).
_DATA_KEYS = {"buy", "sell"}


def test_no_reading_contains_advice_words():
    for prim in (None, "AKUM-ASING", "MARKUP", "DISTRIBUSI-ASING", "MARKDOWN"):
        for tags in (set(), {"KSEI-DIVERGEN"}):
            text = digest._reading(prim, tags) or ""
            assert not _ADVICE.search(text), (prim, tags, text)


def test_digest_module_has_no_trade_call_machinery_and_no_advice_strings():
    """Regression guard for BL-03: the digest must never again build BUY/SELL/stop-loss/target/lot text. Every non-docstring string
    constant in digest.py (f-string parts included) is scanned, and the old helpers must be gone."""
    assert not hasattr(digest, "_trade_line") and not hasattr(digest, "_action") and not hasattr(digest, "calc")
    tree = ast.parse(Path(digest.__file__).read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
    bad = [n.value for n in ast.walk(tree)
           if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings and n.value not in _DATA_KEYS
           and _ADVICE.search(n.value)]
    assert bad == [], bad


def _fake_stats(tag="AKUM-ASING", n=63):
    return [
        {"tag": tag, "n": n, "avg_h5": 0.018, "edge_h1": 0.001,
         "edge_h5": 0.007, "edge_h10": 0.011, "hit_rate": 0.58, "univ_hit_rate": 0.40,
         "n_liquid": 40, "edge_h5_liquid": 0.009, "hit_rate_liquid": 0.55},
    ]


def test_weekly_eval_table(monkeypatch):
    monkeypatch.setattr(digest.CONFIG, "forward_since", None)
    monkeypatch.setattr(digest.engine, "eval_tags", lambda since=None: _fake_stats())
    monkeypatch.setattr(digest.paper, "report", lambda since=None: [])
    out = digest.build_weekly_eval()
    assert "<pre>" in out and "AKUM-ASING" in out
    assert "63" in out
    assert out.count("<pre>") == 1        # in-sample only, no forward block, no paper trades


def test_weekly_eval_paper_trading_section(monkeypatch):
    monkeypatch.setattr(digest.CONFIG, "forward_since", None)
    monkeypatch.setattr(digest.engine, "eval_tags", lambda since=None: _fake_stats())
    fake_paper = [{
        "tag": "FLOAT-ASING-PADAT", "n_open": 2, "n_win": 5, "n_loss": 3, "n_timeout": 1,
        "avg_r_resolved": 0.8, "avg_r_timeout": 0.1, "win_rate": 5 / 8,
    }]
    monkeypatch.setattr(digest.paper, "report", lambda since=None: fake_paper)
    out = digest.build_weekly_eval()
    assert "PAPER TRADING" in out
    assert "FLOAT-ASING-PADAT" in out and out.count("<pre>") == 2   # eval table + paper table


def test_weekly_eval_forward_block(monkeypatch):
    monkeypatch.setattr(digest.CONFIG, "forward_since", date(2026, 9, 4))
    monkeypatch.setattr(digest.paper, "report", lambda since=None: [])
    seen = []

    def fake(since=None):
        seen.append(since)
        return _fake_stats("FLOAT-ASING-PADAT", 12)

    monkeypatch.setattr(digest.engine, "eval_tags", fake)
    out = digest.build_weekly_eval()
    assert seen == [None, date(2026, 9, 4)]          # in-sample call, then forward call
    assert "in-sample" in out and "forward (sejak 2026-09-04)" in out
    assert out.count("BRUTO, sebelum biaya</b>") == 2 and "Semua angka tabel BRUTO (sebelum biaya)" in out and "SETELAH biaya" in out   # the table is gross: said above both tables and in the footnote
    assert out.count("<pre>") == 2
