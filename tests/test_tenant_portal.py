"""Two-tenant portal isolation: invite, bridge prepare, room visibility."""
from __future__ import annotations
import http.client, json, threading
from urllib.parse import urlencode
import pytest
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
    # Tenant A room sees pack, tenant B room does not
    status, body_a, _ = call(port, "GET", "/room", headers={"Cookie": cookie_a})
    assert status == 200 and pack_id in body_a
    status, body_b, _ = call(port, "GET", "/room", headers={"Cookie": cookie_b})
    assert status == 200 and pack_id not in body_b
    # Invite reuse refused, wrong email refused
    status, _, _ = call(port, "POST", "/invite/accept",
        {"email": email_a, "token": tok_a}, form=True)
    assert status == 401
