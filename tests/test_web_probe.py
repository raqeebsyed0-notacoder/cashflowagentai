"""Black-box web probes for the approvals endpoint (security regression suite).

Every test here talks HTTP to a live ``http.server`` instance bound to an
ephemeral loopback port, exactly as a browser or an attacker would. Nothing
imports and calls the request handler directly, so a change that only *looks*
guarded in source (a header helper nobody calls, a token nobody checks) cannot
satisfy these tests.

Payloads replayed from the security audit:

* stored XSS: ``<img src=x onerror=alert(1)>`` posted as the approver name,
  which is persisted to the receipt and rendered back on the next page view;
* reflected XSS: ``<script>alert(1)</script>`` in the rejected decision body
  and in the unknown-invoice path;
* a cross-origin POST that carries the session cookie but no CSRF token;
* an unauthenticated POST;
* ``by=Ali%20Khan`` must decode to ``Ali Khan`` in the receipt and audit record.

Security floor: ``bandit -ll`` over ``src/`` produced no issue at MEDIUM or
above. The run, its interpreter and its exact output are recorded in
``docs/security-floor.md``. Bandit was installed in a throwaway virtualenv
outside the repository; it is not a project dependency.
"""

from __future__ import annotations

import http.client
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import pytest

import cashflow.web.app as web

DIRECTOR_TOKEN = "probe-director-token-7f3a"
STORED_XSS = "<img src=x onerror=alert(1)>"
REFLECTED_XSS = "<script>alert(1)</script>"


@dataclass
class Response:
    status: int
    body: str
    headers: dict[str, str]
    set_cookies: tuple[str, ...] = ()


class ProbeClient:
    """Minimal HTTP client: one connection per request, no redirect following."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies: dict[str, str] = {}

    def _cookie_header(self) -> str:
        return "; ".join(f"{name}={value}" for name, value in self.cookies.items())

    def _store_cookies(self, response: Response) -> None:
        for raw in response.set_cookies:
            name, _, value = raw.partition("=")
            self.cookies[name.strip()] = value.split(";", 1)[0]

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        merged = dict(headers or {})
        if "Cookie" not in merged:
            cookie = self._cookie_header()
            if cookie:
                merged["Cookie"] = cookie
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=merged)
            raw = conn.getresponse()
            text = raw.read().decode("utf-8", errors="replace")
            response = Response(
                status=raw.status,
                body=text,
                headers={k.lower(): v for k, v in raw.getheaders()},
                set_cookies=tuple(
                    v for k, v in raw.getheaders() if k.lower() == "set-cookie"
                ),
            )
            self._store_cookies(response)
            return response
        finally:
            conn.close()

    def form(
        self,
        method: str,
        path: str,
        fields: dict[str, str],
        headers: dict[str, str] | None = None,
    ) -> Response:
        merged = {"Content-Type": "application/x-www-form-urlencoded"}
        merged.update(headers or {})
        return self.request(method, path, urlencode(fields).encode("ascii"), merged)

    def raw_form(self, path: str, body: str, headers: dict[str, str] | None = None) -> Response:
        """POST a hand-built form body, exactly as the audit traffic looked."""
        merged = {"Content-Type": "application/x-www-form-urlencoded"}
        merged.update(headers or {})
        return self.request("POST", path, body.encode("ascii"), merged)

    # -- session helpers ---------------------------------------------------- #
    def login(self) -> str:
        """Authenticate and return the ``Cookie`` header value."""
        page = self.request("GET", "/login")
        assert page.status == 200, f"sign-in page unavailable: {page.status}"
        marker = 'name="csrf_token" value="'
        start = page.body.find(marker)
        assert start != -1, "the sign-in page must carry a csrf_token field"
        start += len(marker)
        token = page.body[start:page.body.find('"', start)]
        response = self.form(
            "POST", "/login",
            {"director_token": DIRECTOR_TOKEN, "csrf_token": token},
        )
        assert response.status == 302, f"login failed: {response.status} {response.body[:120]}"
        set_cookie = response.headers.get("set-cookie", "")
        assert set_cookie, "login must set a session cookie"
        # The pre-session cookie and the session cookie both travel with the
        # client: the login POST is bound to the former, the pages to the
        # latter.
        return self._cookie_header()

    def csrf_token(self, cookie: str) -> str:
        page = self.request("GET", f"/approval/{web.sample_invoice().id}", headers={"Cookie": cookie})
        assert page.status == 200, f"approval page unavailable: {page.status}"
        marker = 'name="csrf_token" value="'
        start = page.body.find(marker)
        assert start != -1, "approval form must carry a csrf_token field"
        start += len(marker)
        end = page.body.find('"', start)
        token = page.body[start:end]
        assert token, "csrf_token field must not be empty"
        return token


@pytest.fixture()
def probe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A live approval server, an isolated receipt file and the client."""
    monkeypatch.setattr(web, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)
    receipt = tmp_path / "approvals.json"
    session = web.AppraisalSession(receipt)
    monkeypatch.setattr(web.Handler, "session", session)

    server = web.Server(web.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = ProbeClient(server.server_address[1])
    try:
        yield client, session, tmp_path / "approvals.json"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _assert_payload_absent(body: str, payload: str) -> None:
    assert payload not in body, f"unescaped payload reached the response: {payload}"
    assert "<script" not in body.lower(), "response contains a script tag"


# --------------------------------------------------------------------------- #
# authentication
# --------------------------------------------------------------------------- #
def test_get_approval_without_cookie_is_401(probe) -> None:
    client, session, _ = probe
    response = client.request("GET", f"/approval/{session.invoice.id}")
    assert response.status == 401
    assert "Approve" not in response.body, "the approval form leaked to an anonymous visitor"
    assert "Pending" not in response.body, "invoice state leaked to an anonymous visitor"


def test_get_approval_with_forged_cookie_is_401(probe) -> None:
    client, session, _ = probe
    forged = {"Cookie": f"{web.DIRECTOR_COOKIE}={DIRECTOR_TOKEN}"}
    response = client.request("GET", f"/approval/{session.invoice.id}", headers=forged)
    assert response.status == 401, "the raw token must not be accepted as the session cookie"


def test_login_issues_httponly_cookie_that_grants_the_screen(probe) -> None:
    client, session, _ = probe
    page = client.request("GET", "/login")
    assert page.status == 200
    marker = 'name="csrf_token" value="'
    start = page.body.find(marker)
    assert start != -1, "the sign-in page must carry a csrf_token field"
    start += len(marker)
    token_field = page.body[start:page.body.find('"', start)]
    login = client.form(
        "POST", "/login",
        {"director_token": DIRECTOR_TOKEN, "csrf_token": token_field},
    )
    set_cookie = login.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=Strict" in set_cookie
    assert f"{DIRECTOR_TOKEN}" not in set_cookie, "cookie must not carry the raw credential"

    cookie = login.headers["set-cookie"].split(";", 1)[0]
    page = client.request("GET", f"/approval/{session.invoice.id}", headers={"Cookie": cookie})
    assert page.status == 200
    assert "Approve" in page.body, "authenticated visitor must see the approval form"
    assert 'name="csrf_token" value="' in page.body, "form must carry a CSRF token"


def test_login_with_wrong_token_rerenders_login(probe) -> None:
    """A failed director submit re-renders /login with the error (U-011) and
    issues no session cookie."""
    client, _, _ = probe
    page = client.request("GET", "/login")
    assert page.status == 200
    marker = 'name="csrf_token" value="'
    start = page.body.find(marker) + len(marker)
    token = page.body[start:page.body.find('"', start)]
    response = client.form(
        "POST", "/login",
        {"director_token": "not-the-token", "csrf_token": token},
    )
    assert response.status == 200
    assert "Invalid director token." in response.body
    assert 'id="director_token"' in response.body
    assert "set-cookie" not in response.headers, "a failed login must not issue a session cookie"


# --------------------------------------------------------------------------- #
# unauthenticated and CSRF-less writes
# --------------------------------------------------------------------------- #
def test_unauthenticated_post_is_rejected_and_mutates_nothing(probe) -> None:
    client, session, receipt = probe
    response = client.form("POST", f"/approval/{session.invoice.id}", {"decision": "approve"})
    assert response.status == 401
    assert session.invoice.status == "PENDING_APPROVAL", "anonymous POST changed invoice state"
    assert not receipt.exists() or receipt.read_text().strip() in ("", "{}")


def test_cross_origin_post_without_csrf_token_is_rejected(probe) -> None:
    client, session, receipt = probe
    cookie = client.login()
    response = client.form(
        "POST",
        f"/approval/{session.invoice.id}",
        {"decision": "approve", "by": "Ali Khan"},
        {"Cookie": cookie, "Origin": "http://evil.example", "Referer": "http://evil.example/x"},
    )
    assert response.status == 403, f"cross-origin POST was not refused: {response.status}"
    assert session.invoice.status == "PENDING_APPROVAL", "cross-origin POST changed invoice state"
    assert not receipt.exists() or receipt.read_text().strip() in ("", "{}")


def test_wrong_csrf_token_is_rejected(probe) -> None:
    client, session, _ = probe
    cookie = client.login()
    real = client.csrf_token(cookie)
    bogus = "0" * len(real)
    response = client.form(
        "POST",
        f"/approval/{session.invoice.id}",
        {"decision": "approve", "csrf_token": bogus},
        {"Cookie": cookie},
    )
    assert response.status == 403
    assert session.invoice.status == "PENDING_APPROVAL"


# --------------------------------------------------------------------------- #
# reflected payloads
# --------------------------------------------------------------------------- #
def test_reflected_script_on_bad_decision_page_is_escaped(probe) -> None:
    client, session, _ = probe
    cookie = client.login()
    csrf = client.csrf_token(cookie)
    response = client.form(
        "POST",
        f"/approval/{session.invoice.id}",
        {"decision": REFLECTED_XSS, "csrf_token": csrf},
        {"Cookie": cookie},
    )
    assert response.status == 400, "an unknown decision must still be refused"
    _assert_payload_absent(response.body, REFLECTED_XSS)
    assert "&lt;script&gt;" in response.body, "the echoed value must be HTML-escaped, not dropped"


def test_reflected_script_in_invoice_path_is_escaped(probe) -> None:
    client, _, _ = probe
    cookie = client.login()
    encoded = "/approval/%3Cscript%3Ealert(1)%3C%2Fscript%3E"
    response = client.request("GET", encoded, headers={"Cookie": cookie})
    assert response.status == 404
    _assert_payload_absent(response.body, REFLECTED_XSS)

    raw = client.request("GET", f"/approval/{REFLECTED_XSS}", headers={"Cookie": cookie})
    assert raw.status == 404
    assert "<script>alert(1)</script>" not in raw.body


# --------------------------------------------------------------------------- #
# stored payload and percent-decoding
# --------------------------------------------------------------------------- #
def test_stored_xss_payload_is_persisted_but_rendered_escaped(probe) -> None:
    client, session, receipt = probe
    cookie = client.login()
    csrf = client.csrf_token(cookie)
    response = client.form(
        "POST",
        f"/approval/{session.invoice.id}",
        {"decision": "approve", "by": STORED_XSS, "csrf_token": csrf},
        {"Cookie": cookie},
    )
    assert response.status == 200, f"approval was not saved: {response.status}"
    _assert_payload_absent(response.body, STORED_XSS)
    assert "&lt;img src=x onerror=alert(1)&gt;" in response.body, "escaping must preserve the text"

    stored = json.loads(receipt.read_text(encoding="utf-8"))
    record = stored[session.invoice.id]
    assert record["approved_by"] == STORED_XSS, "the receipt stores data, not markup: value round-trips"

    # Every later render of the same receipt must stay escaped too.
    again = client.request("GET", f"/approval/{session.invoice.id}", headers={"Cookie": cookie})
    assert again.status == 200
    _assert_payload_absent(again.body, STORED_XSS)


def test_percent_encoded_approver_decodes_in_receipt_and_audit(probe) -> None:
    client, session, receipt = probe
    cookie = client.login()
    csrf = client.csrf_token(cookie)
    # Literal wire body from the audit: by=Ali%20Khan (percent-encoded once).
    body = f"decision=approve&csrf_token={csrf}&by=Ali%20Khan"
    response = client.raw_form(f"/approval/{session.invoice.id}", body, {"Cookie": cookie})
    assert response.status == 200

    stored = json.loads(receipt.read_text(encoding="utf-8"))
    record = stored[session.invoice.id]
    assert record["approved_by"] == "Ali Khan", f"receipt kept the encoded form: {record['approved_by']!r}"
    details = [entry.get("detail", "") for entry in record["audit"]]
    assert "approved by Ali Khan" in details, f"audit record kept the encoded form: {details!r}"
    assert not any("%20" in detail for detail in details), f"encoded text leaked into the audit: {details!r}"
    assert session.invoice.approved_by == "Ali Khan"

    assert "Ali Khan" in response.body
    assert "Ali%20Khan" not in response.body, "the encoded form must never reach the page"


def test_double_submit_is_refused_after_the_first_saved_decision(probe) -> None:
    client, session, _ = probe
    cookie = client.login()
    csrf = client.csrf_token(cookie)
    first = client.form(
        "POST",
        f"/approval/{session.invoice.id}",
        {"decision": "approve", "by": "manager-1", "csrf_token": csrf},
        {"Cookie": cookie},
    )
    assert first.status == 200
    second = client.form(
        "POST",
        f"/approval/{session.invoice.id}",
        {"decision": "reject", "by": "manager-2", "csrf_token": csrf},
        {"Cookie": cookie},
    )
    assert second.status == 409, f"second decision was not refused: {second.status}"
    assert session.invoice.status == "APPROVED", "the second decision overwrote the first"


# --------------------------------------------------------------------------- #
# response header hygiene (ZAP baseline findings)
# --------------------------------------------------------------------------- #
def test_responses_carry_the_hardening_headers(probe) -> None:
    client, session, _ = probe
    anonymous = client.request("GET", f"/approval/{session.invoice.id}")
    assert anonymous.status == 401
    for header, expected in (
        ("x-frame-options", "DENY"),
        ("x-content-type-options", "nosniff"),
        ("referrer-policy", "no-referrer"),
        ("cache-control", "no-store"),
    ):
        assert anonymous.headers.get(header) == expected, f"{header} missing on the 401 page"

    login = client.request("GET", "/login")
    policy = login.headers.get("content-security-policy", "")
    assert "frame-ancestors 'none'" in policy, "CSP must forbid framing"
    assert "default-src 'self'" in policy, "CSP must restrict default sources"
    assert "permissions-policy" in login.headers, "Permissions-Policy header missing"
    assert "BaseHTTP" not in login.headers.get("server", ""), "Server header leaks the interpreter"
