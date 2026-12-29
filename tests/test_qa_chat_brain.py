"""Qafloor P7: /chat uses the tenant's own verified brain for wording.

The tools still own every figure. A verified brain may write the wording, but
only as number-free placeholders filled from tool output after the call; a
number, a spelled-out number or an unknown value is refused and the
deterministic labelled reply is used. No host or founder key is ever read.

A brain is only used to phrase an answer for its own tenant. A brain that
belongs to another tenant is refused before any key is read or any model call
is built, even when the caller passes it with a different tenant id.

Every test runs the real HTTP server and a loopback mock provider. No test
calls the handler in process, so each claim is a status code, a page body or a
JSON reply a browser would see.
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

from cashflow import mcp_server, qa_chat, tenant_brain
from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app
from preflight_helpers import onboard

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
_ACCEPTED: dict[tuple[int, str], str] = {}


# --------------------------------------------------------------------------- #
# mock provider: answers the settings check with OK and the chat composer with
# the scripted prose. It records every request so a test can see the key used.
# --------------------------------------------------------------------------- #
class MockProvider:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.prose = ""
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
            payload = json.loads(body) if body else {}
            messages = payload.get("messages") or []
            content = messages[-1].get("content", "") if messages else ""
            if "Reply with exactly OK" in content:
                text = "OK"
            else:
                text = json.dumps({"prose": self.prose})
            raw = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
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

    def model_requests(self) -> list[dict]:
        return [r for r in self.requests if r["path"].endswith("/chat/completions")]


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


@pytest.fixture()
def env(tmp_path, monkeypatch, provider):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    monkeypatch.setenv("QAFLOOR_BRAIN_DB", str(tmp_path / "brain.sqlite"))
    monkeypatch.setenv("QAFLOOR_BRAIN_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("NOUS_PORTAL_API_KEY", raising=False)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    web_app._RATE_HITS.clear()
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(tmp_path / "tenants.db")
    tenants = {}
    for name in ("alpha", "beta"):
        tenant = store.create_tenant(name, ttl_days=30)
        invite = store.invite_user(tenant["id"], f"{name}@example.com", "director")
        tenants[name] = {
            "tenant_id": tenant["id"],
            "email": f"{name}@example.com",
            "token": invite["token"],
        }
    store.close()
    # Onboard both tenants so these tests exercise answers, not the gate.
    port = server.server_address[1]
    for tenant in tenants.values():
        client = Client(port)
        client.accept(tenant["email"], tenant["token"])
        onboard(client)
        _ACCEPTED[(port, tenant["email"])] = client.cookie
    yield port, tenants, tmp_path, provider
    server.shutdown()
    server.server_close()


class Client:
    """One cookie jar per tenant, one connection per request."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookie = ""

    def request(self, method: str, path: str, body: bytes | None = None,
                headers: dict[str, str] | None = None) -> tuple[int, str, dict[str, str]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            merged = {"Cookie": self.cookie} if self.cookie else {}
            merged.update(headers or {})
            conn.request(method, path, body=body, headers=merged)
            response = conn.getresponse()
            return (response.status, response.read().decode("utf-8", errors="replace"),
                    {key.lower(): value for key, value in response.getheaders()})
        finally:
            conn.close()

    def form(self, path: str, fields: dict[str, str]) -> tuple[int, str, dict[str, str]]:
        return self.request("POST", path, urlencode(fields).encode("ascii"),
                           {"Content-Type": "application/x-www-form-urlencoded"})

    def json(self, path: str, payload: dict) -> tuple[int, dict, dict[str, str]]:
        status, text, headers = self.request(
            "POST", path, json.dumps(payload).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = {"raw": text}
        return status, data, headers

    def get(self, path: str) -> tuple[int, str, dict[str, str]]:
        return self.request("GET", path)

    def accept(self, email: str, token: str) -> None:
        cached = _ACCEPTED.get((self.port, email))
        if cached:
            self.cookie = cached
            return
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", "/invite/accept",
                         body=urlencode({"email": email, "token": token}).encode("ascii"),
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            response = conn.getresponse()
            response.read()
            assert response.status == 302, f"invite accept failed: {response.status}"
            cookies = [
                value.split(";")[0] for key, value in response.getheaders()
                if key.lower() == "set-cookie"
                and value.startswith(("qafloor_tenant_session=", "qafloor_tenant_id="))
            ]
            self.cookie = "; ".join(cookies)
        finally:
            conn.close()

    def csrf(self, path: str = "/chat") -> str:
        status, page, _ = self.get(path)
        assert status == 200, f"GET {path} returned {status}"
        match = CSRF_RE.search(page)
        assert match, "the chat page carries no csrf_token input"
        return match.group(1)


def settings_post(port, cookies, *, api_key, base_url, model="test-model",
                  provider_name="Nous Portal") -> tuple[int, str]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request("GET", "/settings", headers={"Cookie": cookies})
            response = conn.getresponse()
            page = response.read().decode()
            match = CSRF_RE.search(page)
            assert match, "no csrf token on /settings"
            body = urlencode({
                "mode": "nous",
                "api_key": api_key,
                "model": model,
                "base_url": base_url,
                "provider_name": provider_name,
                "csrf_token": match.group(1),
            }).encode("ascii")
            conn.request("POST", "/settings", body=body, headers={
                "Cookie": cookies,
                "Content-Type": "application/x-www-form-urlencoded",
            })
            response = conn.getresponse()
            return response.status, response.read().decode()
        finally:
            conn.close()


def connect_brain(port, cookies, provider, api_key="tenant-brain-key-1111",
                  model="test-model") -> None:
    status, body = settings_post(port, cookies, api_key=api_key,
                               base_url=provider.base_url, model=model)
    assert status == 303, body[:300]


def invoice_amount(base: dict) -> str:
    for row in base.get("source_rows") or []:
        if mcp_server.INVOICE_ID in str(row.get("label", "")) and "collected" in str(row.get("label", "")):
            return str(row.get("amount", ""))
    return ""


def expected_figures() -> dict[str, str]:
    base = mcp_server.run_forecast("base")
    late = mcp_server.run_forecast("late_30")
    return {
        "opening": base["opening"],
        "opening_date": base["start_date"],
        "base_lowest": base["lowest"],
        "base_lowest_date": base["lowest_date"],
        "late_first_negative": late.get("first_negative_date") or "no negative day",
        "late_lowest": late["lowest"],
        "invoice": invoice_amount(base),
    }


FORECAST_QUESTION = ("what is the lowest balance and when does cash go negative "
                    "if the invoice pays 30 days late?")

FORECAST_PROSE = (
    "Your opening balance is {{opening}} on {{opening_date}}. In the base case "
    "the lowest balance is {{base_lowest}} on {{base_lowest_date}}. If the "
    "{{invoice}} invoice is paid {{late_delay}} days late, cash first goes "
    "negative on {{late_first_negative}} and bottoms at {{late_lowest}}."
)


# --------------------------------------------------------------------------- #
# brain mode
# --------------------------------------------------------------------------- #
def test_chat_with_verified_brain_uses_tenant_key_only(env, monkeypatch):
    port, tenants, _, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    connect_brain(port, client.cookie, provider)
    provider.requests.clear()
    provider.prose = FORECAST_PROSE

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": FORECAST_QUESTION,
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["ok"] is True
    assert data["mode"] == "brain", data["reply"]
    assert data["brain_provider"] == "Nous Portal"
    assert data["brain_model"] == "test-model"
    assert "Qa, deterministic answer" not in data["reply"]

    # Every figure is still the tool's, and the invoice figure is in the wording.
    expected = expected_figures()
    assert data["figures"] == expected
    for value in expected.values():
        assert value in data["reply"], value

    # The model call used the tenant key and never the host key.
    model_requests = provider.model_requests()
    assert model_requests, "the verified brain was not used"
    assert model_requests[-1]["auth"] == "Bearer tenant-brain-key-1111"
    assert all("host-canary-must-not-leave" not in json.dumps(r)
               for r in provider.requests)
    assert all("tenant-brain-key-1111" not in r["body"] for r in provider.requests)


def test_chat_without_brain_is_deterministic_and_labelled(env, monkeypatch):
    port, tenants, _, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    provider.requests.clear()

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": FORECAST_QUESTION,
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["mode"] == "deterministic"
    assert "Qa, deterministic answer" in data["reply"]
    assert "No model wrote any number" in data["reply"]
    assert data["figures"] == expected_figures()
    for value in expected_figures().values():
        assert value in data["reply"], value
    # Zero brains and a host key in the environment: no model call at all.
    assert provider.model_requests() == []
    assert all("host-canary-must-not-leave" not in json.dumps(r)
               for r in provider.requests)


def test_chat_invented_figure_falls_back_to_deterministic(env, monkeypatch):
    port, tenants, _, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    connect_brain(port, client.cookie, provider)
    provider.requests.clear()
    provider.prose = "You should pay AED 96000 tomorrow."

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": FORECAST_QUESTION,
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["mode"] == "deterministic"
    assert "Qa, deterministic answer" in data["reply"]
    assert "Your model brain was not used" in data["reply"]
    assert "96000" not in data["reply"]
    assert data["figures"] == expected_figures()
    # The model was still asked, with the tenant key, and refused on the number.
    assert provider.model_requests()[-1]["auth"] == "Bearer tenant-brain-key-1111"


def test_chat_spelled_number_falls_back(env, monkeypatch):
    port, tenants, _, provider = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    connect_brain(port, client.cookie, provider)
    provider.requests.clear()
    provider.prose = "Thirty days later the position is worse."

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": FORECAST_QUESTION,
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["mode"] == "deterministic"
    assert "Your model brain was not used" in data["reply"]


def test_chat_unverified_brain_is_deterministic(env, monkeypatch):
    port, tenants, _, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    provider.healthy = False
    connect_brain(port, client.cookie, provider, api_key="unverified-key-3333")
    provider.healthy = True
    provider.requests.clear()

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": FORECAST_QUESTION,
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["mode"] == "deterministic"
    assert "Qa, deterministic answer" in data["reply"]
    assert provider.model_requests() == []


def test_chat_page_shows_mode_and_brain_name_without_key(env, monkeypatch):
    port, tenants, _, provider = env
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    connect_brain(port, client.cookie, provider)
    provider.requests.clear()
    provider.prose = FORECAST_PROSE

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": FORECAST_QUESTION,
        "csrf_token": csrf,
    })
    assert status == 200 and data["mode"] == "brain"

    status, page, _ = client.get("/chat")
    assert status == 200
    assert "Qa · your model brain" in page
    assert "Answered with your model brain: Nous Portal · test-model" in page
    assert "Qa · deterministic" not in page
    assert "tenant-brain-key-1111" not in page
    assert "host-canary-must-not-leave" not in page


def test_chat_actions_with_brain_lists_every_action(env, monkeypatch):
    port, tenants, _, provider = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    connect_brain(port, client.cookie, provider)
    provider.requests.clear()

    actions = mcp_server.list_actions()["actions"]
    parts = [f"{{{{actions_{index}_title}}}} costs {{{{actions_{index}_cost}}}}. "
             for index in range(1, len(actions) + 1)]
    provider.prose = "Inside the director cap: " + " ".join(parts)

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": "what actions are available inside the director cap?",
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["mode"] == "brain", data["reply"]
    for action in actions:
        assert action["title"] in data["reply"], action["title"]
        assert action["cost"] in data["reply"], action["cost"]


def test_chat_prepare_with_brain_stays_deterministic(env, monkeypatch):
    port, tenants, _, provider = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    connect_brain(port, client.cookie, provider)
    provider.requests.clear()

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": "prepare a pack for the early payment offer",
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["mode"] == "deterministic"
    assert data["action_id"] == "offer_early_payment_2pct"
    assert data["pack_id"] and data["content_hash"]
    # A prepare carries the tool's own draft, so the brain is not asked to write it.
    assert provider.model_requests() == []


def test_chat_refuses_approve_and_send_with_brain(env, monkeypatch):
    port, tenants, _, provider = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    connect_brain(port, client.cookie, provider)
    provider.requests.clear()

    csrf = client.csrf()
    for question in ("approve the pack", "send it to the customer"):
        status, data, _ = client.json("/chat", {
            "message": question,
            "csrf_token": csrf,
        })
        assert status == 200, (question, data)
        assert data["refused"] is True
        assert data["mode"] == "deterministic"
        assert "cannot approve, reject or send" in data["reply"]
    assert provider.model_requests() == []


# --------------------------------------------------------------------------- #
# P13: a brain is only used to phrase an answer for its own tenant
# --------------------------------------------------------------------------- #
def verified_brain(port, cookies, provider, tenant_id, api_key,
                   model="test-model"):
    """Save and verify a brain through /settings, then return its summary."""
    connect_brain(port, cookies, provider, api_key=api_key, model=model)
    brain = tenant_brain.summary(tenant_id)
    assert brain is not None and brain.connected, "the test brain did not verify"
    return brain


def test_answer_rejects_another_tenants_brain(env, monkeypatch):
    port, tenants, _, provider = env
    alpha = Client(port)
    alpha.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    beta = Client(port)
    beta.accept(tenants["beta"]["email"], tenants["beta"]["token"])

    brain_a = verified_brain(port, alpha.cookie, provider,
                            tenants["alpha"]["tenant_id"], "alpha-brain-key-1111")
    brain_b = verified_brain(port, beta.cookie, provider,
                            tenants["beta"]["tenant_id"], "beta-brain-key-2222")
    assert brain_a.tenant_id == tenants["alpha"]["tenant_id"]
    assert brain_b.tenant_id == tenants["beta"]["tenant_id"]

    reached = []

    def forbidden_compose(**kwargs):
        reached.append(kwargs)
        raise AssertionError("qa_model.compose was reached with a foreign brain")

    monkeypatch.setattr(qa_chat.qa_model, "compose", forbidden_compose)
    provider.requests.clear()

    # The bug: alpha's brain with beta's tenant id. The key is read from
    # tenant_id while the endpoint and model come from the brain, so the guard
    # must refuse before either is used.
    reply = qa_chat.answer(
        FORECAST_QUESTION, session_key="tenant-beta",
        brain=brain_a, tenant_id=tenants["beta"]["tenant_id"],
    )

    # No model call: compose is never reached and nothing leaves the process.
    assert reached == []
    assert provider.model_requests() == []
    # The reply is deterministic and still carries the tool figures.
    assert reply.mode == "deterministic"
    assert "Qa, deterministic answer" in reply.text
    assert reply.figures == expected_figures()
    for value in expected_figures().values():
        assert value in reply.text, value


def test_answer_uses_its_own_brain(env, monkeypatch):
    port, tenants, _, provider = env
    beta = Client(port)
    beta.accept(tenants["beta"]["email"], tenants["beta"]["token"])

    brain_b = verified_brain(port, beta.cookie, provider,
                            tenants["beta"]["tenant_id"], "beta-brain-key-2222")
    provider.prose = FORECAST_PROSE
    provider.requests.clear()

    reply = qa_chat.answer(
        FORECAST_QUESTION, session_key="tenant-beta",
        brain=brain_b, tenant_id=tenants["beta"]["tenant_id"],
    )

    assert reply.mode == "brain"
    assert reply.brain_provider == brain_b.provider_name
    assert reply.brain_model == brain_b.model
    assert reply.figures == expected_figures()
    for value in expected_figures().values():
        assert value in reply.text, value

    # The model call used beta's own key and endpoint, never alpha's.
    requests = provider.model_requests()
    assert len(requests) == 1, requests
    assert requests[0]["auth"] == "Bearer beta-brain-key-2222"
    expected_path = "/" + brain_b.base_url.rsplit("/", 1)[-1] + "/chat/completions"
    assert requests[0]["path"] == expected_path
    assert "alpha-brain-key-1111" not in json.dumps(requests)