"""N4-PERF: the Aurora dashboard's first-load byte budget and asset caching.

Pins the perf gate from the Qafloor production-readiness run:

* every local asset the signed-in dashboard page names first-load sums to no
  more than 2.5 MB. The page is ~45 KB, the fontsheet <1 KB, the script ~8 KB,
  four Inter faces ~370 KB, the background video ~249 KB and its poster ~39 KB.
  The budget is measured from the files the page actually names, so adding an
  asset to index.html without paying for it fails the test rather than being
  absorbed by the total;
* fonts.css declares at most six @font-face rules, only the Inter family the
  page uses, only the weights 400/500/600/700 the page's CSS asks for, and
  every url points at a file that exists;
* /static/qafloor-dashboard/<asset> answers 200 with
  Cache-Control: public, max-age=31536000, immutable and an ETag that is the
  sha256 of the bytes. A repeat request with that ETag answers 304 with an
  empty body; a wrong ETag still answers 200 with the full body.
* HTML stays no-store: the dashboard template and /login. Static CSS outside
  the dashboard (room.css) stays no-store too, so the immutable cache is
  limited to the dashboard build assets and never to a rendered page.

Isolation: the live server is a real ThreadingHTTPServer on an ephemeral
loopback port, exactly like tests/test_web_server_lifecycle.py. Each test gets
its own receipt file under tmp_path; the suite-wide CASHFLOW_AUDIT_FILE fixture
keeps the audit trail out of the working tree.
"""

from __future__ import annotations

import hashlib
import http.client
import re
import threading
from pathlib import Path

import pytest

import cashflow.web.app as web

FIRST_LOAD_BUDGET = 2_500_000
FONT_FACE_LIMIT = 6
DASHBOARD_PREFIX = "/static/qafloor-dashboard"
IMMUTABLE = "public, max-age=31536000, immutable"

# Every src=/href= on the dashboard template, including the poster and video.
PAGE_ASSET = re.compile(r'(?:(?:src|href)|poster)="([^"]+)"')
FONT_FACE = re.compile(r"@font-face\s*\{")
FONT_FILE = re.compile(r'url\("\./fonts/([^"]+)"\)')
FONT_FAMILY = re.compile(r"font-family:\s*'([^']+)'")
FONT_WEIGHT = re.compile(r"font-weight:\s*(\d+)")


class Client:
    """One connection per request, no redirect following, bounded timeout."""

    def __init__(self, port: int, timeout: float = 10.0) -> None:
        self._port = port
        self._timeout = timeout

    def get(
        self,
        path: str,
        if_none_match: str | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        headers = {"If-None-Match": if_none_match} if if_none_match else {}
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=self._timeout)
        try:
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            body = response.read()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, body
        finally:
            connection.close()


@pytest.fixture()
def live(tmp_path: Path) -> int:
    """The real app server on an ephemeral loopback port."""
    receipt = tmp_path / "approvals.json"
    web.Handler.session = web.AppraisalSession(receipt)
    server = web.Server(web.Handler, "127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
        assert not thread.is_alive(), "the server thread survived shutdown()"


def test_first_load_asset_bytes_under_budget() -> None:
    """The signed-in dashboard's first load is under 2.5 MB, measured not assumed."""
    html = (web.DASHBOARD_DIR / "index.html").read_text(encoding="utf-8")
    referenced = {
        url for url in PAGE_ASSET.findall(html) if url.startswith(DASHBOARD_PREFIX + "/")
    }
    assert referenced, "the dashboard template must name its assets"
    total = 0
    detail: dict[str, int] = {}
    for url in sorted(referenced):
        path = web.STATIC_DIR / url.removeprefix("/static/")
        assert path.is_file(), f"the page names a missing asset: {url}"
        detail[url] = path.stat().st_size
        total += detail[url]
    assert total <= FIRST_LOAD_BUDGET, (
        f"first load is {total} bytes, over the {FIRST_LOAD_BUDGET} budget: {detail}"
    )
    # The budget is not met by hiding the video: it must actually be small.
    video = detail.get(f"{DASHBOARD_PREFIX}/assets/qafloor-bg.mp4")
    poster = detail.get(f"{DASHBOARD_PREFIX}/assets/qafloor-bg-poster.jpg")
    assert video is not None and video <= 1_200_000, f"background video is {video} bytes"
    assert poster is not None and poster <= 60_000, f"poster is {poster} bytes"


def test_fonts_css_is_trimmed_to_the_faces_the_page_uses() -> None:
    """No Poppins, no Source Serif, no unused weights; every url resolves."""
    css = (web.DASHBOARD_DIR / "fonts.css").read_text(encoding="utf-8")
    faces = FONT_FACE.findall(css)
    assert len(faces) <= FONT_FACE_LIMIT, f"fonts.css declares {len(faces)} @font-face rules"
    assert set(FONT_FAMILY.findall(css)) == {"Inter"}, "only Inter is used by the page"
    assert sorted({int(w) for w in FONT_WEIGHT.findall(css)}) == [400, 500, 600, 700]
    files = FONT_FILE.findall(css)
    assert len(files) == len(faces), "each @font-face must carry exactly one src"
    for name in files:
        assert (web.DASHBOARD_DIR / "fonts" / name).is_file(), f"missing font: {name}"


def test_dashboard_assets_send_immutable_cache_and_etag(live: int) -> None:
    """Dashboard assets are immutable for a year and validate with a 304."""
    client = Client(live)
    paths = [
        f"{DASHBOARD_PREFIX}/fonts.css",
        f"{DASHBOARD_PREFIX}/app.js",
        f"{DASHBOARD_PREFIX}/assets/qafloor-bg.mp4",
        f"{DASHBOARD_PREFIX}/assets/qafloor-bg-poster.jpg",
    ]
    for path in paths:
        status, headers, body = client.get(path)
        assert status == 200, f"{path} answered {status}"
        assert headers["cache-control"] == IMMUTABLE, f"{path} cache-control: {headers.get('cache-control')}"
        etag = headers["etag"]
        assert etag.startswith('"') and etag.endswith('"'), f"{path} ETag is not quoted: {etag!r}"
        assert etag == f'"{hashlib.sha256(body).hexdigest()[:32]}"', f"{path} ETag is not the sha256 prefix"
        # Repeat view: one 304, no body, same validators and policy.
        status2, headers2, body2 = client.get(path, if_none_match=etag)
        assert status2 == 304, f"{path} repeat answered {status2}, expected 304"
        assert body2 == b"", f"{path} 304 carried a {len(body2)}-byte body"
        assert headers2["etag"] == etag
        assert headers2["cache-control"] == IMMUTABLE
        # A wrong validator must not be silently honoured.
        status3, _, body3 = client.get(path, if_none_match='"not-the-etag"')
        assert status3 == 200 and body3 == body, f"{path} answered {status3} to a bogus If-None-Match"


def test_html_pages_stay_no_store(live: int) -> None:
    """Rendered and template HTML are never pinned to a cache."""
    client = Client(live)
    for path in (f"{DASHBOARD_PREFIX}/index.html", "/login"):
        status, headers, body = client.get(path)
        assert status == 200, f"{path} answered {status}"
        assert headers["cache-control"] == "no-store", f"{path} cache-control: {headers.get('cache-control')}"
        assert "etag" not in headers, f"{path} must not carry an ETag"


def test_non_dashboard_static_stays_no_store(live: int) -> None:
    """The immutable cache is scoped to the dashboard, not all of /static."""
    client = Client(live)
    status, headers, body = client.get("/static/room.css")
    assert status == 200
    assert headers["cache-control"] == "no-store"
    assert "etag" not in headers
    assert body, "room.css must still serve its bytes"