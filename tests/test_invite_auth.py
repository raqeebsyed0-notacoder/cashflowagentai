"""Invite sign-up/login and the operator invite console.

The new flow: a director creates a single-use invite, the invitee opens
/invite/accept, sets a password, and gets a session cookie. The same email and
password sign in later through /login. /admin/invites is operator-only.

Every test talks HTTP to a real server on an ephemeral loopback port and uses a
throwaway tenant database, so nothing here touches repo data.
"""

from __future__ import annotations

import html
import http.client
import re
import sqlite3
import threading
from pathlib import Path
from urllib.parse import unquote, urlencode

import pytest

import cashflow.web.app as web_app
from cashflow.tenancy import TenantStore
from invite_flow import accept_invite as accept_invite_flow
from invite_flow import tenant_cookies

DIRECTOR_TOKEN = "test-director-token"
PASSWORD = "correct-horse-battery"
SECOND_PASSWORD = "second-password-123"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db = tmp_path / "tenants.db"
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(db))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    monkeypatch.setattr(web_app, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)
    monkeypatch.setenv("CASHFLOW_COOKIE_SECURE", "0")
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    store = TenantStore(db)
    tenant = store.create_tenant("Alpha", ttl_days=30)
    yield {
        "port": server.server_address[1],
        "store": store,
        "tenant": tenant,
        "db": db,
        "tmp": tmp_path,
        "monkeypatch": monkeypatch,
    }
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    store.close()


def call(port, method, path, body=None, form=False, cookie=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {}
    data = None
    if body is not None:
        if form:
            data = urlencode(body)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = body
            headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    conn.request(method, path, body=data, headers=headers)
    response = conn.getresponse()
    text = response.read().decode("utf-8", "replace")
    cookies = [
        value.split(";")[0]
        for name, value in response.getheaders()
        if name.lower() == "set-cookie"
    ]
    conn.close()
    return response.status, text, cookies


def login_csrf(port):
    """GET /login and return (token, the visitor cookie it was issued to).

    The login POST is bound to the visitor's pre-session cookie, so the
    caller sends that cookie with the token.
    """
    status, body, cookies = call(port, "GET", "/login")
    assert status == 200, status
    match = re.search(r'name="csrf_token" value="([^"]+)"', body)
    assert match, body
    visitor = next((c for c in cookies if c.startswith("qafloor_visit=")), None)
    assert visitor, "GET /login must issue the pre-session cookie"
    return match.group(1), visitor


def login_director(port):
    token, visitor = login_csrf(port)
    status, _, cookies = call(
        port, "POST", "/login",
        {"director_token": DIRECTOR_TOKEN, "csrf_token": token},
        form=True, cookie=visitor,
    )
    assert status == 302, status
    return "; ".join(cookies)


def accept_invite(port, tenant, email, token, password=None,
                  confirm=None):
    """Accept through the real page flow (GET the page, then POST its token).

    Returns (status, body, tenant cookie list). The caller asserts the status
    it expects, so a refusal stays a refusal instead of being papered over.
    """
    status, body, cookies = accept_invite_flow(port, email, token, password, confirm)
    tenant = [c for c in cookies.split("; ")
              if c.startswith(("qafloor_tenant_session=", "qafloor_tenant_id="))]
    return status, body, tenant


def csrf_from(page: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', page)
    assert match, "admin page has no CSRF token"
    return match.group(1)


def invite_link_from(page: str) -> str:
    match = re.search(r'class="invite-link" readonly value="([^"]*)"', page)
    assert match, "admin page did not show the new invite link"
    return html.unescape(match.group(1))


# ---------------------------------------------------------------- sign-up


def test_accept_with_password_then_login(env):
    port = env["port"]
    tenant = env["tenant"]
    invite = env["store"].invite_user(
        tenant["id"], "guest@example.com", "director", ttl_hours=72
    )

    status, _, cookies = accept_invite(
        port, tenant, "guest@example.com", invite["token"], PASSWORD
    )
    assert status == 302, status
    assert len(cookies) == 2, cookies
    tenant_cookie = "; ".join(cookies)

    status, body, _ = call(port, "GET", "/room", cookie=tenant_cookie)
    assert status == 200, status

    # Password is stored as a salted PBKDF2 hash, never in plaintext.
    with sqlite3.connect(env["db"]) as conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE email = 'guest@example.com'"
        ).fetchone()
    assert row is not None
    stored = row[0]
    assert stored.startswith("pbkdf2_sha256$")
    assert PASSWORD not in stored
    algorithm, iterations, salt, digest = stored.split("$")
    assert algorithm == "pbkdf2_sha256"
    assert int(iterations) >= 100_000
    assert len(salt) == 32 and len(digest) == 64

    # A wrong password is refused and a correct one signs in.
    token, visitor = login_csrf(port)
    status, body, _ = call(
        port, "POST", "/login",
        {"email": "guest@example.com", "password": "wrong-password",
         "csrf_token": token},
        form=True, cookie=visitor,
    )
    # A wrong password re-renders /login with 200 and the error (U-011), and
    # mints no session.
    assert status == 200
    assert "Invalid email or password." in body

    token, visitor = login_csrf(port)
    status, _, cookies = call(
        port, "POST", "/login",
        {"email": "guest@example.com", "password": PASSWORD,
         "csrf_token": token},
        form=True, cookie=visitor,
    )
    assert status == 302, status
    assert len(cookies) == 2
    login_cookie = "; ".join(cookies)
    status, body, _ = call(port, "GET", "/room", cookie=login_cookie)
    assert status == 200, status

    # The session is bound to the tenant, not a global cookie.
    status, _, _ = call(port, "GET", "/room")
    assert status == 401


def test_password_mismatch_does_not_consume_invite(env):
    port = env["port"]
    tenant = env["tenant"]
    invite = env["store"].invite_user(tenant["id"], "mismatch@example.com", "viewer")

    status, body, _ = accept_invite_flow(
        port, "mismatch@example.com", invite["token"],
        "first-password", "second-password",
    )
    assert status == 400
    assert "match" in body.lower()

    # The token was not burned by the rejected attempt.
    status, _, cookies = accept_invite(
        port, tenant, "mismatch@example.com", invite["token"], PASSWORD
    )
    assert status == 302, status
    assert len(cookies) == 2


def test_weak_password_rejected_and_token_still_valid(env):
    port = env["port"]
    tenant = env["tenant"]
    invite = env["store"].invite_user(tenant["id"], "weak@example.com", "viewer")

    status, body, _ = accept_invite_flow(
        port, "weak@example.com", invite["token"], "short", "short",
    )
    assert status == 400
    assert "at least 8 characters" in body

    status, _, cookies = accept_invite(
        port, tenant, "weak@example.com", invite["token"], PASSWORD
    )
    assert status == 302, status
    assert len(cookies) == 2


def test_invite_reuse_and_wrong_email(env):
    port = env["port"]
    tenant = env["tenant"]
    invite = env["store"].invite_user(tenant["id"], "reuse@example.com", "viewer")

    status, _, _ = accept_invite(
        port, tenant, "reuse@example.com", invite["token"], PASSWORD
    )
    assert status == 302

    status, _, _ = accept_invite(
        port, tenant, "reuse@example.com", invite["token"], PASSWORD
    )
    assert status == 401

    status, _, _ = accept_invite(
        port, tenant, "someone-else@example.com", invite["token"], PASSWORD
    )
    assert status == 401


def test_same_password_different_users_have_different_hashes(env):
    port = env["port"]
    tenant_a = env["tenant"]
    tenant_b = env["store"].create_tenant("Beta", ttl_days=30)
    invite_a = env["store"].invite_user(tenant_a["id"], "a@example.com", "viewer")
    invite_b = env["store"].invite_user(tenant_b["id"], "b@example.com", "viewer")
    accept_invite(port, tenant_a, "a@example.com", invite_a["token"], PASSWORD)
    accept_invite(port, tenant_b, "b@example.com", invite_b["token"], PASSWORD)

    with sqlite3.connect(env["db"]) as conn:
        rows = conn.execute(
            "SELECT email, password_hash FROM users ORDER BY email"
        ).fetchall()
    assert len(rows) == 2
    assert rows[0][1] != rows[1][1]
    assert all(PASSWORD not in row[1] for row in rows)


def test_login_uses_live_tenant_when_email_reused(env):
    """The same address in a dead tenant and a live one signs into the live one."""
    port = env["port"]
    db = env["tmp"] / "reuse.db"
    monkeypatch = env["monkeypatch"]
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(db))

    store = TenantStore(db)
    try:
        dead = store.create_tenant("Dead", ttl_days=30)
        live = store.create_tenant("Live", ttl_days=30)
        for tenant in (dead, live):
            invite = store.invite_user(
                tenant["id"], "shared@example.com", "viewer"
            )
            store.accept_invite(
                invite["token"], email="shared@example.com", password=PASSWORD
            )
        store.disable_tenant(dead["id"])
    finally:
        store.close()

    token, visitor = login_csrf(port)
    status, _, cookies = call(
        port, "POST", "/login",
        {"email": "shared@example.com", "password": PASSWORD,
         "csrf_token": token},
        form=True, cookie=visitor,
    )
    assert status == 302, status
    tenant_cookie = next(
        cookie for cookie in cookies if cookie.startswith("qafloor_tenant_id=")
    )
    assert tenant_cookie.split("=", 1)[1] == live["id"]


# ------------------------------------------------------------------- migration


def test_old_database_gets_password_column_and_passwordless_user_cannot_login(env):
    """An existing tenant DB without password_hash opens and gains the column."""
    old_db = env["tmp"] / "old.db"
    with sqlite3.connect(old_db) as conn:
        conn.executescript(
            """
            CREATE TABLE tenants (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                kill_switch INTEGER NOT NULL DEFAULT 0,
                daily_qa_quota INTEGER NOT NULL,
                expires_at REAL NOT NULL,
                created_at REAL NOT NULL,
                deleted_at REAL
            );
            CREATE TABLE users (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                email TEXT NOT NULL,
                role TEXT NOT NULL,
                created_at REAL NOT NULL,
                UNIQUE (tenant_id, email)
            );
            CREATE TABLE invites (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                email TEXT NOT NULL,
                role TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at REAL NOT NULL,
                used_at REAL,
                created_at REAL NOT NULL
            );
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at REAL NOT NULL,
                revoked_at REAL,
                created_at REAL NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO tenants (id, tenant_id, name, status, kill_switch, "
            "daily_qa_quota, expires_at, created_at) VALUES (?,?,?,?,?,?,?,?)",
            ("t1", "t1", "Old Tenant", "active", 0, 10, 1_900_000_000.0,
             1_800_000_000.0),
        )
        conn.execute(
            "INSERT INTO users VALUES (?,?,?,?,?)",
            ("u1", "t1", "old@example.com", "viewer", 1_800_000_000.0),
        )
        conn.commit()

    store = TenantStore(old_db)
    try:
        columns = {
            row[1] for row in store._conn.execute("PRAGMA table_info(users)")
        }
        assert "password_hash" in columns
        # The legacy row is still there with no password, so it cannot sign in.
        assert store.login("old@example.com", "anything") is None
        # The operator can set one and then the same account signs in.
        store.set_user_password("u1", PASSWORD)
        result = store.login("old@example.com", PASSWORD)
        assert result is not None
        assert result["email"] == "old@example.com"
        assert result["role"] == "viewer"
    finally:
        store.close()


# ----------------------------------------------------------------- admin page


def test_admin_invites_operator_only_and_listing(env):
    port = env["port"]
    tenant = env["tenant"]

    # Anonymous and tenant-director sessions are refused.
    assert call(port, "GET", "/admin/invites")[0] == 401
    session_invite = env["store"].invite_user(
        tenant["id"], "guest@example.com", "director"
    )
    status, _, cookies = accept_invite(
        port, tenant, "guest@example.com", session_invite["token"], PASSWORD
    )
    assert status == 302
    tenant_director = "; ".join(cookies)
    assert call(port, "GET", "/admin/invites", cookie=tenant_director)[0] == 401

    # A second, unused invite gives the page something to show as pending.
    env["store"].invite_user(tenant["id"], "pending@example.com", "viewer")

    director_cookie = login_director(port)
    status, body, _ = call(port, "GET", "/admin/invites", cookie=director_cookie)
    assert status == 200
    assert 'name="tenant_id"' in body
    assert 'name="csrf_token"' in body
    # The default tenant is Alpha, and both invites belong to Alpha.
    assert "guest@example.com" in body
    assert "pending@example.com" in body
    assert "Pending" in body

    # A POST without the CSRF token is refused and creates nothing.
    status, _, _ = call(
        port, "POST", "/admin/invites",
        {"tenant_id": tenant["id"], "email": "csrf@example.com",
         "role": "viewer", "ttl_hours": "24"},
        form=True,
        cookie=director_cookie,
    )
    assert status == 403
    with sqlite3.connect(env["db"]) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM invites WHERE email = 'csrf@example.com'"
        ).fetchone()[0]
    assert count == 0


def test_admin_creates_invite_and_it_can_be_accepted(env):
    port = env["port"]
    tenant = env["tenant"]
    director_cookie = login_director(port)

    # GET first to obtain the CSRF token, then create.
    status, body, _ = call(port, "GET", "/admin/invites", cookie=director_cookie)
    assert status == 200
    token = csrf_from(body)

    status, body, _ = call(
        port, "POST", "/admin/invites",
        {"tenant_id": tenant["id"], "email": "newbie@example.com",
         "role": "viewer", "ttl_hours": "24", "csrf_token": token},
        form=True,
        cookie=director_cookie,
    )
    assert status == 200, status
    assert "newbie@example.com" in body
    link = invite_link_from(body)
    assert "/invite/accept?token=" in link
    assert "email=newbie%40example.com" in link or "email=newbie@example.com" in link

    # The invite is pending in the list, then accepted through its link.
    assert "Pending" in body
    parsed = link.split("?", 1)[1].split("&")
    params = dict(
        item.split("=", 1) for item in parsed if "=" in item
    )
    token_value = unquote(params["token"])
    email_value = unquote(params["email"])
    assert email_value == "newbie@example.com"

    status, _, cookies = accept_invite(
        port, tenant, email_value, token_value, SECOND_PASSWORD
    )
    assert status == 302, status
    assert len(cookies) == 2
    status, body, _ = call(port, "GET", "/room", cookie="; ".join(cookies))
    assert status == 200, status

    # The list now shows it as accepted.
    status, body, _ = call(port, "GET", "/admin/invites", cookie=director_cookie)
    assert status == 200
    assert "Accepted" in body


def test_admin_invite_link_requires_matching_email(env):
    port = env["port"]
    tenant = env["tenant"]
    director_cookie = login_director(port)
    status, body, _ = call(port, "GET", "/admin/invites", cookie=director_cookie)
    token = csrf_from(body)
    status, body, _ = call(
        port, "POST", "/admin/invites",
        {"tenant_id": tenant["id"], "email": "linked@example.com",
         "role": "viewer", "ttl_hours": "24", "csrf_token": token},
        form=True,
        cookie=director_cookie,
    )
    assert status == 200
    link = invite_link_from(body)
    params = dict(
        item.split("=", 1) for item in link.split("?", 1)[1].split("&") if "=" in item
    )
    token_value = unquote(params["token"])

    status, _, _ = accept_invite(
        port, tenant, "wrong@example.com", token_value, PASSWORD
    )
    assert status == 401

    status, _, cookies = accept_invite(
        port, tenant, "linked@example.com", token_value, PASSWORD
    )
    assert status == 302, status
    assert len(cookies) == 2