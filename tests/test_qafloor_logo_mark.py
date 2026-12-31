"""The founder's Qafloor logo: one asset pair, used on every surface.

The black original is the founder's file, filed byte for byte. The light
variant changes one fill and nothing else. The dashboard copies must equal
the frontend copies so a build cannot drift them apart.
"""
from __future__ import annotations

import hashlib
import http.client
import threading
from pathlib import Path

import pytest

from cashflow.web import app as web_app

REPO = Path(web_app.__file__).resolve().parents[3]
FRONTEND_ASSETS = REPO / "frontend" / "src" / "assets"
DASHBOARD_ASSETS = (
    Path(web_app.__file__).resolve().parent
    / "static"
    / "qafloor-dashboard"
    / "aurora-demo"
)
BLACK = "qafloor-logo-black.svg"
LIGHT = "qafloor-logo-light.svg"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture()
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def test_asset_pair_exists_and_is_byte_identical_across_surfaces():
    for name in (BLACK, LIGHT):
        assert (FRONTEND_ASSETS / name).is_file(), name
        assert (DASHBOARD_ASSETS / name).is_file(), name
        assert _sha(FRONTEND_ASSETS / name) == _sha(DASHBOARD_ASSETS / name), name


def test_light_variant_changes_only_the_fill():
    black = (FRONTEND_ASSETS / BLACK).read_text(encoding="utf-8")
    light = (FRONTEND_ASSETS / LIGHT).read_text(encoding="utf-8")
    assert black.count("fill: #231f20;") == 1
    assert light.count("fill: #ffffff;") == 1
    # Same viewBox and shapes: only the colour token differs.
    assert black.replace("fill: #231f20;", "") == light.replace(
        "fill: #ffffff;", ""
    )
    assert 'viewBox="0 0 564 178"' in black


def test_login_and_demo_serve_the_logo_asset(live: int) -> None:
    for path in ("/login", "/demo"):
        status, _headers, body = _get(live, path)
        assert status == 200, f"{path} returned {status}"
        assert "qafloor-logo-black.svg" in body or "qafloor-logo-light.svg" in body, path
        assert 'alt="Qafloor"' in body, path


def test_dashboard_header_carries_the_logo_and_not_the_placeholder(live: int) -> None:
    _status, _headers, body = _get(live, "/demo")
    assert 'class="brand-logo"' in body
    assert 'alt="Qafloor"' in body
    # The old grid-icon mark in the rail is gone; the header is the brand.
    assert 'id="logoClip"' not in body


def test_landing_built_html_carries_the_logo() -> None:
    index = REPO / "frontend" / "dist" / "index.html"
    assert index.is_file(), "frontend build missing; run npm run build in frontend/"
    body = index.read_text(encoding="utf-8")
    assert "qafloor-logo-light-" in body and ".svg" in body
    assert body.count('alt="Qafloor"') >= 2


def _get(port: int, path: str) -> tuple[int, dict, str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return (
            response.status,
            {key.lower(): value for key, value in response.getheaders()},
            response.read().decode("utf-8", errors="replace"),
        )
    finally:
        conn.close()