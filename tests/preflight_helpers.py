"""Shared HTTP helpers for the Qafloor pre-flight tests.

The helpers speak the real server: they accept a tenant invite, read the CSRF
token from the chat page and POST a multipart CSV to /preflight/upload. They
do not mock the gate, so a broken route fails these helpers and the tests.
"""

from __future__ import annotations

import http.client
import re
import secrets
from urllib.parse import urlencode

from cashflow import preflight

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
VALID_BASIS = preflight.TEMPLATE_CSV


def multipart(fields: dict[str, str], filename: str,
              content: str) -> tuple[bytes, dict[str, str]]:
    boundary = "----qafloor" + secrets.token_hex(8)
    chunks = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
        f'filename="{filename}"\r\nContent-Type: text/csv\r\n\r\n'.encode()
        + content.encode("utf-8") + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), {
        "Content-Type": f"multipart/form-data; boundary={boundary}"
    }


def onboard(client, filename: str = "basis.csv",
            content: str | None = None) -> str:
    """Upload a valid basis through the real route and return the page."""
    body, headers = multipart({"csrf_token": client.csrf()},
                             filename, content or VALID_BASIS)
    status, page, _ = client.request("POST", "/preflight/upload", body, headers)
    assert status == 200, page[:500]
    return page


def onboard_cookie(port: int, cookie: str, filename: str = "basis.csv",
                  content: str | None = None) -> str:
    """Same check for a caller that only has a cookie string (dashboard tests)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", "/chat", headers={"Cookie": cookie})
        response = conn.getresponse()
        page = response.read().decode("utf-8", errors="replace")
        assert response.status == 200, page[:500]
        match = CSRF_RE.search(page)
        assert match, "the chat page carries no csrf_token input"
        body, headers = multipart({"csrf_token": match.group(1)},
                                 filename, content or VALID_BASIS)
        headers["Cookie"] = cookie
        conn.request("POST", "/preflight/upload", body=body, headers=headers)
        response = conn.getresponse()
        page = response.read().decode("utf-8", errors="replace")
        assert response.status == 200, page[:500]
        return page
    finally:
        conn.close()


def accept_cookie(port: int, email: str, token: str) -> str:
    """Accept an invite and return the tenant cookie string."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", "/invite/accept",
                     body=urlencode({"email": email, "token": token}).encode("ascii"),
                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        response = conn.getresponse()
        response.read()
        assert response.status == 302, "invite accept failed"
        return "; ".join(
            value.split(";")[0] for key, value in response.getheaders()
            if key.lower() == "set-cookie"
            and value.startswith(("qafloor_tenant_session=", "qafloor_tenant_id="))
        )
    finally:
        conn.close()