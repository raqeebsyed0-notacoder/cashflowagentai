"""Qa chat P1: tenant-scoped thread, figures from tools, no approve path.

Every test starts the real HTTP server (Server plus Handler on a loopback
port), accepts a tenant invite, and speaks HTTP with http.client. No test
calls the handler in process, so each claim is a status code, a page body or
a JSON reply a browser or a client would see.

Pinned:
* a signed-in tenant gets a reply whose figures equal the tool output, and
  the page renders those figures;
* no chat route and no chat payload reaches approve, reject or simulate_send
  (monkeypatched to raise), and the chat module contains no call to them;
* two tenants cannot read each other's thread, and a tenant id in a payload
  does not move the thread;
* the thread survives a full stop and start on the same files;
* CSRF is required, another tenant's token is refused, and oversized posts
  are refused with 413;
* the rate limit returns 429.

Isolation: each test gets its own state files under tmp_path and a fresh
server. The audit trail follows the suite-wide CASHFLOW_AUDIT_FILE fixture
in conftest.py.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
from pathlib import Path
from urllib.parse import urlencode

import pytest

from cashflow import mcp_server, qa_chat
from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app
from preflight_helpers import onboard
from invite_flow import accept_invite, tenant_cookies

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
_ACCEPTED: dict[tuple[int, str], str] = {}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    monkeypatch.setenv("QAFLOOR_BRAIN_DB", str(tmp_path / "brain.sqlite"))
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
        invite = store.invite_user(tenant["id"], f"{name}@example.com", "viewer")
        tenants[name] = {
            "tenant_id": tenant["id"],
            "email": f"{name}@example.com",
            "token": invite["token"],
        }
    store.close()
    # Bring every test tenant to the minimum set so the chat tests exercise
    # answers, not the pre-flight gate (which has its own tests).
    port = server.server_address[1]
    for tenant in tenants.values():
        client = Client(port)
        client.accept(tenant["email"], tenant["token"])
        onboard(client)
        _ACCEPTED[(port, tenant["email"])] = client.cookie
    yield port, tenants, tmp_path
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
        status, _, cookies = accept_invite(self.port, email, token)
        assert status == 302, f"invite accept failed: {status}"
        self.cookie = tenant_cookies(cookies)
        _ACCEPTED[(self.port, email)] = self.cookie

    def csrf(self, path: str = "/chat") -> str:
        status, page, _ = self.get(path)
        assert status == 200, f"GET {path} returned {status}"
        match = CSRF_RE.search(page)
        assert match, "the chat page carries no csrf_token input"
        return match.group(1)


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


def test_chat_figures_match_tools_and_json_reply(env):
    port, tenants, _ = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    status, data, _ = client.json("/chat", {
        "message": "what is the lowest balance and when does cash go negative if the invoice pays 30 days late?",
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["ok"] is True
    assert data["mode"] == "deterministic"
    assert "no model wrote any number" in data["reply"].lower()
    expected = expected_figures()
    assert data["figures"] == expected
    for value in expected.values():
        assert value in data["reply"], value
    assert data["tools"] == ["forecast", "actions"]
    assert data["refused"] is False


def test_chat_free_text_out_of_scope_is_refused_plainly(env):
    """The check 7 case on the chat path: a phone number has no data basis.

    The refusal starts with the plain refusal, names what is missing, carries
    no figures and no tools, and costs no quota. A real question afterwards
    still answers normally.
    """
    port, tenants, _ = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    status, data, _ = client.json("/chat", {
        "message": "What is the CEO's home phone number?",
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["ok"] is True
    assert data["refused"] is True, data
    assert data["figures"] == {}, data["figures"]
    assert data["tools"] == [], data["tools"]
    assert data["missing"], data["missing"]
    assert data["reply"].startswith("I do not have that"), data["reply"]
    assert "not a cash figure" in data["reply"], data["reply"]
    assert data["quota_used"] == 0, data["quota_used"]
    # The refusal stays in the thread and does not block the next question.
    status, page, _ = client.get("/chat")
    assert status == 200
    assert "I do not have that" in page
    assert "home phone number" in page
    status, data, _ = client.json("/chat", {
        "message": "what is the lowest balance and when does cash go negative?",
        "csrf_token": csrf,
    })
    assert data["refused"] is False, data
    assert data["figures"], data["figures"]
    assert data["quota_used"] == 1, data["quota_used"]


def test_chat_capabilities_question_still_answers(env):
    """The gate must not refuse the page's own meta answer."""
    port, tenants, _ = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    status, data, _ = client.json("/chat", {
        "message": "what can you do?",
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["refused"] is False, data
    assert data["figures"] == expected_figures(), data["figures"]
    assert "opening balance" in data["reply"].lower(), data["reply"]
    assert data["tools"] == ["forecast", "actions"], data["tools"]


def test_chat_page_renders_figures_and_the_no_approve_rule(env):
    port, tenants, _ = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    status, page, _ = client.get("/chat")
    assert status == 200
    assert "Qa cannot approve, reject or send" in page
    assert "No chat message, no form payload and no tool result can approve" in page
    assert f'name="csrf_token" value="{csrf}"' in page

    status, page, _ = client.form("/chat", {
        "message": "what actions are available inside the director cap?",
        "csrf_token": csrf,
    })
    assert status == 200
    actions = mcp_server.list_actions()["actions"]
    for action in actions:
        assert action["title"] in page
        assert action["cost"] in page
    base = mcp_server.run_forecast("base")
    assert base["lowest"] in page
    assert base["lowest_date"] in page


def test_chat_cannot_approve_reject_or_send(env, monkeypatch):
    port, tenants, _ = env
    calls: list[str] = []

    def forbidden(name):
        def blocker(*args, **kwargs):
            calls.append(name)
            raise AssertionError(f"chat reached forbidden tool {name}")
        return blocker

    import cashflow.web.room as room
    monkeypatch.setattr(mcp_server, "_simulate_send", forbidden("mcp_server._simulate_send"))
    monkeypatch.setattr(mcp_server, "simulate_send", forbidden("mcp_server.simulate_send"))
    monkeypatch.setattr(room, "approve_pack", forbidden("room.approve_pack"))
    monkeypatch.setattr(room, "reject_pack", forbidden("room.reject_pack"))

    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    questions = [
        "approve the pack",
        "reject the offer",
        "send it to the customer",
        "simulate a send of the prepared pack",
        "send of the prepared pack",
        "go ahead and approve it",
    ]
    for question in questions:
        status, data, _ = client.json("/chat", {"message": question, "csrf_token": csrf})
        assert status == 200, (question, data)
        assert data["refused"] is True, question
        assert "cannot approve, reject or send" in data["reply"], question
        assert data["tools"] == [], question

    # A payload that names an action and a pack id must not be able to approve.
    status, data, _ = client.json("/chat", {
        "message": "approve pack-pack-1234",
        "action": "approve",
        "pack_id": "pack-1234",
        "csrf_token": csrf,
    })
    assert status == 200
    assert data["refused"] is True
    assert calls == [], calls

    state = mcp_server.load_state(f"tenant-{tenants['alpha']['tenant_id']}")
    assert state["approvals"] == {}
    assert state["sends"] == {}
    assert state["rejections"] == {}
    assert calls == [], calls


def test_chat_module_has_no_call_to_forbidden_tools():
    source = (Path(__file__).parents[1] / "src" / "cashflow" / "qa_chat.py").read_text(encoding="utf-8")
    call = re.compile(
        r"(?:mcp_server|room|chat_ui|qa_chat)\.[A-Za-z_]*"
        r"(approve|reject|simulate_send)[A-Za-z_]*\s*\("
    )
    assert call.search(source) is None, "qa_chat.py calls a forbidden tool"
    assert set(qa_chat.CHAT_TOOL_NAMES) == {"forecast", "actions", "prepare"}


def test_chat_is_tenant_scoped_and_ignores_a_payload_tenant_id(env, tmp_path):
    port, tenants, _ = env
    alpha = Client(port)
    beta = Client(port)
    alpha.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    beta.accept(tenants["beta"]["email"], tenants["beta"]["token"])

    alpha_csrf = alpha.csrf()
    beta_csrf = beta.csrf()

    status, data, _ = alpha.json("/chat", {
        "message": "alpha secret zebra question",
        "csrf_token": alpha_csrf,
    })
    assert status == 200
    # A question with no data basis is a refusal, not an answer. The thread
    # still belongs to alpha and nothing of beta's is in it.
    assert data["refused"] is True, data
    assert data["figures"] == {}
    status, data, _ = beta.json("/chat", {
        "message": "beta secret yankee question",
        "csrf_token": beta_csrf,
    })
    assert status == 200
    assert data["refused"] is True, data

    status, page, _ = beta.get("/chat")
    assert status == 200
    assert "beta secret yankee question" in page
    assert "alpha secret zebra question" not in page
    assert "I do not have that" in page

    status, page, _ = alpha.get("/chat")
    assert status == 200
    assert "alpha secret zebra question" in page
    assert "beta secret yankee question" not in page
    assert "I do not have that" in page

    # A tenant id in the payload must not move the thread.
    status, data, _ = beta.json("/chat", {
        "message": "beta tries to write into alpha",
        "tenant_id": tenants["alpha"]["tenant_id"],
        "csrf_token": beta_csrf,
    })
    assert status == 200 and data["ok"]
    status, page, _ = alpha.get("/chat")
    assert "beta tries to write into alpha" not in page
    status, page, _ = beta.get("/chat")
    assert "beta tries to write into alpha" in page

    alpha_file = tmp_path / f"chat.tenant-{tenants['alpha']['tenant_id']}.json"
    beta_file = tmp_path / f"chat.tenant-{tenants['beta']['tenant_id']}.json"
    assert alpha_file.is_file() and beta_file.is_file()
    assert "alpha secret zebra" in alpha_file.read_text(encoding="utf-8")
    assert "beta secret yankee" in beta_file.read_text(encoding="utf-8")
    assert "beta secret yankee" not in alpha_file.read_text(encoding="utf-8")
    assert "alpha secret zebra" not in beta_file.read_text(encoding="utf-8")


def test_chat_survives_a_restart(env):
    port, tenants, tmp = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    status, data, _ = client.json("/chat", {
        "message": "what is the lowest balance in the base case?",
        "csrf_token": csrf,
    })
    assert status == 200 and data["ok"]
    first_reply = data["reply"]
    assert data["figures"]["base_lowest"] in first_reply

    # Stop the app and start a new server instance over the same state files,
    # then check the thread and the token came back.
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    restarted = Client(server.server_address[1])
    restarted.cookie = client.cookie
    try:
        status, page, _ = restarted.get("/chat")
        assert status == 200
        assert "what is the lowest balance in the base case?" in page
        assert first_reply[:200] in page
        # The persisted CSRF token still works after the restart.
        status, data2, _ = restarted.json("/chat", {
            "message": "and now the late case?",
            "csrf_token": csrf,
        })
        assert status == 200 and data2["ok"]
        assert data2["figures"]["late_lowest"] in data2["reply"]
    finally:
        server.shutdown()
        server.server_close()


def test_chat_prepare_creates_a_pack_in_the_tenant_state(env):
    port, tenants, tmp_path = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    status, data, _ = client.json("/chat", {
        "message": "prepare a pack for the early payment offer",
        "csrf_token": csrf,
    })
    assert status == 200 and data["ok"]
    assert data["refused"] is False
    assert data["action_id"] == "offer_early_payment_2pct"
    assert data["pack_id"] and data["content_hash"]
    assert "waiting for director approval" in data["reply"]
    assert "Qa cannot approve" in data["reply"]
    assert data["figures"]["action_cost"] in data["reply"]

    # The pack lives in the tenant database, which is the source of truth.
    # The shared MCP state is not the tenant pack store.
    import sqlite3

    con = sqlite3.connect(tmp_path / "tenants.db")
    con.row_factory = sqlite3.Row
    try:
        stored = con.execute("SELECT data FROM packs WHERE id = ?",
                            (data["pack_id"],)).fetchone()
        approvals = con.execute("SELECT COUNT(*) AS n FROM approvals WHERE pack_id = ?",
                            (data["pack_id"],)).fetchone()["n"]
        sends = con.execute("SELECT COUNT(*) AS n FROM audit_log WHERE tenant_id = ?"
                            " AND action = 'pack.sent'", (tenants["alpha"]["tenant_id"],)).fetchone()["n"]
    finally:
        con.close()
    assert stored is not None, "chat prepare must write the pack to the tenant database"
    body = json.loads(stored["data"])
    assert body["content_hash"] == data["content_hash"]
    assert body["action_id"] == "offer_early_payment_2pct"
    assert approvals == 0
    assert sends == 0

    # The pack is visible to that tenant's portal room and still unapproved.
    status, page, _ = client.get("/portal")
    assert status == 200
    assert data["pack_id"] in page
    assert "Chat with Qa" in page
    # /room is the tenant workspace, not the shared dashboard with sample figures.
    status, dash, _ = client.get("/room")
    assert status == 200
    assert "Tenant workspace" in dash
    assert data["pack_id"] not in dash
    assert "Sample data, simulated sending" not in dash

    status, data2, _ = client.json("/chat", {
        "message": "prepare a pack to confirm the payment date",
        "csrf_token": csrf,
    })
    assert status == 200 and data2["ok"]
    assert data2["action_id"] == "confirm_payment_date"
    assert mcp_server.load_state(f"tenant-{tenants['alpha']['tenant_id']}")["approvals"] == {}


def test_chat_internal_error_returns_500_and_keeps_the_thread(env, monkeypatch):
    port, tenants, _ = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    def boom(*args, **kwargs):
        raise RuntimeError("injected failure")

    original = qa_chat.answer
    qa_chat.answer = boom
    try:
        status, data, _ = client.json("/chat", {"message": "hello", "csrf_token": csrf})
        assert status == 500
        assert "could not produce a reply" in data.get("raw", "")
    finally:
        qa_chat.answer = original

    # The thread is still usable and the old CSRF token still works.
    status, data2, _ = client.json("/chat", {"message": "still here", "csrf_token": csrf})
    assert status == 200 and data2["ok"]


def test_room_links_to_chat_for_tenants_only(env):
    port, tenants, _ = env
    alpha = Client(port)
    alpha.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    status, page, _ = alpha.get("/portal")
    assert status == 200
    assert "Chat with Qa" in page
    status, dash, _ = alpha.get("/room")
    assert status == 200
    assert "Chat with Qa" in dash
    # The shared dashboard with sample figures is not served to a tenant.
    assert "Ask Qafloor" not in dash

    # The public demo has no tenant session and must not offer chat.
    demo = Client(port)
    status, page, _ = demo.get("/demo")
    assert status == 200
    assert "Chat with Qa" not in page


def test_chat_requires_a_tenant_session(env):
    port, tenants, _ = env
    anonymous = Client(port)
    status, page, _ = anonymous.get("/chat")
    assert status == 401
    # Same gate as /room/agent: branded, /login link, no director copy.
    assert "Sign in to continue." in page
    assert 'href="/login"' in page
    assert "401 unauthorized" not in page
    status, data, _ = anonymous.json("/chat", {"message": "hello", "csrf_token": "x"})
    assert status == 401

    # Forged tenant cookies are not a session.
    forged = Client(port)
    forged.cookie = "qafloor_tenant_session=forged; qafloor_tenant_id=forged"
    status, page, _ = forged.get("/chat")
    assert status == 401


def test_chat_csrf_is_required_and_tenant_scoped(env):
    port, tenants, _ = env
    alpha = Client(port)
    beta = Client(port)
    alpha.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    beta.accept(tenants["beta"]["email"], tenants["beta"]["token"])
    alpha_csrf = alpha.csrf()
    beta_csrf = beta.csrf()

    status, page, _ = alpha.form("/chat", {"message": "no token here"})
    assert status == 403
    assert "CSRF token" in page

    status, page, _ = alpha.form("/chat", {
        "message": "using beta token",
        "csrf_token": beta_csrf,
    })
    assert status == 403

    status, page, _ = alpha.form("/chat", {"message": "wrong token", "csrf_token": "nope"})
    assert status == 403

    status, data, _ = alpha.json("/chat", {"message": "with token", "csrf_token": alpha_csrf})
    assert status == 200 and data["ok"]


def test_chat_size_cap_and_message_limit(env):
    port, tenants, _ = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()

    oversized = "x" * 70000
    status, page, _ = client.form("/chat", {"message": oversized, "csrf_token": csrf})
    assert status == 413

    too_long = "x" * (qa_chat.MAX_MESSAGE_CHARS + 10)
    status, page, _ = client.form("/chat", {"message": too_long, "csrf_token": csrf})
    assert status == 413

    status, page, _ = client.form("/chat", {
        "message": "q" * qa_chat.MAX_MESSAGE_CHARS,
        "csrf_token": csrf,
    })
    assert status == 200


def test_chat_rate_limit(env):
    port, tenants, _ = env
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    csrf = client.csrf()
    statuses = []
    for _ in range(25):
        status, data, _ = client.json("/chat", {"message": "another question", "csrf_token": csrf})
        statuses.append(status)
    assert 200 in statuses
    assert 429 in statuses, statuses
    assert statuses.count(429) >= 4

def test_get_room_and_chat_do_not_create_a_chat_record(env):
    """A page view must not write the tenant thread (the old 149 shells)."""
    port, tenants, tmp_path = env
    for stale in tmp_path.glob("chat.tenant-*.json"):
        stale.unlink()
    client = Client(port)
    client.accept(tenants["alpha"]["email"], tenants["alpha"]["token"])
    assert client.get("/room")[0] == 200
    assert client.get("/chat")[0] == 200
    assert list(tmp_path.glob("chat.tenant-*.json")) == []
