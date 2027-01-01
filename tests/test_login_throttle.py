"""Login throttling: the account is the bucket, not the shared proxy IP.

Behind one proxy every client shares an IP. A throttle keyed on the IP lets
one client lock out everyone, including a demo table of judges. These tests
run a real server on loopback and fail logins for one account from that one
IP, then check that a different account and the director can still sign in.
"""

from __future__ import annotations

import http.client
import re
import threading
from urllib.parse import urlencode

import pytest

import cashflow.web.app as web_app
from cashflow.tenancy import TenantStore
from invite_flow import accept_invite, tenant_cookies

DIRECTOR_TOKEN = "throttle-director-token"
PASSWORD = "correct-horse-battery"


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
    web_app._LOGIN_FAILS.clear()
    web_app._LOGIN_IP_FAILS.clear()
    web_app._RATE_HITS.clear()
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    store = TenantStore(db)
    tenant = store.create_tenant("Throttle Tenant", ttl_days=30)
    yield {
        "port": server.server_address[1],
        "store": store,
        "tenant": tenant,
        "tmp": tmp_path,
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
    caller has to send that cookie with the token.
    """
    status, body, cookies = call(port, "GET", "/login")
    assert status == 200, status
    match = re.search(r'name="csrf_token" value="([^"]+)"', body)
    assert match, body
    visitor = next((c for c in cookies if c.startswith("qafloor_visit=")), None)
    assert visitor, "GET /login must issue the pre-session cookie"
    return match.group(1), visitor


def make_user(env, email, password):
    tenant = env["tenant"]
    invite = env["store"].invite_user(tenant["id"], email, "viewer")
    status, _, _ = accept_invite(
        env["port"], email, invite["token"], password,
    )
    assert status == 302, status


def login(port, email, password):
    token, visitor = login_csrf(port)
    return call(
        port, "POST", "/login",
        {"email": email, "password": password, "csrf_token": token},
        form=True, cookie=visitor,
    )


def test_login_throttle_is_per_account_not_per_shared_ip(env):
    port = env["port"]
    locked = f"locked-{port}@example.com"
    other = f"other-{port}@example.com"
    make_user(env, locked, PASSWORD)
    make_user(env, other, PASSWORD)

    # Ten bad passwords for one account, all from this one IP. A failed
    # login re-renders /login with 200 and the error (U-011), but the attempt
    # is still counted by the account bucket.
    for _ in range(10):
        status, body, _ = login(port, locked, "wrong-password")
        assert status == 200, status
        assert "Invalid email or password." in body
    status, body, _ = login(port, locked, "wrong-password")
    assert status == 429, body

    # The next account from the same IP is not locked by the first account.
    status, _, cookies = login(port, other, PASSWORD)
    assert status == 302, status
    assert cookies

    # And the director is not locked by tenant failures either.
    token, visitor = login_csrf(port)
    status, _, cookies = call(
        port, "POST", "/login",
        {"director_token": DIRECTOR_TOKEN, "csrf_token": token},
        form=True, cookie=visitor,
    )
    assert status == 302, status
    assert cookies


def test_login_throttle_ip_budget_is_separate_from_account(env):
    port = env["port"]
    locked = f"iplock-{port}@example.com"
    other = f"ioother-{port}@example.com"
    make_user(env, locked, PASSWORD)
    make_user(env, other, PASSWORD)

    # Hammer one account so its own account bucket fills. Same as above:
    # 200 is the re-render, not a success.
    for _ in range(10):
        status, body, _ = login(port, locked, "wrong-password")
        assert status == 200, status
        assert "Invalid email or password." in body

    # Then spray many distinct accounts from the same IP so the per-IP
    # budget fills without tripping any single account bucket.
    for index in range(60):
        status, _, _ = login(
            port, f"spray-{index}-{port}@example.com", "wrong-password"
        )
        # The per-IP budget fills during this spray; once full the extra
        # attempts are 429, which is the behaviour being tested. A wrong
        # password re-renders /login with 200 (U-011), so 200 is a counted
        # failure, not a success.
        assert status in (200, 429), status

    # The untouched account from the same IP is now blocked by the IP
    # budget, not by its own account bucket.
    status, _, _ = login(port, other, PASSWORD)
    assert status == 429, status

    # The hammered account is blocked by its own account budget too.
    status, _, _ = login(port, locked, PASSWORD)
    assert status == 429, status


def test_login_throttle_does_not_leak_between_director_and_tenant(env):
    port = env["port"]
    other = f"dirother-{port}@example.com"
    make_user(env, other, PASSWORD)

    # Hammer the director token with wrong guesses. Those are their own
    # buckets, so the real director credential is unaffected.
    for attempt in range(10):
        token, visitor = login_csrf(port)
        status, body, _ = call(
            port, "POST", "/login",
            {"director_token": f"wrong-{attempt}",
             "csrf_token": token},
            form=True, cookie=visitor,
        )
        assert status == 200, status
        assert "Invalid director token." in body

    # A tenant login from the same IP still works.
    status, _, cookies = login(port, other, PASSWORD)
    assert status == 302, status
    assert cookies

    # The real director credential still works; wrong guesses never touched
    # its bucket.
    token, visitor = login_csrf(port)
    status, _, cookies = call(
        port, "POST", "/login",
        {"director_token": DIRECTOR_TOKEN, "csrf_token": token},
        form=True, cookie=visitor,
    )
    assert status == 302, status
    assert cookies