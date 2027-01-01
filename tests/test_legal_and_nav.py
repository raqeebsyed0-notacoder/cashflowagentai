"""Legal pages, dashboard nav wiring and the viewer approval boundary.

GET /terms and GET /privacy are public and carry the same limits line. The
signed-in dashboard's side menu points only at real routes, and a viewer
never sees an approve action on the dashboard or the approval room.
"""
from __future__ import annotations

import http.client
import re
import threading
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode

import pytest

from cashflow import mcp_server
from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app
from invite_flow import accept_invite, tenant_cookies
from cashflow.web.app import DISCLAIMER_LINE

DISCLAIMER = (
    "Estimates from stated assumptions. Not financial advice. "
    "No funds move. Sample data."
)
ROOM_DIR = Path(web_app.TEMPLATES_DIR)


class _NavLinks(HTMLParser):
    """Collect the hrefs of the sidebar's main nav."""

    def __init__(self) -> None:
        super().__init__()
        self.in_nav = 0
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "nav" and a.get("class") == "nav":
            self.in_nav += 1
        elif self.in_nav and tag == "a":
            self.links.append(a.get("href", ""))

    def handle_endtag(self, tag):
        if tag == "nav" and self.in_nav:
            self.in_nav -= 1


def _user_id(email):
    """The director's user id in the throwaway tenant database."""
    import os
    import sqlite3

    con = sqlite3.connect(os.environ["QAFLOOR_TENANT_DB"])
    con.row_factory = sqlite3.Row
    try:
        row = con.execute(
            "SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    finally:
        con.close()
    assert row is not None, f"director {email!r} missing from the tenant database"
    return row["id"]



@pytest.fixture()
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    monkeypatch.setattr(web_app, "CASHFLOW_DIRECTOR_TOKEN", "test-director-token")
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(str(tmp_path / "tenants.db"))
    tenant = store.create_tenant("Aurora Trading", ttl_days=30)
    viewer_invite = store.invite_user(tenant["id"], "viewer@example.com", "viewer")
    director_invite = store.invite_user(tenant["id"], "director@example.com", "director")
    store.close()
    yield {
        "port": server.server_address[1],
        "tenant_id": tenant["id"],
        "viewer": ("viewer@example.com", viewer_invite["token"]),
        "director": ("director@example.com", director_invite["token"]),
    }
    server.shutdown()
    server.server_close()


def call(port: int, method: str, path: str, body=None, cookie: str | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if cookie:
        headers["Cookie"] = cookie
    conn.request(method, path, body=urlencode(body or {}), headers=headers)
    response = conn.getresponse()
    text = response.read().decode("utf-8", errors="replace")
    cookies = "; ".join(
        value.split(";")[0] for key, value in response.getheaders()
        if key.lower() == "set-cookie"
    )
    conn.close()
    return response.status, text, cookies


def accept(port: int, email: str, token: str) -> str:
    status, _, cookies = accept_invite(port, email, token)
    assert status == 302, status
    assert tenant_cookies(cookies), "invite acceptance set no session cookies"
    return cookies


def login_director(port: int) -> str:
    status, _, cookies = call(port, "POST", "/login",
                             {"director_token": "test-director-token"})
    assert status == 302, status
    return cookies.split(";")[0]


def nav_links(page: str) -> list[str]:
    parser = _NavLinks()
    parser.feed(page)
    return parser.links


def test_terms_page_is_public_and_states_the_limits(live):
    status, body, _ = call(live["port"], "GET", "/terms")
    assert status == 200, status
    assert "Terms of use" in body
    assert "Estimates from stated assumptions" in body
    assert "Not financial advice" in body
    assert "No funds move" in body
    assert "Sample data" in body
    assert "401" not in body


def test_privacy_page_is_public_and_states_the_limits(live):
    status, body, _ = call(live["port"], "GET", "/privacy")
    assert status == 200, status
    assert "Privacy" in body
    assert "Estimates from stated assumptions" in body
    assert "Not financial advice" in body
    assert "No funds move" in body
    assert "Sample data" in body
    assert "401" not in body


def test_dashboard_sidebar_wires_every_link_to_a_real_route(live):
    port = live["port"]
    viewer_cookie = accept(port, *live["viewer"])
    status, page, _ = call(port, "GET", "/room", cookie=viewer_cookie)
    assert status == 200, page[:300]
    # The workspace nav is the live route set for a tenant.
    links = nav_links(page)
    assert links, "workspace nav rendered no links"
    assert all(link and not link.startswith("#") for link in links), links
    assert {"/chat", "/portal", "/history"} <= set(links), links
    # A viewer has no export action, so the report item is not rendered.
    assert "/export" not in links
    # Every rendered link resolves to a real page.
    for link in links:
        status, _, _ = call(port, "GET", link, cookie=viewer_cookie)
        assert status in (200, 302), (link, status)


def test_viewer_sees_no_approve_links_in_the_approval_room(live):
    port = live["port"]
    viewer_cookie = accept(port, *live["viewer"])
    director_cookie = accept(port, *live["director"])
    tenant_key = f"tenant-{live['tenant_id']}"
    pack = mcp_server.prepare_pack(
        "confirm_payment_date", session_key=tenant_key,
        tenant_id=live["tenant_id"],
        actor={"email": live["director"][0],
               "user_id": _user_id(live["director"][0])})
    assert pack["ok"], pack

    status, page, _ = call(port, "GET", "/portal", cookie=viewer_cookie)
    assert status == 200, page[:300]
    assert pack["pack_id"] in page
    assert 'action="/room/approve"' not in page
    assert "Approve move" not in page
    assert "Hold / reject" not in page

    status, page, _ = call(port, "GET", "/portal", cookie=director_cookie)
    assert status == 200, page[:300]
    assert pack["pack_id"] in page
    assert 'action="/room/approve"' in page
    assert "Approve move" in page
    assert "Hold / reject" in page

    # The workspace itself carries no approval controls for anyone.
    status, workspace, _ = call(port, "GET", "/room", cookie=director_cookie)
    assert status == 200, workspace[:300]
    assert 'href="/approval/' not in workspace


def test_viewer_portal_cannot_approve_and_director_can(live):
    port = live["port"]
    viewer_cookie = accept(port, *live["viewer"])
    director_cookie = accept(port, *live["director"])
    tenant_key = f"tenant-{live['tenant_id']}"
    pack = mcp_server.prepare_pack(
        "confirm_payment_date", session_key=tenant_key,
        tenant_id=live["tenant_id"],
        actor={"email": live["director"][0],
               "user_id": _user_id(live["director"][0])})
    assert pack["ok"], pack

    status, page, _ = call(port, "GET", "/portal", cookie=viewer_cookie)
    assert status == 200, page[:300]
    assert pack["pack_id"] in page
    assert "Read only" in page
    assert "Approve move" not in page
    assert "Hold / reject" not in page
    assert "Simulated send" not in page

    status, page, _ = call(port, "GET", "/portal", cookie=director_cookie)
    assert status == 200, page[:300]
    assert pack["pack_id"] in page
    assert "Approve move" in page
    assert "Hold / reject" in page


def test_disclaimer_line_is_in_room_and_dashboard_templates():
    # The room template delegates its footer to the shared partial, so the
    # disclaimer is asserted there; the dashboard keeps its own footer.
    room = (ROOM_DIR / "_footer.html").read_text(encoding="utf-8")
    dashboard = (
        ROOM_DIR.parent / "static" / "qafloor-dashboard" / "index.html"
    ).read_text(encoding="utf-8")
    assert DISCLAIMER_LINE in room
    assert DISCLAIMER_LINE in dashboard


def test_terms_and_privacy_reject_post_and_login_get_is_public(live):
    port = live["port"]
    for path in ("/terms", "/privacy"):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("POST", path, body=urlencode({}),
                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        response = conn.getresponse()
        response.read()
        headers = {key.lower(): value for key, value in response.getheaders()}
        conn.close()
        assert response.status == 405, path
        assert headers.get("allow") == "GET"
    status, body, _ = call(port, "GET", "/login")
    assert status == 200, status
    assert 'action="/login"' in body
    assert "Director token" in body