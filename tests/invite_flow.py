"""Invite acceptance through the real page flow.

The /invite/accept POST requires a CSRF token bound to the visitor's
pre-session cookie, so a test has to open the invite page first: that GET
issues the visitor cookie and renders the token the POST must carry. Sharing
one helper keeps every test on the real flow instead of a bare POST the server
now refuses with 403.
"""

from __future__ import annotations

import http.client
import re
from urllib.parse import quote, urlencode

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')

TENANT_COOKIES = ("qafloor_tenant_session=", "qafloor_tenant_id=")


def accept_invite(port: int, email: str, token: str,
                  password: str = "test-password-123",
                  confirm: str | None = None) -> tuple[int, str, str]:
    """Accept an invite the way a browser does.

    Returns (status, body, cookies). `cookies` is the Cookie header value of
    every Set-Cookie the POST returned, including the pre-session cookie; the
    caller picks what it needs.
    """
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request("GET",
                     f"/invite/accept?email={quote(email)}&token={quote(token)}")
        get = conn.getresponse()
        page = get.read().decode("utf-8", errors="replace")
        assert get.status == 200, page[:300]
        match = CSRF_RE.search(page)
        assert match, "the invite page carries no csrf_token"
        visitor = next((value.split(";")[0] for key, value in get.getheaders()
                        if key.lower() == "set-cookie"
                        and value.startswith("qafloor_visit=")), None)
        assert visitor, "GET /invite/accept must issue the visitor cookie"
        body = {"email": email, "token": token, "csrf_token": match.group(1)}
        if password is not None:
            body["password"] = password
            body["confirm"] = password if confirm is None else confirm
        conn.request("POST", "/invite/accept",
                     body=urlencode(body).encode("ascii"),
                     headers={"Content-Type": "application/x-www-form-urlencoded",
                              "Cookie": visitor})
        post = conn.getresponse()
        text = post.read().decode("utf-8", errors="replace")
        cookies = "; ".join(value.split(";")[0]
                           for key, value in post.getheaders()
                           if key.lower() == "set-cookie")
        return post.status, text, cookies
    finally:
        conn.close()


def tenant_cookies(cookies: str) -> str:
    """The tenant session pair out of a full cookie header value."""
    return "; ".join(
        part for part in cookies.split("; ")
        if part.startswith(TENANT_COOKIES)
    )