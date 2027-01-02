"""The judge front door at /: the built Vite page, its routes and assets.

GET / must be the Qafloor landing page (not the old 401 room text) and the
demo and sign-in targets must be real, public, 200 routes. Assets are served
from frontend/dist/assets under /assets/ with a path guard.
"""
from __future__ import annotations

import http.client
import threading
from pathlib import Path

import pytest

from cashflow.web import app as web_app

LANDING_DIST = Path(web_app.LANDING_DIST)

pytestmark = pytest.mark.skipif(
    not (LANDING_DIST / "index.html").is_file(),
    reason="frontend build missing; run npm run build in frontend/",
)


@pytest.fixture()
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def get_raw(port: int, path: str, method: str = "GET",
           headers: dict[str, str] | None = None) -> tuple[int, dict, bytes]:
    """Same as get but keeps the body as bytes, for binary files."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse()
        body = response.read()
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        return response.status, response_headers, body
    finally:
        conn.close()


def get(port: int, path: str, method: str = "GET",
        headers: dict[str, str] | None = None) -> tuple[int, dict, str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse()
        body = response.read().decode("utf-8", errors="replace")
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        return response.status, response_headers, body
    finally:
        conn.close()


def test_root_serves_the_qafloor_hero(live: int) -> None:
    status, headers, body = get(live, "/")
    assert status == 200, status
    assert "QA FLOOR" in body
    assert "Open the demo" in body
    assert "Director sign in" in body
    assert "Director session cookie required" not in body
    assert "text/html" in headers.get("content-type", "")
    # The front door is allowed the font and scene hosts; the room keeps the
    # strict CSP. A landing CSP that dropped fonts would silently lose Sora.
    assert "fonts.googleapis.com" in headers.get("content-security-policy", "")
    assert "prod.spline.design" in headers.get("content-security-policy", "")


def test_landing_header_carries_sign_up_next_to_sign_in(live: int) -> None:
    status, _headers, body = get(live, "/")
    assert status == 200
    assert 'href="/signup"' in body, "the header must offer sign up"
    assert 'href="/login"' in body, "the header must keep sign in"
    assert body.index('href="/signup"') < body.index('href="/login"'), (
        "sign up must sit next to sign in, not after it"
    )
    # Both are plain header links, not buttons that submit anything.
    assert body.count("<form") == 0, "the header must not carry a form"


def test_index_html_is_the_landing_page(live: int) -> None:
    status, _headers, body = get(live, "/index.html")
    assert status == 200
    assert "QA FLOOR" in body


def test_demo_and_login_are_public_200_routes(live: int) -> None:
    for path in ("/demo", "/login"):
        status, _headers, body = get(live, path)
        assert status == 200, f"{path} returned {status}"
        assert body


def test_landing_assets_are_served_under_assets(live: int) -> None:
    js_status, js_headers, js_body = get(live, "/assets/app.js")
    assert js_status == 200
    assert js_headers["content-type"].startswith("text/javascript")
    assert len(js_body) > 10000, "the app bundle looks empty"

    css_status, css_headers, _css_body = get(live, "/assets/index.css")
    assert css_status == 200
    assert css_headers["content-type"].startswith("text/css")


def test_asset_path_traversal_is_refused(live: int) -> None:
    status, _headers, body = get(live, "/assets/../src/cashflow/web/app.py")
    assert status == 404
    assert "def do_GET" not in body

@pytest.mark.parametrize(
    "path,content_type",
    [
        ("/hero-loop.mp4", "video/mp4"),
        ("/hero-poster.webp", "image/webp"),
        ("/scene.splinecode", "application/octet-stream"),
    ],
)
def test_landing_root_files_are_served(live: int, path: str, content_type: str) -> None:
    """Hero media and the Spline scene live at the build root, outside /assets/."""
    status, headers, body = get_raw(live, path)
    assert status == 200, f"{path} returned {status}"
    assert headers["content-type"].startswith(content_type), path
    assert "etag" in headers, f"{path} should carry an ETag"
    assert headers["cache-control"].startswith("public, max-age=3600"), path
    # The served bytes are the built file, byte for byte.
    assert body == (LANDING_DIST / path.lstrip("/")).read_bytes(), path


def test_landing_root_file_etag_revalidates(live: int) -> None:
    status, headers, body = get(live, "/hero-poster.webp")
    assert status == 200
    assert body
    status2, _headers, body2 = get(
        live, "/hero-poster.webp", headers={"If-None-Match": headers["etag"]}
    )
    assert status2 == 304
    assert body2 == ""


def test_landing_root_traversal_is_refused(live: int) -> None:
    status, _headers, body = get(live, "/../src/cashflow/web/app.py")
    assert status == 404
    assert "def do_GET" not in body


def test_landing_favicons_are_served(live: int) -> None:
    for path, content_type in (
        ("/favicon.svg", "image/svg+xml"),
        ("/apple-touch-icon.png", "image/png"),
        ("/apple-touch-icon.svg", "image/svg+xml"),
    ):
        status, headers, body = get_raw(live, path)
        assert status == 200, f"{path} returned {status}"
        assert headers["content-type"].startswith(content_type), path
        assert body == (LANDING_DIST / path.lstrip("/")).read_bytes(), path
