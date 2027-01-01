"""Decision-rights policy tests for the Qafloor approval room.

Policy (docs/DECISION-RIGHTS.md, approved by the founder on 2026-12-31):
- the approver is the client's owner or director role, acting from the
  dashboard, and nothing else approves;
- Qafloor staff never approve a decision on a client's behalf;
- Qa (the AI) cannot approve;
- a viewer is refused and sees "Director decision required" with no approve or
  reject form;
- the role is set when the client invite is created, so a client cannot make
  themselves an approver from the browser;
- every approval records the named approver and appears on /history.

One tenant per test, with a director, an owner and a viewer invited into it.
The tests drive the real web handler over HTTP with real tenant sessions from
the tenancy store, so the role comes from the invite and not from a form field.
Every test uses a throwaway tenant DB, MCP state file and audit file.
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
AGENT_TOKEN = "test-agent-token"
CSRF_RE = re.compile(r"""name=["']csrf_token["'] value=["']([0-9a-f]+)["']""")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("CASHFLOW_AGENT_TOKEN", AGENT_TOKEN)
    monkeypatch.setattr(web_app, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    store = TenantStore(tmp_path / "tenants.db")
    tenant = store.create_tenant("Acme", ttl_days=30)
    users = {}
    for name, role in (("director", "director"), ("owner", "owner"), ("viewer", "viewer")):
        invite = store.invite_user(tenant["id"], f"{name}@example.com", role)
        users[name] = {
            "email": f"{name}@example.com",
            "role": role,
            "invite": invite["token"],
        }
    store.close()
    yield {
        "port": server.server_address[1],
        "tenant_id": tenant["id"],
        "users": users,
        "audit": tmp_path / "audit.jsonl",
        "db": tmp_path / "tenants.db",
        "state": tmp_path / "mcp.json",
    }
    server.shutdown()
    server.server_close()


def call(port, method, path, body=None, cookie=None, headers=None, form=False):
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
    if cookie:
        h["Cookie"] = cookie
    conn.request(method, path, body=data, headers=h)
    resp = conn.getresponse()
    text = resp.read().decode("utf-8")
    cookies = [v.split(";")[0] for k, v in resp.getheaders() if k.lower() == "set-cookie"]
    conn.close()
    return resp.status, text, "; ".join(cookies)


def accept(port, user):
    """Accept an invite and return the tenant session cookies."""
    status, _, cookies = call(port, "POST", "/invite/accept",
                             {"email": user["email"], "token": user["invite"]},
                             form=True)
    assert status == 302, status
    return cookies


def session_token(cookies: str) -> str:
    return cookies.split("qafloor_tenant_session=")[1].split(";")[0]


def prepare(port, token, tenant_id):
    """Let the agent prepare a pack for a tenant. Preparing is not approving."""
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": tenant_id}
    status, text, _ = call(port, "POST", "/agent/prepare",
                           {"action_id": "confirm_payment_date"}, headers=headers)
    assert status == 200, text
    return json.loads(text)["pack_id"]


def csrf(port, cookie):
    """GET /portal and return its CSRF token and body."""
    status, body, _ = call(port, "GET", "/portal", cookie=cookie)
    assert status == 200, body
    match = CSRF_RE.search(body)
    assert match, body
    return match.group(1), body


def post_room(port, cookie, action, pack_id, token):
    return call(port, "POST", f"/room/{action}",
                {"pack_id": pack_id, "csrf_token": token},
                cookie=cookie, form=True)


def read_state(env):
    """The per-tenant MCP state file a room posts to."""
    path = env["state"].with_name(
        f"{env['state'].stem}.tenant-{env['tenant_id']}{env['state'].suffix}")
    return json.loads(path.read_text()) if path.exists() else {
        "packs": {}, "approvals": {}, "sends": {}, "rejections": {}}


def audit_rows(env):
    """Audit rows from the shared JSONL trail and the tenant database.

    Tenant decisions live in the tenant DB audit_log, which is the source of
    truth for them. Operator actions live in the JSONL. Both are merged so
    the test sees every decision with its actor, role and host.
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


def tenant_user_id(db_path, tenant_id, email):
    import sqlite3

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute(
            "SELECT id FROM users WHERE tenant_id = ? AND email = ?",
            (tenant_id, email)).fetchone()
    finally:
        con.close()
    return row["id"] if row else None


def ok_approvals(env, pack_id):
    return [row for row in audit_rows(env)
            if row.get("tool") == "portal_approve"
            and row.get("detail") == "ok"
            and row.get("pack_id") == pack_id]


# --------------------------------------------------------------------- viewer


def test_viewer_is_refused_and_writes_no_row(env):
    """A viewer cannot approve, no approval row is written and the state is unchanged."""
    director = env["users"]["director"]
    viewer = env["users"]["viewer"]

    pack = prepare(env["port"], session_token(accept(env["port"], director)),
                   env["tenant_id"])
    viewer_cookie = accept(env["port"], viewer)
    viewer_token, viewer_body = csrf(env["port"], viewer_cookie)

    # The viewer reads the pack but gets no approve or reject control on the room.
    assert 'action="/room/approve"' not in viewer_body
    assert 'action="/room/reject"' not in viewer_body

    # The workspace is read-only for a viewer: no decision control.
    status, workspace, _ = call(env["port"], "GET", "/room", cookie=viewer_cookie)
    assert status == 200, workspace
    assert 'action="/room/approve"' not in workspace
    assert 'action="/room/reject"' not in workspace
    assert 'href="/approval/' not in workspace
    assert 'href="/review/' not in workspace

    before = read_state(env)
    status, body, _ = post_room(env["port"], viewer_cookie, "approve",
                               pack, viewer_token)
    assert status in (401, 409), body
    assert read_state(env) == before
    assert ok_approvals(env, pack) == []


def test_viewer_cannot_escalate_the_role_from_the_browser(env):
    """A viewer posting a director role or a borrowed name is still refused."""
    director = env["users"]["director"]
    viewer = env["users"]["viewer"]

    pack = prepare(env["port"], session_token(accept(env["port"], director)),
                   env["tenant_id"])
    viewer_cookie = accept(env["port"], viewer)
    viewer_token, _ = csrf(env["port"], viewer_cookie)

    before = read_state(env)
    status, body, _ = call(
        env["port"], "POST", "/room/approve",
        {"pack_id": pack, "csrf_token": viewer_token, "role": "director",
         "by": "director@example.com"},
        cookie=viewer_cookie, form=True,
    )
    assert status == 401, body
    assert read_state(env) == before
    assert ok_approvals(env, pack) == []


# ---------------------------------------------------------------- director


def test_director_approval_names_the_approver_and_history_shows_it(env):
    """A director approves; the row carries the signed-in email and /history shows it."""
    director = env["users"]["director"]
    cookie = accept(env["port"], director)
    pack = prepare(env["port"], session_token(cookie), env["tenant_id"])
    token, _ = csrf(env["port"], cookie)

    # The form's own name is ignored: the signed-in email is the approver.
    status, body, _ = call(
        env["port"], "POST", "/room/approve",
        {"pack_id": pack, "csrf_token": token, "by": "someone-else@example.com"},
        cookie=cookie, form=True,
    )
    assert status == 200, body
    assert "Approved" in body

    # The approval lives in the tenant database, which is the source of
    # truth. The shared MCP state file is not written for tenant packs.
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
    expected_user = tenant_user_id(env["db"], env["tenant_id"], director["email"])
    assert expected_user is not None
    assert stored["actor_user_id"] == expected_user

    rows = ok_approvals(env, pack)
    assert len(rows) == 1
    assert rows[0]["actor_email"] == director["email"]
    assert rows[0]["actor_user_id"] == expected_user
    assert rows[0]["actor_role"] == "director"

    status, history, _ = call(env["port"], "GET", "/history", cookie=cookie)
    assert status == 200, history
    assert director["email"] in history
    assert "Approved" in history
    assert pack in history


# -------------------------------------------------------------------- owner


def test_owner_approval_is_accepted_and_named(env):
    """An owner approves on the same terms as a director."""
    owner = env["users"]["owner"]
    cookie = accept(env["port"], owner)
    pack = prepare(env["port"], session_token(cookie), env["tenant_id"])
    token, _ = csrf(env["port"], cookie)

    status, body, _ = post_room(env["port"], cookie, "approve", pack, token)
    assert status == 200, body
    assert "Approved" in body

    # The approval lives in the tenant database, which is the source of
    # truth. The shared MCP state file is not written for tenant packs.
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
    expected_user = tenant_user_id(env["db"], env["tenant_id"], owner["email"])
    assert expected_user is not None
    assert stored["actor_user_id"] == expected_user

    rows = ok_approvals(env, pack)
    assert len(rows) == 1
    assert rows[0]["actor_email"] == owner["email"]
    assert rows[0]["actor_user_id"] == expected_user
    assert rows[0]["actor_role"] == "owner"

    status, history, _ = call(env["port"], "GET", "/history", cookie=cookie)
    assert status == 200, history
    assert owner["email"] in history


# ----------------------------------------------------------------------- Qa


def test_qa_cannot_approve_through_the_agent_bridge(env):
    """Qa has no approval route: the token that prepares a pack cannot approve it."""
    director = env["users"]["director"]
    tenant_token = session_token(accept(env["port"], director))

    pack = prepare(env["port"], tenant_token, env["tenant_id"])
    before = read_state(env)

    status, text, _ = call(
        env["port"], "POST", "/agent/approve",
        {"pack_id": pack},
        headers={"Authorization": f"Bearer {tenant_token}",
                 "X-Tenant-Id": env["tenant_id"]},
    )
    assert status == 404, text
    assert "No approval route exists for agents" in text
    assert read_state(env) == before
    assert ok_approvals(env, pack) == []


def login_staff(env):
    """Sign in with the shared Qafloor director credential (no tenant session)."""
    conn = http.client.HTTPConnection("127.0.0.1", env["port"], timeout=10)
    conn.request("GET", "/login")
    resp = conn.getresponse()
    body = resp.read().decode("utf-8")
    set_cookie = resp.getheader("Set-Cookie") or ""
    assert resp.status == 200, body
    match = CSRF_RE.search(body)
    assert match, body
    visitor = set_cookie.split(";", 1)[0]
    assert visitor.startswith("qafloor_visit="), f"no pre-session cookie: {set_cookie!r}"
    conn.close()
    status, _, set_cookie = call(
        env["port"], "POST", "/login",
        {"director_token": DIRECTOR_TOKEN, "csrf_token": match.group(1)},
        form=True, cookie=visitor,
    )
    assert status == 302, status
    return set_cookie.split(";")[0]


def test_qa_cannot_approve_the_portal_with_a_bearer_token(env):
    """A bearer token alone is not a session: the portal stays refused."""
    director = env["users"]["director"]
    tenant_token = session_token(accept(env["port"], director))
    pack = prepare(env["port"], tenant_token, env["tenant_id"])
    before = read_state(env)

    status, body, _ = call(
        env["port"], "POST", "/room/approve",
        {"pack_id": pack, "csrf_token": "unused"},
        headers={"Authorization": f"Bearer {tenant_token}"},
    )
    assert status == 401, body
    assert read_state(env) == before
    assert ok_approvals(env, pack) == []


def test_shared_staff_login_cannot_approve_a_client_pack(env):
    """Qafloor staff on the shared login cannot approve a client's pack."""
    director = env["users"]["director"]
    tenant_token = session_token(accept(env["port"], director))
    pack = prepare(env["port"], tenant_token, env["tenant_id"])
    before = read_state(env)

    staff_cookie = login_staff(env)
    staff_token, _ = csrf(env["port"], staff_cookie)
    # A staff session is not a tenant session, so the client's pack is not in
    # the room it acts on and nothing is written.
    status, body, _ = post_room(env["port"], staff_cookie, "approve", pack, staff_token)
    assert status == 409, body
    assert read_state(env) == before
    assert ok_approvals(env, pack) == []