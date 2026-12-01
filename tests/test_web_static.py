"""Static assets (15 Nov 2026): stylesheets, scripts and the two fonts are served from /static, cached by content hash, behind the login."""

import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from vg.web import app as webapp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent / "src" / "vg" / "web"


@pytest.fixture()
def c():
    return TestClient(webapp.app)


def test_static_url_adds_a_content_hash_that_changes_with_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "_STATIC_DIR", tmp_path)
    monkeypatch.setattr(webapp, "_STATIC_HASH", {})
    (tmp_path / "a.css").write_text("a{}")
    first = webapp.static_url("a.css")
    assert re.fullmatch(r"/static/a\.css\?v=[0-9a-f]{10}", first)
    (tmp_path / "a.css").write_text("a{color:red}")
    assert webapp.static_url("a.css") != first
    assert webapp.static_url("missing.css") == "/static/missing.css"          # a missing file still yields a plain address, never an error


def test_stylesheets_scripts_and_fonts_are_served_with_the_right_type(c):
    assert c.get("/static/css/base.css").headers["content-type"].startswith("text/css")
    assert "javascript" in c.get("/static/js/base.js").headers["content-type"]
    for f in ("dm-sans-latin.woff2", "space-grotesk-latin.woff2"):
        r = c.get(f"/static/fonts/{f}")
        assert r.status_code == 200 and r.content[:4] == b"wOF2"


def test_hashed_and_font_addresses_are_cached_for_a_year_and_others_are_revalidated(c):
    assert c.get("/static/css/base.css?v=abc").headers["cache-control"] == "private, max-age=31536000, immutable"
    assert c.get("/static/fonts/dm-sans-latin.woff2").headers["cache-control"] == "private, max-age=31536000, immutable"
    assert c.get("/static/css/base.css").headers["cache-control"] == "private, no-cache"
    assert c.get("/healthz").headers["cache-control"] == "no-store"            # pages themselves are still never cached


def test_a_page_links_its_assets_by_hashed_address_and_loads_nothing_from_google(c):
    html = c.get("/guide").text
    assert re.search(r'<link rel="stylesheet" href="/static/css/base\.css\?v=[0-9a-f]{10}">', html)
    assert re.search(r'<script src="/static/js/base\.js\?v=[0-9a-f]{10}" defer></script>', html)
    assert 'rel="preload" href="/static/fonts/dm-sans-latin.woff2"' in html
    assert "googleapis" not in html and "gstatic" not in html
    assert "googleapis" not in (ROOT / "static" / "css" / "base.css").read_text()


def test_every_static_address_a_template_names_exists():
    for path in (ROOT / "templates").glob("*.html"):
        for rel in re.findall(r"static_url\('([^']+)'\)", path.read_text(encoding="utf-8")):
            assert (ROOT / "static" / rel).is_file(), (path.name, rel)


def test_static_files_stay_public_so_the_public_site_and_login_page_have_styles(monkeypatch):
    from vg.config import CONFIG
    monkeypatch.setattr(CONFIG, "web_password", "correct-horse-battery", raising=False)
    monkeypatch.setattr(CONFIG, "web_user", "vg", raising=False)
    r = TestClient(webapp.app).get("/static/css/base.css")
    assert r.status_code == 200


def test_text_columns_are_marked_to_read_from_the_left():
    js = (ROOT / "static" / "js" / "base.js").read_text()
    assert "t-left" in js and "t-left" in (ROOT / "static" / "css" / "base.css").read_text()


def test_research_keeps_the_verdict_counts_visible_and_folds_the_explanation():
    html = (ROOT / "templates" / "research.html").read_text(encoding="utf-8")
    status = html.index('<p class="r-status">')
    assert status < html.index('<details class="howto"><summary>How the two questions are answered</summary>')
    assert "signal before costs: <b>{{ n_signal }} of {{ n_patterns }}</b>" in html and "pays after costs" in html
    assert "details.howto" in (ROOT / "static" / "css" / "base.css").read_text(encoding="utf-8")
