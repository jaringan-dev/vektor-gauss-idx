"""Telegram messages are HTML, and a long one is cut into pieces whose tags still pair up (17 Nov 2026).

16 Nov: the weekly eval digest was cut inside its <pre> table (one piece with an unclosed <pre>, the next with a stray </pre>) and
Telegram answered HTTP 400. The change that followed set parse_mode="plain", which is not a Telegram value, so every message failed.
"""

from __future__ import annotations

import re

import httpx

from vg.telegram import _LIMIT, TelegramSender, _balance, _split

_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*)[^>]*>")


def _paired(piece: str) -> bool:
    stack = []
    for m in _TAG.finditer(piece):
        if m.group(1):
            if not stack or stack[-1] != m.group(2):
                return False
            stack.pop()
        else:
            stack.append(m.group(2))
    return not stack


def _weekly_like() -> str:
    """Header, a <pre> table far longer than one piece, then an <i> note: the shape of `vg digest --weekly`."""
    rows = "\n".join(f"TAG-{i:03d}            306   +0,30%  38%  38%    234   +1,37%" for i in range(120))
    return ("<b>━━━━━  WEEKLY EVAL  ━━━━━</b>\nForward test, 5 sessions\n\n"
            f"<pre>TAG                    n     edge  hit1 hit2  moved\n{rows}</pre>\n\n"
            '<i>Informational — see <a href="https://vektorgauss.biz.id/track-record">track record</a>.</i>')


def test_a_long_message_is_cut_into_pieces_whose_tags_pair_up():
    text = _weekly_like()
    raw = _split(text)
    assert len(raw) >= 2 and not all(_paired(p) for p in raw)            # the old cut breaks the <pre> table (the 16 Nov failure)
    pieces = _balance(raw)
    assert len(pieces) == len(raw) and all(_paired(p) for p in pieces)
    assert all(len(p) <= 4096 for p in pieces) and _LIMIT < 4096
    cuts = [i for i in range(len(pieces) - 1) if pieces[i].endswith("</pre>") and pieces[i + 1].startswith("<pre>")]
    assert cuts and not raw[cuts[0]].endswith("</pre>")                   # closed at the cut, reopened in the next piece
    assert "\n".join(re.sub(r"</?pre>", "", p) for p in pieces).count("TAG-") == 120   # no row lost


def test_reopened_tags_keep_their_attributes_and_nesting():
    long_line = "x" * 50
    body = "\n".join(long_line for _ in range(200))
    text = f'<b>head</b>\n\n<a href="https://example.org/a"><i>{body}</i></a>'
    pieces = _balance(_split(text, limit=1000))
    assert all(_paired(p) for p in pieces)
    cuts = [i for i in range(len(pieces) - 1)
            if pieces[i].endswith("</i></a>") and pieces[i + 1].startswith('<a href="https://example.org/a"><i>')]
    assert len(cuts) >= 2                                                    # the long link body spans several pieces


def test_a_short_message_is_untouched():
    assert _balance(_split("<b>ok</b> fine")) == ["<b>ok</b> fine"]


def _capture(monkeypatch) -> list[dict]:
    sent: list[dict] = []

    def post(self, url, json=None, **kw):
        sent.append(json)
        return httpx.Response(200, request=httpx.Request("POST", url), json={"ok": True})

    monkeypatch.setattr(httpx.Client, "post", post)
    return sent


def test_html_is_the_default_parse_mode_and_plain_means_none(monkeypatch):
    sent = _capture(monkeypatch)
    s = TelegramSender(token="1:x", chat_id="42")
    s.send("<b>status</b>")
    s.send("no markup", parse_mode="plain")
    s.send("no markup either", parse_mode=None)
    assert sent[0]["parse_mode"] == "HTML"
    assert "parse_mode" not in sent[1] and "parse_mode" not in sent[2]      # Telegram has no "plain": the key is left out


def test_a_long_html_send_posts_balanced_pieces(monkeypatch):
    sent = _capture(monkeypatch)
    n = TelegramSender(token="1:x", chat_id="42").send(_weekly_like(), silent=True)
    assert n == len(sent) >= 2 and all(_paired(b["text"]) for b in sent) and all(b["disable_notification"] for b in sent)
