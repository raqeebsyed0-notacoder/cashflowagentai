"""Qafloor pre-flight gate, end to end over HTTP.

The gate is the behaviour before the first question: the What to bring card,
the exact CSV template, the no-credit upload check, the locked question box,
the refusal that names what is missing without spending credit, and the one
credit spent only when an answer is delivered. Every test starts the real
HTTP server and speaks HTTP, so the assertions are statuses and page bodies a
browser would see, not mocks.

Isolation: each test gets its own tenant database, MCP state, audit file and
server on a loopback port. The tenant's quota is one, so a second answer is a
quota refusal and can be told apart from a pre-flight refusal.
"""

from __future__ import annotations

import csv
import hashlib
import http.client
import io
import json
import re
import secrets
import threading
from urllib.parse import urlencode

import pytest

from cashflow import mcp_server, preflight, qa_chat
from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
VALID = preflight.TEMPLATE_CSV
MISSING_REVENUE = "\n".join(
    line for line in VALID.splitlines() if not line.startswith("revenue,")
)
MIXED_CURRENCY = VALID.replace("120000.00,AED", "120000.00,USD")
BAD_DATE = VALID.replace("2026-02-05", "2026-02-31")


def _multipart(fields: dict[str, str], filename: str,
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
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", "/invite/accept",
                         body=urlencode({"email": email, "token": token}).encode("ascii"),
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            response = conn.getresponse()
            response.read()
            assert response.status == 302, "invite accept failed"
            self.cookie = "; ".join(
                value.split(";")[0] for key, value in response.getheaders()
                if key.lower() == "set-cookie"
                and value.startswith(("qafloor_tenant_session=", "qafloor_tenant_id="))
            )
        finally:
            conn.close()

    def csrf(self, path: str = "/chat") -> str:
        status, page, _ = self.get(path)
        assert status == 200, f"GET {path} returned {status}"
        match = CSRF_RE.search(page)
        assert match, "the page carries no csrf_token input"
        return match.group(1)

    def upload(self, content: str, filename: str = "basis.csv") -> tuple[int, str, dict[str, str]]:
        body, headers = _multipart({"csrf_token": self.csrf()}, filename, content)
        return self.request("POST", "/preflight/upload", body, headers)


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
    tenant = store.create_tenant("Alpha Trading", daily_qa_quota=1, ttl_days=30)
    invite = store.invite_user(tenant["id"], "owner@example.com", "viewer")
    store.close()
    tenant = {**tenant, "email": "owner@example.com", "token": invite["token"]}
    yield server.server_address[1], tenant, tmp_path
    server.shutdown()
    server.server_close()


def _client(env) -> Client:
    port, tenant, _ = env
    client = Client(port)
    client.accept(tenant["email"], tenant["token"])
    return client


def _quota(env, tenant_id: str) -> dict:
    store = TenantStore(env[2] / "tenants.db")
    try:
        return store.quota_status(tenant_id)
    finally:
        store.close()


def test_template_has_exact_columns_and_a_filled_sample():
    assert preflight.TEMPLATE_COLUMNS == ("metric", "value", "currency", "date", "note")
    rows = list(csv.DictReader(io.StringIO(preflight.TEMPLATE_CSV)))
    assert [row["metric"] for row in rows] == list(preflight.ALL_METRICS)
    assert len(rows) == 6
    basis = preflight.parse_preflight_csv(preflight.TEMPLATE_CSV, "template.csv")
    assert basis.ready
    assert basis.row_count == 6
    assert basis.currency == "AED"
    assert basis.missing == ()


def test_card_locks_the_box_and_names_the_minimum_set(env):
    client = _client(env)
    status, page, _ = client.get("/chat")
    assert status == 200
    for label in ("Revenue", "Cost of sales", "Running costs", "Opening cash",
                  "First inflow date", "First outflow date"):
        assert label in page
    assert "Required" in page and "Optional" in page
    assert 'id="chat-message"' in page
    assert "disabled" in page
    assert ("Qa is waiting for revenue, cost of sales, running costs and opening cash"
            in page)
    assert "/preflight/template.csv" in page
    assert "metric, value, currency, date, note" in page

    status, body, headers = client.request("GET", "/preflight/template.csv")
    assert status == 200
    assert headers["content-type"].startswith("text/csv")
    assert body.splitlines()[0] == "metric,value,currency,date,note"


def test_mixed_currency_is_reported_and_consumes_nothing(env):
    client = _client(env)
    status, page, _ = client.upload(MIXED_CURRENCY, "mixed.csv")
    assert status == 200
    assert "What arrived:" in page
    assert "What is missing:" in page
    assert "What looks wrong:" in page
    assert "Mixed currency" in page
    assert "This check used no credit" in page
    assert _quota(env, env[1]["id"])["used"] == 0
    # The refused file did not become the basis.
    assert "Basis in use" not in page


def test_bad_date_is_named_with_its_row_and_consumes_nothing(env):
    client = _client(env)
    status, page, _ = client.upload(BAD_DATE, "bad-date.csv")
    assert status == 200
    assert "Row 6" in page
    assert "not a real date" in page
    assert "This check used no credit" in page
    assert _quota(env, env[1]["id"])["used"] == 0


def test_question_before_minimum_set_is_refused_and_consumes_nothing(env):
    client = _client(env)
    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": "what is the lowest balance?",
        "csrf_token": csrf,
    })
    assert status == 200
    assert data["ok"] is False
    assert data["refused"] is True
    assert data["quota_used"] == 0
    assert data["missing"] == list(preflight.REQUIRED_METRICS)
    assert "revenue" in data["reply"].lower()
    assert "No credit was used" in data["reply"]
    record = qa_chat.load_conversation(f"tenant-{env[1]['id']}")
    assert record is not None
    assert len(record["messages"]) == 2
    assert record["messages"][1]["refused"] is True


def test_missing_file_names_the_missing_item_and_then_a_complete_one_consumes_one(env):
    client = _client(env)
    status, page, _ = client.upload(MISSING_REVENUE, "no-revenue.csv")
    assert status == 200
    assert "Required still missing: Revenue" in page
    assert _quota(env, env[1]["id"])["used"] == 0

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": "what is the lowest balance?",
        "csrf_token": csrf,
    })
    assert status == 200
    assert data["refused"] is True
    assert "revenue" in data["missing"]
    assert "revenue" in data["reply"].lower()
    assert data["quota_used"] == 0
    assert _quota(env, env[1]["id"])["used"] == 0

    # The same owner brings the complete file; the answer is delivered once.
    status, page, _ = client.upload(VALID, "complete.csv")
    assert status == 200
    assert "Basis in use" in page and "complete.csv" in page
    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": "what is the lowest balance?",
        "csrf_token": csrf,
    })
    assert status == 200, data
    assert data["ok"] is True
    assert data["refused"] is False
    assert data["quota_used"] == 1
    assert _quota(env, env[1]["id"])["used"] == 1
    assert data["basis"]["filename"] == "complete.csv"
    assert data["basis"]["sha256"] == hashlib.sha256(VALID.encode("utf-8")).hexdigest()
    assert data["basis"]["row_count"] == 6
    assert data["figures"], "the answer must carry the figures it used"
    base = mcp_server.run_forecast("base")
    assert data["figures"]["opening"] == base["opening"]

    # The page shows the file and the figures beside it.
    status, page, _ = client.get("/chat")
    assert status == 200
    assert "Basis: complete.csv" in page
    assert "sha256" in page
    assert base["opening"] in page


def test_bad_upload_after_a_good_one_keeps_the_good_basis(env):
    client = _client(env)
    status, page, _ = client.upload(VALID, "good.csv")
    assert status == 200
    assert "Basis in use" in page and "good.csv" in page

    status, page, _ = client.upload(MIXED_CURRENCY, "bad.csv")
    assert status == 200
    assert "Mixed currency" in page
    assert "Your previous basis is still active" in page
    assert "Basis in use" in page and "good.csv" in page

    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": "what is the lowest balance?",
        "csrf_token": csrf,
    })
    assert status == 200 and data["ok"] is True
    assert data["basis"]["filename"] == "good.csv"
    assert data["quota_used"] == 1


def test_exhausted_quota_refuses_without_a_second_charge(env):
    client = _client(env)
    client.upload(VALID, "basis.csv")
    csrf = client.csrf()
    status, first, _ = client.json("/chat", {
        "message": "what is the lowest balance?",
        "csrf_token": csrf,
    })
    assert status == 200 and first["ok"] is True
    assert first["quota_used"] == 1

    status, second, _ = client.json("/chat", {
        "message": "and now the late case?",
        "csrf_token": csrf,
    })
    assert status == 200
    assert second["refused"] is True
    assert "quota" in second["reply"].lower()
    assert second["quota_used"] == 0
    assert _quota(env, env[1]["id"])["used"] == 1
    # The refused answer did not join the thread.
    record = qa_chat.load_conversation(f"tenant-{env[1]['id']}")
    assert len(record["messages"]) == 2


def test_template_download_requires_a_tenant_session(env):
    client = Client(env[0])
    status, page, _ = client.get("/preflight/template.csv")
    assert status == 401
    assert "Sign in" in page

def test_preflight_locked_box_names_the_file_problem_when_no_item_is_missing(env):
    # Every required item is present; the outflow date is not a real date.
    bad_outflow = VALID.replace("2026-02-10", "2026-02-31")
    client = _client(env)
    status, page, _ = client.upload(bad_outflow, "bad-outflow.csv")
    assert status == 200
    assert "Row 7" in page and "not a real date" in page
    assert _quota(env, env[1]["id"])["used"] == 0
    # The locked box names the file problem instead of listing all four.
    assert ("Qa is waiting because Row 7 (First outflow date) has a problem" in page)
    assert "2026-02-31" in page and "is not a real date" in page
    assert "Optional not supplied" not in page
    assert "Qa is waiting for revenue" not in page
    csrf = client.csrf()
    status, data, _ = client.json("/chat", {
        "message": "what is the lowest balance?",
        "csrf_token": csrf,
    })
    assert status == 200
    assert data["refused"] is True
    assert data["quota_used"] == 0
    assert "Row 7 (First outflow date)" in data["reply"]
