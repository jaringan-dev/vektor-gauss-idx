"""Login page: public visitors see the public site, a signed-in superadmin sees everything (vg.web.auth sessions + /login routes)."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("psycopg")

from fastapi.testclient import TestClient  # noqa: E402

from vg.web import app as webapp  # noqa: E402
from vg.web import auth  # noqa: E402

PW = "correct-horse-battery"
FORM = {"origin": "http://testserver", "content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(webapp.CONFIG, "web_public", False)
    monkeypatch.setattr(webapp.CONFIG, "web_password", PW)
    monkeypatch.setattr(webapp.CONFIG, "web_user", "vg")
    monkeypatch.setattr(webapp.CONFIG, "web_secret", "")
    c = TestClient(webapp.app)
    c.get("/guide")                                   # builds the middleware stack
    _reset_throttle()
    yield c
    _reset_throttle()


def _reset_throttle():
    """The app is module-level, so the login throttle would carry one test's failures into the next."""
    mw = webapp.app.middleware_stack
    while mw is not None and not isinstance(mw, auth.AuthMiddleware):
        mw = getattr(mw, "app", None)
    mw._fails.clear(); mw._locked_until.clear(); mw._all_fails.clear()


def _login(c, password=PW, user="vg", nxt="/guide"):
    return c.post("/login", content=f"username={user}&password={password}&next={nxt}", headers=FORM, follow_redirects=False)


def test_session_cookie_roundtrip_expiry_and_forgery():
    t = auth.sign_session("vg", "k", now=1000, ttl=60)
    assert auth.verify_session(t, "vg", "k", 1030)
    assert not auth.verify_session(t, "vg", "k", 1061)              # expired
    assert not auth.verify_session(t, "vg", "other", 1030)          # signed with another key
    assert not auth.verify_session(t, "someone", "k", 1030)         # another user
    assert not auth.verify_session(t[:-1] + ("0" if t[-1] != "0" else "1"), "vg", "k", 1030)
    assert not auth.verify_session("junk", "vg", "k", 1030) and not auth.verify_session(None, "vg", "k", 1030)


def test_public_visitor_sees_no_private_pages_but_gets_a_sign_in_link(client):
    assert client.get("/system").status_code == 404
    html = client.get("/guide").text
    assert 'href="/login"' in html and 'href="/system"' not in html and "Sign out" not in html


def test_login_opens_the_private_pages_and_logout_closes_them(client):
    r = _login(client)
    assert r.status_code == 303 and r.headers["location"] == "/guide"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert client.get("/system").status_code != 404
    assert "Sign out" in client.get("/guide").text
    out = client.post("/logout", headers=FORM, follow_redirects=False)
    assert out.status_code == 303
    assert client.get("/system").status_code == 404


def test_wrong_password_is_refused_without_a_cookie(client):
    r = _login(client, password="nope")
    assert r.status_code == 401 and "set-cookie" not in r.headers and "Wrong username or password" in r.text
    assert client.get("/system").status_code == 404


def test_repeated_failures_lock_the_client_out(client):
    for _ in range(auth.MAX_FAILURES):
        _login(client, password="nope")
    assert _login(client, password="nope").status_code == 429


def test_login_post_needs_a_same_origin_label_and_next_cannot_leave_the_site(client):
    assert client.post("/login", content=f"username=vg&password={PW}", headers={"content-type": FORM["content-type"]}).status_code == 403
    assert _login(client, nxt="//evil.example").headers["location"] == "/"
    assert _login(client, nxt="https://evil.example").headers["location"] == "/"


def test_forged_cookie_is_the_public_visitor(client):
    client.cookies.set(auth.SESSION_COOKIE, "x.9999999999.deadbeef")
    assert client.get("/system").status_code == 404


def test_login_is_disabled_when_the_server_is_forced_public_or_has_no_password(client, monkeypatch):
    monkeypatch.setattr(webapp.CONFIG, "web_public", True)
    assert client.get("/login").status_code == 404
    monkeypatch.setattr(webapp.CONFIG, "web_public", False)
    monkeypatch.setattr(webapp.CONFIG, "web_password", "")
    assert client.get("/login").status_code == 404
    assert client.get("/system").status_code != 404                 # no password = local use: everything visible


def test_holdings_and_watchlist_follow_the_login(client, monkeypatch):
    monkeypatch.setattr(webapp.CONFIG, "holdings", ("BBCA",))
    monkeypatch.setattr(webapp.watchlistmod, "load", lambda: ["TLKM"])
    assert webapp._holdings() == () and webapp._watchlist() == []   # outside a login (also the cache warm-up thread)
    token = auth.IS_ADMIN.set(True)
    try:
        assert webapp._holdings() == ("BBCA",) and webapp._watchlist() == ["TLKM"]
    finally:
        auth.IS_ADMIN.reset(token)
