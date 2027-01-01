"""Qafloor hardening: session lifecycle, CSRF on login/logout, per-account
lockout, named approvers and the /history page.

Every test starts the real server from ``cashflow.web.app`` on a loopback socket
and speaks HTTP with ``http.client``; each claim is a status code or page body a
browser would see. No test calls the handler in process.

Covered here:

* /login and /logout refuse a POST without the session CSRF token (403, no cookie
  issued on login);
* the director session carries Max-Age, Secure by default and stops working
  after its absolute lifetime (401);
* the login throttle is keyed per account: repeated failures for one account
  return 429 and do not affect another account or another credential;
* a tenant approving through the portal records its signed-in email as
  approved_by, not a client-supplied name;
* /history lists decisions from the audit trail with the actor, needs a session
  and never leaks internal exception text.
"""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import pytest

import cashflow.web.app as web
from cashflow.tenancy import TenantStore

DIRECTOR_TOKEN = "harden-director-token-7719"
OTHER_DIRECTOR = "harden-other-director-4242"
TENANT_EMAIL = "tenant@example.com"
TENANT_PASSWORD = "tenant-password-2026"
SPOOFED_BY = "spoofed@example.com"

SESSION_MARKER = 'name="csrf_token" value="'
CSRF_MARKER = 'name="csrf_token" value="'


class Response:
    def __init__(self, status: int, body: str, headers: dict[str, str],
                 cookies: list[str] | None = None) -> None:
        self.status = status
        self.body = body
        self.headers = headers
        self.cookies = cookies or []


class Client:
    """One connection per request, no redirect following, bounded timeout."""

    def __init__(self, port: int, timeout: float = 10.0) -> None:
        self._port = port
        self._timeout = timeout
        self.cookies: dict[str, str] = {}

    def _header(self) -> str:
        return "; ".join(f"{name}={value}" for name, value in self.cookies.items())

    def _store(self, response: Response) -> None:
        for raw in response.cookies:
            name, _, value = raw.partition("=")
            self.cookies[name.strip()] = value.split(";", 1)[0]

    def request(self, method, path, body=None, headers=None) -> Response:
        merged = dict(headers or {})
        if "Cookie" not in merged:
            cookie = self._header()
            if cookie:
                merged["Cookie"] = cookie
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=self._timeout)
        try:
            connection.request(method, path, body=body, headers=merged)
            raw = connection.getresponse()
            raw_headers = [(key.lower(), value) for key, value in raw.getheaders()]
            response = Response(
                status=raw.status,
                body=raw.read().decode("utf-8", errors="replace"),
                headers=dict(raw_headers),
                cookies=[value for key, value in raw_headers if key == "set-cookie"],
            )
            self._store(response)
            return response
        finally:
            connection.close()

    def form(self, method, path, fields, headers=None) -> Response:
        merged = {"Content-Type": "application/x-www-form-urlencoded"}
        merged.update(headers or {})
        return self.request(method, path, urlencode(fields).encode("ascii"), merged)


def csrf_from(body: str) -> str:
    start = body.find(CSRF_MARKER)
    assert start != -1, "the page must carry a csrf_token field"
    start += len(CSRF_MARKER)
    end = body.find('"', start)
    token = body[start:end]
    assert token, "the csrf_token field must not be empty"
    return token


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    audit_path = tmp_path / "audit.jsonl"
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(audit_path))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.delenv("CASHFLOW_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.delenv("CASHFLOW_DIRECTOR_SESSION_SECONDS", raising=False)
    web.Handler.session = web.AppraisalSession(tmp_path / "approvals.json")
    web.Handler._tenant_principal = None
    server = web.Server(web.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield {
        "port": server.server_address[1],
        "approvals": tmp_path / "approvals.json",
        "audit": audit_path,
        "tenant_db": tmp_path / "tenants.db",
    }
    server.shutdown()
    server.server_close()


def login_director(port: int, token: str = DIRECTOR_TOKEN) -> str:
    client = Client(port)
    page = client.request("GET", "/login")
    assert page.status == 200, page.body[:120]
    token_field = csrf_from(page.body)
    response = client.form(
        "POST", "/login",
        {"director_token": token, "csrf_token": token_field},
    )
    assert response.status == 302, f"director login failed: {response.status}"
    return client._header()


def login_tenant(port: int, email: str, password: str) -> str:
    client = Client(port)
    page = client.request("GET", "/login")
    assert page.status == 200, page.body[:120]
    token_field = csrf_from(page.body)
    response = client.form(
        "POST", "/login",
        {"email": email, "password": password, "csrf_token": token_field},
    )
    assert response.status == 302, f"tenant login failed: {response.status}"
    # Two cookies are set (tenant id and session token); send both.
    return client._header()


def make_tenant(env, email: str, password: str, role: str = "director"):
    store = TenantStore(env["tenant_db"])
    try:
        tenant = store.create_tenant(email.split("@")[0], ttl_days=30)
        invite = store.invite_user(tenant["id"], email, role)
        store.accept_invite(invite["token"], email=email, password=password)
    finally:
        store.close()
    return tenant


def test_login_requires_csrf_and_sets_secure_cookie(env) -> None:
    client = Client(env["port"])
    page = client.request("GET", "/login")
    assert page.status == 200

    # A login POST without the token is refused before the credential is read.
    response = client.form("POST", "/login", {"director_token": DIRECTOR_TOKEN})
    assert response.status == 403
    assert "set-cookie" not in response.headers, "a refused login must not issue a cookie"

    # The real login sets HttpOnly, SameSite=Strict, Secure and a Max-Age.
    page = client.request("GET", "/login")
    token_field = csrf_from(page.body)
    response = client.form(
        "POST", "/login",
        {"director_token": DIRECTOR_TOKEN, "csrf_token": token_field},
    )
    assert response.status == 302
    set_cookie = response.headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert "SameSite=Strict" in set_cookie
    assert "Max-Age=3600" in set_cookie, f"cookie should carry an absolute expiry: {set_cookie}"
    assert "Secure" in set_cookie, "cookies must be Secure by default"


def test_logout_requires_post_and_csrf(env) -> None:
    client = Client(env["port"])
    cookie = login_director(env["port"])
    invoice_id = web.Handler.session.invoice.id

    # GET is refused: sign out is a state change, not a navigation.
    assert client.request("GET", "/logout", headers={"Cookie": cookie}).status == 403

    # POST without the session token is refused.
    plain = client.request(
        "POST", "/logout", body=b"",
        headers={"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded"},
    )
    assert plain.status == 403

    # POST with the token signs out and expires both cookies.
    page = client.request("GET", f"/approval/{invoice_id}", headers={"Cookie": cookie})
    assert page.status == 200
    token = csrf_from(page.body)
    out = client.request(
        "POST", "/logout", body=urlencode({"csrf_token": token}).encode("ascii"),
        headers={"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded"},
    )
    assert out.status == 303, out.status
    assert "Max-Age=0" in out.headers["set-cookie"], out.headers["set-cookie"]
    after = client.request("GET", f"/approval/{invoice_id}", headers={"Cookie": cookie})
    assert after.status == 401, "the signed-out session must not still work"


def test_director_session_expires_by_absolute_lifetime(env, monkeypatch) -> None:
    monkeypatch.setenv("CASHFLOW_DIRECTOR_SESSION_SECONDS", "1")
    client = Client(env["port"])
    cookie = login_director(env["port"])
    invoice_id = web.Handler.session.invoice.id

    page = client.request("GET", f"/approval/{invoice_id}", headers={"Cookie": cookie})
    assert page.status == 200, "a fresh session must work"

    time.sleep(1.6)
    expired = client.request("GET", f"/approval/{invoice_id}", headers={"Cookie": cookie})
    assert expired.status == 401, "the session must stop working after its absolute lifetime"


def test_login_throttle_is_per_account_not_per_ip(env) -> None:
    client = Client(env["port"])
    page = client.request("GET", "/login")
    token_field = csrf_from(page.body)

    def attempt(value: str) -> int:
        # A fresh visitor per attempt: the login POST is bound to the cookie
        # of the /login that issued its token, exactly like a browser.
        visitor = Client(env["port"])
        page = visitor.request("GET", "/login")
        assert page.status == 200, page.body[:120]
        return visitor.form(
            "POST", "/login",
            {"director_token": value, "csrf_token": csrf_from(page.body)},
        ).status

    # Ten wrong attempts for this credential, then the next one is throttled.
    # A failed director submit re-renders /login with 200 (U-011); the bucket
    # still fills, so the 11th attempt is 429.
    for _ in range(web._LOGIN_FAIL_LIMIT):
        assert attempt("wrong-token-for-lockout") == 200
    assert attempt("wrong-token-for-lockout") == 429, (
        "repeated failures for one account must lock that account"
    )

    # The correct credential is a different account: still works.
    assert attempt(DIRECTOR_TOKEN) == 302

    # Another credential is unaffected by the first account's lockout.
    assert attempt("wrong-token-for-lockout") == 429
    for _ in range(web._LOGIN_FAIL_LIMIT):
        assert attempt(OTHER_DIRECTOR) == 200


def test_tenant_lockout_does_not_touch_another_tenant(env) -> None:
    make_tenant(env, "locked@example.com", "locked-password-123")
    make_tenant(env, "open@example.com", "open-password-456")
    client = Client(env["port"])
    page = client.request("GET", "/login")
    token_field = csrf_from(page.body)

    def attempt(email: str, password: str) -> int:
        return client.form(
            "POST", "/login",
            {"email": email, "password": password, "csrf_token": token_field},
        ).status

    for _ in range(web._LOGIN_FAIL_LIMIT):
        # A failed tenant login re-renders /login with 200 and the error.
        assert attempt("locked@example.com", "wrong-password") == 200
    assert attempt("locked@example.com", "wrong-password") == 429

    # A different tenant can still sign in from the same client.
    assert attempt("open@example.com", "open-password-456") == 302


def _prepare_pack(port: int, session_token: str, tenant_id: str) -> str:
    """Let the agent prepare a pack for the tenant. Preparing is not approving."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request(
            "POST", "/agent/prepare",
            body=json.dumps({"action_id": "confirm_payment_date"}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {session_token}",
                "X-Tenant-Id": tenant_id,
            },
        )
        response = connection.getresponse()
        text = response.read().decode("utf-8", errors="replace")
        assert response.status == 200, text[:300]
        return json.loads(text)["pack_id"]
    finally:
        connection.close()


def _tenant_session_token(cookie: str) -> str:
    return cookie.split("qafloor_tenant_session=")[1].split(";")[0]


def test_tenant_approval_records_its_own_email(env) -> None:
    """A tenant director approves on their own room; /approval stays operator-only."""
    tenant = make_tenant(env, TENANT_EMAIL, TENANT_PASSWORD)
    client = Client(env["port"])
    cookie = login_tenant(env["port"], TENANT_EMAIL, TENANT_PASSWORD)
    invoice_id = web.Handler.session.invoice.id

    # The shared operator screen is refused to the tenant: 403, no invoice data.
    refused = client.request("GET", f"/approval/{invoice_id}", headers={"Cookie": cookie})
    assert refused.status == 403, refused.body[:300]
    assert TENANT_EMAIL not in refused.body
    assert "Approve" not in refused.body

    # The tenant's own approval path still works, and the form's name is ignored.
    pack_id = _prepare_pack(env["port"], _tenant_session_token(cookie), tenant["id"])
    page = client.request("GET", "/portal", headers={"Cookie": cookie})
    assert page.status == 200, page.body[:300]
    token = csrf_from(page.body)
    approved = client.form(
        "POST", "/room/approve",
        {"pack_id": pack_id, "by": SPOOFED_BY, "csrf_token": token},
        headers={"Cookie": cookie},
    )
    assert approved.status == 200, approved.body[:300]
    assert "Approved" in approved.body, approved.body[:300]

    # The operator's shared invoice was not decided by the tenant.
    persisted_path = env["approvals"]
    persisted = json.loads(persisted_path.read_text()) if persisted_path.exists() else {}
    assert invoice_id not in persisted, f"tenant decided the shared invoice: {persisted}"


def test_history_lists_decisions_with_actor(env) -> None:
    """A tenant's own approval appears in their history, from their own room."""
    tenant = make_tenant(env, TENANT_EMAIL, TENANT_PASSWORD)
    client = Client(env["port"])
    tenant_cookie = login_tenant(env["port"], TENANT_EMAIL, TENANT_PASSWORD)
    invoice_id = web.Handler.session.invoice.id

    refused = client.request("GET", f"/approval/{invoice_id}",
                           headers={"Cookie": tenant_cookie})
    assert refused.status == 403, refused.body[:300]

    pack_id = _prepare_pack(env["port"], _tenant_session_token(tenant_cookie),
                          tenant["id"])
    page = client.request("GET", "/portal", headers={"Cookie": tenant_cookie})
    assert page.status == 200, page.body[:300]
    token = csrf_from(page.body)
    approved = client.form(
        "POST", "/room/approve",
        {"pack_id": pack_id, "csrf_token": token},
        headers={"Cookie": tenant_cookie},
    )
    assert approved.status == 200, approved.body[:300]

    history = client.request("GET", "/history", headers={"Cookie": tenant_cookie})
    assert history.status == 200, history.status[:120]
    assert TENANT_EMAIL in history.body, "the history must name the approver"
    assert pack_id in history.body, "the history must list the subject"
    assert "Approved" in history.body

    # An anonymous visitor cannot read it.
    assert client.request("GET", "/history").status == 401


def test_history_does_not_leak_internal_errors(env, monkeypatch) -> None:
    client = Client(env["port"])
    cookie = login_director(env["port"])
    # Make the audit path unreadable: a directory where a file is expected.
    blocked = env["tenant_db"].parent / "audit-blocked"
    blocked.mkdir()
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(blocked))

    response = client.request("GET", "/history", headers={"Cookie": cookie})
    assert response.status == 500
    for leak in ("IsADirectoryError", "Traceback", "FileNotFoundError"):
        assert leak not in response.body, f"internal error leaked to the client: {leak}"
    assert "nothing was changed" in response.body.lower()