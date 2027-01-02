"""Step 4: a customer stopping their own hire, and the dashboard stop.

The owner or director can end their own hire before its end date. That is a
customer cancel: the data is deleted, the sandbox is wiped and the receipt is
stamped, unlike an operator force on a live hire. The receipt says truthfully
whether the sandbox was removed, because a portal without a manager cannot
remove one.

Every test uses throwaway stores and a fake Northflank, so nothing touches a
real sandbox.
"""

from __future__ import annotations

import http.client
import re
import sqlite3
import sys
import threading
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cashflow.tenancy import TenantStore  # noqa: E402

# The fake Northflank and the expiry fixture live in another test module. Load
# it by path so this test does not depend on the tests package being importable.
import importlib.util  # noqa: E402

_SANDBOX_TEST = Path(__file__).resolve().parent.parent / "qa_sandbox" / "test_sandbox.py"
_spec = importlib.util.spec_from_file_location("_qf_sandbox_test", _SANDBOX_TEST)
_sandbox_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sandbox_mod)
PROJECT = _sandbox_mod.PROJECT
make_expiry_fixture = _sandbox_mod.make_expiry_fixture

PASSWORD = "tenant-password-123"
DAY = 86400.0


class Clock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _client(port: int):
    class Client:
        def __init__(self) -> None:
            self.cookies: dict[str, str] = {}

        def request(self, method: str, path: str, body: dict | None = None):
            headers = {}
            if self.cookies:
                headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            raw = None
            if body is not None:
                raw = urllib.parse.urlencode(body).encode()
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
            try:
                conn.request(method, path, body=raw, headers=headers)
                resp = conn.getresponse()
                data = resp.read()
                location = None
                for key, value in resp.getheaders():
                    if key.lower() == "set-cookie":
                        name, _, rest = value.partition("=")
                        self.cookies[name.strip()] = rest.split(";")[0]
                    if key.lower() == "location":
                        location = value
                return resp.status, location, data
            finally:
                conn.close()

        def get(self, path: str):
            return self.request("GET", path)

        def post(self, path: str, body: dict):
            return self.request("POST", path, body)

    return Client()


@pytest.fixture()
def web(tmp_path, monkeypatch):
    """The real app on loopback with a throwaway tenant database."""
    from cashflow.web import app as web_app

    db = tmp_path / "tenants.db"
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(db))
    monkeypatch.delenv("NOUS_PORTAL_API_KEY", raising=False)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    web_app._RATE_HITS.clear()
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield SimpleNamespace(port=server.server_address[1], db=db)
    finally:
        server.shutdown()
        server.server_close()


def _signup(client, email: str, name: str = "Acme Co"):
    status, _, _ = client.post("/signup", {
        "company": name,
        "email": email,
        "password": PASSWORD,
        "days": "7",
    })
    assert status == 302
    return client


def _csrf_from(html: str) -> str:
    match = re.search(r"name='csrf_token' value='([^']+)'", html)
    assert match, "the page carries no csrf token"
    return match.group(1)


def test_customer_cancel_wipes_the_sandbox_and_stamps_the_receipt(tmp_path, monkeypatch):
    """A live hire, ended by its owner, removes the service and the disk."""
    store, manager, client, tenant, record, clock = make_expiry_fixture(
        tmp_path, monkeypatch)
    assert store.hire_status(tenant["id"])["status"] == "active"
    assert client.list_services(PROJECT), "the sandbox exists before the cancel"

    receipt = store.cancel_tenant(tenant["id"], actor=tenant["id"])

    assert receipt["sandbox_wiped"] is True
    assert receipt["receipt_id"]
    assert client.list_services(PROJECT) == [], "the service must be gone"
    assert client.list_volumes(PROJECT) == [], "the disk must be gone"
    assert store.hire_status(tenant["id"])["status"] == "deleted"


def test_customer_cancel_without_a_manager_says_so_truthfully(tmp_path, monkeypatch):
    """A portal with no manager still deletes the data and admits it."""
    clock = Clock()
    monkeypatch.setenv("QAFLOOR_BRAIN_DATA_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("QAFLOOR_TELEGRAM_DB", str(tmp_path / "tg.sqlite"))
    store = TenantStore(tmp_path / "tenants.db", clock=clock)
    try:
        tenant = store.create_tenant("No Manager", daily_qa_quota=5, ttl_days=30)
        store.hire_tenant(tenant["id"], 7)
        receipt = store.cancel_tenant(tenant["id"], actor=tenant["id"])
        assert receipt["sandbox_wiped"] is False
        assert receipt is not None
        assert store.hire_status(tenant["id"])["status"] == "deleted"
        actions = [row["action"] for row in store.list_audit(tenant["id"])]
        assert "tenant.expired" in actions
    finally:
        store.close()


def test_an_operator_force_still_does_not_wipe_a_live_sandbox(tmp_path, monkeypatch):
    """The operator gate stays: only the customer can cancel a live hire."""
    store, manager, client, tenant, record, clock = make_expiry_fixture(
        tmp_path, monkeypatch)
    before = store.hire_status(tenant["id"])["expires_at_epoch"]
    receipt = store.expire_tenant(tenant["id"], reason="operator_force",
                                 actor="operator", force=True)
    assert receipt["sandbox_wiped"] is False
    assert client.list_services(PROJECT), "an operator force leaves it running"
    assert store.hire_status(tenant["id"])["status"] == "deleted"


def test_hire_page_offers_a_pay_and_continue_and_an_early_stop(web):
    client = _client(web.port)
    _signup(client, "owner@example.com")
    status, _, body = client.get("/hire")
    assert status == 200
    text = body.decode()
    assert "Pay and continue (test checkout)" in text
    assert "AED 56" in text
    assert "no card" in text.lower()
    assert "Do not pay: stop and delete the team" in text


def test_dashboard_shows_days_left_and_stops_the_hire(web):
    client = _client(web.port)
    _signup(client, "owner@example.com")
    status, _, body = client.get("/room")
    assert status == 200
    text = body.decode()
    assert "Your hire" in text
    assert "Days left" in text
    assert "Stop the hire now" in text
    token = _csrf_from(text)

    status, _, body = client.post("/hire", {"action": "end", "csrf_token": token})
    assert status == 200
    text = body.decode()
    assert "Your team is gone" in text


def test_a_cross_site_stop_without_the_token_is_refused(web):
    client = _client(web.port)
    _signup(client, "owner@example.com")
    status, _, body = client.post("/hire", {"action": "end"})
    assert status == 403
    assert "403 forbidden" in body.decode()
    # The hire is still alive.
    with sqlite3.connect(web.db) as conn:
        row = conn.execute(
            "SELECT status FROM hires ORDER BY rowid DESC LIMIT 1").fetchone()
    assert row[0] == "active"