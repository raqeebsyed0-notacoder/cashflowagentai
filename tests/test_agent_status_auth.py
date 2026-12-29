"""P9: /agent/status requires a session, reads only the caller's own run.

Acceptance covered here:
- unauthenticated GET /agent/status is 401 with no run data;
- /health stays public and data-free;
- a signed-in tenant gets their own status only;
- tenant A cannot read tenant B's status, by cookie or by bearer token;
- an operator agent token may read the operator state.
"""
from __future__ import annotations

import http.client
import json
import threading
from urllib.parse import urlencode

import pytest

from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app


@pytest.fixture()
def env(tmp_path, monkeypatch, healthy_storage):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("CASHFLOW_AGENT_TOKEN", "operator-agent-token")
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    store = TenantStore(tmp_path / "tenants.db")
    tenants = []
    for name in ("alpha", "beta"):
        tenant = store.create_tenant(name, ttl_days=30)
        invite = store.invite_user(tenant["id"], f"{name}@example.com", "director")
        tenants.append({
            "tenant_id": tenant["id"],
            "email": f"{name}@example.com",
            "invite": invite["token"],
        })
    store.close()
    yield server.server_address[1], tenants, tmp_path / "tenants.db"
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


def prepare(port, token, tenant_id):
    status, text, _ = call(
        port, "POST", "/agent/prepare", {"action_id": "confirm_payment_date"},
        {"Authorization": f"Bearer {token}", "X-Tenant-Id": tenant_id},
    )
    assert status == 200, text
    return json.loads(text)["pack_id"]


def test_health_is_public_and_data_free(env):
    port, _, _ = env
    status, body, _ = call(port, "GET", "/health")
    assert status == 200
    assert body.strip() == "ok"


def test_unauthenticated_status_is_401_with_no_run_data(env):
    port, _, _ = env
    status, body, _ = call(port, "GET", "/agent/status")
    assert status == 401
    for leak in ("model_reasoning", "model_lane", "model_connected",
                 "pack_id", "run_id", "activity"):
        assert leak not in body


def test_random_bearer_with_tenant_id_is_401(env):
    port, tenants, _ = env
    status, body, _ = call(
        port, "GET", "/agent/status",
        {"Authorization": "Bearer not-a-real-token",
         "X-Tenant-Id": tenants[0]["tenant_id"]},
    )
    assert status == 401
    assert "model_reasoning" not in body


def test_operator_token_can_read_operator_status(env):
    port, _, _ = env
    status, body, _ = call(
        port, "GET", "/agent/status",
        headers={"Authorization": "Bearer operator-agent-token"},
    )
    assert status == 200
    assert json.loads(body)["model_connected"] is False


def test_tenant_cannot_read_other_tenant_status(env):
    port, tenants, db_path = env
    alpha = next(t for t in tenants if t["email"] == "alpha@example.com")
    beta = next(t for t in tenants if t["email"] == "beta@example.com")
    cookie_a = accept(port, alpha["email"], alpha["invite"])
    cookie_b = accept(port, beta["email"], beta["invite"])
    token_a = session_token(cookie_a)
    token_b = session_token(cookie_b)

    pack_a = prepare(port, token_a, alpha["tenant_id"])
    pack_b = prepare(port, token_b, beta["tenant_id"])

    # A's token naming B's tenant is refused outright.
    status, body, _ = call(
        port, "GET", "/agent/status",
        {"Authorization": f"Bearer {token_a}",
         "X-Tenant-Id": beta["tenant_id"]},
    )
    assert status == 401
    assert pack_b not in body

    # A's token with no tenant header reads A's own state only.
    status, body, _ = call(port, "GET", "/agent/status",
                           headers={"Authorization": f"Bearer {token_a}"})
    assert status == 200
    assert pack_a in body
    assert pack_b not in body

    # And the cookie path does the same.
    status, body, _ = call(port, "GET", "/agent/status", headers={"Cookie": cookie_a})
    assert status == 200
    assert pack_a in body
    assert pack_b not in body

    # Symmetrically, B cannot read A.
    status, body, _ = call(
        port, "GET", "/agent/status",
        {"Authorization": f"Bearer {token_b}",
         "X-Tenant-Id": alpha["tenant_id"]},
    )
    assert status == 401
    assert pack_a not in body


def test_tenant_status_never_returns_other_tenants_pack_id(env):
    port, tenants, _ = env
    alpha = next(t for t in tenants if t["email"] == "alpha@example.com")
    beta = next(t for t in tenants if t["email"] == "beta@example.com")
    cookie_a = accept(port, alpha["email"], alpha["invite"])
    token_a = session_token(cookie_a)
    pack_a = prepare(port, token_a, alpha["tenant_id"])
    pack_b = prepare(port, session_token(accept(port, beta["email"], beta["invite"])),
                     beta["tenant_id"])

    status, body, _ = call(port, "GET", "/agent/status", headers={"Cookie": cookie_a})
    assert status == 200
    data = json.loads(body)
    assert pack_a in json.dumps(data["activity"])
    assert pack_b not in json.dumps(data)