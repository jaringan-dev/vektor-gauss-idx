"""The EOD digest's MARKET SUMMARY (6 Dec 2026, owner's request): six lists from the dashboard's own code plus one broker over half of the
buying, every stock code a link to its page, URL buttons under the message, and a two-line watchlist. No DB, no network."""

from __future__ import annotations

import re
from datetime import date

from vg import digest
from vg.telegram import TelegramSender, _balance, _split
from vg.web.narrative import FORBIDDEN

SITE = "https://vektorgauss.biz.id"
# Word-boundary version of the advice words of test_digest.py (BL-03): a description, never an instruction.
_ADVICE = re.compile(r"\b(BUY|SELL|ADD|REDUCE|AVOID|HOLD|WATCH|SL|AKSI)\b|stop-?loss|\btarget\b|\blots?\b|trailing", re.IGNORECASE)


def _data(**over) -> dict:
    d = {
        "errors": {},
        "px": {"BBCA": (9850.0, 9732.0), "TLKM": (3010.0, 3000.0), "GOTO": (61.0, 62.0), "MBAP": (5000.0, 5000.0), "XYZA": (120.0, 100.0)},
        "bpi": [{"t": "BBCA", "bpi": 0.342, "live": False}, {"t": "TLKM", "bpi": 0.21, "live": True}],
        "n_bpi": 40,
        "agree": [{"t": "TLKM", "agree": 4, "known": 5, "keys": ["bpi5", "buyer", "net", "haka"], "bpi5": 0.18}],
        "n_agree": 1,
        "foreign": {"buy": [{"t": "BBCA", "net": 235.1e9, "share": 0.21}], "sell": [{"t": "GOTO", "net": -12.4e9, "share": -0.08}],
                    "n_buy": 1, "n_sell": 1, "n_sessions": 5},
        "retail": {"sell": [{"t": "BBCA", "net": -47.4e9, "share": -0.06}], "buy": [{"t": "MBAP", "net": 3.05e8, "share": 0.11}],
                   "n_buy": 1, "n_sell": 1, "n_sessions": 15},
        "dominant": {"day": date(2026, 12, 4), "min_value": 1_000_000_000, "n": 12,
                     "rows": [{"t": "XYZA", "code": "YP", "share": 0.63, "crossing": None},
                              {"t": "MBAP", "code": "AK", "share": 0.55, "crossing": "72%"}]},
    }
    d.update(over)
    return d


def _text(d: dict, site: str = SITE) -> str:
    return "\n".join(digest.summary_lines(d, site))


def test_every_section_is_there_with_its_numbers():
    t = _text(_data())
    for title in ("MARKET SUMMARY", "BPI tertinggi", "Tanda akumulasi sepakat", "Asing beli bersih", "Asing jual bersih",
                  "Non-retail flow", "Retail flow", "Satu broker &gt; 50% pembelian"):
        assert title in t, title
    assert "1. " in t and "BPI +34,2 poin" in t and "BPI +21,0 poin (dihitung)" in t       # live score marked
    assert "9.850  +1,2%" in t                                                               # price and change of the session, Indonesian format
    assert "4/5 tanda  ·  BPI 5s +18,0" in t and "pembeli teratas sama" in t
    assert "+235,1B  (21% nilai)" in t and "-12,4B  (8% nilai)" in t
    assert "ritel -47,4B  (6% nilai)" in t and "ritel +305Jt  (11% nilai)" in t
    assert "5 sesi sebelum sesi terakhir" in t and "15 sesi" in t
    assert "YP 63% dari pembelian" in t and "AK 55% dari pembelian  ·  ⚠️ crossing 72%" in t and "sesi 04 Dec" in t


def test_stock_codes_link_to_their_page_and_the_rest_of_the_dominant_list_links_to_the_full_page():
    t = _text(_data())
    assert f'<a href="{SITE}/stock/BBCA"><b>BBCA</b></a>' in t
    assert f'<a href="{SITE}/dominant-broker">+10 saham lain</a>' in t


def test_without_a_site_address_the_text_has_no_links():
    t = _text(_data(), site="")
    assert "<a " not in t and "<b>BBCA</b>" in t and "+10 saham lain" in t


def test_empty_lists_say_so_instead_of_vanishing():
    t = _text(_data(bpi=[], agree=[], foreign={"buy": [], "sell": [], "n_buy": 0, "n_sell": 0, "n_sessions": 5},
                    retail=None, dominant={"day": None, "min_value": 1, "n": 0, "rows": []}))
    assert "belum ada BPI untuk sesi ini" in t and "tidak ada saham hari ini" in t
    assert t.count("tidak ada saham yang lolos batas") == 4 and "tidak ada saham" in t


def test_a_source_that_failed_is_named_not_hidden():
    t = _text(_data(errors={"home": "OperationalError", "dominant": "UndefinedTable"}, bpi=None, agree=None, foreign=None, retail=None,
                    dominant=None))
    assert t.count("tidak bisa dibaca (OperationalError)") == 6        # BPI, agree, foreign x2, retail x2
    assert "tidak bisa dibaca (UndefinedTable)" in t


def test_summary_is_descriptive_and_its_html_pairs_up_when_cut():
    t = _text(_data())
    assert not re.search(r"<(?![a-z/])|(?<![a-z\"/])>", t), "a bare < or > outside a tag: Telegram HTML wants &lt; / &gt;"
    assert not _ADVICE.search(re.sub(r"<[^>]+>", "", t)), _ADVICE.search(t)
    assert not any(w in t.lower() for w in FORBIDDEN)
    pieces = _balance(_split(t * 6, limit=900))
    assert len(pieces) > 1
    for p in pieces:
        assert len(re.findall(r"<a ", p)) == p.count("</a>") and p.count("<b>") == p.count("</b>") and p.count("<i>") == p.count("</i>")


def test_watchlist_stock_is_two_lines_with_a_tag_count_instead_of_the_tag_list():
    out = digest.watch_lines("MYOR", close=1500.0, prev=1510.0, quad="AKUMULASI", cons=4, nff0=-1.1e9, nff1=6.9e8, bkr_net=1.6e9,
                             cr3=0.67, tags={"BROKER-ASING-AKUM", "DOM-RETAIL", "FOREIGN-INST"}, prim=None, held=True, changed=False,
                             site=SITE)
    assert len(out) == 2
    assert out[0].startswith(f'🟢 <a href="{SITE}/stock/MYOR"><b>MYOR</b></a>  1.500  <b>-0,7%</b>  ·  AKUMULASI  ·  asing 4/10  📌')
    assert out[1] == "   asing hari ini -1,1B  ·  1 mgg +690Jt  ·  broker asing +1,6B  ·  CR3 67%  ·  3 tag"
    assert "BROKER-ASING-AKUM" not in "\n".join(out)


def test_watchlist_reading_line_only_when_the_flow_tags_say_something():
    out = digest.watch_lines("TOWR", close=374.0, prev=378.0, quad=None, cons=None, nff0=None, nff1=None, bkr_net=None, cr3=None,
                             tags={"AKUM-ASING"}, prim="AKUM-ASING", held=False, changed=True, site="")
    assert len(out) == 3 and out[2] == "   bacaan data: arus asing masuk bersih" and out[0].endswith("⚡")


def test_buttons_point_at_the_full_pages_and_vanish_without_a_site():
    b = digest.daily_buttons(SITE)
    urls = [u for row in b for _l, u in row]
    assert f"{SITE}/retail-flow" in urls and f"{SITE}/dominant-broker" in urls and f"{SITE}/ranking" in urls
    assert all(u.startswith("https://") for u in urls) and all(len(row) <= 3 for row in b)
    assert digest.daily_buttons("") is None


def test_buttons_ride_on_the_last_piece_only(monkeypatch):
    import httpx

    sent: list[dict] = []

    def post(self, url, json=None, **kw):
        sent.append(json)
        return httpx.Response(200, request=httpx.Request("POST", url), json={"ok": True})

    monkeypatch.setattr(httpx.Client, "post", post)
    long = "\n\n".join("<b>baris</b> " + "x" * 900 for _ in range(10))
    n = TelegramSender(token="1:x", chat_id="42").send(long, buttons=[[("Ranking", f"{SITE}/ranking")]])
    assert n == len(sent) >= 2
    assert all("reply_markup" not in b for b in sent[:-1])
    assert sent[-1]["reply_markup"] == {"inline_keyboard": [[{"text": "Ranking", "url": f"{SITE}/ranking"}]]}
    TelegramSender(token="1:x", chat_id="42").send("tanpa tombol")
    assert "reply_markup" not in sent[-1]


def test_load_summary_reads_the_dashboard_lists_and_keeps_each_failure_apart(monkeypatch):
    """The lists come from web.home / web.dominant (the site's own code); a failing source is named and the others still fill."""
    from vg.web import dominant, home

    def row(t, bpi, liquid=True, agree=None):
        ev = {"agree": agree or 0, "known": 5, "agree_keys": ["bpi5", "net", "haka"][: agree or 0], "state": "agree" if agree else "mixed"}
        return {"ticker": t, "bpi_raw": bpi, "liquid": liquid, "bpi_live": False, "ev": ev, "bpi5d_raw": 0.12}

    rows = [row("AAAA", 0.50, liquid=False), row("BBBB", 0.30), row("CCCC", 0.40, agree=3), row("DDDD", None)]
    view = {"rows": rows, "clusters": {"agree": [rows[2]], "n_agree": 1},
            "foreign": {"buy": [{"ticker": "BBBB", "net": 1e10, "share": 0.1}], "sell": [], "n_buy": 1, "n_sell": 0, "n_sessions": 5},
            "foreign_error": None, "retail": None, "retail_error": "UndefinedTable"}

    class _Cur:
        def execute(self, *a):
            pass

        def fetchall(self):
            return [("BBBB", 100, 98)]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Conn(_Cur):
        def cursor(self):
            return _Cur()

    monkeypatch.setattr(digest, "connect", lambda: _Conn())
    monkeypatch.setattr(home, "load", lambda sd: {"sd": sd})
    monkeypatch.setattr(home, "build_view", lambda raw: view)

    def boom(day):
        raise RuntimeError("no table")

    monkeypatch.setattr(dominant, "load", boom)
    d = digest.load_summary(date(2026, 12, 4))
    assert [r["t"] for r in d["bpi"]] == ["CCCC", "BBBB"]          # liquid only, highest first, no-score rows out
    assert d["agree"][0]["t"] == "CCCC" and d["agree"][0]["agree"] == 3
    assert d["foreign"]["buy"][0] == {"t": "BBBB", "net": 1e10, "share": 0.1}
    assert d["errors"] == {"retail": "UndefinedTable", "dominant": "RuntimeError"} and "retail" not in d and "dominant" not in d
    assert d["px"] == {"BBBB": (100.0, 98.0)}

    monkeypatch.setattr(dominant, "load", lambda day: {"days": [day], "day": day, "rows": [("BBBB", "YP", 6e9, 0), ("BBBB", "AK", 4e9, 1e10)],
                                                       "bars": {"BBBB": (100, 98, 1e10, 0)}})
    d = digest.load_summary(date(2026, 12, 4))
    assert d["dominant"]["rows"] == [{"t": "BBBB", "code": "YP", "share": 0.6, "crossing": None}] and d["dominant"]["n"] == 1
