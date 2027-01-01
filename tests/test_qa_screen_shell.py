"""Qafloor screens QA fixes: 401 shell and empty sign-in feedback.

The 2026-12-31 live screens pass found the refusal pages had no viewport meta
and no title, and an empty sign-in submit came back without a sentence. These
tests pin the page shell and the empty form message.
"""
from __future__ import annotations

import http.client
import re
import threading
from pathlib import Path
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


def get(port: int, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict, str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        body = response.read().decode("utf-8", errors="replace")
        headers = {key.lower(): value for key, value in response.getheaders()}
        if path == "/login":
            for raw in response.getheaders():
                if raw[0].lower() == "set-cookie" and raw[1].startswith("qafloor_visit="):
                    _VISITOR_COOKIES[port] = raw[1].split(";", 1)[0]
        return response.status, headers, body
    finally:
        conn.close()


def post_form(port: int, path: str, fields: dict[str, str]) -> tuple[int, dict, str]:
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
        headers = {key.lower(): value for key, value in response.getheaders()}
        return response.status, headers, body
    finally:
        conn.close()


def csrf(body: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]*)"', body)
    assert match, "the sign-in page must carry a csrf_token field"
    return match.group(1)


def test_unauthorized_pages_carry_the_mobile_shell(live: int) -> None:
    for path, message in (
        # /room and /history are mixed visitor pages: the gate copy must not
        # tell a tenant that a director cookie is required.
        ("/room", "Sign in to continue."),
        ("/history", "Sign in to continue."),
        ("/admin/invites", "Director sign-in required."),
    ):
        status, _headers, body = get(live, path)
        assert status == 401, f"{path} returned {status}"
        assert 'name="viewport" content="width=device-width, initial-scale=1"' in body, path
        assert "<title>Qafloor — sign in required</title>" in body, path
        assert message in body, path
        assert "POST /login first" not in body, path
        assert 'class="login-wrap"' in body, path


def test_empty_sign_in_shows_a_plain_message(live: int) -> None:
    status, _headers, page = get(live, "/login")
    assert status == 200
    token = csrf(page)

    status, _headers, body = post_form(
        live, "/login", {"email": "", "password": "", "csrf_token": token}
    )
    assert status == 200, status
    assert "Enter your email and password." in body
    assert 'role="alert"' in body
    assert "Invalid director token." not in body
    # The form is still there, so the owner can type and retry.
    assert 'id="email"' in body and 'id="password"' in body


def test_partial_sign_in_shows_the_same_message(live: int) -> None:
    status, _headers, page = get(live, "/login")
    token = csrf(page)

    status, _headers, body = post_form(
        live, "/login", {"email": "owner@example.com", "password": "", "csrf_token": token}
    )
    assert status == 200, status
    assert "Enter your email and password." in body


def test_director_sign_in_still_works(live: int) -> None:
    status, _headers, page = get(live, "/login")
    assert status == 200
    token = csrf(page)

    status, headers, body = post_form(
        live, "/login", {"director_token": DIRECTOR_TOKEN, "csrf_token": token}
    )
    assert status == 302, body[:200]
    assert headers.get("location") == "/room"
    cookie = headers.get("set-cookie", "").split(";", 1)[0]
    assert cookie.startswith("cashflow_director="), cookie

    status, _headers, room = get(live, "/room", headers={"Cookie": cookie})
    assert status == 200, status
    # The signed-in approval room, not the refusal shell.
    assert "401 — sign in required" not in room
    assert "<title>qafloor — director approval</title>" in room


def test_wrong_director_token_rerenders_the_sign_in_page(live: int) -> None:
    """A failed director submit re-renders /login with the error, not a bare
    401 shell, and mints no session (U-011)."""
    status, _headers, page = get(live, "/login")
    assert status == 200
    token = csrf(page)

    status, headers, body = post_form(
        live, "/login", {"director_token": "not-the-credential", "csrf_token": token}
    )
    assert status == 200, status
    assert "Invalid director token." in body
    assert 'id="director_token" name="director_token" type="password"' in body
    assert 'id="email" name="email" type="email"' in body
    # Not the refusal shell and not the approval room.
    assert "401 — sign in required" not in body
    assert "<title>qafloor — director approval</title>" not in body
    assert "cashflow_director=" not in headers.get("set-cookie", "")