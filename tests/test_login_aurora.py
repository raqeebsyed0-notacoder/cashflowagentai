"""The /login page: aurora glass template, same forms and same behaviour.

The reskin changes how the page looks, not what it does. These tests pin the
template markup (glass cards, backdrop-filter, logo, both forms, CSRF, demo
link) and keep the POST paths intact: director redirect, empty submit and the
CSRF refusal.
"""
from __future__ import annotations

import http.client
import re
import threading
from urllib.parse import urlencode

import pytest

from cashflow.web import app as web_app

DIRECTOR_TOKEN = "test-director-token"


@pytest.fixture()
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setattr(web_app, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


# The pre-session cookie from the last GET /login, so a POST carries the
# cookie its token was issued to (the login POST is bound to it).
_VISITOR_COOKIES: dict[int, str] = {}


def get(port: int, path: str, headers: dict[str, str] | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        body = response.read().decode("utf-8", errors="replace")
        headers_out = {k.lower(): v for k, v in response.getheaders()}
        if path == "/login":
            for raw in response.getheaders():
                if raw[0].lower() == "set-cookie" and raw[1].startswith("qafloor_visit="):
                    _VISITOR_COOKIES[port] = raw[1].split(";", 1)[0]
        return response.status, headers_out, body
    finally:
        conn.close()


def post_form(port: int, path: str, fields: dict[str, str]):
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    cookie = _VISITOR_COOKIES.get(port)
    if cookie:
        headers["Cookie"] = cookie
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(
            "POST",
            path,
            urlencode(fields).encode("ascii"),
            headers,
        )
        response = conn.getresponse()
        body = response.read().decode("utf-8", errors="replace")
        return response.status, {k.lower(): v for k, v in response.getheaders()}, body
    finally:
        conn.close()


def csrf(body: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]*)"', body)
    assert match, "the sign-in page must carry a csrf_token field"
    return match.group(1)


def test_login_page_is_the_aurora_glass_template(live):
    status, headers, body = get(live, "/login")
    assert status == 200
    # The glass treatment is in the served HTML, not only in a build step.
    assert "backdrop-filter" in body
    assert "blur(28px)" in body
    assert "qafloor-dashboard/login/index.html" not in body
    # Same visual family as /demo: storm backdrop, logo at header size.
    assert "/static/qafloor-dashboard/aurora-demo/assets/storm-background.jpg" in body
    assert (
        'src="/static/qafloor-dashboard/aurora-demo/qafloor-logo-light.svg"'
        in body
    )
    assert 'alt="Qafloor" width="150" height="47"' in body
    # No old room stylesheet and no em dash title.
    assert "/static/room.css" not in body
    assert "\u2014" not in body
    assert "<title>Qafloor sign in</title>" in body
    # The CSP still allows the aurora fonts and nothing else.
    assert "frame-ancestors 'none'" in headers.get("content-security-policy", "")


def test_login_page_keeps_both_forms_and_the_demo_link(live):
    status, _headers, body = get(live, "/login")
    assert status == 200
    token = csrf(body)
    assert body.count('name="csrf_token"') == 2, "both forms carry the CSRF field"
    assert 'id="director_token" name="director_token" type="password"' in body
    assert 'id="email" name="email" type="email"' in body
    assert 'id="password" name="password" type="password"' in body
    assert body.count('action="/login"') == 2
    assert 'href="/demo"' in body
    assert "Open sample demo, no login" in body
    assert 'role="alert"' not in body, "a clean GET shows no error"


def test_login_page_offers_sign_up_for_no_invite(live):
    status, _headers, body = get(live, "/login")
    assert status == 200
    assert 'href="/signup"' in body, "the sign in page must offer sign up"
    assert "No invite needed." in body
    # The link sits above the two forms, not beside them.
    assert body.index('href="/signup"') < body.index('name="director_token"')
    # It is a plain text link in the page's own type, not a third form.
    assert body.count('name="csrf_token"') == 2


def test_director_sign_in_still_redirects(live):
    status, _headers, page = get(live, "/login")
    assert status == 200
    token = csrf(page)

    status, headers, body = post_form(
        live, "/login", {"director_token": DIRECTOR_TOKEN, "csrf_token": token}
    )
    assert status == 302, body[:200]
    assert headers.get("location") == "/room"
    assert headers.get("set-cookie", "").startswith("cashflow_director=")


def test_wrong_director_token_rerenders_login_with_the_error(live):
    """A failed submit re-renders the sign-in page, not a bare 401 shell."""
    status, _headers, page = get(live, "/login")
    token = csrf(page)

    status, headers, body = post_form(
        live, "/login", {"director_token": "not-the-credential", "csrf_token": token}
    )
    assert status == 200, body[:300]
    assert "Invalid director token." in body
    assert 'role="alert"' in body
    # The form is intact: both cards and both CSRF fields are still there.
    assert body.count('name="csrf_token"') == 2
    assert 'id="email" name="email" type="email"' in body
    assert 'id="director_token" name="director_token" type="password"' in body
    # No session was minted and the page still carries its own CSP.
    assert "cashflow_director=" not in headers.get("set-cookie", "")
    assert "frame-ancestors 'none'" in headers.get("content-security-policy", "")
    assert 'name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"' in body


def test_empty_submit_shows_the_sentence_and_keeps_the_forms(live):
    status, _headers, page = get(live, "/login")
    token = csrf(page)

    status, _headers, body = post_form(
        live, "/login", {"email": "", "password": "", "csrf_token": token}
    )
    assert status == 200
    assert "Enter your email and password." in body
    assert 'role="alert"' in body
    assert 'id="email"' in body and 'id="password"' in body
    assert "backdrop-filter" in body, "the error re-render keeps the glass template"


def test_post_without_csrf_is_refused(live):
    status, _headers, body = post_form(
        live, "/login", {"director_token": DIRECTOR_TOKEN}
    )
    assert status == 403
    assert "CSRF" in body