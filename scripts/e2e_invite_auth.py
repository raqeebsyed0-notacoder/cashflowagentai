#!/usr/bin/env python3
"""End-to-end check: director creates an invite, the invitee sets a password,
logs in with email+password, and reaches the room. Prints ok on success.

Run from the repo root:
    PYTHONPATH=src python scripts/e2e_invite_auth.py

Uses a throwaway tenant database and audit file; touches no repo data.
"""

from __future__ import annotations

import http.client
import os
import re
import sys
import tempfile
import threading
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app

DIRECTOR_TOKEN = "e2e-director-token"
PASSWORD = "e2e-password-123"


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


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="qf-e2e-"))
    os.environ["QAFLOOR_TENANT_DB"] = str(tmp / "tenants.db")
    os.environ["CASHFLOW_AUDIT_FILE"] = str(tmp / "audit.jsonl")
    os.environ["QAFLOOR_OUTBOX_FILE"] = str(tmp / "outbox.jsonl")
    os.environ["CASHFLOW_DIRECTOR_TOKEN"] = DIRECTOR_TOKEN
    os.environ["CASHFLOW_COOKIE_SECURE"] = "0"
    web_app.CASHFLOW_DIRECTOR_TOKEN = DIRECTOR_TOKEN

    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    tenant = store.create_tenant("E2E Tenant", ttl_days=30)
    store.close()

    web_app.Handler.session = web_app.AppraisalSession(tmp / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    try:
        # 1. Operator sign-in.
        status, _, cookies = call(
            port, "POST", "/login",
            {"director_token": DIRECTOR_TOKEN}, form=True,
        )
        assert status == 302, f"director login: {status}"
        director = "; ".join(cookies)

        # 2. Create an invite through the operator console.
        status, body, _ = call(port, "GET", "/admin/invites", cookie=director)
        assert status == 200, f"admin page: {status}"
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', body).group(1)
        status, body, _ = call(
            port, "POST", "/admin/invites",
            {"tenant_id": tenant["id"], "email": "newcomer@example.com",
             "role": "viewer", "ttl_hours": "24", "csrf_token": csrf},
            form=True,
            cookie=director,
        )
        assert status == 200, f"create invite: {status}"
        match = re.search(r'class="invite-link" readonly value="([^"]*)"', body)
        assert match, "admin page did not show the invite link"
        link = unescape(match.group(1))
        params = parse_qs(urlparse(link).query)
        invite_token = params["token"][0]
        invite_email = params["email"][0]
        assert invite_email == "newcomer@example.com"

        # 3. Accept the invite and set a password.
        status, _, cookies = call(
            port, "POST", "/invite/accept",
            {"email": invite_email, "token": invite_token,
             "password": PASSWORD, "confirm": PASSWORD},
            form=True,
        )
        assert status == 302, f"accept: {status}"
        tenant_cookie = "; ".join(cookies)
        assert len(cookies) == 2

        status, _, _ = call(port, "GET", "/room", cookie=tenant_cookie)
        assert status == 200, f"room after accept: {status}"

        # 4. The same email and password sign in later.
        status, _, cookies = call(
            port, "POST", "/login",
            {"email": invite_email, "password": PASSWORD},
            form=True,
        )
        assert status == 302, f"login: {status}"
        login_cookie = "; ".join(cookies)
        status, _, _ = call(port, "GET", "/room", cookie=login_cookie)
        assert status == 200, f"room after login: {status}"

        # 5. A wrong password is refused.
        status, _, _ = call(
            port, "POST", "/login",
            {"email": invite_email, "password": "wrong-password"},
            form=True,
        )
        assert status == 401, f"wrong password: {status}"

        # 6. The invite token is single-use.
        status, _, _ = call(
            port, "POST", "/invite/accept",
            {"email": invite_email, "token": invite_token,
             "password": PASSWORD, "confirm": PASSWORD},
            form=True,
        )
        assert status == 401, f"reused invite: {status}"

        print("ok: invite created, accepted with a password, logged in, "
              "wrong password refused, invite single-use")
    finally:
        server.shutdown()
        server.server_close()
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())