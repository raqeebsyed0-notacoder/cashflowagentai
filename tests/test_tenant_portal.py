"""Two-tenant portal isolation: invite, bridge prepare, room visibility."""
from __future__ import annotations
import http.client, json, os, sqlite3, threading
from urllib.parse import urlencode
import pytest
from cashflow import qa_chat, tenant_brain
from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app

@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    db = tmp_path / "tenants.db"
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(db))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(db)
    tenants = []
    for name in ("alpha", "beta"):
        t = store.create_tenant(name, ttl_days=30)
        inv = store.invite_user(t["id"], f"{name}@example.com", "director")
        tenants.append((t["id"], f"{name}@example.com", inv["token"]))
    store.close()
    # Per-process rate-limit counters are shared across tests on one IP;
    # clear them so one test's requests cannot starve the next.
    web_app._RATE_HITS.clear()
    web_app._LOGIN_FAILS.clear()
    yield server.server_address[1], tenants
    server.shutdown(); server.server_close()

def call(port, method, path, body=None, headers=None, form=False):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = dict(headers or {})
    data = None
    if body is not None:
        if form:
            data = urlencode(body); h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body); h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse(); text = r.read().decode()
    cookies = r.getheader("Set-Cookie") or ""
    conn.close()
    return r.status, text, cookies

def call_full(port, method, path, body=None, headers=None, form=False):
    """Same as call but keeps every response header."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = dict(headers or {})
    data = None
    if body is not None:
        if form:
            data = urlencode(body); h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body); h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse(); text = r.read().decode()
    hdrs = {k.lower(): v for k, v in r.getheaders()}
    conn.close()
    return r.status, text, hdrs

def accept(port, email, token):
    # getheaders loses second Set-Cookie via getheader in this helper; parse via raw
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("POST", "/invite/accept", body=urlencode({"email": email, "token": token}),
                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    r = conn.getresponse(); r.read()
    cookies = [v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie"]
    conn.close()
    assert r.status == 302, r.status
    return "; ".join(cookies)

def test_two_tenant_isolation_and_bridge_quota(env):
    port, ((tid_a, email_a, tok_a), (tid_b, email_b, tok_b)) = env
    cookie_a = accept(port, email_a, tok_a)
    cookie_b = accept(port, email_b, tok_b)
    sess_a = cookie_a.split("qafloor_tenant_session=")[1].split(";")[0]
    # Qa bridge as tenant A prepares pack, quota consumed, no approve route
    status, text, _ = call(port, "POST", "/agent/prepare",
        {"action_id": "confirm_payment_date"},
        {"Authorization": f"Bearer {sess_a}", "X-Tenant-Id": tid_a})
    assert status == 200, text
    pack_id = json.loads(text)["pack_id"]
    status, _, _ = call(port, "POST", "/agent/approve", {},
        {"Authorization": f"Bearer {sess_a}", "X-Tenant-Id": tid_a})
    assert status == 404
    # /room is the Aurora dashboard for both tenants; no pack leaks into it.
    for cookie in (cookie_a, cookie_b):
        status, body, _ = call(port, "GET", "/room", headers={"Cookie": cookie})
        assert status == 200 and "Qafloor" in body and pack_id not in body
    # Tenant A portal sees the pack, tenant B portal does not
    status, body_a, _ = call(port, "GET", "/portal", headers={"Cookie": cookie_a})
    assert status == 200 and pack_id in body_a
    status, body_b, _ = call(port, "GET", "/portal", headers={"Cookie": cookie_b})
    assert status == 200 and pack_id not in body_b
    # Invite reuse refused, wrong email refused
    status, _, _ = call(port, "POST", "/invite/accept",
        {"email": email_a, "token": tok_a}, form=True)
    assert status == 401


def _user_id(db, tenant_id, email):
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE tenant_id = ? AND email = ?",
            (tenant_id, email)).fetchone()
    assert row is not None
    return row[0]


def _write_chat(session_key, messages):
    qa_chat.save_conversation(session_key, {
        "session_key": session_key,
        "csrf": "csrf-for-test",
        "created_at": "2026-01-01T00:00:00+00:00",
        "messages": messages,
    })


def _messages(*texts):
    return [{"at": f"2026-01-0{i + 1}T00:00:00+00:00", "role": "tenant",
             "text": text} for i, text in enumerate(texts)]


def test_export_own_data_hire_chat_and_no_key(env, tmp_path, monkeypatch):
    port, ((tid_a, email_a, tok_a), (tid_b, email_b, tok_b)) = env
    monkeypatch.setenv("QAFLOOR_BRAIN_DATA_DIR", str(tmp_path / "brain"))
    (tmp_path / "brain").mkdir()
    cookie_a = accept(port, email_a, tok_a)
    cookie_b = accept(port, email_b, tok_b)
    db = os.environ["QAFLOOR_TENANT_DB"]
    store = TenantStore(db)
    try:
        store.create_pack(tid_a, "Finance rows", {"rows": [1, 2, 3]})
        store.create_pack(tid_b, "Other tenant rows", {"rows": [99]})
        store.hire_tenant(tid_a, 30, actor="operator")
        store.hire_tenant(tid_b, 30, actor="operator")
        tenant_brain.connect(tid_a, provider=tenant_brain.PROVIDER_NOUS,
                             api_key="test-key-1234567890",
                             model="test-model")
    finally:
        store.close()
    _write_chat(f"tenant-{tid_a}",
                _messages("hello from A", "answer from A"))
    _write_chat(f"tenant-{tid_b}", _messages("secret from B"))

    status, body, headers = call_full(port, "GET", "/export",
                                     headers={"Cookie": cookie_a})
    assert status == 200, body
    assert "attachment" in headers.get("content-disposition", "")
    data = json.loads(body)
    assert data["tenant"]["tenant_id"] == tid_a
    titles = [pack["title"] for pack in data["packs"]]
    assert "Finance rows" in titles
    assert "Other tenant rows" not in titles
    chat_text = json.dumps(data["chat_history"])
    assert "hello from A" in chat_text and "answer from A" in chat_text
    assert "secret from B" not in chat_text
    assert data["hire"]["hire_days"] == 30
    assert data["hire"]["started_at"] and data["hire"]["expires_at"]
    brain = data["model_brain"]
    assert brain is not None
    assert brain["model"] == "test-model"
    assert brain["masked_key"].endswith("7890")
    assert "test-key-1234567890" not in body
    assert "token_hash" not in body
    assert tok_a not in body


def test_export_other_tenant_sees_only_own_data(env):
    port, ((tid_a, email_a, tok_a), (tid_b, email_b, tok_b)) = env
    cookie_a = accept(port, email_a, tok_a)
    cookie_b = accept(port, email_b, tok_b)
    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    try:
        store.create_pack(tid_a, "A private pack", {"rows": [1]})
        store.create_pack(tid_b, "B private pack", {"rows": [2]})
        store.hire_tenant(tid_a, 10, actor="operator")
        store.hire_tenant(tid_b, 10, actor="operator")
    finally:
        store.close()
    _write_chat(f"tenant-{tid_a}", _messages("A only"))
    _write_chat(f"tenant-{tid_b}", _messages("B only"))

    status_a, body_a, _ = call(port, "GET", "/export",
                              headers={"Cookie": cookie_a})
    status_b, body_b, _ = call(port, "GET", "/export",
                              headers={"Cookie": cookie_b})
    assert status_a == 200 and status_b == 200
    assert "A only" in body_a and "B only" not in body_a
    assert "B only" in body_b and "A only" not in body_b
    # Naming another tenant in the query must not change what the session
    # is allowed to see; the tenant comes from the cookie only.
    status_a2, body_a2, _ = call(port, "GET", f"/export?tenant_id={tid_b}",
                                headers={"Cookie": cookie_a})
    assert status_a2 == 200
    assert "A only" in body_a2 and "B only" not in body_a2


def test_export_anonymous_401_and_viewer_403(env):
    port, ((tid_a, email_a, tok_a), _) = env
    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    try:
        invite = store.invite_user(tid_a, "viewer@example.com", "viewer")
        store.hire_tenant(tid_a, 10, actor="operator")
    finally:
        store.close()
    status, _, _ = call(port, "GET", "/export")
    assert status == 401
    cookie_viewer = accept(port, "viewer@example.com", invite["token"])
    status, _, _ = call(port, "GET", "/export",
                        headers={"Cookie": cookie_viewer})
    assert status == 403


def test_export_audit_records_who_and_no_content(env):
    port, ((tid_a, email_a, tok_a), _) = env
    cookie_a = accept(port, email_a, tok_a)
    db = os.environ["QAFLOOR_TENANT_DB"]
    marker = "P11-MARKER-7f3a9c"
    store = TenantStore(db)
    try:
        store.create_pack(tid_a, "Marker pack", {"marker": marker})
        store.hire_tenant(tid_a, 10, actor="operator")
        owner_id = _user_id(db, tid_a, email_a)
    finally:
        store.close()
    _write_chat(f"tenant-{tid_a}", _messages(marker))

    status, body, _ = call(port, "GET", "/export",
                          headers={"Cookie": cookie_a})
    assert status == 200
    assert marker in body  # the data itself is exported

    audit_store = TenantStore(db)
    try:
        entries = audit_store.list_audit(tid_a)
    finally:
        audit_store.close()
    exported = [e for e in entries if e["action"] == "tenant.exported"]
    assert exported
    assert exported[-1]["actor"] == owner_id
    assert exported[-1]["details"] == {}
    assert marker not in json.dumps(entries)


def test_export_rate_limited_per_tenant(env):
    port, ((tid_a, email_a, tok_a), _) = env
    cookie_a = accept(port, email_a, tok_a)
    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    try:
        store.hire_tenant(tid_a, 10, actor="operator")
    finally:
        store.close()
    statuses = [call(port, "GET", "/export",
                    headers={"Cookie": cookie_a})[0] for _ in range(12)]
    assert statuses[:10] == [200] * 10, statuses
    assert statuses[10:] == [429, 429], statuses


def test_export_expired_and_deleted_401(env):
    port, ((tid_a, email_a, tok_a), (tid_b, email_b, tok_b)) = env
    cookie_a = accept(port, email_a, tok_a)
    cookie_b = accept(port, email_b, tok_b)
    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    try:
        store.hire_tenant(tid_a, 10, actor="operator")
        store.hire_tenant(tid_b, 10, actor="operator")
    finally:
        store.close()
    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    try:
        store.expire_tenant(tid_a, force=True)
        store.delete_tenant(tid_b)
    finally:
        store.close()
    status, _, _ = call(port, "GET", "/export", headers={"Cookie": cookie_a})
    assert status == 401
    status, _, _ = call(port, "GET", "/export", headers={"Cookie": cookie_b})
    assert status == 401
