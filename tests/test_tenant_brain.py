"""P2: a tenant connects their own model brain, and Qa uses that brain.

Everything here runs against a local mock provider (loopback http) and a real
tenant session. No real key is used. The four acceptance points are:

1. a tenant can store a Nous Portal connection or an own API key at /settings
2. status is connected only after a successful validated call, and says plainly
   when it is not
3. a tenant request never uses the host/founder key
4. the stored secret is never returned in a page, status, log or audit entry
"""
from __future__ import annotations

import http.client
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlencode

import pytest
from cryptography.fernet import Fernet

from cashflow import qa_model, qa_worker, tenant_brain
from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


# --------------------------------------------------------------------------- #
# mock provider and tiny response helpers
# --------------------------------------------------------------------------- #
class MockProvider:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.healthy = True

    def handler(self, req):
        length = int(req.headers.get("Content-Length") or 0)
        body = req.rfile.read(length).decode() if length else ""
        self.requests.append({
            "path": req.path,
            "auth": req.headers.get("Authorization", ""),
            "body": body,
        })
        if not self.healthy:
            raw = b'{"error":"provider unavailable"}'
            req.send_response(503)
        elif req.path.endswith("/chat/completions"):
            raw = json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode()
            req.send_response(200)
        else:
            raw = b'{"error":"unknown endpoint"}'
            req.send_response(404)
        req.send_header("Content-Type", "application/json")
        req.send_header("Content-Length", str(len(raw)))
        req.end_headers()
        req.wfile.write(raw)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"


class Resp:
    def __init__(self, obj):
        self.obj = obj

    def read(self):
        return json.dumps(self.obj).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


ACTIONS = {"ok": True, "actions": [
    {"action_id": "confirm_payment_date", "title": "Confirm"},
    {"action_id": "offer_discount", "title": "Discount"},
]}


def model_resp(action="offer_discount", reasoning="Protect the floor with the least disruptive listed move.",
               draft="Please confirm the payment timing so we can plan payroll with confidence."):
    return Resp({"choices": [{"message": {"content": json.dumps(
        {"action_id": action, "reasoning": reasoning, "draft": draft})}}]})


@pytest.fixture()
def provider():
    mock = MockProvider()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            mock.handler(self)

        def log_message(self, *args):
            pass

    mock.server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=mock.server.serve_forever, daemon=True).start()
    yield mock
    mock.server.shutdown()


# --------------------------------------------------------------------------- #
# app + tenant fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture()
def env(tmp_path, monkeypatch, provider):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("QAFLOOR_BRAIN_DB", str(tmp_path / "brain.sqlite"))
    monkeypatch.setenv("QAFLOOR_BRAIN_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("NOUS_PORTAL_API_KEY", raising=False)
    monkeypatch.delenv("QAFLOOR_MODEL_MOCK", raising=False)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(tmp_path / "tenants.db")
    tenant = store.create_tenant("alpha", ttl_days=30)
    invite = store.invite_user(tenant["id"], "alpha@example.com", "director")
    store.close()
    yield server.server_address[1], tenant["id"], invite["token"], provider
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
    return r.status, text, cookies


def accept(port, email, token):
    status, _, cookies = call(port, "POST", "/invite/accept",
                             {"email": email, "token": token}, form=True)
    assert status == 302, status
    return "; ".join(cookies)


def session_token(cookies: str) -> str:
    return cookies.split("qafloor_tenant_session=")[1].split(";")[0]


def csrf_from(body: str) -> str:
    match = CSRF_RE.search(body)
    assert match, "no csrf token in the page"
    return match.group(1)


def settings_get(port, cookies):
    return call(port, "GET", "/settings", headers={"Cookie": cookies})


def settings_post(port, cookies, *, mode="nous", api_key="", model="test-model",
                  base_url="", provider_name="Nous Portal", token=None):
    if token is None:
        status, body, _ = settings_get(port, cookies)
        assert status == 200, body[:200]
        token = csrf_from(body)
    return call(port, "POST", "/settings",
                {"mode": mode, "api_key": api_key, "model": model,
                 "base_url": base_url, "provider_name": provider_name,
                 "csrf_token": token},
                headers={"Cookie": cookies}, form=True)


# --------------------------------------------------------------------------- #
# 1. store a connection
# --------------------------------------------------------------------------- #
def test_settings_stores_nous_portal_connection_and_shows_masked_only(env):
    port, tid, token, provider = env
    cookies = accept(port, "alpha@example.com", token)
    status, _, _ = settings_post(port, cookies, api_key="nous-test-key-1234",
                               base_url=provider.base_url)
    assert status == 303
    status, body, _ = settings_get(port, cookies)
    assert status == 200
    assert "Connected" in body
    assert "Nous Portal" in body
    assert "ending ••••1234" in body
    assert "nous-test-key-1234" not in body
    summary = tenant_brain.summary(tid)
    assert summary is not None
    assert summary.masked_key == "ending ••••1234"
    assert summary.provider == tenant_brain.PROVIDER_NOUS
    # the encrypted store does not hold the raw key
    assert b"nous-test-key-1234" not in open(tenant_brain.db_path(), "rb").read()


def test_own_api_key_provider_is_accepted(env):
    port, tid, token, provider = env
    cookies = accept(port, "alpha@example.com", token)
    status, _, _ = settings_post(port, cookies, mode="custom",
                                api_key="custom-key-9876",
                                provider_name="Other Provider",
                                model="custom-model",
                                base_url=provider.base_url)
    assert status == 303
    status, body, _ = settings_get(port, cookies)
    assert status == 200 and "Connected" in body
    assert "Other Provider" in body
    assert "custom-model" in body
    assert "custom-key-9876" not in body
    assert provider.requests, "the provider was never called"


def test_custom_base_url_defaults_to_https_and_rejects_plain_http(env):
    port, tid, token, provider = env
    cookies = accept(port, "alpha@example.com", token)
    # no base URL: the safe https default for an OpenAI-compatible provider
    status, _, _ = settings_post(port, cookies, mode="custom",
                                api_key="default-key-0000", base_url="")
    assert status == 303
    summary = tenant_brain.summary(tid)
    assert summary is not None
    assert summary.base_url == "https://api.openai.com/v1"

    # plain http outside loopback is refused before anything is stored
    status, body, _ = settings_post(port, cookies, mode="custom",
                                   api_key="x", base_url="http://example.com/v1")
    assert status == 400
    assert "Plain http" in body


# --------------------------------------------------------------------------- #
# 2. connected only after a successful call; plain refusal when none
# --------------------------------------------------------------------------- #
def test_status_is_not_connected_until_a_successful_call(env):
    port, tid, token, provider = env
    cookies = accept(port, "alpha@example.com", token)
    provider.healthy = False
    status, _, _ = settings_post(port, cookies, api_key="broken-key-0000",
                               base_url=provider.base_url)
    assert status == 303
    status, body, _ = settings_get(port, cookies)
    assert status == 200
    assert "Not connected" in body
    assert "failed" in body.lower()
    assert "broken-key-0000" not in body

    # a failing check never marks a saved brain connected
    summary = tenant_brain.summary(tid)
    assert summary is not None
    assert summary.connected is False

    provider.healthy = True
    status, _, _ = call(port, "POST", "/settings/test",
                        {"csrf_token": csrf_from(settings_get(port, cookies)[1])},
                        headers={"Cookie": cookies}, form=True)
    assert status == 303
    status, body, _ = settings_get(port, cookies)
    assert "Connected" in body
    assert tenant_brain.summary(tid).connected is True


def test_no_brain_says_not_connected_plainly(env):
    port, tid, token, provider = env
    cookies = accept(port, "alpha@example.com", token)
    status, body, _ = settings_get(port, cookies)
    assert status == 200
    assert "Not connected" in body
    assert "No tenant model brain is connected" in body
    assert "does not use any host" in body


def test_local_models_are_not_offered(env):
    port, tid, token, provider = env
    cookies = accept(port, "alpha@example.com", token)
    status, body, _ = settings_post(port, cookies, mode="local", api_key="x",
                                   base_url=provider.base_url)
    assert status == 400
    assert "Local models are not supported" in body
    with pytest.raises(tenant_brain.BrainConfigError):
        tenant_brain.connect(tid, provider="local", api_key="x")


# --------------------------------------------------------------------------- #
# 3. no founder/host key for a tenant request
# --------------------------------------------------------------------------- #
def test_tenant_request_never_uses_the_host_key(env, monkeypatch):
    port, tid, token, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    cookies = accept(port, "alpha@example.com", token)
    settings_post(port, cookies, api_key="tenant-brain-key-1111",
                  base_url=provider.base_url)
    provider.requests.clear()

    # tenant prepare with no action id: Qa must choose with the tenant brain
    status, body, _ = call(port, "POST", "/agent/prepare", {},
                           headers={"Authorization": f"Bearer {session_token(cookies)}",
                                    "X-Tenant-Id": tid})
    assert status == 200, body
    payload = json.loads(body)
    assert payload.get("ok") is True, payload

    model_requests = [r for r in provider.requests if r["path"].endswith("/chat/completions")]
    assert model_requests, "the tenant brain was not used for the model call"
    assert model_requests[-1]["auth"] == "Bearer tenant-brain-key-1111"
    assert all("host-canary-must-not-leave" not in json.dumps(r) for r in provider.requests)
    assert all("host-canary-must-not-leave" not in r["body"] for r in provider.requests)


def test_worker_and_model_module_never_read_the_host_key(env, monkeypatch):
    port, tid, token, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    cookies = accept(port, "alpha@example.com", token)
    settings_post(port, cookies, api_key="tenant-brain-key-2222",
                  base_url=provider.base_url)

    seen = {}

    def model(req, timeout=0):
        seen["auth"] = req.headers.get("Authorization")
        seen["url"] = req.full_url
        return model_resp()

    # direct lane with the tenant key only
    out = qa_model.choose_action({}, {}, ACTIONS, opener=model,
                                api_key="tenant-brain-key-2222")
    assert out["connected"] is True
    assert seen["auth"] == "Bearer tenant-brain-key-2222"

    # worker with the tenant key, host key in the environment
    calls = []

    def bridge(req, timeout=0):
        calls.append(req.full_url)
        if req.full_url.endswith("/actions"):
            return Resp(ACTIONS)
        if req.full_url.endswith("/prepare"):
            return Resp({"ok": True, "pack_id": "pack-x", "content_hash": "abc"})
        return Resp({"ok": True, "lowest": "AED 14,000.00"})

    out = qa_worker.run_once("https://example.test", "agent-token", opener=bridge,
                             model_opener=model, model_key="tenant-brain-key-2222")
    assert out["model"]["connected"] is True
    assert "host-canary-must-not-leave" not in json.dumps(out)
    assert not any("host-canary" in c for c in calls)


# --------------------------------------------------------------------------- #
# 4. secret never in page, status, log or audit
# --------------------------------------------------------------------------- #
def test_secret_never_returned_in_page_status_or_logs(env, caplog):
    port, tid, token, provider = env
    caplog.set_level("DEBUG")
    cookies = accept(port, "alpha@example.com", token)
    settings_post(port, cookies, api_key="top-secret-key-4321",
                  base_url=provider.base_url)
    provider.requests.clear()

    status, body, _ = settings_get(port, cookies)
    assert status == 200
    assert "top-secret-key-4321" not in body
    assert "ending ••••4321" in body

    # chat page
    status, chat, _ = call(port, "GET", "/chat", headers={"Cookie": cookies})
    assert status == 200
    assert "top-secret-key-4321" not in chat

    # force a live provider call and check the key only appears in the header
    status, _, _ = call(port, "POST", "/settings/test",
                        {"csrf_token": csrf_from(body)},
                        headers={"Cookie": cookies}, form=True)
    assert status == 303
    assert provider.requests
    assert all("top-secret-key-4321" not in r["body"] for r in provider.requests)
    assert all(r["auth"] == "Bearer top-secret-key-4321" for r in provider.requests)

    # summary/status objects never carry the key
    live = tenant_brain.status(tid, check_live=True, timeout=5)
    assert b"top-secret-key-4321" not in json.dumps(live.__dict__).encode()
    assert "top-secret-key-4321" not in caplog.text


def test_disconnect_removes_the_key(env):
    port, tid, token, provider = env
    cookies = accept(port, "alpha@example.com", token)
    settings_post(port, cookies, api_key="remove-me-0000",
                  base_url=provider.base_url)
    status, body, _ = settings_get(port, cookies)
    assert "Connected" in body

    status, _, _ = call(port, "POST", "/settings/remove",
                        {"csrf_token": csrf_from(body)},
                        headers={"Cookie": cookies}, form=True)
    assert status == 303
    status, body, _ = settings_get(port, cookies)
    assert "Not connected" in body
    assert "remove-me-0000" not in body
    assert tenant_brain.summary(tid) is None


def test_settings_requires_csrf_and_tenant_isolation(env):
    port, tid_a, token_a, provider = env
    import os
    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    tenant_b = store.create_tenant("beta", ttl_days=30)
    invite_b = store.invite_user(tenant_b["id"], "beta@example.com", "director")
    store.close()
    cookies_a = accept(port, "alpha@example.com", token_a)
    cookies_b = accept(port, "beta@example.com", invite_b["token"])

    settings_post(port, cookies_a, api_key="alpha-key-1234",
                  base_url=provider.base_url)

    # B has no brain and cannot read A's status
    status, body_b, _ = settings_get(port, cookies_b)
    assert status == 200
    assert "Not connected" in body_b
    assert "alpha-key-1234" not in body_b

    # A's CSRF does not work for B
    status, _, _ = call(port, "POST", "/settings/remove",
                        {"csrf_token": csrf_from(settings_get(port, cookies_a)[1])},
                        headers={"Cookie": cookies_b}, form=True)
    assert status == 403

    # no csrf at all is refused
    status, _, _ = call(port, "POST", "/settings",
                        {"mode": "nous", "api_key": "x", "csrf_token": ""},
                        headers={"Cookie": cookies_a}, form=True)
    assert status == 403


def test_agent_status_reports_tenant_brain_without_key(env, monkeypatch):
    port, tid, token, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    cookies = accept(port, "alpha@example.com", token)
    settings_post(port, cookies, api_key="status-key-7777",
                  base_url=provider.base_url)
    headers = {"Authorization": f"Bearer {session_token(cookies)}", "X-Tenant-Id": tid}
    status, body, _ = call(port, "GET", "/agent/status", headers=headers)
    assert status == 200
    data = json.loads(body)
    brain = data.get("tenant_brain") or {}
    assert brain.get("connected") is True
    assert brain.get("masked_key") == "ending ••••7777"
    assert "status-key-7777" not in json.dumps(data)
    assert "host-canary-must-not-leave" not in json.dumps(data)


def test_unverified_brain_does_not_call_the_provider(env, monkeypatch):
    port, tid, token, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    cookies = accept(port, "alpha@example.com", token)
    provider.healthy = False
    settings_post(port, cookies, api_key="unverified-key-3333",
                  base_url=provider.base_url)
    provider.requests.clear()

    status, body, _ = call(port, "POST", "/agent/prepare", {},
                           headers={"Authorization": f"Bearer {session_token(cookies)}",
                                    "X-Tenant-Id": tid})
    assert status == 200, body
    payload = json.loads(body)
    assert payload.get("ok") is True, payload
    # no model call: the brain is saved but not verified
    assert not [r for r in provider.requests if r["path"].endswith("/chat/completions")]
    assert all("host-canary-must-not-leave" not in json.dumps(r) for r in provider.requests)

    status, body, _ = call(port, "GET", "/agent/status",
                           headers={"Authorization": f"Bearer {session_token(cookies)}",
                                    "X-Tenant-Id": tid})
    brain = json.loads(body).get("tenant_brain") or {}
    assert brain.get("connected") is False
    assert brain.get("state") == "check_failed"
    assert "unverified-key-3333" not in json.dumps(body)


def test_agent_prepare_with_host_key_and_zero_brains_makes_no_model_call(env, monkeypatch):
    port, tid, token, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    cookies = accept(port, "alpha@example.com", token)
    assert tenant_brain.summary(tid) is None, "this test must start with zero brains"
    provider.requests.clear()

    status, body, _ = call(port, "POST", "/agent/prepare", {},
                           headers={"Authorization": f"Bearer {session_token(cookies)}",
                                    "X-Tenant-Id": tid})
    assert status == 200, body
    payload = json.loads(body)
    assert payload.get("ok") is True, payload
    # No brain at all: the host key must not be used and no model call happens.
    assert not [r for r in provider.requests if r["path"].endswith("/chat/completions")]
    assert all("host-canary-must-not-leave" not in json.dumps(r)
               for r in provider.requests)