"""Access control for the dashboard (RENCANA-UI-UX §3.6 / checklist I3): HTTP Basic auth + security headers.

Since 1 Dec 2026 the web app runs the middleware in `soft` mode: nobody is challenged. The public site is open, and the superadmin signs in
at /login (signed session cookie, see `sign_session`) or sends Basic credentials (scripts) to see the private pages. The text below
describes the strict mode, still used when `soft` is off.

The dashboard shows a personal watchlist and holdings, so it must never be reachable without a password once it listens
on anything other than the local machine. Rules:

  * `vg serve --host <non-loopback>` REFUSES to start unless VG_WEB_PASSWORD is set and long enough (`startup_error`);
  * with a password set, every request (except /healthz) needs HTTP Basic credentials; comparisons are constant-time;
  * repeated failures from one client address are throttled (HTTP 429) so a password cannot be guessed at speed;
  * all responses carry no-store / no-sniff / no-frame headers, a Content-Security-Policy, and `Referrer-Policy: same-origin` (nothing is
    leaked to another site, but a browser can still label a form post from this dashboard with its own address, which the watchlist forms
    check; `no-referrer` made it send `Origin: null` for every post, so the dashboard could not tell its own forms from a stranger's);
  * the throttle is bounded in memory (MAX_TRACKED clients) and has a GLOBAL limit: when failures from all addresses together pass
    GLOBAL_MAX_FAILURES in FAIL_WINDOW, wrong credentials are refused outright (429) without being evaluated, so a guess spread over many
    addresses is slowed too; correct credentials always pass that global limit (the owner is never locked out by strangers).
  (Audit stage: BL-33 / VG-SEC-007, 13 Nov 2026.)

Basic auth sends the password in every request, so it must travel over an encrypted path (Tailscale/WireGuard, or HTTPS
from a tunnel). The setup guide (PHONE-ACCESS.md) says so, and recommends the encrypted route first.
"""

from __future__ import annotations

import base64
import binascii
import contextvars
import hashlib
import hmac
import time
from collections import defaultdict, deque
from collections.abc import Callable

MIN_PASSWORD_LEN = 12
EXEMPT_PATHS = frozenset({"/healthz"})
MAX_FAILURES = 8          # failures allowed per client within FAIL_WINDOW before it is locked out
FAIL_WINDOW = 300.0       # seconds
LOCKOUT = 600.0           # seconds
SESSION_COOKIE = "vg_session"
SESSION_TTL = 12 * 3600   # seconds a login lasts
MAX_TRACKED = 5000        # clients remembered at once (the table used to grow without bound under a scan from many addresses)
GLOBAL_MAX_FAILURES = 120  # failures from ALL clients together within FAIL_WINDOW before wrong credentials are refused outright

# The dashboard serves its own HTML, stylesheets, scripts and fonts (/static) and loads nothing from outside. 'unsafe-inline' stays only
# for the few small inline snippets (theme flash guard, the glossary JSON) and for style="" attributes.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "font-src 'self' data:; img-src 'self' data:; connect-src 'self'; object-src 'none'; "
       "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")

_SECURITY_HEADERS = [
    (b"cache-control", b"no-store"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
    (b"content-security-policy", CSP.encode()),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
]


def is_loopback(host: str) -> bool:
    h = (host or "").strip().lower()
    return h in ("localhost", "::1", "[::1]") or h.startswith("127.")


def startup_error(host: str, password: str | None) -> str | None:
    """A message when serving on `host` with this password would be unsafe, else None."""
    if is_loopback(host):
        return None
    if not password:
        return (f"Refusing to listen on {host}: set VG_WEB_PASSWORD (at least {MIN_PASSWORD_LEN} characters) in .env first. "
                "The dashboard shows your watchlist and holdings and must not be open without a password.")
    if len(password) < MIN_PASSWORD_LEN:
        return f"VG_WEB_PASSWORD is too short ({len(password)} characters); use at least {MIN_PASSWORD_LEN}."
    return None


def _parse_basic(header: str | None) -> tuple[str, str] | None:
    if not header or not header.lower().startswith("basic "):
        return None
    try:
        raw = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    user, sep, password = raw.partition(":")
    return (user, password) if sep else None


def check_credentials(header: str | None, user: str, password: str) -> bool:
    """Constant-time comparison of both parts (no early exit on the first mismatch)."""
    got = _parse_basic(header)
    if got is None:
        return False
    ok_user = hmac.compare_digest(got[0].encode(), user.encode())
    ok_pass = hmac.compare_digest(got[1].encode(), password.encode())
    return ok_user and ok_pass


# ---- login sessions (halaman /login) -------------------------------------------------------------------------------------------
# The cookie is `<base64url user>.<expiry epoch>.<hex HMAC-SHA256>`. Nothing is stored on the server: changing the signing key
# (VG_WEB_SECRET, or the password when no secret is set) ends every session at once.

IS_ADMIN: contextvars.ContextVar[bool] = contextvars.ContextVar("vg_is_admin", default=False)


def _sig(key: str, payload: str) -> str:
    return hmac.new(key.encode(), payload.encode(), hashlib.sha256).hexdigest()


def sign_session(user: str, key: str, now: float, ttl: int = SESSION_TTL) -> str:
    payload = f"{base64.urlsafe_b64encode(user.encode()).decode().rstrip('=')}.{int(now + ttl)}"          # no "=": it would get the cookie quoted
    return f"{payload}.{_sig(key, payload)}"


def verify_session(token: str | None, user: str, key: str, now: float) -> bool:
    """True only for an unexpired cookie signed with `key` for exactly this user. Constant-time on the signature."""
    if not token or not key:
        return False
    payload, _, sig = token.rpartition(".")
    if not payload or not hmac.compare_digest(sig.encode(), _sig(key, payload).encode()):
        return False
    name, _, expiry = payload.partition(".")
    try:
        if base64.urlsafe_b64decode((name + "=" * (-len(name) % 4)).encode()).decode() != user or int(expiry) <= now:
            return False
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    return True


def _cookie_value(headers, name: str) -> str | None:
    for k, v in headers:
        if k == b"cookie":
            for part in v.decode("latin-1").split(";"):
                n, _, val = part.strip().partition("=")
                if n == name:
                    return val.strip('"')
    return None


def check_login(user_in: str, password_in: str, user: str, password: str) -> bool:
    """The login form's check: both parts compared in constant time, and a server without a password never lets anyone in."""
    if not password:
        return False
    ok_user = hmac.compare_digest(user_in.encode(), user.encode())
    ok_pass = hmac.compare_digest(password_in.encode(), password.encode())
    return ok_user and ok_pass


class AuthMiddleware:
    """ASGI middleware. `creds()` is read per request, so configuration changes (and tests) take effect immediately.
    No password configured -> only the security headers are added (loopback-only use)."""

    def __init__(self, app, creds: Callable[[], tuple[str, str]], clock: Callable[[], float] = time.monotonic,
                 soft: bool = False, secret: Callable[[], str] | None = None, wall: Callable[[], float] = time.time):
        """`soft=True` is the site with a login page: nobody is challenged. A request is an administrator when it carries a valid
        session cookie (or correct Basic credentials, for scripts); everything else simply continues as the public visitor.
        `secret()` is the key the session cookie is signed with (default: the password)."""
        self.app = app
        self.creds = creds
        self.clock = clock
        self.soft = soft
        self.secret = secret
        self.wall = wall
        self._fails: dict[str, deque] = defaultdict(deque)
        self._locked_until: dict[str, float] = {}
        self._all_fails: deque = deque()                 # the time of every failure, from any client

    # -- throttle ---------------------------------------------------------------------------------------------
    def _locked(self, who: str) -> bool:
        until = self._locked_until.get(who)
        if until is None:
            return False
        if self.clock() >= until:
            del self._locked_until[who]
            self._fails.pop(who, None)
            return False
        return True

    def _fail(self, who: str) -> None:
        now = self.clock()
        q = self._fails[who]
        q.append(now)
        while q and now - q[0] > FAIL_WINDOW:
            q.popleft()
        if len(q) >= MAX_FAILURES:
            self._locked_until[who] = now + LOCKOUT
        self._all_fails.append(now)
        self._trim_global(now)
        if len(self._fails) + len(self._locked_until) > MAX_TRACKED:
            self._prune(now)

    def _trim_global(self, now: float) -> None:
        while self._all_fails and now - self._all_fails[0] > FAIL_WINDOW:
            self._all_fails.popleft()

    def _global_limit_hit(self) -> bool:
        self._trim_global(self.clock())
        return len(self._all_fails) >= GLOBAL_MAX_FAILURES

    def _prune(self, now: float) -> None:
        """Forget what no longer matters, then the oldest clients if that is not enough: memory stays bounded whatever the scan."""
        for who in [w for w, until in self._locked_until.items() if now >= until]:
            del self._locked_until[who]
        for who in [w for w, q in self._fails.items() if not q or now - q[-1] > FAIL_WINDOW]:
            self._fails.pop(who, None)
        extra = len(self._fails) + len(self._locked_until) - MAX_TRACKED
        if extra > 0:
            for who in sorted(self._fails, key=lambda w: self._fails[w][-1] if self._fails[w] else 0)[:extra]:
                if who not in self._locked_until:                  # a client that is locked out stays locked
                    self._fails.pop(who, None)

    # -- used by the /login route (the same throttle as a wrong Basic password) ----------------------------------------------
    def locked(self, who: str) -> bool:
        return self._locked(who) or self._global_limit_hit()

    def failed(self, who: str) -> None:
        self._fail(who)

    def succeeded(self, who: str) -> None:
        self._fails.pop(who, None)

    def session_cookie(self, user: str) -> str:
        return sign_session(user, self._key(), self.wall())

    def _key(self) -> str:
        return (self.secret() if self.secret else "") or self.creds()[1]

    # -- ASGI -------------------------------------------------------------------------------------------------
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message = dict(message)
                have = {k.lower() for k, _ in message.get("headers", [])}
                # A response that sets its own Cache-Control (the /static files, /api/suggest) keeps it; every other one is no-store.
                message["headers"] = list(message.get("headers", [])) + [h for h in _SECURITY_HEADERS if h[0] not in have]
            await send(message)

        user, password = self.creds()
        if self.soft:
            await self._soft(scope, receive, send_with_headers, user, password)
            return
        if not password or scope.get("path") in EXEMPT_PATHS:
            await self.app(scope, receive, send_with_headers)
            return

        who = (scope.get("client") or ("unknown", 0))[0]
        if self._locked(who):
            await self._respond(send_with_headers, 429, b"Too many failed attempts. Try again later.", [(b"retry-after", b"600")])
            return
        header = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"authorization"), None)
        if check_credentials(header, user, password):
            self._fails.pop(who, None)
            await self.app(scope, receive, send_with_headers)
            return
        if header is not None:                     # a missing header is just the browser's first, unauthenticated request
            if self._global_limit_hit():             # too many wrong guesses from everywhere: refuse without evaluating more of them
                await self._respond(send_with_headers, 429, b"Too many failed attempts. Try again later.", [(b"retry-after", b"300")])
                return
            self._fail(who)
        await self._respond(send_with_headers, 401, b"Authentication required.",
                            [(b"www-authenticate", b'Basic realm="Vektor Gauss", charset="UTF-8"')])

    async def _soft(self, scope, receive, send, user: str, password: str) -> None:
        scope["vg_auth"] = self
        headers = scope.get("headers", [])
        admin = False
        if password:
            who = (scope.get("client") or ("unknown", 0))[0]
            header = next((v.decode("latin-1") for k, v in headers if k == b"authorization"), None)
            if header is not None:                                     # a script: wrong Basic credentials are refused, as before
                if self._locked(who) or (self._global_limit_hit() and not check_credentials(header, user, password)):
                    await self._respond(send, 429, b"Too many failed attempts. Try again later.", [(b"retry-after", b"600")])
                    return
                if not check_credentials(header, user, password):
                    self._fail(who)
                    await self._respond(send, 401, b"Authentication required.",
                                        [(b"www-authenticate", b'Basic realm="Vektor Gauss", charset="UTF-8"')])
                    return
                admin = True
            else:
                admin = verify_session(_cookie_value(headers, SESSION_COOKIE), user, self._key(), self.wall())
        token = IS_ADMIN.set(admin)
        try:
            await self.app(scope, receive, send)
        finally:
            IS_ADMIN.reset(token)

    @staticmethod
    async def _respond(send, status: int, body: bytes, extra: list) -> None:
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(body)).encode())] + extra})
        await send({"type": "http.response.body", "body": body})
