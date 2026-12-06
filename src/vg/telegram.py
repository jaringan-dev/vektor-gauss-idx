"""Minimal Telegram Bot API sender (sendMessage only).

Every message the app sends is written as Telegram HTML (<b>, <i>, <pre>; text escaped with html.escape), so HTML is the default
parse mode. A long message is cut into several; an HTML tag left open at a cut is closed at the end of that piece and opened again at
the start of the next one (`_balance`), because Telegram rejects a message whose tags do not pair up (HTTP 400).

17 Nov 2026: the weekly eval digest (4,983 characters) was cut inside its <pre> table and rejected on 16 Nov; the change that followed
set the default parse mode to "plain", which is not a Telegram value, so from then on EVERY message was rejected with HTTP 400.
"plain" (or an empty value) now means "no parse mode": the key is left out of the request.
"""

from __future__ import annotations

import re

import httpx

from .config import CONFIG

_LIMIT = 3800  # under Telegram's 4096, leaving room for entities


def _split(text: str, limit: int = _LIMIT) -> list[str]:
    if len(text) <= limit:
        return [text]
    out, buf = [], ""
    for para in text.split("\n\n"):
        block = (buf + "\n\n" + para) if buf else para
        if len(block) <= limit:
            buf = block
            continue
        if buf:
            out.append(buf)
        # a single paragraph over the limit — hard-split on lines
        buf = ""
        for line in para.split("\n"):
            if len(buf) + len(line) + 1 > limit:
                out.append(buf)
                buf = line
            else:
                buf = (buf + "\n" + line) if buf else line
    if buf:
        out.append(buf)
    return out


_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*)([^>]*)>")


def _balance(chunks: list[str]) -> list[str]:
    """Each piece closes the HTML tags still open at its end and reopens them (same attributes, e.g. <a href>) at the start of the next."""
    out, carry = [], []                       # carry: the opening tags (full text) still open after the previous piece
    for chunk in chunks:
        stack = list(carry)
        for m in _TAG.finditer(chunk):
            if m.group(1):
                for i in range(len(stack) - 1, -1, -1):          # close the innermost tag of that name
                    if _TAG.match(stack[i]).group(2).lower() == m.group(2).lower():
                        del stack[i]
                        break
            else:
                stack.append(m.group(0))
        closing = "".join(f"</{_TAG.match(t).group(2)}>" for t in reversed(stack))
        out.append("".join(carry) + chunk + closing)
        carry = stack
    return out


class TelegramError(RuntimeError):
    """A Telegram send failed. The message carries the HTTP status or the exception class ONLY.

    The request URL is https://api.telegram.org/bot<TOKEN>/sendMessage, and httpx puts that URL in the text of its errors; every caller
    prints `type(exc).__name__: exc`, so the bot token landed in eod.log (audit BL-07 / VG-SEC-005). Never chain the original error either.
    """


class TelegramSender:
    def __init__(self, token: str | None = None, chat_id: str | None = None) -> None:
        self.token = token or CONFIG.telegram_bot_token
        self.chat_id = chat_id or CONFIG.telegram_chat_id

    @property
    def configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, text: str, parse_mode: str | None = "HTML", silent: bool = False,
             buttons: list[list[tuple[str, str]]] | None = None) -> int:
        """Send `text` (cut into pieces when long). `buttons`: rows of (label, https URL), drawn as URL buttons under the LAST piece,
        so they sit at the end of the message; opening one needs no bot process (Telegram opens the link itself)."""
        if not self.configured:
            raise RuntimeError(
                "VG_TELEGRAM_BOT_TOKEN / VG_TELEGRAM_CHAT_ID not set — use --dry-run to preview"
            )
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        html_mode = (parse_mode or "").upper() == "HTML"
        chunks = _balance(_split(text)) if html_mode else _split(text)
        mode = parse_mode if parse_mode and parse_mode.lower() != "plain" else None     # "plain" = no parse mode (not a Telegram value)
        with httpx.Client(timeout=CONFIG.http_timeout) as client:
            for i, chunk in enumerate(chunks):
                try:
                    body = {"chat_id": self.chat_id, "text": chunk, "disable_web_page_preview": True, "disable_notification": silent}
                    if mode:
                        body["parse_mode"] = mode
                    if buttons and i == len(chunks) - 1:
                        body["reply_markup"] = {"inline_keyboard": [[{"text": t, "url": u} for t, u in row] for row in buttons]}
                    resp = client.post(url, json=body)
                    resp.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    raise TelegramError(f"Telegram sendMessage failed: HTTP {exc.response.status_code}") from None
                except httpx.HTTPError as exc:
                    raise TelegramError(f"Telegram sendMessage failed: {type(exc).__name__}") from None
        return len(chunks)
