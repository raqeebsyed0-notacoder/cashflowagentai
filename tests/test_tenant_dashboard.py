"""The signed-in Aurora dashboard: auth boundary, live figures, live Qa chat.

/room is the tenant page (sign-in required), /portal keeps the approval room,
and the dashboard's chat panel posts JSON to /chat with the tenant's CSRF.
"""
from __future__ import annotations

import http.client
import json
import re
import threading
from html.parser import HTMLParser
from urllib.parse import urlencode

import pytest

from cashflow import demo_case, qa_chat
from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app
from cashflow.web import dashboard as dashboard_ui
from preflight_helpers import onboard_cookie


class _Buttons(HTMLParser):
    """Collect every <button> and <a> with its form/href context."""

    def __init__(self) -> None:
        super().__init__()
        self.buttons: list[dict] = []
        self._form_depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._form_depth += 1
        elif tag == "button":
            self.buttons.append({
                "type": a.get("type", ""),
                "in_form": self._form_depth > 0,
                "has_form_attr": bool(a.get("form")),
                "href": a.get("href", ""),
                "data_href": a.get("data-href", ""),
            })

    def handle_endtag(self, tag):
        if tag == "form" and self._form_depth:
            self._form_depth -= 1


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
    tenant = store.create_tenant("Aurora Trading", ttl_days=30)
    invite = store.invite_user(tenant["id"], "viewer@example.com", "viewer")
    store.close()
    web_app._RATE_HITS.clear()
    web_app._LOGIN_FAILS.clear()
    yield server.server_address[1], {
        "tenant_id": tenant["id"],
        "email": "viewer@example.com",
        "token": invite["token"],
    }
    server.shutdown()
    server.server_close()


def call(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    h = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body)
        h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    text = r.read().decode("utf-8", errors="replace")
    hdrs = {k.lower(): v for k, v in r.getheaders()}
    cookies = [v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie"]
    conn.close()
    return r.status, text, hdrs, "; ".join(cookies)


def accept(port, email, token):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.request("POST", "/invite/accept", body=urlencode({"email": email, "token": token}),
                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    r = conn.getresponse()
    r.read()
    cookies = [v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie"]
    conn.close()
    assert r.status == 302, r.status
    return "; ".join(cookies)


def _csrf(html: str) -> str:
    # The chat page carries the token in a hidden form field; the dashboard
    # carries it in a meta tag. Both are the same session token.
    for pattern in (r'name=["\']csrf_token["\'] value=["\']([A-Za-z0-9_-]{20,})["\']',
                    r'<meta name="csrf-token" content="([A-Za-z0-9_-]{20,})"'):
        m = re.search(pattern, html)
        if m:
            return m.group(1)
    raise AssertionError("page has no CSRF token")


def test_room_requires_sign_in(env):
    port, _ = env
    status, body, _, _ = call(port, "GET", "/room")
    assert status == 401
    assert "401" in body


def test_signed_in_room_serves_workspace_without_sample_figures(env):
    port, t = env
    cookie = accept(port, t["email"], t["token"])
    status, page, headers, _ = call(port, "GET", "/room", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    assert "Qafloor" in page
    # The tenant name comes from the store, not the email and not a demo name.
    assert "Aurora Trading" in page
    assert "viewer@example.com" not in page
    assert "Layla Hassan" not in page
    # A real tenant never sees the sample ledger or its figures.
    for figure in ("14,000", "-82,000", "96,000"):
        assert figure not in page
    assert "Tenant workspace" in page
    # The workspace keeps the security headers; it is not the dashboard app.
    csp = headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert headers.get("x-content-type-options") == "nosniff"
    # No dead controls.
    parser = _Buttons()
    parser.feed(page)
    for b in parser.buttons:
        assert b["in_form"] or b["has_form_attr"] or b["href"] or b["data_href"], b


def test_dashboard_chat_posts_json_with_csrf(env):
    port, t = env
    cookie = accept(port, t["email"], t["token"])
    onboard_cookie(port, cookie)
    # The chat page carries the CSRF token; the workspace links to it.
    status, page, _, _ = call(port, "GET", "/chat", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    csrf = _csrf(page)
    # Without CSRF: refused.
    status, _, _, _ = call(port, "POST", "/chat",
                           {"message": "what is the lowest balance?", "csrf_token": "bad"},
                           headers={"Cookie": cookie})
    assert status == 403
    # With the page's token: a real server reply with figures.
    status, raw, _, _ = call(port, "POST", "/chat",
                             {"message": "what is the lowest balance?", "csrf_token": csrf},
                             headers={"Cookie": cookie})
    assert status == 200, raw[:400]
    data = json.loads(raw)
    assert data["ok"] is True
    assert data["reply"]
    assert data["figures"]
    record = qa_chat.load_conversation(f"tenant-{t['tenant_id']}")
    assert record and len(record["messages"]) == 2


def test_redirects_lead_to_room(env):
    port, _ = env
    for path in ("/dashboard/", "/dashboard"):
        status, _, headers, _ = call(port, "GET", path)
        assert status == 302 and headers.get("location") == "/room", (path, status)


def test_dashboard_assets_serve(env):
    port, _ = env
    for path, ctype in (
        ("/static/qafloor-dashboard/fonts.css", "text/css"),
        ("/static/qafloor-dashboard/app.js", "text/javascript"),
        ("/static/qafloor-dashboard/assets/qafloor-bg.mp4", "video/mp4"),
    ):
        status, _, headers, _ = call(port, "GET", path)
        assert status == 200 and headers.get("content-type", "").startswith(ctype), path
