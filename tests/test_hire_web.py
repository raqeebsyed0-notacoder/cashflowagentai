"""Qafloor P3 over HTTP: the signed-in tenant sees the hire and the warning.

Starts the real portal on a loopback port with a throwaway tenant DB and a
fake MCP state file. The page is the product surface for the day N-1 notice;
the store itself is covered by test_hiring.py with a fake clock.

Pinned:
* anonymous /hire is refused;
* a signed-in owner sees the hire form, starts a hire, and sees it active;
* moving the hire into its last day makes the page show the warning that the
  sandbox will be deleted and the audit entries stay;
* expiry writes the receipt and kills the session.
"""

from __future__ import annotations

import http.client
import os
import sqlite3
import threading
import time
from urllib.parse import urlencode

import pytest

from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.delenv("NOUS_PORTAL_API_KEY", raising=False)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    web_app._RATE_HITS.clear()
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(tmp_path / "tenants.db")
    tenant = store.create_tenant("hire-test", daily_qa_quota=20, ttl_days=30)
    invite = store.invite_user(tenant["id"], "owner@example.com", "owner")
    store.close()
    yield server.server_address[1], tenant["id"], invite["token"]
    server.shutdown()
    server.server_close()


class Client:
    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies = ""

    def request(self, method: str, path: str, body: bytes | None = None,
                headers: dict | None = None) -> tuple[int, list[tuple[str, str]], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp.getheaders(), resp.read()
        finally:
            conn.close()

    def accept(self, token: str) -> None:
        status, headers, _ = self.request(
            "POST", "/invite/accept",
            urlencode({"token": token, "email": "owner@example.com"}).encode(),
            {"Content-Type": "application/x-www-form-urlencoded"})
        assert status == 302, status
        cookies = []
        for name, value in headers:
            if name.lower() == "set-cookie":
                for part in value.split(";"):
                    name, _, value = part.strip().partition("=")
                    if name in ("qafloor_tenant_session", "qafloor_tenant_id"):
                        cookies.append(f"{name}={value}")
        self.cookies = "; ".join(cookies)

    def get(self, path: str) -> tuple[int, bytes]:
        status, _headers, body = self.request(
            "GET", path, headers={"Cookie": self.cookies})
        return status, body

    def post_form(self, path: str, fields: dict[str, str]) -> tuple[int, bytes]:
        status, _headers, body = self.request(
            "POST", path, urlencode(fields).encode(),
            {"Content-Type": "application/x-www-form-urlencoded",
             "Cookie": self.cookies})
        return status, body


def test_hire_page_requires_login(env):
    port, _tenant_id, _token = env
    status, body = Client(port).get("/hire")
    assert status == 401
    assert b"Sign in" in body


def test_owner_can_start_a_hire_and_sees_it(env):
    port, _tenant_id, token = env
    client = Client(port)
    client.accept(token)

    status, body = client.get("/hire")
    assert status == 200
    assert b"No hire" in body
    assert b"Start test hire" in body

    status, _body = client.post_form("/hire", {"days": "2"})
    assert status == 302

    status, body = client.get("/hire")
    assert status == 200
    assert b"2 days" in body
    assert b"Active" in body
    assert b"Test/sample hire" in body


def test_day_n_minus_one_shows_the_deletion_warning(env):
    port, tenant_id, token = env
    client = Client(port)
    client.accept(token)
    status, _body = client.post_form("/hire", {"days": "3"})
    assert status == 302

    # Move the hire into its last day without waiting a real day.
    db_path = os.environ["QAFLOOR_TENANT_DB"]
    now = time.time()
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE hires SET expires_at = ? WHERE tenant_id = ?",
                     (now + 3600, tenant_id))
        conn.execute("UPDATE tenants SET expires_at = ? WHERE id = ?",
                     (now + 3600, tenant_id))
        conn.commit()

    status, body = client.get("/hire")
    assert status == 200
    text = body.decode()
    assert "Your hire is ending" in text
    assert "sandbox is deleted" in text
    assert "audit entries stay" in text
    assert "No payment is taken" in text


def test_expire_writes_receipt_and_kills_the_session(env):
    port, tenant_id, token = env
    client = Client(port)
    client.accept(token)
    status, _body = client.post_form("/hire", {"days": "1"})
    assert status == 302

    # Move the hire into its past, then expire it through the store.
    db_path = os.environ["QAFLOOR_TENANT_DB"]
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE hires SET expires_at = ? WHERE tenant_id = ?",
                     (time.time() - 1, tenant_id))
        conn.execute("UPDATE tenants SET expires_at = ? WHERE id = ?",
                     (time.time() - 1, tenant_id))
        conn.commit()

    store = TenantStore(db_path)
    try:
        receipt = store.expire_tenant(tenant_id)
    finally:
        store.close()
    assert receipt["hire_days"] == 1
    assert receipt["deleted_counts"]["users"] >= 1
    assert receipt["kept_counts"]["audit_log_entries"] >= 3

    # The old session is gone; the tenant cannot use the portal.
    status, _body = client.get("/hire")
    assert status == 401


def test_swept_tenant_cannot_read_the_receipt(env):
    port, tenant_id, token = env
    client = Client(port)
    client.accept(token)
    status, _body = client.post_form("/hire", {"days": "1"})
    assert status == 302

    db_path = os.environ["QAFLOOR_TENANT_DB"]
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE hires SET expires_at = ? WHERE tenant_id = ?",
                     (time.time() - 1, tenant_id))
        conn.execute("UPDATE tenants SET expires_at = ? WHERE id = ?",
                     (time.time() - 1, tenant_id))
        conn.commit()

    store = TenantStore(db_path)
    try:
        # The background sweep's action, not the tenant's visit.
        receipt = store.expire_tenant(tenant_id)
    finally:
        store.close()

    status, body = client.get("/hire")
    assert status == 401
    text = body.decode()
    assert receipt["receipt_id"] not in text
    assert "Deletion receipt" not in text


def test_expired_tenant_is_refused_before_any_sweep(env):
    port, tenant_id, token = env
    client = Client(port)
    client.accept(token)
    assert client.post_form("/hire", {"days": "1"})[0] == 302

    db_path = os.environ["QAFLOOR_TENANT_DB"]
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE hires SET expires_at = ? WHERE tenant_id = ?",
                     (time.time() - 1, tenant_id))
        conn.execute("UPDATE tenants SET expires_at = ? WHERE id = ?",
                     (time.time() - 1, tenant_id))
        conn.commit()

    # The tenant row itself is expired, so the portal refuses the session
    # before any sweep runs. The lazy sweep on that request writes the
    # receipt, but the tenant is still refused and cannot read it.
    status, body = client.get("/hire")
    assert status == 401
    store = TenantStore(db_path)
    try:
        receipt = store.deletion_receipt(tenant_id)
        assert receipt is not None, "the lazy sweep on the refused request writes it"
    finally:
        store.close()

    status, body = client.get("/hire")
    assert status == 401
    text = body.decode()
    assert receipt["receipt_id"] not in text
    assert "Deletion receipt" not in text
