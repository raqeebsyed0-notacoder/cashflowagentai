"""The completed liquid-glass sample dashboard and its two entry points.

/demo is the public read-only sample. The signed-in demo tenant's /room serves
the same build. A real tenant still gets the workspace page, and /room without
a session is still 401.
"""
from __future__ import annotations

import http.client
import threading
from urllib.parse import urlencode

import pytest

from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app


def _call(port, method, path, body=None, cookie=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    headers = {}
    data = None
    if body is not None:
        data = urlencode(body)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if cookie:
        headers["Cookie"] = cookie
    conn.request(method, path, body=data, headers=headers)
    r = conn.getresponse()
    text = r.read().decode("utf-8", errors="replace")
    cookies = [v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie"]
    headers_out = {k.lower(): v for k, v in r.getheaders()}
    conn.close()
    return r.status, text, headers_out, "; ".join(cookies)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    db = tmp_path / "tenants.db"
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(db))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(db)
    tenant = store.create_tenant("Aurora Demo", demo=True, ttl_days=30)
    invite = store.invite_user(tenant["id"], "demo@example.com", "director")
    store.close()
    web_app._RATE_HITS.clear()
    web_app._LOGIN_FAILS.clear()
    yield server.server_address[1], {
        "email": "demo@example.com",
        "token": invite["token"],
    }
    server.shutdown()
    server.server_close()


def _accept(port, email, token):
    status, _, _, cookies = _call(
        port, "POST", "/invite/accept",
        {"email": email, "token": token,
         "password": "demo-password-123", "confirm": "demo-password-123"},
    )
    assert status == 302, status
    return cookies


def test_demo_serves_the_completed_sample_dashboard(env):
    port, _ = env
    status, body, headers, cookies = _call(port, "GET", "/demo")
    assert status == 200, body[:400]
    assert "Weather Forecast" in body
    assert "Calfin Danang" in body
    assert "Know when cash hits the floor" not in body
    assert "<form" not in body
    assert "csrf_token" not in body
    assert cookies == ""
    assert headers.get("x-frame-options") == "DENY"


def test_demo_background_asset_serves(env):
    port, _ = env
    status, body, headers, _ = _call(
        port, "GET", "/static/qafloor-dashboard/aurora-demo/assets/storm-background.jpg")
    assert status == 200
    assert headers.get("content-type") == "image/jpeg"
    # The body is binary, so the test compares the served length, not a
    # decoded string.
    assert headers.get("content-length") == "206194"


def test_demo_tenant_room_serves_the_same_dashboard(env):
    port, t = env
    cookie = _accept(port, t["email"], t["token"])
    status, body, _, _ = _call(port, "GET", "/room", cookie=cookie)
    assert status == 200, body[:400]
    assert "Weather Forecast" in body
    assert "Calfin Danang" in body
    assert "Know when cash hits the floor" not in body
    assert "Tenant workspace" not in body


def test_room_requires_sign_in_and_dashboard_redirects(env):
    port, _ = env
    status, body, _, _ = _call(port, "GET", "/room")
    assert status == 401
    assert "401" in body
    status, _, headers, _ = _call(port, "GET", "/dashboard")
    assert status == 302
    assert headers.get("location") == "/room"