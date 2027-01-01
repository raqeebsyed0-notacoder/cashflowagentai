"""Regression tests for the 2027-01-01 backend findings F-02 and F-03.

F-02 (High): a tenant director could reach the operator's shared review and
approval data on /review, /review/<id> and /approval/<id>, and decide it. Those
routes are operator-only now; a tenant director is refused 403 and anonymous
visitors 401. Tenant decisions still work on /room/approve and /portal/<action>.

F-03 (Medium): the invite acceptance POST had no CSRF token or check. It now
requires a token bound to the visitor's pre-session cookie, rendered on the
page the visitor opens. A POST without a token, or with another visitor's
token, is refused 403 and does not consume the invite.

Every test drives the real server over HTTP with a throwaway tenant database,
so the role and the token come from the store and the page, never from a form.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
from urllib.parse import quote, urlencode

import pytest

from cashflow.web import app as web_app
from cashflow.tenancy import TenantStore

DIRECTOR_TOKEN = "test-director-token"
PASSWORD = "tenant-password-123"
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
INVITE_PAGE_MARKER = 'name="csrf_token" value="'


class Response:
    def __init__(self, status: int, body: str, headers: dict[str, str],
                 cookies: list[str]) -> None:
        self.status = status
        self.body = body
        self.headers = headers
        self.cookies = cookies


class Client:
    """One connection per request, no redirect following, cookie jar."""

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

    def request(self, method: str, path: str, body: bytes | None = None,
                headers: dict[str, str] | None = None) -> Response:
        merged = dict(headers or {})
        if "Cookie" not in merged:
            cookie = self._header()
            if cookie:
                merged["Cookie"] = cookie
        connection = http.client.HTTPConnection("127.0.0.1", self._port,
                                               timeout=self._timeout)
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

    def form(self, method: str, path: str, fields: dict[str, str],
             headers: dict[str, str] | None = None) -> Response:
        merged = {"Content-Type": "application/x-www-form-urlencoded"}
        merged.update(headers or {})
        return self.request(method, path, urlencode(fields).encode("ascii"), merged)


def csrf_from(body: str) -> str:
    match = CSRF_RE.search(body)
    assert match, "the page carries no csrf_token field"
    token = match.group(1)
    assert token, "the csrf_token field must not be empty"
    return token


def accept_invite(client: Client, email: str, token: str,
                  password: str | None = None) -> Response:
    """Accept an invite the way a browser does: GET the page, then POST its token.

    Returns the POST response. The client keeps the visitor cookie and the
    tenant session cookies it receives.
    """
    page = client.request(
        "GET", f"/invite/accept?email={quote(email)}&token={quote(token)}"
    )
    assert page.status == 200, page.body[:300]
    token_field = csrf_from(page.body)
    body = {"email": email, "token": token, "csrf_token": token_field}
    if password is not None:
        body["password"] = password
        body["confirm"] = password
    return client.form("POST", "/invite/accept", body)


def login_director(port: int) -> Client:
    client = Client(port)
    page = client.request("GET", "/login")
    assert page.status == 200, page.body[:120]
    response = client.form("POST", "/login", {
        "director_token": DIRECTOR_TOKEN,
        "csrf_token": csrf_from(page.body),
    })
    assert response.status == 302, response.body[:200]
    return client


def login_tenant(client: Client, email: str, password: str) -> Response:
    page = client.request("GET", "/login")
    assert page.status == 200, page.body[:120]
    return client.form("POST", "/login", {
        "email": email,
        "password": password,
        "csrf_token": csrf_from(page.body),
    })


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(web_app, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.delenv("CASHFLOW_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    store = TenantStore(tmp_path / "tenants.db")
    tenant = store.create_tenant("Acme", ttl_days=30)
    invite = store.invite_user(tenant["id"], "director@example.com", "director")
    store.close()
    yield {
        "port": server.server_address[1],
        "tenant_id": tenant["id"],
        "invite": invite,
        "approvals": tmp_path / "approvals.json",
    }
    server.shutdown()
    server.server_close()


def _tenant_director(env) -> Client:
    """A signed-in tenant director, the role the finding says must be refused.

    The invite is accepted through the real page flow, so the session is a real
    one and the invite token is still unused when the test starts.
    """
    client = Client(env["port"])
    response = accept_invite(client, "director@example.com",
                            env["invite"]["token"], PASSWORD)
    assert response.status == 302, response.body[:300]
    return client


# ---------------------------------------------------------------------------
# F-02: tenant director must not reach operator-only shared data
# ---------------------------------------------------------------------------


def test_tenant_director_is_refused_shared_review_and_approval_pages(env):
    """A tenant director gets 403 on /review and /approval/<id>, not the page."""
    client = _tenant_director(env)
    invoice_id = web_app.Handler.session.invoice.id

    review = client.request("GET", "/review")
    assert review.status == 403, review.body[:300]
    assert "Operator sign-in required" in review.body

    approval = client.request("GET", f"/approval/{invoice_id}")
    assert approval.status == 403, approval.body[:300]
    assert "Operator sign-in required" in approval.body
    # No invoice data leaks on the refusal.
    assert web_app.Handler.session.invoice.supplier not in approval.body


def test_tenant_director_is_refused_shared_review_detail(env):
    """/review/<id> is operator-only too, not just the list page."""
    client = _tenant_director(env)
    detail = client.request("GET", f"/review/{web_app.Handler.session.review.scenario_id}")
    assert detail.status == 403, detail.body[:300]
    assert "Operator sign-in required" in detail.body
    # The operator still gets the detail page: the gate is not over-broad.
    operator = login_director(env["port"])
    allowed = operator.request("GET", f"/review/{web_app.Handler.session.review.scenario_id}")
    assert allowed.status == 200, allowed.body[:300]


def test_tenant_director_is_refused_shared_review_and_approval_posts(env):
    """A tenant director cannot decide the shared review or the shared invoice."""
    client = _tenant_director(env)
    invoice_id = web_app.Handler.session.invoice.id

    # The tenant can read their own room, so they have a valid token of their
    # own; that token must not open the operator's shared data.
    room = client.request("GET", "/room")
    assert room.status == 200, room.body[:300]
    tenant_token = csrf_from(room.body)

    # /review POST: refused before the form is read, and nothing is decided.
    review_post = client.form(
        "POST", f"/review/{web_app.Handler.session.review.scenario_id}",
        {"decision": "approve", "csrf_token": tenant_token},
    )
    assert review_post.status == 403, review_post.body[:300]

    # /approval POST with the tenant's own valid token: still 403 at the gate.
    approval_post = client.form(
        "POST", f"/approval/{invoice_id}",
        {"decision": "approve", "csrf_token": tenant_token},
    )
    assert approval_post.status == 403, approval_post.body[:300]

    # The shared invoice was not decided: the operator still sees Pending, and
    # the approvals file carries no entry for it.
    operator = login_director(env["port"])
    after = operator.request("GET", f"/approval/{invoice_id}")
    assert after.status == 200, after.body[:300]
    assert "Pending" in after.body, after.body[:400]
    assert "Decision saved:" not in after.body, after.body[:400]
    persisted_path = env["approvals"]
    persisted = json.loads(persisted_path.read_text()) if persisted_path.exists() else {}
    assert invoice_id not in persisted, f"invoice was decided: {persisted}"


def test_operator_director_still_reaches_shared_review_and_approval(env):
    """The gate is not over-broad: the operator director still gets both pages."""
    operator = login_director(env["port"])
    invoice_id = web_app.Handler.session.invoice.id

    review = operator.request("GET", "/review")
    assert review.status == 200, review.body[:300]

    approval = operator.request("GET", f"/approval/{invoice_id}")
    assert approval.status == 200, approval.body[:300]
    assert "Approve" in approval.body


def test_anonymous_is_refused_operator_only_routes(env):
    """No session at all is 401, so the 403 above is about the role, not auth."""
    anonymous = Client(env["port"])
    assert anonymous.request("GET", "/review").status == 401
    invoice_id = web_app.Handler.session.invoice.id
    assert anonymous.request("GET", f"/approval/{invoice_id}").status == 401


# ---------------------------------------------------------------------------
# F-03: invite acceptance requires a visitor-bound CSRF token
# ---------------------------------------------------------------------------


def test_invite_accept_without_csrf_is_refused_and_does_not_consume(env):
    """A POST with a valid invite token and password but no CSRF token is 403."""
    client = Client(env["port"])
    response = client.form(
        "POST", "/invite/accept",
        {"email": "director@example.com", "token": env["invite"]["token"],
         "password": PASSWORD, "confirm": PASSWORD},
    )
    assert response.status == 403, response.body[:300]
    assert "CSRF" in response.body

    # The invite was not consumed: the real flow still works with the same token.
    fresh = Client(env["port"])
    accepted = accept_invite(fresh, "director@example.com",
                            env["invite"]["token"], PASSWORD)
    assert accepted.status == 302, accepted.body[:300]

    # And the new session can sign in with the password.
    login = login_tenant(Client(env["port"]), "director@example.com", PASSWORD)
    assert login.status == 302, login.body[:200]


def test_invite_accept_rejects_another_visitors_token(env):
    """A token from one visitor's page is refused with another visitor's cookie."""
    attacker = Client(env["port"])
    attacker_page = attacker.request(
        "GET", f"/invite/accept?email=director@example.com"
        f"&token={quote(env['invite']['token'])}"
    )
    assert attacker_page.status == 200
    attacker_token = csrf_from(attacker_page.body)

    victim = Client(env["port"])
    victim_page = victim.request(
        "GET", f"/invite/accept?email=director@example.com"
        f"&token={quote(env['invite']['token'])}"
    )
    assert victim_page.status == 200
    victim_cookie = victim._header()

    # The attacker's token with the victim's cookie: refused, nothing consumed.
    cross = victim.form(
        "POST", "/invite/accept",
        {"email": "director@example.com", "token": env["invite"]["token"],
         "password": PASSWORD, "confirm": PASSWORD,
         "csrf_token": attacker_token},
        headers={"Cookie": victim_cookie},
    )
    assert cross.status == 403, cross.body[:300]

    # The invite is still usable by the victim with their own token.
    own = victim.form(
        "POST", "/invite/accept",
        {"email": "director@example.com", "token": env["invite"]["token"],
         "password": PASSWORD, "confirm": PASSWORD,
         "csrf_token": csrf_from(victim_page.body)},
        headers={"Cookie": victim_cookie},
    )
    assert own.status == 302, own.body[:300]


def test_invite_accept_valid_flow_passes(env):
    """The real browser flow still works and sets the tenant session."""
    client = Client(env["port"])
    response = accept_invite(client, "director@example.com",
                            env["invite"]["token"], PASSWORD)
    assert response.status == 302, response.body[:300]
    set_cookies = " ".join(response.cookies)
    assert "qafloor_tenant_session=" in set_cookies
    assert "qafloor_tenant_id=" in set_cookies


def test_invite_accept_page_carries_a_token(env):
    """The page renders a non-empty token bound to the visitor, per visitor."""
    first = Client(env["port"])
    first_page = first.request(
        "GET", f"/invite/accept?email=director@example.com"
        f"&token={quote(env['invite']['token'])}"
    )
    assert first_page.status == 200
    first_token = csrf_from(first_page.body)
    assert first_token

    second = Client(env["port"])
    second_page = second.request(
        "GET", f"/invite/accept?email=director@example.com"
        f"&token={quote(env['invite']['token'])}"
    )
    second_token = csrf_from(second_page.body)
    assert second_token != first_token, "two visitors must not share a token"

    # Each page's token is only valid with its own visitor cookie.
    cross = second.form(
        "POST", "/invite/accept",
        {"email": "director@example.com", "token": env["invite"]["token"],
         "password": PASSWORD, "confirm": PASSWORD,
         "csrf_token": first_token},
        headers={"Cookie": second._header()},
    )
    assert cross.status == 403, cross.body[:300]