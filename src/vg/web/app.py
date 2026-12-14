"""Local superadmin dashboard — Layar 3: forward-test / gate tracker.

RENCANA-UI-UX §3.4. A thin, read-only FastAPI layer over `engine.eval_tags()`:
no new methodology, no writes. Single-operator; `vg serve` binds to 127.0.0.1
(§3.6). The forward-test table rendered here is the same component reused later
as the public "Rapor Publik" (§4.2), once the gate is cleared.
"""

from __future__ import annotations

import json
import re
import threading
from contextlib import asynccontextmanager
import hashlib
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import engine, foreign20_research, group_research, research, retail_research, risk, risk_eval, zones_research
from .. import status as sysstatus
from ..config import CONFIG
from ..db import connect
from . import charts, coverage as cov
from . import edge, eodlog, freshness, fmt, glossary, home as homemod, groups as groupsmod, indices as indicesmod, listing, market as marketmod, movers as moversmod, riskview, rotation as rotmod, runlog, tradingcal, upcoming as upcomingmod, watchlist as watchlistmod
from . import balance as balancemod, chartapi, inventory as inventorymod, lbreprogress, runtrade as runtrademod, retailflow as retailflowmod, seasonal as seasonalmod, stalker as stalkermod, tape as tapemod
from . import txchart as txchartmod
from . import techchart as techchartmod
from . import combined_tests as combinedmod
from . import dominant as dominantmod
from . import insider as insidermod
from . import ranking as rankingmod
from . import auth
from .auth import AuthMiddleware
from . import status as gate
from . import pattern as patternmod
from . import stock as stockmod
from . import suggest as suggestmod
from .cache import TTLCache

_TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
glossary.install(_TEMPLATES.env)

# Stylesheets, scripts and the two web fonts are served from static/ (same origin, so the CSP needs nothing from outside).
# static_url() appends a short content hash, so a changed file gets a new address and the old one can be cached for a year.
_STATIC_DIR = Path(__file__).parent / "static"
_STATIC_HASH: dict[str, tuple[tuple[int, int], str]] = {}


def static_url(rel: str) -> str:
    f = _STATIC_DIR / rel
    try:
        st = f.stat()
    except OSError:
        return f"/static/{rel}"
    key = (st.st_mtime_ns, st.st_size)
    hit = _STATIC_HASH.get(rel)
    if hit is None or hit[0] != key:
        hit = (key, hashlib.sha256(f.read_bytes()).hexdigest()[:10])
        _STATIC_HASH[rel] = hit
    return f"/static/{rel}?v={hit[1]}"


class _Static(StaticFiles):
    """StaticFiles + Cache-Control: an address with ?v=<hash> (and every font) never changes, so the browser keeps it for a year;
    anything else is revalidated on each use (ETag). `private` because the whole site sits behind the login."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            versioned = path.startswith("fonts/") or "v" in parse_qs(scope.get("query_string", b"").decode("latin-1"))
            resp.headers["Cache-Control"] = "private, max-age=31536000, immutable" if versioned else "private, no-cache"
        return resp


_TEMPLATES.env.globals["static_url"] = static_url
_TEMPLATES.env.globals["public_mode"] = lambda: _is_public()
_TEMPLATES.env.globals["login_enabled"] = lambda: bool(CONFIG.web_password) and not CONFIG.web_public
_TEMPLATES.env.globals["is_admin"] = lambda: bool(CONFIG.web_password) and not _is_public()
from .. import hsc as _hsc  # noqa: E402

_TEMPLATES.env.globals["hsc_info"] = _hsc.info   # the HSC risk badge next to every ticker link (cached official list)
# Popover data for the explain-in-place cards; `</` is escaped so it can never close the <script> tag early.
_GLOSSARY_JSON = json.dumps(glossary.popover_data(), ensure_ascii=False).replace("</", "<\\/")

# Sidebar (A1). `key` must equal the `active_page` each route passes to its template.
_NAV = [
    {"title": "Overview", "items": [
        {"key": "home", "label": "Screener", "href": "/", "icon": "📊", "desc": "Every stock with a pattern or a broker score this session, with filters"},
        {"key": "market", "label": "Market", "href": "/market", "icon": "🏛️", "desc": "The latest session: your watchlist, foreign money of the session, filings, halts, HSC and corporate actions"},
    ]},
    {"title": "Patterns", "items": [
        {"key": "tracker", "label": "Track record", "href": "/track-record", "icon": "📈", "desc": "How each pattern did afterwards, before and after the forward clock"},
        {"key": "risk", "label": "Stop & target test", "href": "/risk-test", "icon": "🎯", "desc": "What fixed stop and target rules would have returned after costs"},
        {"key": "research", "label": "Is the edge real?", "href": "/research", "icon": "🧪", "desc": "Each pattern tested against similar stocks, sectors, momentum and costs"},
    ]},
    {"title": "Stocks", "items": [
        {"key": "screener", "label": "Foreign-flow screener", "href": "/screener", "icon": "🔍", "desc": "Stocks sorted by foreign buying or selling over a day or a week"},
        {"key": "movers", "label": "Top movers", "href": "/movers", "icon": "🚀", "desc": "Biggest gainers, losers, value, volume and trade count of a session"},
        {"key": "ranking", "label": "Top rankings", "href": "/ranking", "icon": "🏆", "desc": "Leaders of every ranking side by side"},
        {"key": "runtrade", "label": "Running trade", "href": "/running-trade", "icon": "⚡", "desc": "Trades minute by minute and the large trades of the session"},
        {"key": "rotation", "label": "Sector rotation", "href": "/rotation", "icon": "🔄", "desc": "Which sectors gained strength against the index and which lost it"},
        {"key": "indices", "label": "Indices", "href": "/indices", "icon": "📉", "desc": "Every IDX index with its 1-day to year-to-date change"},
        {"key": "groups", "label": "Business groups", "href": "/groups", "icon": "🏢", "desc": "Listed companies of the large business groups (hand-kept list)"},
    ]},
    {"title": "Analysis", "items": [
        {"key": "balance", "label": "Balance position", "href": "/balance", "icon": "🧮", "desc": "Who holds each stock by month, from KSEI ownership data"},
        {"key": "seasonality", "label": "Seasonality", "href": "/seasonality", "icon": "🗓️", "desc": "How a stock or the index did by weekday and by month"},
        {"key": "stalker", "label": "Broker stalker", "href": "/stalker", "icon": "🕵️", "desc": "What one broker bought and sold, stock by stock"},
        {"key": "dominant", "label": "One broker over half", "href": "/dominant-broker", "icon": "⚖️",
         "desc": "Stocks where one broker bought, or sold, more than half of the session's traded value"},
        {"key": "inventory", "label": "Broker inventory", "href": "/inventory", "icon": "📦", "desc": "The running net position of the top brokers in one stock"},
        {"key": "txchart", "label": "Transaction chart", "href": "/transaction-chart", "icon": "📊", "desc": "The running net of foreign, retail and institution brokers in one stock"},
        {"key": "technical", "label": "Technical × transactions", "href": "/technical", "icon": "📈",
         "desc": "Moving averages, Bollinger band and RSI of one stock next to its foreign flow and BPI, and how complete its data is"},
        {"key": "retail_flow", "label": "Retail flow", "href": "/retail-flow", "icon": "👥", "desc": "Where retail-app brokers bought or sold over 15 sessions"},
        {"key": "insider", "label": "Insider filings", "href": "/insider", "icon": "🧾", "desc": "Ownership changes reported by directors, commissioners and 5%+ holders, every stock"},
    ]},
    {"title": "Data", "items": [
        {"key": "calendar", "label": "Exchange calendar", "href": "/calendar", "icon": "📅", "desc": "Trading days, holidays and the sessions on record"},
        {"key": "health", "label": "System health", "href": "/health", "icon": "⚙️", "desc": "Is every collection running, how fresh is the data, quota and disk"},
        {"key": "coverage", "label": "Coverage & gaps", "href": "/coverage", "icon": "🗺️", "desc": "Which days and stocks have data and where it is missing"},
    ]},
    {"title": "Help", "items": [
        {"key": "guide", "label": "Guide & glossary", "href": "/guide", "icon": "📖", "desc": "Every term and pattern explained in plain words"},
    ]},
]

# Top bar: the four main sections. It links the canonical addresses (`/track-record`, `/health`); `/eval` and `/system` still serve
# the same pages (aliases, not redirects) so old bookmarks keep working. The stock link opens a sample stock; the page highlights it
# for every /stock/... address.
_TOP_NAV = [
    {"key": "screener", "label": "Screener", "href": "/"},
    {"key": "stock", "label": "Stock Detail", "href": "/stock/BBCA"},
    {"key": "eval", "label": "Signal Evaluator", "href": "/track-record"},
    {"key": "system", "label": "System Monitor", "href": "/health"},
]
# active_page (the sidebar key) -> top-bar section. A route can override it with ctx["section"] (the stock page does).
_SECTION = {"home": "screener", "screener": "screener", "movers": "screener", "ranking": "screener", "runtrade": "screener",
            "rotation": "screener", "calendar": "screener", "indices": "screener", "market": "screener", "groups": "screener",
            "balance": "stock", "seasonality": "stock", "stalker": "stock", "dominant": "stock", "inventory": "stock", "txchart": "stock", "technical": "stock", "insider": "stock",
            "tracker": "eval", "risk": "eval", "research": "eval", "health": "system", "coverage": "system"}


def _top_nav(ctx: dict) -> list[dict]:
    section = ctx.get("section") or _SECTION.get(ctx.get("active_page", ""))
    return [{**it, "active": it["key"] == section} for it in _TOP_NAV]


# Coverage heatmap (F1): per-day row counts for 4 sources; cheap but not free, so 2 minutes.
_COVERAGE_CACHE = TTLCache(ttl_seconds=120, serve_stale=True)
_COVERAGE_WINDOWS = (30, 60, 120, 250)

# FreshnessStrip (A2): four small queries, checked at most once a minute across all pages.
_STRIP_CACHE = TTLCache(ttl_seconds=60)


def _strip_ctx() -> dict:
    """Context for the global freshness strip. A failure is shown AS a red strip — never hidden,
    and never allowed to break the page it decorates."""
    try:
        items, wall, _hit = _STRIP_CACHE.get_or_compute(
            ("strip", date.today()), lambda: freshness.build_strip(freshness.load_inputs())
        )
        return {
            "items": [i.as_dict() for i in items],
            "level": freshness.worst(i.level for i in items),
            "checked_at": datetime.fromtimestamp(wall).strftime("%H:%M"),
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001
        return {"items": [], "level": freshness.BAD, "checked_at": None,
                "error": f"{type(exc).__name__}: {exc}"}


def _is_public() -> bool:
    """True when THIS request is the public visitor: the server is forced public (VG_WEB_PUBLIC=1), or a password is set and the request
    carries no valid login. With no password (local use only) everything is visible. Outside a request (the cache warm-up thread) there
    is no login, so a server with a password warms the public view."""
    if CONFIG.web_public:
        return True
    return bool(CONFIG.web_password) and not auth.IS_ADMIN.get()


def _render(name: str, ctx: dict, status_code: int = 200) -> HTMLResponse:
    """Render a page inside the shell. Renders manually + wraps in HTMLResponse: avoids depending on
    the TemplateResponse positional signature, which changed across Starlette versions."""
    ctx["nav_groups"] = _NAV if not _is_public() else [
        {**g, "items": [i for i in g["items"] if i["href"] not in _PRIVATE_PATHS]} for g in _NAV]
    ctx["top_nav"] = [t for t in _top_nav(ctx) if not (_is_public() and t["href"] in _PRIVATE_PATHS)]
    ctx["strip"] = _strip_ctx()
    ctx["glossary_json"] = _GLOSSARY_JSON
    return HTMLResponse(_TEMPLATES.get_template(name).render(ctx), status_code=status_code)

def _holdings() -> tuple[str, ...]:
    """The owner's positions; never shown in public mode (VG_WEB_PUBLIC=1)."""
    return () if _is_public() else tuple(CONFIG.holdings)


def _watchlist() -> list[str]:
    """The user's own watchlist. A failed read is an empty list here (the /market panel reports it); it never breaks the page it decorates.
    Public mode shows no personal list."""
    if _is_public():
        return []
    try:
        return watchlistmod.load()
    except Exception:  # noqa: BLE001
        return []


# Tag-eval tables are slow (in-sample ≈ 2.9s) but only change after `vg compute` /
# `vg backfill-outcomes`. 30-minute TTL, invalidated early by _eval_version() (which moves
# whenever outcomes are rewritten); the page always prints when the numbers were computed,
# so the cache is never hidden (B1).
_EVAL_CACHE = TTLCache(ttl_seconds=1800, serve_stale=True)


def _warm_cache() -> None:
    """Fill the tracker cache in the background at startup so the first visit is not the slow one."""
    try:
        _cached_view_rows(None)
        if CONFIG.forward_since:
            _cached_view_rows(CONFIG.forward_since)
    except Exception:  # noqa: BLE001 — DB down at startup: the first real request shows the error panel
        pass
    _strip_ctx()  # never raises; primes the freshness cache


WARM_EVERY = 240.0      # seconds between background refreshes of the slow pages


def _warm_pages() -> None:
    """Build the slow pages' data (tracker, broker list, coverage) so no visitor is the one who pays for it. Each call goes through the same
    caches the routes use, and those are stale-while-revalidate, so calling this often only starts a rebuild when something has expired."""
    for page in (forward_tracker, stalker, coverage, system_health):
        try:
            page()
        except Exception:  # noqa: BLE001 — a page that fails here fails for its visitor too, and shows its own error panel
            pass


def _warm_loop(stop: threading.Event) -> None:
    _warm_cache()
    _warm_pages()
    while not stop.wait(WARM_EVERY):
        _warm_pages()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    stop = threading.Event()
    threading.Thread(target=_warm_loop, args=(stop,), daemon=True, name="vg-cache-warm").start()
    try:
        yield
    finally:
        stop.set()


# /docs, /redoc and /openapi.json are switched off: behind the login they only hand a stranger who guessed the password a map of every route
# (audit BL-33 / VG-SEC-007).
app = FastAPI(title="Vektor Gauss — Superadmin", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# Password gate + security headers. Credentials are read per request; with no VG_WEB_PASSWORD only the headers apply.
# Pages that stay private in public mode (VG_WEB_PUBLIC=1): server health and the edge research. They answer 404 and leave the menus.
_PRIVATE_PATHS = frozenset({"/health", "/system", "/research", "/coverage", "/coverage/missing"})


@app.middleware("http")
async def _hide_private_pages(request: Request, call_next):
    if _is_public() and request.url.path.rstrip("/") in _PRIVATE_PATHS:
        return PlainTextResponse("Not found.", status_code=404)
    return await call_next(request)


app.add_middleware(AuthMiddleware, creds=lambda: (CONFIG.web_user, "" if CONFIG.web_public else CONFIG.web_password),
                   soft=True, secret=lambda: CONFIG.web_secret)
app.mount("/static", _Static(directory=str(_STATIC_DIR)), name="static")
app.include_router(chartapi.router)             # /api/chart/... JSON for the interactive charts (chartapi.py)
chartapi.data_version = lambda: _data_version()   # looked up at call time, so the charts follow the same token as the pages


# Formatting lives in fmt.py (shared with the plain-language summaries); short aliases keep the call sites readable.
_pct, _cell, _hit, _price, _idr, _signcls = fmt.pct, fmt.cell, fmt.hit, fmt.price, fmt.idr, fmt.signcls
_TREND = {"up": "↑", "down": "↓", "flat": "→", "nodata": "?"}


def _eval_version() -> tuple:
    """Cheap change token for the eval tables: `market_breadth2` is tiny (~1.6k rows) and is
    rebuilt by every `vg backfill-outcomes2`, so its newest computed_at + row count moves
    exactly when the underlying (v2) outcomes do."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(computed_at), count(*) FROM market_breadth2")
        ts, n = cur.fetchone()
    return (str(ts), n)


def _data_version() -> int | None:
    """Change token for the pages that show the evening run's rows (24 Nov 2026): every collect/compute step of eod.sh writes one
    run_log row, so the newest run_id moves exactly when new data lands (one primary-key lookup). The caches below that pass it
    rebuild while the visitor waits when it moves, instead of first showing the numbers from before the run."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(run_id) FROM run_log")
        return cur.fetchone()[0]


def _snapshot_version():
    """Change token for the saved analyses (`analysis_snapshot`: research, risk test, zone/group/foreign tests, retail test). They are
    written by `--save` commands, not by the EOD run, so `_data_version()` does not move with them (audit 6 Dec 2026: a new
    `vg research --save` stayed hidden behind the old cached snapshot). A handful of rows: one cheap read."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(computed_at), count(*) FROM analysis_snapshot")
        ts, n = cur.fetchone()
    return (str(ts), n)


def _cached_view_rows(since, fresh: bool = False) -> tuple[list[dict], float, bool]:
    """(rows, computed_at_epoch, was_cache_hit) for the tracker tables."""
    return _EVAL_CACHE.get_or_compute(
        ("tracker", since), lambda: _view_rows(since), version=_eval_version(), fresh=fresh
    )


def _view_rows(since) -> list[dict]:
    """Shape `engine.eval_tags(since)` into display rows, each with an honest verdict."""
    rows = []
    eval_rows = engine.eval_tags(since)
    monthly = engine.tag_monthly_edge(since)
    y_max = charts.spark_scale(list(monthly.values()), small_n=patternmod.SMALL_MONTH_N)
    for r in eval_rows:
        st = gate.classify(r)
        rows.append(
            {
                "tag": r["tag"],
                "trend": charts.sparkline(monthly.get(r["tag"], []), y_max=y_max, small_n=patternmod.SMALL_MONTH_N,
                                          uid=f"trend-{'f' if since else 'a'}-{r['tag']}"),
                "n": r["n"],
                "small_n": gate.is_small_n(r["n"]),
                "n_days": r.get("n_days") or 0,
                "n_liquid": r.get("n_liquid") or 0,
                "span_days": gate.span_days(r.get("first_date"), r.get("last_date")),
                "first_date": r.get("first_date"),
                "last_date": r.get("last_date"),
                "edge_h1": _cell(r.get("edge_h1")),
                "edge_h5": _cell(r.get("edge_h5")),
                "edge_h10": _cell(r.get("edge_h10")),
                "edge_h5_liquid": _cell(r.get("edge_h5_liquid")),
                "edge_h5_v1": _cell(r.get("edge_h5_v1")),
                "edge_h5_clean": _cell(r.get("edge_h5_clean")),
                "n_flagged": r.get("n_flagged") or 0,
                "hit": _hit(r.get("hit_rate")),
                "univ_hit": _hit(r.get("univ_hit_rate")),
                "status": st,
                "edge_after_cost": _cell(st.edge_after_cost),
            }
        )
    return gate.order_rows(rows)


def _first_eval_t() -> str:
    """Earliest first forward evaluation (FORWARD-REGISTER.md §5), counted the same way as the home page's Forward test panel."""
    return homemod.forward_status(date.today())["earliest_t"]


# Pattern pages run several aggregate queries (about 1.5 s cold) but only change after the EOD run, so the built view is kept for
# 10 minutes per pattern; `?fresh=1` recomputes. The page prints when it was built, so the cache is never hidden.
_PATTERN_CACHE = TTLCache(ttl_seconds=600, serve_stale=True, wait_on_new_version=True)


_HOME_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, wait_on_new_version=True)
_UPCOMING_CACHE = TTLCache(ttl_seconds=300, serve_stale=True)


@app.get("/", response_class=HTMLResponse)
def home(q: str = "", view: str = "", liquid: str = "0", wl: str = "0", sort: str = "bpi", dir: str = "",  # `dir` is the public query-string name
         page: str = "1", fresh: bool = False) -> HTMLResponse:
    """The interactive score screener: a sortable, filterable table (BPI, shared houses, aggressor ratio, wash badge)."""
    p = homemod.clean({"q": q, "view": view, "liquid": liquid, "wl": wl, "sort": sort, "dir": dir, "page": page})
    ctx: dict = {"active_page": "home", "error": None, "session_date": None, "v": None, "rows": [], "p": p, "pg": None,
                 "chips": homemod.chips(p), "sorts": {k: homemod.sort_link(p, k) for k in homemod.SORTS}, "q_text": p["q"],
                 "pg_prev": None, "pg_next": None, "clear": homemod.query(homemod.DEFAULTS), "filtered": False,
                 "computed_at": None, "cache_hit": False}
    dv = None
    try:
        dv = _data_version()
        sd = engine.latest_signal_date()
        if sd is not None:
            ctx["session_date"] = sd
            raw, wall, ctx["cache_hit"] = _HOME_CACHE.get_or_compute(("home", sd), lambda: homemod.load(sd), version=dv, fresh=fresh)
            ctx["computed_at"] = datetime.fromtimestamp(wall).strftime("%H:%M")  # noqa: DTZ006 — local wall-clock label
            v = homemod.build_view(raw, _watchlist(), _holdings())
            filtered = homemod.apply(v["rows"], p)
            pg = listing.paginate(len(filtered), p["page"], homemod.PER_PAGE)
            ctx.update(v=v, pg=pg, rows=filtered[pg["start"]:pg["end"]], filtered=any((p["q"], p["view"], p["liquid"], p["wl"])),
                       pg_prev=homemod.query(p, page=pg["page"] - 1) if pg["has_prev"] else None,
                       pg_next=homemod.query(p, page=pg["page"] + 1) if pg["has_next"] else None)
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    # "Coming up" (upcoming.py): ex-dates, payments and fresh announcements. Its own try: a failure only hides that section, never the screener.
    ctx["up"] = None
    try:
        today_ = datetime.now(ZoneInfo("Asia/Jakarta")).date()
        uraw, _w, _h = _UPCOMING_CACHE.get_or_compute(("up", today_), lambda: upcomingmod.load(today_))
        ctx["up"] = upcomingmod.build(uraw, today_)
    except Exception:  # noqa: BLE001
        ctx["up"] = None
    # Top movers tape + cards: its own try, same cache as /movers. A failure here only hides the tape, never the screener.
    ctx["rf_test"] = _retail_test()                       # the weekly retail-flow test: the two retail boxes say what it found
    ctx["rf_status"] = retail_research.status(ctx["rf_test"])
    ctx["tape"], ctx["tape_error"] = None, None
    try:
        mraw, _w, _h = _MOVERS_CACHE.get_or_compute(("movers", None), lambda: moversmod.load(None), version=dv)
        ctx["tape"] = moversmod.tape(mraw)
    except Exception as exc:  # noqa: BLE001
        ctx["tape_error"] = type(exc).__name__
    # Sector rotation, short list (rotation.mini): its own try and its own cache key with the data version, so a new EOD shows at once
    # (the /rotation page keys its cache without a version; sharing its key would make the two pages throw each other's entry away).
    ctx["rot"], ctx["rot_error"] = None, None
    try:
        rraw, _w, _h = _ROTATION_CACHE.get_or_compute(("rotation-home",), lambda: rotmod.load(""), version=dv)
        ctx["rot"] = rotmod.mini(rraw)
    except Exception as exc:  # noqa: BLE001
        ctx["rot_error"] = type(exc).__name__
    return _render("home.html", ctx)


@app.get("/retail-flow", response_class=HTMLResponse)
def retail_flow(sort: str = "") -> HTMLResponse:
    """The retail-app brokers' net per stock over the last 15 sessions, both sides in full (retailflow.py). Stored rows only."""
    srt = retailflowmod.clean_sort(sort)

    def work():
        raw = _ANALYSIS_CACHE.get_or_compute(("retail-flow",), retailflowmod.load_latest, version=_data_version())[0]
        return retailflowmod.build(raw, srt)
    return _analysis({"active_page": "retail_flow", "error": None, "v": None, "rt": _retail_test()}, "retail_flow.html", work)


_RETAIL_TEST_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, wait_on_new_version=True)


def _retail_test() -> dict | None:
    """The saved weekly retail-flow test (retail_research.summary), or None before the first run. Never raises."""
    try:
        snap, _wall, _hit = _RETAIL_TEST_CACHE.get_or_compute(("retail-test",), lambda: retail_research.load_snapshot() or (None, None), version=_snapshot_version())
    except Exception:  # noqa: BLE001
        return None
    payload, computed = snap
    return retail_research.summary(payload, computed)


async def _form(request: Request) -> dict[str, str]:
    """The fields of a small urlencoded form post (python-multipart is not installed, and none of these forms need it)."""
    body = (await request.body())[:20_000].decode("utf-8", "replace")
    return {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}


def _same_origin(request: Request) -> bool:
    """A change is only accepted from a page of this dashboard. Login is HTTP Basic, which the browser re-sends by itself, so another site
    could otherwise post a form here; a browser always labels such a post with the page it came from (`Origin`). Since 13 Nov 2026 a post
    with NO such label is refused (it used to be allowed for curl and tests): the only fallbacks are the browser's own `Sec-Fetch-Site:
    same-origin` and a `Referer` on this host, both of which a page on another site cannot forge. (Audit BL-33 / VG-SEC-007.)"""
    allowed = {request.headers.get("host", ""), request.headers.get("x-forwarded-host", "")} - {""}      # a proxy may carry the public name
    origin = request.headers.get("origin")
    if origin is not None:
        return urlparse(origin).netloc in allowed                                                       # "null" never matches
    if request.headers.get("sec-fetch-site") == "same-origin":
        return True
    referer = request.headers.get("referer")
    return bool(referer) and urlparse(referer).netloc in allowed


@app.post("/watchlist/add")
async def watchlist_add(request: Request):
    if _is_public():
        return PlainTextResponse("The public dashboard is read-only.", status_code=403)
    if not _same_origin(request):
        return PlainTextResponse("Refused: this form was not sent from the dashboard.", status_code=403)
    form = await _form(request)
    nxt = watchlistmod.safe_next(form.get("next"))
    try:
        result = watchlistmod.add(form.get("tickers"))
    except Exception:  # noqa: BLE001
        return RedirectResponse(watchlistmod.redirect_url(nxt, error=True), status_code=303)
    return RedirectResponse(watchlistmod.redirect_url(nxt, result=result), status_code=303)


@app.post("/watchlist/remove")
async def watchlist_remove(request: Request):
    if _is_public():
        return PlainTextResponse("The public dashboard is read-only.", status_code=403)
    if not _same_origin(request):
        return PlainTextResponse("Refused: this form was not sent from the dashboard.", status_code=403)
    form = await _form(request)
    nxt = watchlistmod.safe_next(form.get("next"))
    try:
        removed = watchlistmod.remove(form.get("ticker"))
    except Exception:  # noqa: BLE001
        return RedirectResponse(watchlistmod.redirect_url(nxt, error=True), status_code=303)
    return RedirectResponse(watchlistmod.redirect_url(nxt, removed=removed), status_code=303)


# ---- login (the superadmin sees every page; everyone else is the public visitor) -----------------------------------------------------

_NEXT_OK = re.compile(r"/[A-Za-z0-9_\-./?=&%,]*")


def _login_next(value: str | None) -> str:
    """Where to go after signing in: a path on this site only (never `//host`, a scheme, or a backslash)."""
    v = value or "/"
    return v if _NEXT_OK.fullmatch(v) and not v.startswith("//") and not v.startswith("/login") else "/"


def _login_page(nxt: str, error: str | None = None, status_code: int = 200) -> HTMLResponse:
    return _render("login.html", {"active_page": "login", "next": nxt, "error": error}, status_code=status_code)


def _login_available() -> bool:
    return bool(CONFIG.web_password) and not CONFIG.web_public


@app.get("/login", response_class=HTMLResponse)
def login_form(next: str = "/") -> HTMLResponse:  # noqa: A002 — `next` is the public query-string name
    if not _login_available():
        return PlainTextResponse("Not found.", status_code=404)
    nxt = _login_next(next)
    if auth.IS_ADMIN.get():
        return RedirectResponse(nxt, status_code=303)
    return _login_page(nxt)


@app.post("/login")
async def login_submit(request: Request):
    if not _login_available():
        return PlainTextResponse("Not found.", status_code=404)
    if not _same_origin(request):
        return PlainTextResponse("Refused: this form was not sent from the dashboard.", status_code=403)
    form = await _form(request)
    nxt = _login_next(form.get("next"))
    mw = request.scope.get("vg_auth")
    who = (request.client.host if request.client else "unknown")
    if mw is not None and mw.locked(who):
        return PlainTextResponse("Too many failed attempts. Try again later.", status_code=429, headers={"Retry-After": "600"})
    if not auth.check_login(form.get("username", ""), form.get("password", ""), CONFIG.web_user, CONFIG.web_password):
        if mw is not None:
            mw.failed(who)
        return _login_page(nxt, "Wrong username or password.", status_code=401)
    if mw is not None:
        mw.succeeded(who)
    resp = RedirectResponse(nxt, status_code=303)
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(auth.SESSION_COOKIE, mw.session_cookie(CONFIG.web_user) if mw is not None else "", max_age=auth.SESSION_TTL,
                    httponly=True, secure=secure, samesite="lax", path="/")
    return resp


@app.post("/logout")
async def logout(request: Request):
    if not _same_origin(request):
        return PlainTextResponse("Refused: this form was not sent from the dashboard.", status_code=403)
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(auth.SESSION_COOKIE, path="/")
    return resp



@app.get("/track-record", response_class=HTMLResponse)
@app.get("/eval", response_class=HTMLResponse)
def forward_tracker(fresh: bool = False, scope: str = "all") -> HTMLResponse:
    ctx: dict = {
        "active_page": "tracker",
        "forward_since": CONFIG.forward_since,
        "cost_bp": round(gate.ROUND_TRIP_COST * 10000),
        "min_n": gate.MIN_SIGNALS,
        "min_days": gate.MIN_SIGNAL_DAYS,
        "first_eval_t": _first_eval_t(),
        "error": None,
        "insample": [],
        "forward": [],
        "computed_at": None,
        "cache_hit": False,
        "cache_minutes": int(_EVAL_CACHE.ttl // 60),
        "n_passed": 0,
        "edge_rows": [], "edge_cmp": None, "edge_error": None,
    }
    try:
        ctx["insample"], t_in, hit_in = _cached_view_rows(None, fresh)
        if CONFIG.forward_since:
            ctx["forward"], t_fw, hit_fw = _cached_view_rows(CONFIG.forward_since, fresh)
        else:
            t_fw, hit_fw = t_in, hit_in
        ctx["n_passed"] = sum(1 for r in ctx["forward"] if r["status"].code == gate.READY)
        # Report the OLDER of the two timestamps: the page is only as fresh as its stalest table.
        ctx["computed_at"] = datetime.fromtimestamp(min(t_in, t_fw)).strftime("%d %b %Y %H:%M:%S")
        ctx["cache_hit"] = hit_in and hit_fw
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    if not ctx["error"]:
        try:
            data, _wall, _hit = _EVAL_CACHE.get_or_compute(("edge-horizons",), edge.load, version=_eval_version(), fresh=fresh)
            ctx["edge_rows"] = edge.view(data, order=[r["tag"] for r in ctx["insample"]])
            ctx["edge_cmp"] = edge.compare(data)
        except Exception as exc:  # noqa: BLE001 — the extra panel must never take the page down
            ctx["edge_error"] = f"{type(exc).__name__}: {exc}"
        try:  # distribution + de-duplicated view: its own try, so a failure here keeps the table above
            stats, _w, _h = _EVAL_CACHE.get_or_compute(("edge-stats",), edge.load_stats, version=_eval_version(), fresh=fresh)
            ctx["edge_stats"] = edge.stats_view(stats, order=[r["tag"] for r in ctx["insample"]])
        except Exception as exc:  # noqa: BLE001
            ctx["edge_stats_error"] = f"{type(exc).__name__}: {exc}"
        try:  # saved `vg edge-inference --save`; absent = the panel says how to produce it
            from .. import edge_inference

            snap, _w, _h = _EVAL_CACHE.get_or_compute(("edge-inference",), lambda: edge_inference.load_snapshot() or (None, None),
                                                      version=(_eval_version(), edge_inference.snapshot_stamp()), fresh=fresh)
            scope = "liquid" if scope == "liquid" else "all"
            payload, computed = snap
            ctx["edge_inf"] = edge.inference_view(payload, scope, order=[r["tag"] for r in ctx["insample"]])
            ctx["edge_pf"] = edge.portfolio_view(payload, scope, order=[r["tag"] for r in ctx["insample"]])
            ctx["edge_inf_scope"] = scope
            ctx["edge_inf_at"] = computed.strftime("%d %b %Y %H:%M") if computed else None
        except Exception as exc:  # noqa: BLE001
            ctx["edge_inf_error"] = f"{type(exc).__name__}: {exc}"
    return _render("forward_test.html", ctx)


def _screener_view() -> tuple:
    """Latest signalled session + one decorated row per tagged ticker (newest flow first)."""
    sd = engine.latest_signal_date()
    wl = set(_watchlist())
    held = set(_holdings())
    rows: list[dict] = []
    if sd is not None:
        for r in engine.screener_rows(sd):
            close, prev = r.get("close"), r.get("prev")
            chg = (close / prev - 1) if (close and prev) else None
            cr3 = r.get("bkr_cr3")
            cons = r.get("foreign_consistency_10d")
            rows.append(
                {
                    "ticker": r["ticker"],
                    "in_wl": r["ticker"] in wl,
                    "held": r["ticker"] in held,
                    "quad": r.get("quadrant") or "",
                    "price": _price(close),
                    "chg": _cell(chg, 1),
                    "nff_d0": _idr(r.get("nff_d0")), "nff_d0_c": _signcls(r.get("nff_d0")),
                    "nff_w1": _idr(r.get("nff_w1")), "nff_w1_c": _signcls(r.get("nff_w1")),
                    "bkr_net": _idr(r.get("bkr_foreign_net_d0")),
                    "bkr_net_c": _signcls(r.get("bkr_foreign_net_d0")),
                    "cr3": f"{cr3 * 100:.0f}%" if cr3 is not None else "—",
                    "cons": f"{int(cons)}/10" if cons is not None else "—",
                    "ksei": _TREND.get(r.get("ksei_foreign_trend_3m") or "", "?"),
                    "tags": r.get("tags") or "",
                    "tag_list": glossary.split_tags(r.get("tags")),
                    # raw values for server-side filtering and sorting (web/listing.py)
                    "price_raw": close, "chg_raw": chg, "nff_d0_raw": r.get("nff_d0"), "nff_w1_raw": r.get("nff_w1"),
                    "bkr_raw": r.get("bkr_foreign_net_d0"), "cr3_raw": cr3, "cons_raw": cons, "value_raw": r.get("value"),
                    "n_tags": len(glossary.split_tags(r.get("tags"))),
                    "search": " ".join([r["ticker"], r.get("tags") or "", *[glossary.plain_tag(c) for c in glossary.split_tags(r.get("tags"))],
                                        glossary.quad_word(r.get("quadrant"))]).upper(),
                }
            )
    return sd, rows


_ROTATION_CACHE = TTLCache(ttl_seconds=600, wait_on_new_version=True)


@app.get("/rotation", response_class=HTMLResponse)
def rotation(sector: str = "", freq: str = "daily", tail: str = str(rotmod.TAIL_DEFAULT), fresh: bool = False) -> HTMLResponse:
    """Relative rotation chart: every sector against the market, or one sector's most liquid stocks against its index."""
    p = rotmod.clean({"sector": sector, "freq": freq, "tail": tail})
    ctx: dict = {"active_page": "rotation", "error": None, "v": None, "p": p, "chips": rotmod.chips(p),
                 "quad_words": rotmod.QUADRANT_WORDS, "computed_at": None, "cache_hit": False}
    try:
        raw, wall, ctx["cache_hit"] = _ROTATION_CACHE.get_or_compute(("rotation", p["sector"]), lambda: rotmod.load(p["sector"]), fresh=fresh, version=_data_version())
        ctx["v"] = rotmod.build_view(raw, p)
        ctx["computed_at"] = datetime.fromtimestamp(wall).strftime("%H:%M")  # noqa: DTZ006 — local wall-clock label
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("rotation.html", ctx)


_GROUPS_CACHE = TTLCache(ttl_seconds=300, wait_on_new_version=True)


@app.get("/groups", response_class=HTMLResponse)
def business_groups(group: str = "", sort: str = "") -> HTMLResponse:
    """Hand-curated business groups: each group's listed stocks and how they traded on the newest session."""
    p = groupsmod.clean({"group": group, "sort": sort})
    ctx: dict = {"active_page": "groups", "error": None, "v": None}
    try:
        raw, _wall, _hit = _GROUPS_CACHE.get_or_compute(("groups",), groupsmod.load, version=_data_version())
        ctx["v"] = groupsmod.build_view(raw, p)
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("groups.html", ctx)


_MARKET_CACHE = TTLCache(ttl_seconds=120, wait_on_new_version=True)


# `/today` serves the same page (5 Dec 2026: the owner merged "Today" into Market), so old bookmarks and `/today#watchlist` links keep working.
@app.get("/market", response_class=HTMLResponse)
@app.get("/today", response_class=HTMLResponse)
def market(request: Request) -> HTMLResponse:
    """The latest session: Composite, breadth, the user's stocks, leaders, foreign flow of the session, its exchange events and what comes next."""
    ctx: dict = {"active_page": "market", "error": None, "v": None, "wl": set(), "wl_list": [], "wl_error": None,
                 "wl_msgs": watchlistmod.messages(dict(request.query_params)), "held": set(_holdings())}
    try:
        ctx["wl_list"] = _watchlist() if _is_public() else watchlistmod.load()
    except Exception as exc:  # noqa: BLE001 — the rest of the page still works; the panel says why the list is missing
        ctx["wl_error"] = f"{type(exc).__name__}: {exc}"
    ctx["wl"] = set(ctx["wl_list"])
    watch = tuple(dict.fromkeys((*ctx["wl_list"], *_holdings())))
    try:
        raw, _wall, _hit = _MARKET_CACHE.get_or_compute(("market", watch), lambda: marketmod.load(watch), version=_data_version())
        ctx["v"] = marketmod.build_view(raw)
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("market.html", ctx)


_INSIDER_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, max_entries=60, wait_on_new_version=True)


@app.get("/insider", response_class=HTMLResponse)
def insider_filings(request: Request) -> HTMLResponse:
    """Ownership changes reported by directors, commissioners and 5%+ holders across every stock (IDX forms; RENCANA-INSIDER.md)."""
    p = insidermod.clean(dict(request.query_params), datetime.now(ZoneInfo("Asia/Jakarta")).date())
    ctx: dict = {"active_page": "insider", "error": None, "v": None, "p": p, "actions": insidermod.ACTIONS, "roles": insidermod.ROLES,
                 "sorts": insidermod.SORTS}
    try:
        raw, _wall, _hit = _INSIDER_CACHE.get_or_compute(("insider", p["from"], p["to"], p["ticker"], p["name"]),
                                                         lambda: insidermod.load(p), version=_data_version())
        ctx["v"] = insidermod.build_view(raw, p)
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("insider.html", ctx)


_INDICES_CACHE = TTLCache(ttl_seconds=300, wait_on_new_version=True)


@app.get("/indices", response_class=HTMLResponse)
def indices(group: str = "", sort: str = "", code: str = "", range: str = "") -> HTMLResponse:  # noqa: A002 — `range` is the public query-string name
    """Every IDX index we collect, grouped, with 1d / 1w / 1m / year-to-date change; one index's history on request."""
    p = indicesmod.clean({"group": group, "sort": sort, "code": code, "range": range})
    ctx: dict = {"active_page": "indices", "error": None, "v": None}
    try:
        raw, _wall, _hit = _INDICES_CACHE.get_or_compute(("indices", p["code"], p["range"]),
                                                         lambda: indicesmod.load(p["code"], indicesmod.RANGES[p["range"]]), version=_data_version())
        ctx["v"] = indicesmod.build_view(raw, p)
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("indices.html", ctx)


_CALENDAR_CACHE = TTLCache(ttl_seconds=300, wait_on_new_version=True)


@app.get("/calendar", response_class=HTMLResponse)
def exchange_calendar(month: str = "") -> HTMLResponse:
    """Exchange calendar: announced closed days, days that really traded, and the days still expected to be open."""
    today = datetime.now(ZoneInfo("Asia/Jakarta")).date()
    p = tradingcal.clean({"month": month}, today)
    ctx: dict = {"active_page": "calendar", "error": None, "v": None}
    try:
        raw, _wall, _hit = _CALENDAR_CACHE.get_or_compute(("traded", p["month"].year), lambda: tradingcal.load(date(p["month"].year - 1, 1, 1)), version=_data_version())
        ctx["v"] = tradingcal.build_view(raw, p, today)
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("calendar.html", ctx)


@app.get("/screener", response_class=HTMLResponse)
def screener(q: str = "", quad: str = "", liquid: str = "0", flow: str = "", wl: str = "0", sort: str = "foreign_1w",
             dir: str = "", page: str = "1") -> HTMLResponse:  # noqa: A002 — `dir` is the public query-string name
    p = listing.clean({"q": q, "quad": quad, "liquid": liquid, "flow": flow, "wl": wl, "sort": sort, "dir": dir, "page": page})
    ctx: dict = {"active_page": "screener", "error": None, "session_date": None, "rows": [], "p": p, "total_all": 0, "pg": None,
                 "chips": listing.chips(p), "sorts": {k: listing.sort_link(p, k) for k in listing.SORTS}, "q_text": p["q"],
                 "pg_prev": None, "pg_next": None, "clear": listing.query(listing.DEFAULTS)}
    try:
        ctx["session_date"], all_rows = _screener_view()
        ctx["total_all"] = len(all_rows)
        filtered = listing.apply(all_rows, p)
        pg = listing.paginate(len(filtered), p["page"])
        ctx["pg"] = pg
        ctx["rows"] = filtered[pg["start"]:pg["end"]]
        ctx["pg_prev"] = listing.query(p, page=pg["page"] - 1) if pg["has_prev"] else None
        ctx["pg_next"] = listing.query(p, page=pg["page"] + 1) if pg["has_next"] else None
        ctx["filtered"] = any((p["q"], p["quad"], p["liquid"], p["flow"], p["wl"]))
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("screener.html", ctx)


def _ranked(raw: list[dict]) -> list[dict]:
    rows = []
    for i, r in enumerate(raw, 1):
        close, prev = r.get("close"), r.get("prev")
        chg = (close / prev - 1) if (close and prev) else None
        rows.append(
            {
                "rank": i,
                "ticker": r["ticker"],
                "quad": r.get("quadrant") or "",
                "val": _idr(r.get("val")), "val_c": _signcls(r.get("val")),
                "price": _price(close), "chg": _cell(chg, 1),
                "tags": r.get("tags") or "",
                "tag_list": glossary.split_tags(r.get("tags")),
            }
        )
    return rows


def _rank_rows(column: str, desc: bool) -> tuple:
    sd, total, raw = engine.rank_components(column, desc=desc, limit=15)
    return sd, total, _ranked(raw)


def _ranking_view(h: str) -> tuple:
    """Build the four ranked panels for horizon h ('1d' or '5d'). The two foreign-flow panels rank IDX's foreign net (nff_d0, or nff_w1 =
    the 5 sessions BEFORE the session); the two broker panels rank the complete broker table over the SAME days (ranking.py, audit
    6 Dec 2026: the old columns came from the top-20 net buyers only and could not see selling)."""
    h = "1d" if h == "1d" else "5d"
    fcol = "nff_d0" if h == "1d" else "nff_w1"
    sd = None
    panels = []
    for title, desc in (("Biggest foreign buying", True), ("Biggest foreign selling", False)):
        s, total, rows = _rank_rows(fcol, desc)
        sd = sd or s
        panels.append({"title": title, "note": "net foreign flow, " + ("largest inflow" if desc else "largest outflow")
                       + " (all foreign accounts, IDX, almost the whole market)", "total": total, "rows": rows})
    days: list = []
    if sd is not None:
        with connect() as conn, conn.cursor() as cur:
            b = rankingmod.load(cur, sd, h)
        days = b["days"]
        span = (f"{days[0]} to {days[-1]}" if len(days) > 1 else str(days[0])) if days else "no sessions"
        full = "only stocks with a complete table that session" if len(days) == 1 else f"only stocks with a complete table on all {len(days)} sessions"
        for title, key, what in (("Foreign brokers buying most", "foreign", "net buying by foreign broker houses"),
                                 ("Retail brokers selling most", "retail", "net selling by retail-app broker houses")):
            total, raw = b[key]
            panels.append({"title": title, "note": f"{what}, {span}, from the complete broker table (every house, buying and selling); {full}",
                           "total": total, "rows": _ranked(raw)})
    return sd, h, panels, days


@app.get("/ranking", response_class=HTMLResponse)
def ranking(h: str = "5d") -> HTMLResponse:
    ctx: dict = {"active_page": "ranking", "error": None, "session_date": None, "h": "5d", "panels": [], "days": []}
    try:
        ctx["session_date"], ctx["h"], ctx["panels"], ctx["days"] = _ranking_view(h)
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("ranking.html", ctx)


_MOVERS_CACHE = TTLCache(ttl_seconds=300, wait_on_new_version=True)
_MOVERS_FEED_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, max_entries=40, wait_on_new_version=True)


@app.get("/movers", response_class=HTMLResponse)
def movers(board: str = "gainer", liquid: str = "0", reg: str = "0", d: str = Query("", alias="date")) -> HTMLResponse:
    """The five daily rankings (top gainer / loser / value / volume / frequency) from the stored end-of-day summary."""
    ctx: dict = {"active_page": "movers", "error": None, "v": None}
    try:
        try:
            want = date.fromisoformat(d) if d else None
        except ValueError:
            want = None                                     # a mistyped date falls back to the newest session
        raw, _wall, _hit = _MOVERS_CACHE.get_or_compute(("movers", want), lambda: moversmod.load(want), version=_data_version())
        try:                                                # the arjum-feed block is extra: a failure there is shown on the page, it never takes the rankings down
            feed, _w, _h = _MOVERS_FEED_CACHE.get_or_compute(("feed", raw.get("session_date")), lambda: moversmod.load_feed_block(raw.get("session_date")),
                                                             version=_data_version())
        except Exception as exc:  # noqa: BLE001
            feed, ctx["feed_error"] = None, f"{type(exc).__name__}: {exc}"
        ctx["v"] = moversmod.build_view({**raw, "feed": feed}, board, liquid=liquid == "1", regular=reg == "1")
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("movers.html", ctx)


_ANALYSIS_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, wait_on_new_version=True)


def _analysis(ctx: dict, template: str, work) -> HTMLResponse:
    """The four analysis pages share one shape: do the (cached) work, show a failure instead of hiding it."""
    try:
        ctx["v"] = work()
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render(template, ctx)


@app.get("/seasonality", response_class=HTMLResponse)
def seasonality(ticker: str = "", years: str = "") -> HTMLResponse:
    """Weekday and calendar-month up/down rates and average return for one stock or the index."""
    t, y = seasonalmod.clean_ticker(ticker), seasonalmod.clean_years(years)

    def work():
        res, _w, _h = _ANALYSIS_CACHE.get_or_compute(("season", t, y), lambda: seasonalmod.load(t, y), version=_data_version())
        return seasonalmod.build_view(res, t, y)
    return _analysis({"active_page": "seasonality", "error": None, "v": None}, "seasonality.html", work)


@app.get("/balance", response_class=HTMLResponse)
def balance(ticker: str = "", months: str = "") -> HTMLResponse:
    """Who holds a stock, month-end by month-end (KSEI), on a page of its own."""
    t, m = balancemod.clean_ticker(ticker), balancemod.clean_months(months)

    def work():
        rows, _w, _h = _ANALYSIS_CACHE.get_or_compute(("balance", t, m), lambda: balancemod.load(t, m), version=_data_version())
        return balancemod.build_view(rows, t, m)
    return _analysis({"active_page": "balance", "error": None, "v": None}, "balance.html", work)


# The broker list is a GROUP BY over every broker flow ever stored (about 15 s) and effectively never changes: six hours, never waited for.
_BROKERS_CACHE = TTLCache(ttl_seconds=6 * 3600, serve_stale=True)


@app.get("/stalker", response_class=HTMLResponse)
def stalker(broker: str = "", window: str = "", foreign: str = "0") -> HTMLResponse:
    """One broker's net buys and sells per stock over a window."""
    b, w = stalkermod.clean_broker(broker), stalkermod.clean_window(window)

    def work():
        brokers, _w1, _h1 = _BROKERS_CACHE.get_or_compute(("brokers",), stalkermod.load_brokers)
        raw = _ANALYSIS_CACHE.get_or_compute(("stalk", b, w), lambda: stalkermod.load(b, w), version=_data_version())[0] if b else {"days": [], "rows": []}
        return stalkermod.build_view(raw, brokers, b, w, foreign == "1")
    return _analysis({"active_page": "stalker", "error": None, "v": None}, "stalker.html", work)


@app.get("/dominant-broker", response_class=HTMLResponse)
def dominant_broker(day: str = "", min_value: str = "") -> HTMLResponse:
    """Stocks where one broker bought, or sold, more than half of the session's traded value (complete broker table)."""
    d, mv = dominantmod.clean_day(day), dominantmod.clean_min_value(min_value)

    def work():
        brokers, _w1, _h1 = _BROKERS_CACHE.get_or_compute(("brokers",), stalkermod.load_brokers)
        raw = _ANALYSIS_CACHE.get_or_compute(("dominant", d), lambda: dominantmod.load(d), version=_data_version())[0]
        return dominantmod.build_view(raw, stalkermod.describe(brokers), mv)
    return _analysis({"active_page": "dominant", "error": None, "v": None}, "dominant.html", work)


_LIVE_CACHE = TTLCache(ttl_seconds=10)       # the recorder flushes every ~10 s; a longer cache would make a "live" page lie


_TAPE_CACHE = TTLCache(ttl_seconds=1)         # the page polls every ~2 s; one second keeps several open tabs from multiplying the queries


@app.get("/running-trade", response_class=HTMLResponse)
def running_trade(day: str = "", window: str = "", sort: str = "", ticker: str = "", refresh: str = "",
                  tmin: str = Query("", alias="min"), tside: str = Query("", alias="side")) -> HTMLResponse:
    """The exchange's running trade: minute by minute, and trade by trade, from what the recorder stored (it never connects to the feed itself)."""
    w, s, t, r = runtrademod.clean_window(window), runtrademod.clean_sort(sort), runtrademod.clean_ticker(ticker), runtrademod.clean_refresh(refresh)
    mk, sd = tapemod.clean_min(tmin), tapemod.clean_side(tside)

    def work():
        days = _LIVE_CACHE.get_or_compute(("rt-days",), runtrademod.load_days)[0]
        d = runtrademod.clean_day(day, days)
        raw = _LIVE_CACHE.get_or_compute(("rt", d, w, t), lambda: runtrademod.load(d, w, t))[0]
        now = datetime.now(runtrademod.WIB)
        v = runtrademod.build_view(raw, days, w, s, t, now)
        if not v["empty"]:
            try:                                  # the tape must never take the minute view down with it (e.g. the table is not there yet)
                traw = _TAPE_CACHE.get_or_compute(("first", mk, sd, t), lambda: tapemod.load(0, tapemod.min_value(mk), sd, t, tapemod.FIRST_ROWS))[0]
                big = _TAPE_CACHE.get_or_compute(("big", d, t), lambda: tapemod.load_big(d, t))[0]
                v["ticks"] = tapemod.build_view(traw, big, now, minimum=mk, side=sd, ticker=t, asked=d)
            except Exception as exc:  # noqa: BLE001
                v["ticks"] = {"error": f"{type(exc).__name__}: {exc}"}
        return v
    return _analysis({"active_page": "runtrade", "error": None, "v": None, "refresh": r}, "running_trade.html", work)


@app.get("/api/running-trade/tape")
def api_running_trade_tape(after: str = "", ticker: str = "", limit: str = "",
                           tmin: str = Query("", alias="min"), tside: str = Query("", alias="side")) -> JSONResponse:
    """New trades for the live list: rows with an id above `after`, newest first. The page asks about every two seconds. Never a 500: a
    database failure answers with `error` set and no rows, and the page keeps what it has."""
    a, mk, sd, t, n = tapemod.clean_after(after), tapemod.clean_min(tmin), tapemod.clean_side(tside), tapemod.clean_stock(ticker), tapemod.clean_limit(limit, tapemod.MAX_ROWS)
    try:
        raw = _TAPE_CACHE.get_or_compute(("api", a, mk, sd, t, n), lambda: tapemod.load(a, tapemod.min_value(mk), sd, t, n))[0]
        body = tapemod.build_api(raw, datetime.now(runtrademod.WIB))
    except Exception as exc:  # noqa: BLE001
        body = {"rows": [], "last_id": a, "day": None, "live": False, "state": "error", "text": "Cannot read the tape", "delay": None,
                "error": f"{type(exc).__name__}: {exc}"}
    return JSONResponse(body)                     # the app already marks every response no-store


@app.get("/inventory", response_class=HTMLResponse)
def inventory(ticker: str = "", range_: str = Query("", alias="range"), unit: str = "", investor: str = "") -> HTMLResponse:
    """Running net position of a stock's biggest net-buying and net-selling brokers."""
    t, r = inventorymod.clean_ticker(ticker), inventorymod.clean_range(range_)
    u, i = inventorymod.clean_unit(unit), inventorymod.clean_investor(investor)

    def work():
        raw, _w, _h = _ANALYSIS_CACHE.get_or_compute(("inv", t, r), lambda: inventorymod.load(t, r), version=_data_version())
        return inventorymod.build_view(raw, t, r, u, i)
    return _analysis({"active_page": "inventory", "error": None, "v": None}, "inventory.html", work)


@app.get("/transaction-chart", response_class=HTMLResponse)
def transaction_chart(ticker: str = "", range_: str = Query("", alias="range")) -> HTMLResponse:
    """Running net of the broker groups (foreign, retail, institution, zombi) of one stock, plus the Sultan overlay."""
    t, r = txchartmod.clean_ticker(ticker), txchartmod.clean_range(range_)

    def work():
        raw, _w, _h = _ANALYSIS_CACHE.get_or_compute(("txchart", t, r), lambda: txchartmod.load(t, r), version=_data_version())
        return txchartmod.build_view(raw, t, r)
    return _analysis({"active_page": "txchart", "error": None, "v": None}, "txchart.html", work)


@app.get("/technical", response_class=HTMLResponse)
def technical_page(ticker: str = "") -> HTMLResponse:
    """The "Technical × transactions" readings of one stock on a page of their own (techchart.py): the /stock panel's numbers, the chart, and coverage."""
    t = techchartmod.clean_ticker(ticker)

    def work():
        raw, _w, _h = _STOCK_CACHE.get_or_compute(("stock", t), lambda: stockmod.load(t), version=_data_version())
        v = techchartmod.build_view(raw, t)
        market, _w, _h = _ANALYSIS_CACHE.get_or_compute(("tech-market",), techchartmod.load_market, version=_data_version())
        return {"ticker": t, "tf": None, "rows": []} | (v or {}) | {"found": raw is not None, "market": techchartmod.market_view(market)}
    return _analysis({"active_page": "technical", "error": None, "v": None}, "technical.html", work)


def _counts(n_days: int) -> tuple[list, dict]:
    return _COVERAGE_CACHE.get_or_compute(("counts", n_days), lambda: cov.load_counts(n_days))[0]


@app.get("/coverage", response_class=HTMLResponse)
def coverage(days: int = 60) -> HTMLResponse:
    n = max(10, min(250, days))
    ctx: dict = {"active_page": "coverage", "error": None, "n_days": n, "windows": _COVERAGE_WINDOWS,
                 "rows": [], "summary": []}
    try:
        day_list, counts = _counts(n)
        ctx["rows"], ctx["summary"] = cov.grid_view(cov.build_grid(day_list, counts))
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("coverage.html", ctx)


def _missing_error(message: str, status: int) -> HTMLResponse:
    return _render("coverage_missing.html", {"active_page": "coverage", "error": None,
                                             "bad_request": message, "m": None}, status_code=status)


@app.get("/coverage/missing", response_class=HTMLResponse)
def coverage_missing(d: str = Query("", alias="date"), source: str = "price") -> HTMLResponse:
    """Which tickers/indices a source is missing on a day, relative to its nearest healthy day."""
    if source not in cov.SOURCE_KEYS:
        return _missing_error(f"Unknown source: {source!r}. Options: {', '.join(cov.SOURCE_KEYS)}.", 400)
    if not d:
        return _missing_error("The date is missing. Add it to the address as date=YYYY-MM-DD, or pick a day on the coverage map.", 400)
    try:
        target = date.fromisoformat(d)
    except ValueError:
        return _missing_error(f"Invalid date: {d!r}. Use the format YYYY-MM-DD.", 400)
    ctx: dict = {"active_page": "coverage", "error": None, "bad_request": None, "m": None}
    try:
        day_list, counts = _counts(250)
        if target not in day_list:
            return _missing_error(f"{target} is not one of the last 250 trading days.", 404)
        grid = cov.build_grid(day_list, counts)
        meta = grid["summary"][source]
        cell = next(r["cells"][source] for r in grid["rows"] if r["date"] == target)
        ref = cov.nearest_healthy_day(target, day_list, counts[source], meta["baseline"])
        present = cov.load_tickers(source, target)
        expected = cov.load_tickers(source, ref) if ref else set()
        missing = cov.missing_names(expected, present)
        unit = next(u for k, _l, u, _t, _c in cov.SOURCES if k == source)
        ctx["m"] = {
            "source": source, "source_label": cov.source_label(source), "unit": unit,
            "date_label": freshness.fmt_date(target), "iso": target.isoformat(),
            "cell": cell.as_dict(), "baseline": round(meta["baseline"]) if meta["baseline"] else None,
            "present": len(present), "ref_label": freshness.fmt_date(ref) if ref else None,
            "expected": len(expected), "missing_total": len(missing), "missing": missing[:400],
            "commands": cov.repair_commands(source, target),
        }
    except Exception as exc:  # noqa: BLE001
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("coverage_missing.html", ctx)


def _rule_test_for(codes: list[str]) -> dict | None:
    """Evidence for the stock page: how the 2R rule performed across all stocks, and on this stock's flagged patterns."""
    payload, _computed = _risk_snapshot()
    if not payload:
        return None
    rows = {r["tag"]: r for r in payload["scopes"]["all"]}
    base = rows.get(payload["baseline"])
    if not base:
        return None
    mine = [{"tag": c, "name": glossary.plain_tag(c), "n": rows[c]["n"], "res": _rule_cells(rows[c]["r"]["2"]),
             "hold": fmt.cell(rows[c]["hold"])} for c in codes if c in rows]
    return {"window": payload["window"], "n": base["n"], "base": _rule_cells(base["r"]["2"]), "hold": fmt.cell(base["hold"]),
            "cost": f"{payload['cost'] * 100:.1f}%", "horizon": payload["horizon"], "mine": mine,
            "tested_k": f"{payload['stop_atr']:g}", "differs": abs(payload["stop_atr"] - CONFIG.atr_sl_mult) > 1e-9}


def _track_by_tag() -> dict:
    """Forward-test verdict per tag, for the pattern chips on the stock page. Never raises (the page still renders)."""
    try:
        rows, _t, _hit_ = _cached_view_rows(CONFIG.forward_since)
    except Exception:  # noqa: BLE001
        return {}
    return {
        r["tag"]: {"code": r["status"].code, "label": r["status"].label, "n": r["n"], "small_n": r["small_n"],
                   "edge_h5": r["edge_h5"], "edge_after_cost": r["edge_after_cost"]}
        for r in rows
    }


_RISK_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, wait_on_new_version=True)


def _risk_snapshot_or_error():
    """(payload, computed_at, error): error is the failure text when the snapshot could not be READ (DB down), so /risk-test can say
    so instead of "No analysis saved yet" (audit 6 Dec 2026)."""
    try:
        snap, _wall, _hit = _RISK_CACHE.get_or_compute(("risk",), lambda: risk_eval.load_snapshot() or (None, None), version=_snapshot_version())
    except Exception as exc:  # noqa: BLE001 — table missing / DB down
        return None, None, f"{type(exc).__name__}: {exc}"
    payload, computed = snap
    return payload, computed, None


def _risk_snapshot():
    """(payload, computed_at_epoch) of the saved stop/target backtest, or (None, None). Never raises: other pages simply omit the panel."""
    payload, computed, _err = _risk_snapshot_or_error()
    return payload, computed


_ZONE_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, wait_on_new_version=True)


def _zone_evidence() -> dict:
    """Does a saved pre-registered test allow price-zone / broker-group areas on the stock chart? Never raises: no snapshot or a DB error means
    "not passed". The broker-group test (`group_research`) rides along under "groups" so the note under the chart can say what it found."""
    try:
        snap, _wall, _hit = _ZONE_CACHE.get_or_compute(("zones",), lambda: zones_research.load_snapshot() or (None, None), version=_snapshot_version())
        payload, computed = snap
        ev = zones_research.evidence(payload, computed)
    except Exception:  # noqa: BLE001 — table missing / DB down: nothing is drawn and the page says no test has passed
        ev = {"known": False, "passed": False}
    try:
        gsnap, _wall, _hit = _ZONE_CACHE.get_or_compute(("groups",), lambda: group_research.load_snapshot() or (None, None), version=_snapshot_version())
        ev["groups"] = group_research.evidence(*gsnap)
    except Exception:  # noqa: BLE001
        ev["groups"] = {"known": False, "passed": False, "groups": []}
    try:
        fsnap, _wall, _hit = _ZONE_CACHE.get_or_compute(("foreign20",), lambda: foreign20_research.load_snapshot() or (None, None), version=_snapshot_version())
        ev["forward"] = foreign20_research.evidence(*fsnap)
    except Exception:  # noqa: BLE001
        ev["forward"] = foreign20_research.evidence(None)
    return ev


def _rule_cells(r: dict) -> dict:
    return {"stop": fmt.pct_plain(r["stop_pct"], 0), "target": fmt.pct_plain(r["target_pct"], 0),
            "time": fmt.pct_plain(r["time_pct"], 0), "net": fmt.cell(r["net"]), "win": fmt.pct_plain(r["win"], 0)}


def _risk_rows(payload: dict, scope: str) -> list[dict]:
    out = []
    for row in payload["scopes"][scope]:
        out.append({"tag": row["tag"], "is_baseline": row["tag"] == payload["baseline"], "n": row["n"],
                    "hold": fmt.cell(row["hold"]), "r": {k: _rule_cells(v) for k, v in row["r"].items()}})
    return out


_RESEARCH_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, wait_on_new_version=True)


def _research_snapshot_or_error():
    """(payload, computed_at, error): error is the failure text when the snapshot could not be READ, so /research can say so instead
    of "No analysis saved yet" (audit 6 Dec 2026)."""
    try:
        snap, _wall, _hit = _RESEARCH_CACHE.get_or_compute(("research",), lambda: research.load_snapshot() or (None, None), version=_snapshot_version())
    except Exception as exc:  # noqa: BLE001
        return None, None, f"{type(exc).__name__}: {exc}"
    return snap[0], snap[1], None


_COMBINED_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, wait_on_new_version=True)


def _combined_tests() -> tuple[list[dict] | None, str | None]:
    """(rows, error) of the Combined tests section of /research (combined_tests.py). A failed read is the section's own message; the
    rest of the page still renders."""
    try:
        snaps, _wall, _hit = _COMBINED_CACHE.get_or_compute(("combined",), combinedmod.load, version=_snapshot_version())
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"
    return combinedmod.view(snaps), None


def _research_snapshot():
    """(payload, computed_at) of the saved K10-K13 analysis, or (None, None). Never raises."""
    payload, computed, _err = _research_snapshot_or_error()
    return payload, computed


def _ci_cell(e: dict) -> dict:
    if not e or e.get("point") is None:
        return {"t": "n/a", "ci": "", "c": ""}
    ci = "" if e.get("lo") is None else f"[{fmt.signed(e['lo'] * 100)}, {fmt.signed(e['hi'] * 100)}]"
    return {"t": fmt.pct(e["point"]), "ci": ci, "c": fmt.signcls(e["point"]), "sig": e.get("lo") is not None and e["lo"] > 0}


def _research_row(tag: str, r: dict) -> dict:
    folds = [{"label": f["label"], "n": f["n"], "edge": fmt.cell(f["edge"]) if f["edge"] is not None else None} for f in r["folds"]]
    regimes = {k: {"n": v["n"], "edge": fmt.cell(v["edge"]) if v["edge"] is not None else None} for k, v in r["regimes"].items()}
    return {"tag": tag, "n": r["n"], "days": r["days"], "eff": r["eff_blocks"], "raw": _ci_cell(r["edge_raw"]),
            "neut": _ci_cell(r["edge_neut"]), "net": _ci_cell(r["edge_net"]),
            "fac": _ci_cell(r.get("edge_fac")), "q_fac": "-" if r.get("q_fac") is None else f"{r['q_fac']:.2f}",
            "q_fac_ok": r.get("q_fac") is not None and r["q_fac"] < research.Q_MAX,
            "folds_pos_fac": "-" if r.get("folds_pos_fac") is None else f"{r['folds_pos_fac'] * 100:.0f}%",
            "has_fac": r.get("edge_fac") is not None,
            "cl_neut": _ci_cell((r.get("cl") or {}).get("neut")), "n_stocks": r.get("n_stocks"),
            "unc": _ci_cell(r.get("edge_unc")), "q_unc": "-" if r.get("q_unc") is None else f"{r['q_unc']:.2f}",
            "q_unc_ok": r.get("q_unc") is not None and r["q_unc"] < research.Q_MAX, "cost": fmt.pct_plain(r["mean_cost"], 2),
            "q": "-" if r.get("q_net") is None else f"{r['q_net']:.2f}",
            "q_neut": "-" if r.get("q_neut") is None else f"{r['q_neut']:.2f}",
            "q_neut_ok": r.get("q_neut") is not None and r["q_neut"] < research.Q_MAX,
            "folds_pos": "-" if r.get("folds_pos") is None else f"{r['folds_pos'] * 100:.0f}%",
            "folds_pos_neut": "-" if r.get("folds_pos_neut") is None else f"{r['folds_pos_neut'] * 100:.0f}%",
            "price_conditioned": bool(r.get("price_conditioned")), "folds": folds, "regimes": regimes,
            "strength": r["strength"], "candidate": r["strength"].startswith("Candidate"),
            "signal": r.get("signal"), "economics": r.get("economics"), "avoid": bool(r.get("avoid")),
            "avoid_value": fmt.pct_plain(r["avoid_value"], 2) if r.get("avoid_value") is not None else None,
            "q_neg": "-" if r.get("q_neg") is None else f"{r['q_neg']:.2f}"}


@app.get("/research", response_class=HTMLResponse)
def research_page(scope: str = "all", sample: str = "full") -> HTMLResponse:
    scope = "liquid" if scope == "liquid" else "all"
    sample = "forward" if sample == "forward" else "full"
    payload, computed = _research_snapshot()
    err = None if payload else _research_snapshot_or_error()[2]      # nothing saved, or the read failed: say which
    ctx: dict = {"active_page": "research", "scope": scope, "sample": sample, "payload": payload, "error": err}
    ctx["combined"], ctx["combined_error"] = _combined_tests()
    if payload:
        res = payload["results"].get(scope, {}).get(sample, {})
        rows = [_research_row(t, r) for t, r in sorted(res.items(), key=lambda kv: -kv[1]["n"])]
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["strength"]] = counts.get(r["strength"], 0) + 1
        ctx.update(rows=rows, counts=counts, n_patterns=len(rows), n_candidates=sum(1 for r in rows if r["candidate"]),
                   n_avoid=sum(1 for r in rows if r["avoid"]), n_signal=sum(1 for r in rows if (r.get("signal") or "").startswith("Yes")),
                   computed_at=computed.strftime("%d %b %Y %H:%M") if computed else None, params=payload["params"],
                   window=payload["window"], forward_since=payload.get("forward_since"),
                   has_forward=bool(payload["results"].get(scope, {}).get("forward")))
    return _render("research.html", ctx)


_HEALTH_CACHE = TTLCache(ttl_seconds=60, serve_stale=True)
_LBRE_CACHE = TTLCache(ttl_seconds=30, serve_stale=True)           # the LBRE backfill panel: a few small reads, never in a visitor's wait
_RUNLOG_CACHE = TTLCache(ttl_seconds=60, serve_stale=True)      # the run_log read is an unindexed sort: fine once a minute, never in a visitor's wait
_STOCK_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, max_entries=400, wait_on_new_version=True)   # per ticker; the EOD run changes it once a day


def _health_view() -> dict:
    """Live-light facts (fast queries only) merged with what the last `vg status` run saved (GitHub, the backfill plan)."""
    f = sysstatus.gather(full=False)
    checks = sysstatus.build_checks(f)
    level, head = sysstatus.headline(checks)
    saved = None
    try:
        saved = sysstatus.load_snapshot()
    except Exception:  # noqa: BLE001
        pass
    prog = sysstatus.deep_progress(f.get("deep"))
    return {
        "level": level, "headline": head, "checks": [c.as_dict() for c in checks], "progress": prog,
        "last_deep": (f.get("deep") or {}).get("last"), "recent": f.get("recent_runs", []),
        "now": f["now"].strftime("%d %b %Y %H:%M"),
        "last_report": saved[1].astimezone().strftime("%d %b %Y %H:%M") if saved else None,
        "budget": sysstatus.DEEP_BUDGET,
    }


@app.get("/health", response_class=HTMLResponse)
@app.get("/system", response_class=HTMLResponse)
def system_health(runs: str = "all") -> HTMLResponse:
    ctx: dict = {"active_page": "health", "error": None, "h": None, "eod": None, "eod_error": None, "runlog": None, "runlog_error": None,
                 "lbre": None, "lbre_error": None}
    try:
        ctx["h"], _wall, _hit = _HEALTH_CACHE.get_or_compute(("health",), _health_view)
    except Exception as exc:  # noqa: BLE001
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    if not ctx["error"]:
        try:                                              # the two extra panels fail on their own, never the page
            ctx["eod"] = eodlog.load()
        except Exception as exc:  # noqa: BLE001
            ctx["eod_error"] = f"{type(exc).__name__}: {exc}"
        try:
            ctx["runlog"] = runlog.view(_RUNLOG_CACHE.get_or_compute(("runlog",), runlog.load)[0], runs)
        except Exception as exc:  # noqa: BLE001
            ctx["runlog_error"] = f"{type(exc).__name__}: {exc}"
        try:                                              # progress of the LBRE backfill (lbreprogress.py): its own panel, its own failure
            db, files = _LBRE_CACHE.get_or_compute(("lbre",), lbreprogress.load)[0]
            ctx["lbre"] = lbreprogress.view(db, files, datetime.now(runtrademod.WIB))
        except Exception as exc:  # noqa: BLE001
            ctx["lbre_error"] = f"{type(exc).__name__}: {exc}"
    return _render("health.html", ctx)


@app.get("/risk-test", response_class=HTMLResponse)
def risk_test(scope: str = "all", r: str = "2") -> HTMLResponse:
    scope = "liquid" if scope == "liquid" else "all"
    r = riskview.pick_r(r)
    payload, computed = _risk_snapshot()
    err = None if payload else _risk_snapshot_or_error()[2]
    ctx: dict = {"active_page": "risk", "scope": scope, "payload": payload, "error": err, "r": r, "r_keys": riskview.R_KEYS}
    if payload:
        ctx.update(exit_rows=riskview.exit_rows(payload, scope, r), ambiguity=riskview.ambiguity(payload, scope, r),
                   path_rows=riskview.path_rows(payload, scope), inference=riskview.inference_view(payload, scope),
                   grid=riskview.grid_view(payload, scope), rp=riskview.portfolio_rp_view(payload, scope),
                   cost_mode=payload.get("cost_mode", "flat"), entry_mode=payload.get("entry_mode", "close"))
        rows = _risk_rows(payload, scope)
        base = next((r for r in payload["scopes"][scope] if r["tag"] == payload["baseline"]), None)
        big = [r for r in payload["scopes"][scope] if r["tag"] != payload["baseline"] and r["n"] >= 200]
        two = lambda r: r["r"]["2"]["net"]  # noqa: E731
        ctx.update(
            rows=rows, window=payload["window"], computed_at=computed.strftime("%d %b %Y %H:%M") if computed else None,
            cost_pct=f"{payload['cost'] * 100:.1f}%", horizon=payload["horizon"], stop_atr=f"{payload['stop_atr']:g}",
            cost_text=("each trade's own modelled cost (commission and tax, the tick spread and market impact for an order of Rp100 million)"
                       if payload.get("cost_mode") == "model" else f"the {payload['cost'] * 100:.1f}% trading cost"),
            n_total=base["n"] if base else None,
            base_net=fmt.pct(two(base)) if base else None, base_hold=fmt.pct(base["hold"]) if base else None,
            n_big=len(big), n_positive=sum(1 for r in big if two(r) > 0),
            best=max(big, key=two) if big else None, best_net=fmt.pct(two(max(big, key=two))) if big else None,
        )
    return _render("risk_test.html", ctx)


@app.get("/guide", response_class=HTMLResponse)
def guide() -> HTMLResponse:
    groups = [{"key": k, "title": title, "terms": [t for t in glossary.TERMS.values() if t.group == k]}
              for k, title in glossary.GROUPS]
    families = [{"key": k, "title": title, "tags": [t for t in glossary.TAGS.values() if t.family == k]}
                for k, title in glossary.TAG_FAMILIES.items()]
    return _render("guide.html", {"active_page": "guide", "groups": groups, "families": families,
                                  "cost_bp": round(gate.ROUND_TRIP_COST * 10000), "min_n": gate.MIN_SIGNALS,
                                  "min_days": gate.MIN_SIGNAL_DAYS})


def _ticker_exists(ticker: str) -> bool:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM price_bars WHERE ticker = %s LIMIT 1", (ticker,))
        return cur.fetchone() is not None


_SUGGEST_CACHE = TTLCache(ttl_seconds=600)


@app.get("/api/suggest")
def api_suggest(q: str = "") -> JSONResponse:
    """Search-as-you-type for the top search box. The stock list is cached (10 min), so typing never queries the database per key.
    A database failure still answers (patterns and terms only) with `error` set, never a 500 the box would have to handle."""
    error = None
    try:
        stocks, _wall, _hit = _SUGGEST_CACHE.get_or_compute("stocks", suggestmod.load_stocks)
    except Exception as exc:  # noqa: BLE001
        stocks, error = [], f"{type(exc).__name__}"
    items = suggestmod.suggest(q, stocks, glossary.TAGS.values(), glossary.TERMS.values(), hsc=set(_hsc.current()))
    return JSONResponse({"q": q.strip()[:suggestmod.MAX_Q], "items": items, "error": error},
                        headers={"Cache-Control": "private, max-age=60"})


@app.get("/search", response_class=HTMLResponse)
def search(q: str = ""):
    q = q.strip()[:60]
    ctx: dict = {"active_page": "", "q": q, "tickers": [], "terms": [], "tags": [], "error": None}
    if not q:
        return _render("search.html", ctx)
    up = q.upper()
    try:
        if stockmod.TICKER_RE.match(up) and _ticker_exists(up):
            return RedirectResponse(f"/stock/{up}", status_code=303)
        like = f"%{q}%"
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT ticker, name FROM tickers WHERE ticker ILIKE %s OR name ILIKE %s ORDER BY ticker LIMIT 20",
                        (f"{q}%", like))
            ctx["tickers"] = [{"ticker": r[0], "name": r[1] or ""} for r in cur.fetchall()]
    except Exception as exc:  # noqa: BLE001
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    ql = q.lower()
    ctx["terms"] = [t for t in glossary.TERMS.values() if ql in t.name.lower() or ql in t.key or ql in t.short.lower()][:12]
    ctx["tags"] = [t for t in glossary.TAGS.values() if ql in t.name.lower() or ql in t.tag.lower()][:12]
    return _render("search.html", ctx)


def _rule_all_targets(code: str) -> dict | None:
    """The saved stop/target test for one pattern at every target, next to the all-stocks baseline. None without a snapshot."""
    payload, _computed = _risk_snapshot()
    if not payload:
        return None
    rows = {r["tag"]: r for r in payload["scopes"]["all"]}
    mine, base = rows.get(code), rows.get(payload["baseline"])
    if not mine or not base:
        return None
    cells = lambda r: {k: _rule_cells(v) for k, v in r["r"].items()}  # noqa: E731
    return {"targets": payload["targets"], "window": payload["window"], "cost": f"{payload['cost'] * 100:.1f}%",
            "n": mine["n"], "mine": cells(mine), "hold": fmt.cell(mine["hold"]), "base": cells(base),
            "base_n": base["n"], "base_hold": fmt.cell(base["hold"])}


@app.get("/pattern/{tag}", response_class=HTMLResponse)
def pattern_detail(tag: str, fresh: bool = False) -> HTMLResponse:
    code = tag.strip().upper()
    ctx: dict = {"active_page": "tracker", "code": code, "error": None, "not_found": False, "v": None,
                 "min_n": gate.MIN_SIGNALS, "min_days": gate.MIN_SIGNAL_DAYS, "cost_bp": round(gate.ROUND_TRIP_COST * 10000),
                 "first_eval_t": _first_eval_t(),
                 "forward_since": CONFIG.forward_since}
    if code not in glossary.TAGS:
        ctx["not_found"] = True
        return _render("pattern.html", ctx, status_code=404)
    try:
        raw, _wall, _hit = _PATTERN_CACHE.get_or_compute(("pattern", code, engine.latest_signal_date()), lambda: patternmod.load(code), fresh=fresh, version=_data_version())
        forward = full = None
        if CONFIG.forward_since:
            forward = next((r for r in _cached_view_rows(CONFIG.forward_since)[0] if r["tag"] == code), None)
        full = next((r for r in _cached_view_rows(None)[0] if r["tag"] == code), None)
        ctx["v"] = patternmod.build_view(raw, forward, full, _rule_all_targets(code))
        ctx["research_row"] = None
        # /research is private (_PRIVATE_PATHS); its per-pattern numbers stay private too (owner decision 6 Dec 2026: the public
        # /pattern page showed the intervals, q-value, folds and regimes while only hiding the link).
        rp = None if _is_public() else _research_snapshot()[0]
        if rp:
            r = rp["results"].get("all", {}).get("full", {}).get(code)
            ctx["research_row"] = _research_row(code, r) if r else None
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("pattern.html", ctx)


@app.get("/stock/{ticker}", response_class=HTMLResponse)
def stock_detail(ticker: str, capital: float | None = None, risk_pct: float | None = None) -> HTMLResponse:
    t = ticker.strip().upper()
    # Defaults come from .env, the same settings the Telegram digest uses (VG_ACCOUNT_BALANCE, VG_RISK_PCT, VG_FEE_PCT, ...).
    if capital is None and CONFIG.account_balance > 0:
        capital = CONFIG.account_balance / 1_000_000
    if risk_pct is None:
        risk_pct = CONFIG.risk_pct * 100
    ctx: dict = {"active_page": "stock", "section": "stock", "ticker": t, "error": None, "not_found": False, "v": None,
                 "capital": capital, "risk_pct": risk_pct}
    if not stockmod.TICKER_RE.match(t):
        ctx["not_found"] = True
        return _render("stock.html", ctx, status_code=404)
    try:
        raw, _w, _h = _STOCK_CACHE.get_or_compute(("stock", t), lambda: stockmod.load(t), version=_data_version())
        if raw is None:
            ctx["not_found"] = True
            return _render("stock.html", ctx, status_code=404)
        rp = min(max(risk_pct, 0.1), 5.0)
        ctx["risk_pct"] = rp
        # The same 15-session retail flow as /retail-flow and the boxes on / (retailflow.one), on its own: a failure only hides that panel.
        try:
            rraw = _ANALYSIS_CACHE.get_or_compute(("rf-one", t), lambda: retailflowmod.load_one(t), version=_data_version())[0]
            ctx["rfo"] = retailflowmod.one(rraw, t)
            ctx["rf_status_short"] = retail_research.status(_retail_test())
        except Exception as exc:  # noqa: BLE001
            ctx["rfo"], ctx["rfo_error"] = None, type(exc).__name__
        # The transaction chart (running net by broker group), 6 months, on its own: a failure only hides that panel.
        try:
            txraw = _ANALYSIS_CACHE.get_or_compute(("txchart", t, txchartmod.DEFAULT_RANGE), lambda: txchartmod.load(t, txchartmod.DEFAULT_RANGE), version=_data_version())[0]
            ctx["txv"] = txchartmod.build_view(txraw, t, txchartmod.DEFAULT_RANGE, uid="txs")
        except Exception as exc:  # noqa: BLE001
            ctx["txv"], ctx["tx_error"] = None, type(exc).__name__
        balance = capital * 1_000_000 if capital and capital > 0 else None
        ctx["v"] = stockmod.build_view(raw, _track_by_tag(), balance=balance, risk_pct=rp / 100, fee=CONFIG.fee_pct, zone_evidence=_zone_evidence())
        ctx["rule_test"] = _rule_test_for([t["code"] for t in ctx["v"]["tags_today"]])
        ctx["in_wl"] = t in _watchlist()                 # the star on the title card: add or remove (POST /watchlist/add|remove)
    except Exception as exc:  # noqa: BLE001 — DB down / schema not applied: show it, don't hide it
        ctx["error"] = f"{type(exc).__name__}: {exc}"
    return _render("stock.html", ctx)


@app.get("/healthz")
def healthz():
    return {"ok": True}
