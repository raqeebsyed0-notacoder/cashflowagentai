"""P9: portal approve/reject/send audit rows name the signed-in actor.

A tenant approval carries that tenant's real user id and email. The shared
director login has no user record, so its row is labelled as the portal
operator rather than given a fabricated identity.
"""
from __future__ import annotations

import http.client
import json
import re
import sqlite3
import threading
from urllib.parse import urlencode

import pytest

from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app

DIRECTOR_TOKEN = "test-director-token"
OPERATOR_TOKEN = "operator-agent-token"
CSRF_RE = re.compile(r'name="csrf_token" value="([0-9a-f]+)"')


def login_csrf(port):
    """GET /login and return (token, the visitor cookie it was issued to).

    The login POST is bound to the visitor's pre-session cookie.
    """
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", "/login")
    resp = conn.getresponse()
    body = resp.read().decode("utf-8")
    set_cookie = resp.getheader("Set-Cookie") or ""
    assert resp.status == 200, body
    match = CSRF_RE.search(body)
    assert match, "the sign-in page must carry a csrf_token field"
    visitor = set_cookie.split(";", 1)[0]
    assert visitor.startswith("qafloor_visit="), f"no pre-session cookie: {set_cookie!r}"
    conn.close()
    return match.group(1), visitor


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    audit_path = tmp_path / "audit.jsonl"
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(audit_path))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setattr(web_app, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)
    monkeypatch.setenv("CASHFLOW_AGENT_TOKEN", OPERATOR_TOKEN)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    store = TenantStore(tmp_path / "tenants.db")
    tenants = []
    for name, role in (("alpha", "director"), ("beta", "viewer")):
        tenant = store.create_tenant(name, ttl_days=30)
        invite = store.invite_user(tenant["id"], f"{name}@example.com", role)
        tenants.append({
            "tenant_id": tenant["id"],
            "email": f"{name}@example.com",
            "invite": invite["token"],
        })
    store.close()
    yield {
        "port": server.server_address[1],
        "tenants": tenants,
        "audit": audit_path,
        "db": tmp_path / "tenants.db",
        "state": tmp_path / "mcp.json",
    }
    server.shutdown()
    server.server_close()


def call(port, method, path, body=None, headers=None, form=False):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    h = dict(headers or {})
    data = None
    if body is not None:
        if form:
            data = urlencode(body)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body)
            h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    text = r.read().decode()
    cookies = [v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie"]
    conn.close()
    return r.status, text, "; ".join(cookies)


def accept(port, email, token):
    status, _, cookies = call(port, "POST", "/invite/accept",
                             {"email": email, "token": token}, form=True)
    assert status == 302, status
    return cookies


def session_token(cookies: str) -> str:
    return cookies.split("qafloor_tenant_session=")[1].split(";")[0]


def user_id(db_path, tenant_id, email):
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT id FROM users WHERE tenant_id = ? AND email = ?",
            (tenant_id, email),
        ).fetchone()
    finally:
        conn.close()
    assert row, f"no user {email} in tenant {tenant_id}"
    return row[0]


def prepare(port, token, tenant_id=None):
    headers = {"Authorization": f"Bearer {token}"}
    if tenant_id:
        headers["X-Tenant-Id"] = tenant_id
    status, text, _ = call(port, "POST", "/agent/prepare",
                           {"action_id": "confirm_payment_date"}, headers)
    assert status == 200, text
    return json.loads(text)["pack_id"]


def csrf(port, cookie):
    status, body, _ = call(port, "GET", "/portal", headers={"Cookie": cookie})
    assert status == 200, body
    match = CSRF_RE.search(body)
    assert match, body
    return match.group(1)


def post_room(port, cookie, action, pack_id, token):
    return call(port, "POST", f"/room/{action}",
                {"pack_id": pack_id, "csrf_token": token},
                headers={"Cookie": cookie}, form=True)


def audit_rows(env):
    """Audit rows from the shared JSONL trail and the tenant database.

    Tenant decisions live in the tenant DB audit_log, which is the source of
    truth for them. Operator actions live in the JSONL. Both are merged here
    so the test sees every decision with its actor and host.
    """
    rows = []
    path = env["audit"]
    if path.exists():
        rows.extend(json.loads(line) for line in path.read_text().splitlines() if line.strip())
    db = env.get("db")
    if db is not None and db.exists():
        import sqlite3

        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        try:
            for row in con.execute("SELECT * FROM audit_log ORDER BY created_at, rowid"):
                details = json.loads(row["details"] or "{}")
                action = row["action"]
                if action == "approval.recorded":
                    tool = ("portal_reject" if details.get("decision") == "rejected"
                            else "portal_approve")
                elif action == "pack.sent":
                    tool = "simulate_send"
                else:
                    continue
                rows.append({
                    "tool": tool, "detail": "ok",
                    "pack_id": details.get("pack_id"),
                    "actor_user_id": row["actor"],
                    "actor_email": details.get("actor_email", ""),
                    "actor": details.get("actor_email") or row["actor"],
                    "actor_role": details.get("actor_role", ""),
                    "tenant_id": row["tenant_id"],
                    "host": row["host"],
                    "created_at": row["created_at"],
                })
        finally:
            con.close()
    return rows


def last_tool(env, tool, pack_id):
    matches = [r for r in audit_rows(env)
               if r.get("tool") == tool and r.get("detail") == "ok"
               and r.get("pack_id") == pack_id]
    assert matches, f"no ok {tool} row for {pack_id}"
    return matches[-1]


def test_tenant_approve_audit_carries_actor(env):
    alpha = next(t for t in env["tenants"] if t["email"] == "alpha@example.com")
    cookies = accept(env["port"], alpha["email"], alpha["invite"])
    token = session_token(cookies)
    pack = prepare(env["port"], token, alpha["tenant_id"])

    status, body, _ = post_room(env["port"], cookies, "approve", pack, csrf(env["port"], cookies))
    assert status == 200, body

    row = last_tool(env, "portal_approve", pack)
    assert row["actor_user_id"] == user_id(env["db"], alpha["tenant_id"], alpha["email"])
    assert row["actor_email"] == alpha["email"]
    assert row["actor"] == alpha["email"]
    assert row["tenant_id"] == alpha["tenant_id"]
    assert row["actor_role"] == "director"

    # The approval itself lives in the tenant database, which is the source
    # of truth. The shared MCP state file is not written for tenant packs.
    import sqlite3

    con = sqlite3.connect(env["db"])
    con.row_factory = sqlite3.Row
    try:
        stored = con.execute(
            "SELECT actor_user_id, decision FROM approvals WHERE pack_id = ?",
            (pack,)).fetchone()
    finally:
        con.close()
    assert stored is not None, "approval missing from the tenant database"
    assert stored["decision"] == "approved"
    assert stored["actor_user_id"] == row["actor_user_id"]


def test_tenant_reject_audit_carries_actor(env):
    alpha = next(t for t in env["tenants"] if t["email"] == "alpha@example.com")
    cookies = accept(env["port"], alpha["email"], alpha["invite"])
    token = session_token(cookies)
    pack = prepare(env["port"], token, alpha["tenant_id"])

    status, body, _ = post_room(env["port"], cookies, "reject", pack, csrf(env["port"], cookies))
    assert status == 200, body

    row = last_tool(env, "portal_reject", pack)
    assert row["actor_user_id"] == user_id(env["db"], alpha["tenant_id"], alpha["email"])
    assert row["actor_email"] == alpha["email"]
    assert row["tenant_id"] == alpha["tenant_id"]


def test_tenant_send_audit_carries_actor(env):
    alpha = next(t for t in env["tenants"] if t["email"] == "alpha@example.com")
    cookies = accept(env["port"], alpha["email"], alpha["invite"])
    token = session_token(cookies)
    pack = prepare(env["port"], token, alpha["tenant_id"])

    status, body, _ = post_room(env["port"], cookies, "approve", pack, csrf(env["port"], cookies))
    assert status == 200, body
    status, body, _ = post_room(env["port"], cookies, "send", pack, csrf(env["port"], cookies))
    assert status == 200, body

    approval = last_tool(env, "portal_approve", pack)
    send = last_tool(env, "simulate_send", pack)
    for row in (approval, send):
        assert row["actor_user_id"] == user_id(env["db"], alpha["tenant_id"], alpha["email"])
        assert row["actor_email"] == alpha["email"]
        assert row["tenant_id"] == alpha["tenant_id"]


def test_shared_director_row_is_labelled_not_fabricated(env):
    alpha = next(t for t in env["tenants"] if t["email"] == "alpha@example.com")
    pack = prepare(env["port"], OPERATOR_TOKEN)  # operator session, default state
    token, visitor = login_csrf(env["port"])
    status, _, set_cookie = call(
        env["port"], "POST", "/login",
        {"director_token": DIRECTOR_TOKEN, "csrf_token": token},
        form=True, headers={"Cookie": visitor},
    )
    assert status == 302
    director_cookie = set_cookie.split(";")[0]
    status, body, _ = post_room(env["port"], director_cookie, "approve", pack,
                               csrf(env["port"], director_cookie))
    assert status == 200, body

    row = last_tool(env, "portal_approve", pack)
    assert row["actor"] == "director (portal)"
    assert row["actor_user_id"] == "director"
    assert row["actor_email"] == ""
    assert row["tenant_id"] == ""