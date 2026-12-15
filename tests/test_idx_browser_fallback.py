"""Offline tests for the headless-Chrome fallback used when IDX's Cloudflare challenges curl_cffi (no network, no Chrome)."""

from __future__ import annotations

import pytest

from vg.config import CONFIG
from vg.sources import browser_fetch, idx

CHALLENGE = (403, "text/html; charset=UTF-8", b"<html><title>Just a moment...</title></html>")
JSON_OK = (200, "application/json", b'{"draw":0,"recordsTotal":1,"data":[{"StockCode":"AADI"}]}')
PARAMS = {"length": "1", "start": "0"}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(idx, "_browser_preferred", False)
    monkeypatch.setattr(idx.time, "sleep", lambda s: None)  # the retry back-off
    monkeypatch.setattr(idx, "_fetch_curl_cffi", None)  # replaced per test; never hit the network by accident


def _wire(monkeypatch, *, curl, browser, enabled=True):
    calls = {"curl": 0, "browser": 0}

    def fake_curl(*a, **kw):
        calls["curl"] += 1
        return curl

    def fake_browser(warmup_url, url, params, headers):
        calls["browser"] += 1
        calls["browser_headers"] = headers
        if isinstance(browser, Exception):
            raise browser
        return browser

    monkeypatch.setattr(idx, "curl_requests", object())  # selects the curl_cffi code path
    monkeypatch.setattr(idx, "_fetch_curl_cffi", fake_curl)
    monkeypatch.setattr(browser_fetch, "get", fake_browser)
    monkeypatch.setattr(CONFIG, "idx_browser", enabled)
    return calls


def test_challenge_falls_back_to_browser_and_returns_its_body(monkeypatch):
    calls = _wire(monkeypatch, curl=CHALLENGE, browser=JSON_OK)
    body = idx._idx_get("https://www.idx.co.id", idx._STOCK_PATH, PARAMS, max_retries=3)
    assert body == JSON_OK[2]
    assert calls["curl"] == 1 and calls["browser"] == 1  # no extra curl 403s once the challenge is seen
    # fetch() inside a page sets User-Agent/Referer itself; only the safe headers are passed on
    assert set(calls["browser_headers"]) <= {"Accept", "Accept-Language", "X-Requested-With"}


def test_after_one_browser_success_later_calls_skip_curl(monkeypatch):
    calls = _wire(monkeypatch, curl=CHALLENGE, browser=JSON_OK)
    idx._idx_get("https://www.idx.co.id", idx._STOCK_PATH, PARAMS)
    idx._idx_get("https://www.idx.co.id", idx._STOCK_PATH, PARAMS)
    assert calls["curl"] == 1 and calls["browser"] == 2


def test_disabled_by_default_keeps_the_old_behaviour(monkeypatch):
    calls = _wire(monkeypatch, curl=CHALLENGE, browser=JSON_OK, enabled=False)
    with pytest.raises(idx.IdxAccessBlocked):
        idx._idx_get("https://www.idx.co.id", idx._STOCK_PATH, PARAMS, max_retries=2)
    assert calls["browser"] == 0 and calls["curl"] == 2


def test_browser_failure_is_reported_in_the_error_not_swallowed(monkeypatch):
    _wire(monkeypatch, curl=CHALLENGE, browser=browser_fetch.BrowserUnavailable("no Chrome/Chromium on PATH"))
    with pytest.raises(idx.IdxAccessBlocked) as err:
        idx._idx_get("https://www.idx.co.id", idx._STOCK_PATH, PARAMS, max_retries=2)
    msg = str(err.value)
    assert "HTTP 403" in msg and "browser: BrowserUnavailable: no Chrome/Chromium on PATH" in msg


def test_browser_that_is_challenged_too_does_not_become_preferred(monkeypatch):
    _wire(monkeypatch, curl=CHALLENGE, browser=CHALLENGE)
    with pytest.raises(idx.IdxAccessBlocked):
        idx._idx_get("https://www.idx.co.id", idx._STOCK_PATH, PARAMS, max_retries=1)
    assert idx._browser_preferred is False


def test_announcement_pdf_also_falls_back(monkeypatch):
    pdf = (200, "application/pdf", b"%PDF-1.7 fake")
    calls = _wire(monkeypatch, curl=CHALLENGE, browser=pdf)
    url = "https://www.idx.co.id/StaticData/NewsAndAnnouncement/ANNOUNCEMENTSTOCK/From_EREG/x.pdf"
    assert idx.idx_fetch_file(url, max_retries=1) == pdf[2]
    assert calls["browser"] == 1


@pytest.mark.parametrize("given, expected", [
    ("", None),
    ("socks5h://127.0.0.1:1080", "socks5://127.0.0.1:1080"),  # Chrome has no socks5h; socks5 already resolves via the proxy
    ("socks5://127.0.0.1:1080", "socks5://127.0.0.1:1080"),
    ("http://proxy:3128", "http://proxy:3128"),
])
def test_chrome_proxy_arg_from_vg_idx_proxy(given, expected):
    assert browser_fetch.chrome_proxy_arg(given) == expected


def test_find_chrome_reports_a_missing_binary(monkeypatch):
    monkeypatch.setattr(CONFIG, "chrome_path", "")
    monkeypatch.setattr(browser_fetch.shutil, "which", lambda name: None)
    with pytest.raises(browser_fetch.BrowserUnavailable, match="no Chrome/Chromium"):
        browser_fetch.find_chrome()
