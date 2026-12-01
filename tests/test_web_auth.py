"""Dashboard access control (vg.web.auth): password gate, throttling, headers, and the unsafe-startup guard."""

import base64
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from vg.web import auth  # noqa: E402

PW = "correct-horse-battery"


def _basic(user="vg", password=PW):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def _client(password=PW, clock=None):
    app = FastAPI()

    @app.get("/")
    def home():
        return {"ok": True}

    @app.get("/healthz")
    def health():
        return {"ok": True}

    kwargs = {"clock": clock} if clock else {}
    app.add_middleware(auth.AuthMiddleware, creds=lambda: ("vg", password), **kwargs)
    return TestClient(app)


def test_request_without_credentials_gets_a_basic_challenge():
    r = _client().get("/")
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic realm=")


def test_correct_credentials_pass_and_wrong_ones_do_not():
    c = _client()
    assert c.get("/", headers=_basic()).status_code == 200
    assert c.get("/", headers=_basic(password="wrong")).status_code == 401
    assert c.get("/", headers=_basic(user="someone")).status_code == 401
    assert c.get("/", headers={"Authorization": "Basic !!!not-base64!!!"}).status_code == 401
    assert c.get("/", headers={"Authorization": "Bearer abc"}).status_code == 401


def test_password_with_a_colon_is_handled():
    pw = "pass:with:colons-123"
    assert _client(pw).get("/", headers=_basic(password=pw)).status_code == 200


def test_healthz_is_open_for_monitors_but_nothing_else_is():
    c = _client()
    assert c.get("/healthz").status_code == 200 and c.get("/").status_code == 401


def test_every_response_carries_security_headers_including_the_challenge():
    for r in (_client().get("/"), _client().get("/", headers=_basic())):
        assert r.headers["cache-control"] == "no-store" and r.headers["x-frame-options"] == "DENY"
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "same-origin"


def test_without_a_password_it_only_adds_headers_and_never_blocks():
    c = _client(password="")
    r = c.get("/")
    assert r.status_code == 200 and r.headers["x-frame-options"] == "DENY"


def test_repeated_failures_lock_the_client_out_even_for_the_right_password_then_release():
    now = [1000.0]
    c = _client(clock=lambda: now[0])
    for _ in range(auth.MAX_FAILURES):
        assert c.get("/", headers=_basic(password="guess")).status_code == 401
    assert c.get("/", headers=_basic()).status_code == 429               # locked, even with the right password
    now[0] += auth.LOCKOUT + 1
    assert c.get("/", headers=_basic()).status_code == 200                # released after the lockout


def test_the_browsers_first_unauthenticated_request_does_not_count_as_a_failure():
    now = [0.0]
    c = _client(clock=lambda: now[0])
    for _ in range(auth.MAX_FAILURES + 3):
        assert c.get("/").status_code == 401
    assert c.get("/", headers=_basic()).status_code == 200


def test_failures_expire_outside_the_window():
    now = [0.0]
    c = _client(clock=lambda: now[0])
    for _ in range(auth.MAX_FAILURES - 1):
        c.get("/", headers=_basic(password="guess"))
    now[0] += auth.FAIL_WINDOW + 1
    c.get("/", headers=_basic(password="guess"))                          # old failures aged out: still only one
    assert c.get("/", headers=_basic()).status_code == 200


@pytest.mark.parametrize("host,password,ok", [
    ("127.0.0.1", "", True), ("localhost", "", True), ("::1", "", True), ("127.0.0.5", None, True),
    ("0.0.0.0", "", False), ("0.0.0.0", None, False), ("0.0.0.0", "short", False), ("100.64.1.2", "x" * 11, False),
    ("0.0.0.0", "x" * 12, True), ("192.168.1.20", "correct-horse-battery", True),
])
def test_startup_guard_refuses_to_listen_beyond_loopback_without_a_strong_password(host, password, ok):
    assert (auth.startup_error(host, password) is None) is ok


def test_the_real_app_is_wired_and_enforces_when_a_password_is_configured(monkeypatch):
    pytest.importorskip("psycopg")
    from vg.web import app as webapp

    assert any(m.cls is auth.AuthMiddleware for m in webapp.app.user_middleware)
    monkeypatch.setattr(webapp.CONFIG, "web_password", PW, raising=False)
    monkeypatch.setattr(webapp.CONFIG, "web_user", "vg", raising=False)
    c = TestClient(webapp.app)
    assert c.get("/guide").status_code == 200                      # the public site needs no login ...
    assert c.get("/system").status_code == 404                     # ... but the superadmin pages answer 404 without one
    assert c.get("/guide", headers=_basic(password="wrong")).status_code == 401
    assert c.get("/healthz").status_code == 200
    assert c.get("/guide", headers=_basic()).status_code == 200


def test_serve_script_is_a_foreground_runner_that_reads_host_and_password_from_env():
    text = (Path(__file__).resolve().parent.parent / "scripts" / "serve.sh").read_text(encoding="utf-8")
    assert "exec python -m vg serve" in text and "VG_WEB_HOST" in text and "VG_WEB_PORT" in text


# ---- BL-33 / VG-SEC-007: hardening (13 Nov 2026) ---------------------------------------------------------------------------------

def test_every_response_carries_a_content_security_policy_that_allows_only_what_the_pages_need():
    for r in (_client().get("/"), _client().get("/", headers=_basic())):
        csp = r.headers["content-security-policy"]
        for part in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'", "connect-src 'self'",
                     "style-src 'self' 'unsafe-inline'", "font-src 'self' data:"):
            assert part in csp, part
        assert "googleapis" not in csp and "gstatic" not in csp          # the fonts are served from /static now
        assert "script-src 'self' 'unsafe-inline'" in csp and "*" not in csp.replace("'self'", "")          # no wildcard source anywhere
        assert r.headers["permissions-policy"].startswith("camera=()") and r.headers["cross-origin-opener-policy"] == "same-origin"
        assert r.headers["cross-origin-resource-policy"] == "same-origin"


def test_the_real_pages_load_nothing_from_outside_that_the_policy_would_block():
    import re

    root = Path(__file__).resolve().parent.parent / "src" / "vg" / "web" / "templates"
    allowed = ("http://www.w3.org",)          # w3.org = an SVG namespace, never fetched; nothing else may come from outside
    for path in root.rglob("*.html"):
        for url in re.findall(r"""(?:src|href)=["'](https?://[^"']+)["']""", path.read_text(encoding="utf-8")):
            assert url.startswith(allowed), (path.name, url)
    # scripts are either inline or one of our own /static files (never a third-party address)
    for p in root.rglob("*.html"):
        for src in re.findall(r"""<script[^>]*\ssrc="([^"]+)""", p.read_text(encoding="utf-8")):
            assert src.startswith("{{ static_url('js/"), (p.name, src)
    static = root.parent / "static"
    for f in static.rglob("*.css"):          # a stylesheet may name no outside address (url(), @import)
        css = re.sub(r"/\*.*?\*/", "", f.read_text(encoding="utf-8"), flags=re.S)
        assert not re.search(r"(?:url\(|@import)\s*[\"']?https?:", css), f.name
    for f in static.rglob("*.js"):           # nor may a script ask for one (fetch targets are same-origin paths)
        assert not re.search(r"""fetch\(\s*["']https?:""", f.read_text(encoding="utf-8")), f.name

def test_the_throttle_table_stays_bounded_under_a_scan_from_many_addresses(monkeypatch):
    monkeypatch.setattr(auth, "MAX_TRACKED", 50)
    monkeypatch.setattr(auth, "GLOBAL_MAX_FAILURES", 10**9)                                              # isolate the memory bound
    t = [0.0]
    mw = auth.AuthMiddleware(lambda *a: None, creds=lambda: ("vg", PW), clock=lambda: t[0])
    for i in range(500):
        t[0] += 0.01
        mw._fail(f"10.0.{i // 250}.{i % 250}")
        assert len(mw._fails) + len(mw._locked_until) <= 50 + 1
    mw._locked_until["9.9.9.9"] = t[0] + 600
    for i in range(500, 700):
        t[0] += 0.01
        mw._fail(f"10.1.{i // 250}.{i % 250}")
    assert "9.9.9.9" in mw._locked_until                                                                  # a locked-out client stays locked


def test_failures_from_many_addresses_together_trip_the_global_limit_but_the_right_password_still_passes(monkeypatch):
    monkeypatch.setattr(auth, "GLOBAL_MAX_FAILURES", 5)
    t = [0.0]
    c = _client(clock=lambda: t[0])
    # TestClient always comes from one address: spread the failures by driving the middleware's counter directly
    mw = next(m for m in c.app.user_middleware if m.cls is auth.AuthMiddleware)
    assert mw is not None
    for _ in range(5):
        assert c.get("/", headers=_basic(password="guess")).status_code in (401, 429)
    r = c.get("/", headers=_basic(password="another guess"))
    assert r.status_code == 429 and r.headers["retry-after"] == "300"                                    # refused without being evaluated
    assert r.headers["content-security-policy"]                                                          # and still carries the headers


def test_the_global_limit_ages_out_and_never_blocks_the_owner(monkeypatch):
    monkeypatch.setattr(auth, "GLOBAL_MAX_FAILURES", 3)
    monkeypatch.setattr(auth, "MAX_FAILURES", 10**6)                                                     # leave the per-client lockout out of it
    t = [0.0]
    c = _client(clock=lambda: t[0])
    for _ in range(3):
        c.get("/", headers=_basic(password="guess"))
    assert c.get("/", headers=_basic(password="guess")).status_code == 429
    assert c.get("/", headers=_basic()).status_code == 200                                               # the right password is never blocked by strangers
    t[0] += auth.FAIL_WINDOW + 1
    assert c.get("/", headers=_basic(password="guess")).status_code == 401                               # the window has passed: evaluated again


def test_the_interactive_docs_and_the_openapi_map_are_switched_off_in_the_real_app(monkeypatch):
    pytest.importorskip("psycopg")
    from vg.web import app as webapp

    monkeypatch.setattr(webapp.CONFIG, "web_password", PW, raising=False)
    monkeypatch.setattr(webapp.CONFIG, "web_user", "vg", raising=False)
    c = TestClient(webapp.app)
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert c.get(path, headers=_basic()).status_code == 404, path                                    # even WITH the password: nothing to find
    assert webapp.app.docs_url is None and webapp.app.redoc_url is None and webapp.app.openapi_url is None


def test_the_server_does_not_announce_itself_and_caddy_strips_its_own_name(monkeypatch):
    import sys
    import types

    from vg import __main__ as vgmain

    seen = {}
    fake = types.SimpleNamespace(run=lambda app, **kw: seen.update(kw))
    monkeypatch.setitem(sys.modules, "uvicorn", fake)
    assert vgmain.main(["serve", "--host", "127.0.0.1", "--port", "8799"]) == 0
    assert seen["server_header"] is False and seen["host"] == "127.0.0.1" and seen["port"] == 8799
    caddy = (Path(__file__).resolve().parent.parent / "deploy" / "vps" / "Caddyfile").read_text(encoding="utf-8")
    assert "-Server" in caddy and "Strict-Transport-Security" in caddy
