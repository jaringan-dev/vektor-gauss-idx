"""Fetch a Cloudflare-fronted IDX URL through a real (headless) Chrome.

Why: on 14 Dec 2026 IDX's Cloudflare began answering every curl_cffi request, the app's own client included, with a managed
challenge ("Just a moment...", HTTP 403) from the home IP, while a normal Chrome from the same IP got HTTP 200. Tested 15 Dec:
headless Chrome with an empty profile also passes, so no personal profile or cookie is needed. This module is only the fallback
that `idx._idx_get` / `idx.idx_fetch_file` use when curl_cffi is challenged and VG_IDX_BROWSER=1.

Mechanics: start Chrome with a throwaway profile (and VG_IDX_PROXY if set), drive it over the DevTools protocol with the
`websockets` client we already depend on, open one warm-up page of the site, then run `fetch()` inside that page so the request
carries the browser's own TLS, cookies and challenge result. One browser per process; closed at exit or by `close()`.
"""

from __future__ import annotations

import atexit
import base64
import contextlib
import json
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from contextlib import ExitStack
from urllib.parse import urlencode

from ..config import CONFIG

_CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
_CHALLENGE_TITLES = ("just a moment", "attention required")
_WARM_WAIT_SECONDS = 25.0


class BrowserUnavailable(RuntimeError):
    """Chrome is not installed, did not start, or the page never got past the Cloudflare challenge."""


def chrome_proxy_arg(proxy: str) -> str | None:
    """VG_IDX_PROXY (httpx/curl style) -> Chrome's --proxy-server value. Chrome has no `socks5h`; its socks5 already resolves
    names through the proxy. Blank -> None (direct)."""
    proxy = proxy.strip()
    if not proxy:
        return None
    scheme, _, rest = proxy.partition("://")
    return f"{'socks5' if scheme.lower() in ('socks5', 'socks5h') else scheme.lower()}://{rest}"


def find_chrome() -> str:
    if CONFIG.chrome_path:
        path = shutil.which(CONFIG.chrome_path)
        if path:
            return path
        raise BrowserUnavailable(f"VG_CHROME_PATH={CONFIG.chrome_path!r} was not found")
    for name in _CHROME_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    raise BrowserUnavailable("no Chrome/Chromium on PATH (set VG_CHROME_PATH or install google-chrome)")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_FETCH_JS = """(async () => {
  const r = await fetch(%(url)s, {headers: %(headers)s});
  const bytes = new Uint8Array(await r.arrayBuffer());
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return JSON.stringify({status: r.status, ctype: r.headers.get('content-type') || '', b64: btoa(bin)});
})()"""


class Browser:
    """One headless Chrome driven over CDP. Not thread-safe (the collectors are single-threaded)."""

    def __init__(self) -> None:
        self._stack = ExitStack()
        self._proc: subprocess.Popen | None = None
        self._ws = None
        self._msg_id = 0
        self._warm_url: str | None = None

    # -- lifecycle -------------------------------------------------------------------
    def _start(self) -> None:
        if self._ws is not None:
            return
        chrome = find_chrome()
        port = _free_port()
        profile = tempfile.mkdtemp(prefix="vg-chrome-")
        self._stack.callback(shutil.rmtree, profile, ignore_errors=True)
        args = [chrome, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
                "--no-first-run", "--no-default-browser-check", "--disable-gpu", "about:blank"]
        proxy = chrome_proxy_arg(CONFIG.idx_proxy)
        if proxy:
            args.insert(1, f"--proxy-server={proxy}")
        self._proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._stack.callback(self._stop_process)
        page = self._wait_for_page(port)
        from websockets.sync.client import connect  # imported late: only the fallback needs it

        self._ws = self._stack.enter_context(connect(page["webSocketDebuggerUrl"], max_size=None))
        self._call("Page.enable")
        # Headless Chrome announces itself as "HeadlessChrome"; send the plain Chrome string it would send with a window.
        ua = self._eval("navigator.userAgent")
        self._call("Network.setUserAgentOverride", userAgent=ua.replace("HeadlessChrome", "Chrome"))

    def _wait_for_page(self, port: int) -> dict:
        deadline = time.monotonic() + 20
        last = "no response"
        while time.monotonic() < deadline:
            if self._proc is not None and self._proc.poll() is not None:
                raise BrowserUnavailable(f"Chrome exited at start (code {self._proc.returncode})")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2) as resp:
                    for tab in json.load(resp):
                        if tab.get("type") == "page":
                            return tab
            except OSError as exc:
                last = f"{type(exc).__name__}: {exc}"
            time.sleep(0.4)
        raise BrowserUnavailable(f"Chrome did not open its DevTools port in 20 s ({last})")

    def _stop_process(self) -> None:
        if self._proc is None:
            return
        self._proc.terminate()
        try:
            self._proc.wait(10)
        except subprocess.TimeoutExpired:
            self._proc.kill()
        self._proc = None

    def close(self) -> None:
        self._stack.close()
        self._stack = ExitStack()
        self._ws, self._warm_url = None, None

    def forget_warmup(self) -> None:
        """Make the next fetch load the warm-up page again (renews the cookies, like idx.reset_session for curl_cffi)."""
        self._warm_url = None

    # -- CDP ---------------------------------------------------------------------------
    def _call(self, method: str, **params) -> dict:
        self._msg_id += 1
        self._ws.send(json.dumps({"id": self._msg_id, "method": method, "params": params}))
        deadline = time.monotonic() + CONFIG.http_timeout + 30
        while time.monotonic() < deadline:
            msg = json.loads(self._ws.recv(timeout=CONFIG.http_timeout + 30))
            if msg.get("id") == self._msg_id:
                if "error" in msg:
                    raise BrowserUnavailable(f"{method}: {msg['error']}")
                return msg.get("result", {})
        raise BrowserUnavailable(f"{method}: no reply")

    def _eval(self, expression: str, *, await_promise: bool = False):
        res = self._call("Runtime.evaluate", expression=expression, awaitPromise=await_promise, returnByValue=True)
        if "exceptionDetails" in res:
            raise BrowserUnavailable(f"page script failed: {res['exceptionDetails'].get('text')}")
        return res["result"].get("value")

    def _warm(self, warmup_url: str) -> None:
        self._call("Page.navigate", url=warmup_url)
        deadline = time.monotonic() + _WARM_WAIT_SECONDS
        title = ""
        while time.monotonic() < deadline:
            time.sleep(1.0)
            state = self._eval("document.readyState")
            title = (self._eval("document.title") or "").strip()
            if state == "complete" and title and not title.lower().startswith(_CHALLENGE_TITLES):
                self._warm_url = warmup_url
                return
        raise BrowserUnavailable(f"warm-up page never passed Cloudflare in {_WARM_WAIT_SECONDS:.0f} s (title {title!r})")

    # -- public ------------------------------------------------------------------------
    def get(self, warmup_url: str, url: str, params: dict[str, str], headers: dict[str, str]) -> tuple[int, str, bytes]:
        """(status, content-type, body) of GET url?params, run as fetch() inside the page loaded from warmup_url."""
        self._start()
        if self._warm_url != warmup_url:
            self._warm(warmup_url)
        full = f"{url}?{urlencode(params)}" if params else url
        js = _FETCH_JS % {"url": json.dumps(full), "headers": json.dumps(headers)}
        raw = self._eval(js, await_promise=True)
        data = json.loads(raw)
        return data["status"], data["ctype"], base64.b64decode(data["b64"])


_browser: Browser | None = None


def get_browser() -> Browser:
    global _browser
    if _browser is None:
        _browser = Browser()
        atexit.register(close)
    return _browser


def close() -> None:
    global _browser
    if _browser is not None:
        with contextlib.suppress(Exception):
            _browser.close()
        _browser = None


def get(warmup_url: str, url: str, params: dict[str, str], headers: dict[str, str]) -> tuple[int, str, bytes]:
    return get_browser().get(warmup_url, url, params, headers)
