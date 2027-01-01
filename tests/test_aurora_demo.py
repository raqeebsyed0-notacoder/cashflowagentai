"""The read-only Qafloor sample dashboard and its two entry points.

/demo is the public sample. The signed-in demo tenant's /room serves the same
dashboard with a working Sign out. A real tenant still gets the workspace
page, and /room without a session is still 401.
"""
from __future__ import annotations

import http.client
import re
import threading
from urllib.parse import urlencode

import pytest

from cashflow import mcp_server, qa_chat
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
    # Prepare the sample pack so the approvals panel carries real fields.
    prepared = mcp_server.prepare_pack(
        "confirm_payment_date", session_key=mcp_server.env_session_key()
    )
    assert prepared.get("ok"), prepared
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


def _assert_sample_content(body, signed_in=False):
    for forbidden in ("Weather Forecast", "Calfin", "Strom", "Jakarta", 'href="#"', "{{"):
        assert forbidden not in body, forbidden
    expected_pill = (
        "SAMPLE DATA · SIGNED IN · READ ONLY" if signed_in else "SAMPLE READ ONLY. No login."
    )
    for figure in (
        "AED 145,000.00",
        "AED 234,000.00",
        "AED 345,000.00",
        "AED 14,000.00",
        "AED -82,000.00",
        "Prepared, waiting for director",
        "What the action does",
        "Simulated send draft",
        expected_pill,
    ):
        assert figure in body, figure
    for anchor in ("#overview", "#forecast", "#approvals", "#ledger"):
        assert f'href="{anchor}"' in body, anchor


def test_demo_serves_the_qafloor_sample_dashboard(env):
    port, _ = env
    status, body, headers, cookies = _call(port, "GET", "/demo")
    assert status == 200, body[:400]
    _assert_sample_content(body)
    # Public sample: no auth form, no CSRF, no cookies.
    assert "<form" not in body
    assert "csrf_token" not in body
    assert 'href="/login"' in body
    assert cookies == ""
    assert headers.get("x-frame-options") == "DENY"


def test_demo_tenant_room_serves_the_same_dashboard_with_sign_out(env):
    port, t = env
    cookie = _accept(port, t["email"], t["token"])
    status, body, _, _ = _call(port, "GET", "/room", cookie=cookie)
    assert status == 200, body[:400]
    _assert_sample_content(body, signed_in=True)
    # Signed in: Sign out posts to /logout with the page's CSRF token.
    assert 'action="/logout"' in body
    assert 'name="csrf_token"' in body
    assert "Sign out" in body
    assert 'href="/login"' not in body
    token = re.search(r'name="csrf_token" value="([^"]+)"', body)
    assert token, body[:500]
    status, _, headers, _ = _call(
        port, "POST", "/logout", {"csrf_token": token.group(1)}, cookie=cookie
    )
    assert status == 303, status
    assert headers.get("location") == "/login"


def test_demo_get_does_not_write_a_chat_record(env):
    port, _ = env
    key = mcp_server.env_session_key()
    chat_path = qa_chat.resolve_chat_path(key)
    qa_chat.save_conversation(
        key,
        {
            "session_key": key or "",
            "csrf": "existing",
            "created_at": "2026-12-31T00:00:00+00:00",
            "messages": [
                {"at": "2026-12-31T00:00:00+00:00", "role": "tenant", "text": "keep"}
            ],
        },
    )
    before = chat_path.read_text(encoding="utf-8")
    _call(port, "GET", "/demo")
    _call(port, "GET", "/demo")
    after = chat_path.read_text(encoding="utf-8")
    assert before == after


def test_room_requires_sign_in_and_dashboard_redirects(env):
    port, _ = env
    status, body, _, _ = _call(port, "GET", "/room")
    assert status == 401
    assert "401" in body
    status, _, headers, _ = _call(port, "GET", "/dashboard")
    assert status == 302
    assert headers.get("location") == "/room"