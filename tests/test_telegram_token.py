"""The Telegram bot token must never reach a log (audit BL-07 / VG-SEC-005).

The request URL is https://api.telegram.org/bot<TOKEN>/sendMessage and httpx writes that URL into the text of its errors. Every caller prints
`type(exc).__name__: exc` (eod.log), so a failed send used to put the token in the log. TelegramSender.send now raises TelegramError with the
HTTP status or the exception class only, and does not chain the original error.
"""

from __future__ import annotations

import httpx
import pytest

from vg import telegram as telegram_module
from vg.telegram import TelegramError, TelegramSender

TOKEN = "123456789:AAH-secret-token-value_xyz"


def _sender() -> TelegramSender:
    return TelegramSender(token=TOKEN, chat_id="42")


def _assert_clean(exc: BaseException) -> None:
    text = f"{type(exc).__name__}: {exc}"
    assert TOKEN not in text and "AAH-secret" not in text and "api.telegram.org" not in text and "/bot" not in text
    assert exc.__cause__ is None and exc.__suppress_context__      # the original error (which carries the URL) is not chained


def test_http_error_status_is_reported_without_the_url(monkeypatch):
    def post(self, url, **kw):
        return httpx.Response(400, request=httpx.Request("POST", url), json={"ok": False})

    monkeypatch.setattr(httpx.Client, "post", post)
    with pytest.raises(TelegramError) as ei:
        _sender().send("hello")
    assert "HTTP 400" in str(ei.value)
    _assert_clean(ei.value)


def test_transport_error_is_reported_by_class_only(monkeypatch):
    def post(self, url, **kw):
        raise httpx.ConnectError(f"cannot reach {url}")

    monkeypatch.setattr(httpx.Client, "post", post)
    with pytest.raises(TelegramError) as ei:
        _sender().send("hello")
    assert "ConnectError" in str(ei.value)
    _assert_clean(ei.value)


def test_a_successful_send_returns_the_chunk_count(monkeypatch):
    def post(self, url, **kw):
        return httpx.Response(200, request=httpx.Request("POST", url), json={"ok": True})

    monkeypatch.setattr(httpx.Client, "post", post)
    assert _sender().send("hello") == 1


def test_unconfigured_sender_does_not_mention_a_token_value(monkeypatch):
    # TelegramSender(token="") falls back to CONFIG; on a machine whose .env has real credentials the sender would then be configured and this
    # test would SEND a real message (it did on the VPS, 12 Nov 2026). Blank the fallback so the test can never reach the network.
    monkeypatch.setattr(telegram_module.CONFIG, "telegram_bot_token", "")
    monkeypatch.setattr(telegram_module.CONFIG, "telegram_chat_id", "")
    with pytest.raises(RuntimeError) as ei:
        TelegramSender(token="", chat_id="").send("x")
    assert TOKEN not in str(ei.value)
