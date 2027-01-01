"""Regression: the CSRF token is bound to the session that owns the request.

Finding F-01 (backend critique lane 3, 2027-01-01): the CSRF token was one
random value per server process, rendered on the anonymous /login page and
accepted for any POST. Any visitor could read it and forge an authenticated
state-changing request with a victim's cookies.

These tests talk HTTP to a real server on loopback and never call the handler
in process, so they prove the behaviour a browser and an attacker see:

* two anonymous /login fetches no longer return one shared token;
* a token from /login is rejected on POST /logout when the request carries
  another session's cookies (director and tenant);
* the legitimate flow still works: GET /login, POST /login, then a
  state-changing POST with the token from the page the visitor was just
  served.
"""

from __future__ import annotations

import http.client
import threading
from pathlib import Path
from urllib.parse import quote, urlencode
from invite_flow import accept_invite, tenant_cookies

import pytest

import cashflow.web.app as web_app
from cashflow.tenancy import TenantStore

DIRECTOR_TOKEN = "csrf-regression-director"
PASSWORD = "correct-horse-battery"


def csrf_from(body: str) -> str:
    """Pull the hidden CSRF token out of a rendered page."""
    marker = 'name="csrf_token" value="'
    start = body.find(marker)
    assert start != -1, "the page must carry a csrf_token field"
    start += len(marker)
    token = body[start:body.find('"', start)]
    assert token, "the csrf_token field must not be empty"
    return token


class Client:
    """Cookie jar plus plain HTTP: what a browser keeps, and what an attacker replays."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies: dict[str, str] = {}

    def _cookie_header(self) -> str:
        return "; ".join(f"{name}={value}" for name, value in self.cookies.items())

    def _store(self, response: http.client.HTTPResponse) -> None:
        for raw in response.getheaders():
            if raw[0].lower() != "set-cookie":
                continue
            name, _, value = raw[1].partition("=")
            self.cookies[name.strip()] = value.split(";", 1)[0]

    def request(self, method: str, path: str, fields: dict | None = None,
                headers: dict | None = None,
                send_cookies: bool = True) -> tuple[int, str, dict[str, str]]:
        merged = dict(headers or {})
        if "Cookie" not in merged and send_cookies:
            cookie = self._cookie_header()
            if cookie:
                merged["Cookie"] = cookie
        data = None
        if fields is not None:
            data = urlencode(fields).encode("ascii")
            merged["Content-Type"] = "application/x-www-form-urlencoded"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=data, headers=merged)
            response = conn.getresponse()
            body = response.read().decode("utf-8", errors="replace")
            self._store(response)
            return response.status, body, {
                k.lower(): v for k, v in response.getheaders()
            }
        finally:
            conn.close()

    def get(self, path: str) -> tuple[int, str, dict[str, str]]:
        return self.request("GET", path)

    def post_form(self, path: str, fields: dict,
                  send_cookies: bool = True) -> tuple[int, str, dict[str, str]]:
        return self.request("POST", path, fields=fields, send_cookies=send_cookies)

    def login(self, email: str | None = None, password: str | None = None,
              director_token: str | None = None) -> None:
        """GET /login, then POST the credentials with that visitor's token."""
        status, body, _ = self.get("/login")
        assert status == 200, f"sign-in page unavailable: {status}"
        token = csrf_from(body)
        fields: dict[str, str] = {"csrf_token": token}
        if director_token:
            fields["director_token"] = director_token
        else:
            fields["email"] = email or ""
            fields["password"] = password or ""
        status, _, _ = self.post_form("/login", fields)
        assert status == 302, f"login failed: {status}"

    def token_for(self, path: str) -> str:
        """Fetch an authenticated page and return the token it renders."""
        status, body, _ = self.get(path)
        assert status == 200, f"{path} unavailable: {status}"
        return csrf_from(body)


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "tenants.db"
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(db))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    monkeypatch.setenv("CASHFLOW_COOKIE_SECURE", "0")
    monkeypatch.setattr(web_app, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)
    receipt = tmp_path / "approvals.json"
    web_app.Handler.session = web_app.AppraisalSession(receipt)
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    store = TenantStore(db)
    alpha = store.create_tenant("Alpha", ttl_days=30)
    beta = store.create_tenant("Beta", ttl_days=30)
    yield {
        "port": server.server_address[1],
        "store": store,
        "alpha": alpha,
        "beta": beta,
        "receipt": receipt,
    }
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    store.close()


def sign_up(port: int, store: TenantStore, tenant_id: str, email: str,
            password: str) -> Client:
    """Invite, accept the invite through the page flow, then sign in."""
    invite = store.invite_user(tenant_id, email, "viewer")
    client = Client(port)
    status, body, _ = client.get(
        f"/invite/accept?email={quote(email)}&token={quote(invite['token'])}"
    )
    assert status == 200, f"invite page failed: {status}"
    status, _, _ = client.post_form(
        "/invite/accept",
        {"email": email, "token": invite["token"],
         "password": password, "confirm": password,
         "csrf_token": csrf_from(body)},
    )
    assert status == 302, f"invite acceptance failed: {status}"
    client.login(email=email, password=password)
    return client


@pytest.fixture()
def alpha_user(env) -> Client:
    return sign_up(env["port"], env["store"], env["alpha"]["id"],
                   f"alpha-{env['alpha']['id']}@example.com", PASSWORD)


@pytest.fixture()
def beta_user(env) -> Client:
    return sign_up(env["port"], env["store"], env["beta"]["id"],
                   f"beta-{env['beta']['id']}@example.com", PASSWORD)


# --------------------------------------------------------------------------- #
# the finding: one token per process, served to everyone
# --------------------------------------------------------------------------- #
def test_two_anonymous_logins_do_not_share_a_token(env) -> None:
    port = env["port"]
    first = Client(port)
    second = Client(port)
    status1, body1, _ = first.get("/login")
    status2, body2, _ = second.get("/login")
    assert status1 == status2 == 200
    token1, token2 = csrf_from(body1), csrf_from(body2)
    assert token1 != token2, (
        "two visitors fetching /login must not receive one shared token"
    )
    assert first.cookies.get("qafloor_visit"), "the first visitor must get a pre-session cookie"
    assert second.cookies.get("qafloor_visit"), "the second visitor must get a pre-session cookie"
    assert first.cookies["qafloor_visit"] != second.cookies["qafloor_visit"]


def test_login_post_requires_the_visitors_own_cookie(env) -> None:
    port = env["port"]
    stranger = Client(port)
    status, body, _ = stranger.get("/login")
    token = csrf_from(body)
    # The token is valid for the visitor who fetched it, but that visitor
    # never sent the cookie: a token alone must not sign anyone in.
    status, _, headers = stranger.post_form(
        "/login", {"director_token": DIRECTOR_TOKEN, "csrf_token": token},
        send_cookies=False,
    )
    assert status == 403, f"login POST without the visitor cookie was accepted: {status}"
    assert "set-cookie" not in headers, "a rejected login must not set a session cookie"


# --------------------------------------------------------------------------- #
# the finding: a token from /login accepted for any POST
# --------------------------------------------------------------------------- #
def test_foreign_token_rejected_on_logout_for_director(env) -> None:
    port = env["port"]
    # Visitor A reads a token off the anonymous page and keeps no cookie.
    attacker = Client(port)
    status, body, _ = attacker.get("/login")
    assert status == 200
    stolen = csrf_from(body)

    # Director B is signed in with their own session.
    director = Client(port)
    director.login(director_token=DIRECTOR_TOKEN)
    assert director.cookies.get("cashflow_director"), "director login must set a session"

    # The stolen token with B's cookies: must be refused, and B stays signed in.
    status, _, _ = director.request("POST", "/logout", fields={"csrf_token": stolen})
    assert status == 403, f"a /login token was accepted on /logout: {status}"
    status, _, _ = director.get(f"/approval/{web_app.sample_invoice().id}")
    assert status == 200, "the victim's session was revoked by the forged logout"


def test_foreign_token_rejected_on_logout_for_tenant(
    env, alpha_user: Client, beta_user: Client
) -> None:
    # Beta reads a token off the anonymous page and keeps no cookie.
    attacker = Client(env["port"])
    status, body, _ = attacker.get("/login")
    assert status == 200
    stolen = csrf_from(body)

    # Alpha is signed in with their own tenant session.
    status, _, _ = alpha_user.request("POST", "/logout", fields={"csrf_token": stolen})
    assert status == 403, f"a /login token was accepted on /logout for a tenant: {status}"
    # Alpha's session still works: a fresh page renders with their own token.
    assert alpha_user.token_for("/room") != ""


def test_own_token_still_works_for_tenant_logout(env, alpha_user: Client) -> None:
    token = alpha_user.token_for("/room")
    status, _, headers = alpha_user.request("POST", "/logout", fields={"csrf_token": token})
    assert status == 303, f"the tenant's own token was refused on /logout: {status}"
    assert "qafloor_tenant_session=" not in headers.get("set-cookie", ""), (
        "logout must clear the tenant session cookie"
    )


# --------------------------------------------------------------------------- #
# the login flow still works, and a page token still authorizes its own POST
# --------------------------------------------------------------------------- #
def test_legitimate_director_login_and_approval_pass(env) -> None:
    client = Client(env["port"])
    client.login(director_token=DIRECTOR_TOKEN)
    invoice_id = web_app.sample_invoice().id
    token = client.token_for(f"/approval/{invoice_id}")
    status, body, _ = client.post_form(
        f"/approval/{invoice_id}",
        {"decision": "approve", "by": "manager-1", "csrf_token": token},
    )
    assert status == 200, f"the legitimate approval was refused: {status}"
    assert "APPROVED" in body
    assert env["receipt"].is_file()


def test_legitimate_tenant_login_and_logout_pass(env, alpha_user: Client) -> None:
    page = alpha_user.get("/room")
    assert page[0] == 200, "a signed-in tenant must still reach /room"
    token = csrf_from(page[1])
    status, _, _ = alpha_user.post_form("/logout", {"csrf_token": token})
    assert status == 303