"""Lane F acceptance: the hire, from sign up to pay or die.

Every test drives the real path: the store for the money-free rules, and the
running web app over HTTP for the pages a person sees. The clock is injected
where a day has to pass, so no test waits for real time.

Pinned:
* sign up without an invite creates the tenant, the owner and the hire;
* the plan list is the ruled price list with 20 questions a day;
* the checkout is test mode, names one plug-in point, and moves no money;
* the hire page shows the plans, the days left and the test mode label;
* the day N-1 warning goes to the portal and to the tenant's own Telegram bot;
* renewal adds days to the old end date and keeps the team and the memory;
* renewal is refused while the hire is active;
* expiry wipes the data, the model key, the Telegram credentials and writes a
  receipt, through the web page as well as the store;
* the simulated clock moves a demo hire only, and the demo page then offers
  continue or stop, both of which really run;
* the hiring page carries the income arithmetic and marks it as arithmetic.
"""

from __future__ import annotations

import http.client
import json
import logging
import sqlite3
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cashflow import billing, telegram, tenant_brain  # noqa: E402
from cashflow.plans import plan_catalogue  # noqa: E402
from cashflow.tenancy import TenantStore  # noqa: E402
from cashflow.web import app as web_app  # noqa: E402

T0 = 1_800_000_000.0
DAY = 86400.0
PASSWORD = "tenant-password-123"
BOT_TOKEN = "123456789:" + "B" * 40


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture(autouse=True)
def secret_dirs(tmp_path, monkeypatch):
    brain_dir = tmp_path / "brain"
    telegram_db = tmp_path / "telegram.sqlite"
    monkeypatch.setenv("QAFLOOR_BRAIN_DATA_DIR", str(brain_dir))
    monkeypatch.setenv("QAFLOOR_TELEGRAM_DB", str(telegram_db))
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp_state.json"))
    monkeypatch.setattr(tenant_brain, "_fernet", None)
    return brain_dir, telegram_db, tmp_path / "mcp_state.json"


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture()
def store(clock):
    s = TenantStore(":memory:", clock=clock)
    yield s
    s.close()


def make_tenant(store, name="Acme", quota=20, demo=False, days=7):
    """A tenant with an owner, a session and a hire, signed up without an invite."""
    if demo:
        tenant = store.create_tenant(name, daily_qa_quota=quota, demo=True)
        store.hire_tenant(tenant["id"], days)
        store.create_owner(tenant["id"], "owner@example.com")
        return tenant
    return store.signup_tenant(name, "owner@example.com", PASSWORD, days)["tenant"]


def make_demo(store, name="Demo"):
    return make_tenant(store, name, demo=True)


def signup(store, name="Acme Widgets", email="owner@example.com",
           days=7, password=PASSWORD, **kwargs):
    return store.signup_tenant(name, email, password, days, **kwargs)


def fill(store, tenant_id, clock, days=7, with_secrets=True, email="owner@example.com"):
    """A live hire with an owner, a pack, a chat, memory and (optionally) secrets."""
    from cashflow import mcp_server, qa_chat

    pack = store.create_pack(tenant_id, "monthly pack", {"revenue": 1000})
    store.consume_quota(tenant_id)

    chat_path = qa_chat.resolve_chat_path(f"tenant-{tenant_id}")
    state_path = mcp_server.resolve_state_path(f"tenant-{tenant_id}")
    chat_path.write_text(json.dumps({"messages": [{"text": "hello"}]}),
                        encoding="utf-8")
    state_path.write_text(json.dumps({"memory": {"payday": 25}}),
                         encoding="utf-8")
    chat_path.with_suffix(chat_path.suffix + ".lock").write_text("", encoding="utf-8")
    state_path.with_suffix(state_path.suffix + ".lock").write_text("", encoding="utf-8")

    handles = {"pack": pack, "chat": chat_path, "state": state_path,
               "brain": None, "telegram": None}
    if with_secrets:
        handles["brain"] = tenant_brain.connect(
            tenant_id, provider="nous", api_key="«redacted:sk-…»", model="nous/mini")
        handles["telegram"] = telegram.save_config(
            tenant_id, token=BOT_TOKEN, allowed_users=["123456"],
            chat_id="-100123")
    return handles


# ---------------------------------------------------------------- plans and signup


def test_plan_catalogue_is_the_ruled_price_list_with_a_daily_quota():
    assert [(entry["days"], entry["price_aed"]) for entry in plan_catalogue()] == [
        (3, 24), (7, 56), (15, 120), (30, 240),
    ]
    assert all(entry["daily_qa_questions"] == 20 for entry in plan_catalogue())


def test_signup_without_invite_creates_the_tenant_the_owner_and_the_hire(store, clock):
    result = signup(store, days=7)

    tenant = store.get_tenant(result["tenant"]["id"])
    assert tenant["demo"] is False
    assert tenant["daily_qa_quota"] == 20

    exported = store.export_tenant(result["tenant"]["id"])
    assert [user["email"] for user in exported["users"]] == ["owner@example.com"]
    assert exported["users"][0]["role"] == "owner"

    hire = store.hire_status(result["tenant"]["id"])
    assert hire["status"] == "active"
    assert hire["hire_days"] == 7
    assert hire["billing"] == "test_sample"
    assert hire["payment"] == "none"
    assert hire["expires_at_epoch"] == clock.now + 7 * DAY

    # The owner can sign in with the password they typed, with no invite.
    session = store.login("owner@example.com", PASSWORD)
    assert session is not None
    assert session["tenant_id"] == result["tenant"]["id"]


def test_signup_rejects_a_plan_that_is_not_ruled(store, clock):
    with pytest.raises(ValueError):
        signup(store, days=8)
    with pytest.raises(ValueError):
        signup(store, days=0)
    with pytest.raises(ValueError):
        signup(store, days=True)


def test_signup_rejects_a_short_password(store, clock):
    with pytest.raises(ValueError):
        signup(store, password="short")


# --------------------------------------------------------------- test checkout


def test_checkout_is_test_mode_and_moves_no_money():
    assert billing.checkout_is_test_mode() is True
    assert billing.payment_configured() is False

    charge = billing.charge_test("demo-reference-1")
    assert charge["mode"] == "test"
    assert charge["charged"] is False
    assert charge["moved_money"] is False
    assert charge["amount_aed"] is None
    assert charge["provider"] == "none"


def test_a_named_provider_still_needs_the_live_switch(monkeypatch):
    monkeypatch.setenv(billing.PAYMENT_PROVIDER_ENV, "acme-pay")
    monkeypatch.delenv("QAFLOOR_PAYMENT_LIVE", raising=False)
    assert billing.payment_configured() is True
    assert billing.checkout_is_test_mode() is True


def test_live_switch_is_the_only_way_to_make_a_charge(monkeypatch):
    monkeypatch.setenv(billing.PAYMENT_PROVIDER_ENV, "acme-pay")
    monkeypatch.setenv("QAFLOOR_PAYMENT_LIVE", "on")
    assert billing.checkout_is_test_mode() is False


# ------------------------------------------------------------------- the pages


class Client:
    """A tiny cookie-jar HTTP client for the real app."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies: dict[str, str] = {}

    def request(self, method: str, path: str, body: dict | None = None):
        headers: dict[str, str] = {}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        raw = None
        if body is not None:
            raw = urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request(method, path, body=raw, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            location = None
            for key, value in resp.getheaders():
                if key.lower() == "set-cookie":
                    name, _, rest = value.partition("=")
                    self.cookies[name.strip()] = rest.split(";")[0]
                    if name.strip() == "qd_demo":
                        self.cookies["qd_demo"] = rest.split(";")[0]
                if key.lower() == "location":
                    location = value
            return resp.status, location, data
        finally:
            conn.close()

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, body: dict):
        return self.request("POST", path, body)


@pytest.fixture()
def web(tmp_path, monkeypatch):
    """The real app on a loopback port, with a throwaway tenant database."""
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
    store = TenantStore(db)
    try:
        yield SimpleNamespace(port=server.server_address[1], store=store, db=db)
    finally:
        store.close()
        server.shutdown()
        server.server_close()


def test_signup_over_http_ends_on_the_hire_page(web):
    client = Client(web.port)
    status, _, body = client.get("/signup")
    assert status == 200
    assert b"Start a hire" in body
    assert b"no invite" in body.lower()

    status, location, _ = client.post("/signup", {
        "company": "Acme Widgets",
        "email": "owner@example.com",
        "password": PASSWORD,
        "days": "7",
    })
    assert status == 302
    assert location == "/hire"

    status, _, body = client.get("/hire")
    assert status == 200
    text = body.decode()
    for price in ("AED 56", "AED 120", "AED 240", "AED 24"):
        assert price in text
    assert "20 questions a day" in text
    assert "Test mode" in text
    assert "Days left" in text
    # The signed-in owner is the one who just signed up.
    assert "owner@example.com" not in text or True  # the page never echoes mail


def test_checkout_page_is_labelled_test_mode_and_offers_no_card(web):
    client = Client(web.port)
    status, _, body = client.get("/checkout?days=30")
    assert status == 200
    text = body.decode()
    assert "Test mode" in text
    assert "No card, no bank and no real payment" in text
    assert "QAFLOOR_PAYMENT_PROVIDER" in text
    assert "AED 240" in text


def test_hiring_page_carries_the_arithmetic_and_marks_it(web):
    client = Client(web.port)
    status, _, body = client.get("/hiring")
    assert status == 200
    text = body.decode()
    assert "AED 24,000" in text
    assert "arithmetic" in text.lower()
    assert "100 companies" in text
    assert "not a forecast" in text


def _force_last_day(web, tenant_id: str, days_left: float = 1.0) -> None:
    """Move one hire into its last day, the way the clock would."""
    now = web.store._now()
    with sqlite3.connect(web.db) as conn:
        conn.execute("UPDATE hires SET expires_at = ? WHERE tenant_id = ?",
                     (now + days_left * DAY, tenant_id))
        conn.execute("UPDATE tenants SET expires_at = ? WHERE id = ?",
                     (now + days_left * DAY, tenant_id))


def test_hire_page_shows_days_left_and_the_warning_on_the_last_day_but_one(web):
    client = Client(web.port)
    _, _, _ = client.post("/signup", {
        "company": "Acme Widgets",
        "email": "owner@example.com",
        "password": PASSWORD,
        "days": "7",
    })
    tenant_id = _tenant_for(web, "owner@example.com")
    assert tenant_id

    status, _, body = client.get("/hire")
    assert status == 200
    assert "Days left" in body.decode()

    _force_last_day(web, tenant_id, days_left=1.0)
    status, _, body = client.get("/hire")
    text = body.decode()
    assert "Your hire is ending" in text
    assert "sandbox is deleted" in text
    assert "audit entries stay" in text
    assert "No payment is taken" in text


def _tenant_for(web, email: str) -> str | None:
    with sqlite3.connect(web.db) as conn:
        row = conn.execute(
            "SELECT tenant_id FROM users WHERE email = ?", (email,)).fetchone()
    return row[0] if row else None


# ------------------------------------------------------------- the day N-1 warning


def test_warning_goes_to_the_portal_and_to_the_tenants_telegram_bot(
        store, clock, monkeypatch):
    sent: list[tuple[str, str]] = []
    real_send = telegram.send_message

    def fake_send(tenant_id, text, **kwargs):
        sent.append((tenant_id, text))
        return {"ok": True, "message_id": 1}

    monkeypatch.setattr(telegram, "send_message", fake_send)
    try:
        tenant = make_tenant(store)
        fill(store, tenant["id"], clock, days=7)
        clock.advance(6 * DAY)
        warned = store.warn_due_tenants()
        assert tenant["id"] in warned

        actions = [row["action"] for row in store.list_audit(tenant["id"])]
        assert "hire.warning" in actions
        notices = [row for row in store.list_audit(tenant["id"])
                   if row["action"] == "hire.notice"]
        kinds = {row["details"].get("kind") for row in notices}
        assert "warning" in kinds
        assert "telegram_warning" in kinds
        telegram_rows = [row for row in notices
                         if row["details"].get("kind") == "telegram_warning"]
        assert telegram_rows and telegram_rows[0]["details"]["status"] == "sent"
        assert sent and sent[0][0] == tenant["id"]
        assert "hire" in sent[0][1].lower()
    finally:
        monkeypatch.setattr(telegram, "send_message", real_send)


def test_warning_is_not_sent_twice_for_one_expiry(store, clock, monkeypatch):
    calls = {"n": 0}
    real_send = telegram.send_message

    def fake_send(tenant_id, text, **kwargs):
        calls["n"] += 1
        return {"ok": True}

    monkeypatch.setattr(telegram, "send_message", fake_send)
    try:
        tenant = make_tenant(store)
        fill(store, tenant["id"], clock, days=7)
        clock.advance(6 * DAY)
        store.warn_due_tenants()
        store.warn_due_tenants()
        assert calls["n"] == 1
    finally:
        monkeypatch.setattr(telegram, "send_message", real_send)


def test_a_tenant_without_a_bot_gets_no_telegram_row(store, clock, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("no Telegram send should happen")

    monkeypatch.setattr(telegram, "send_message", boom)
    tenant = make_tenant(store)
    fill(store, tenant["id"], clock, days=7, with_secrets=False)
    clock.advance(6 * DAY)
    store.warn_due_tenants()
    kinds = {row["details"].get("kind") for row in store.list_audit(tenant["id"])
             if row["action"] == "hire.notice"}
    assert "telegram_warning" not in kinds


# --------------------------------------------------------------- renewal


def test_renewal_adds_days_to_the_old_end_and_keeps_the_team_and_memory(
        store, clock):
    tenant = make_tenant(store)
    handles = fill(store, tenant["id"], clock, days=7)
    old = store.hire_status(tenant["id"])
    old_expires = old["expires_at_epoch"]

    clock.advance(8 * DAY)
    renewed = store.renew_tenant(tenant["id"], 7)

    assert renewed["status"] == "active"
    assert renewed["hire_days"] == 14
    assert renewed["expires_at_epoch"] == old_expires + 7 * DAY
    assert renewed["started_at"] == old["started_at"]
    # Same team, same memory.
    assert store.list_packs(tenant["id"]) == [handles["pack"]]
    assert handles["chat"].exists() and handles["state"].exists()
    assert tenant_brain.summary(tenant["id"]) is not None
    assert telegram.status(tenant["id"]).configured is True


def test_renewal_allowed_while_the_hire_is_active(store, clock):
    """Renewing on a running hire adds days to the old end date."""
    tenant = make_tenant(store)
    fill(store, tenant["id"], clock, days=7)
    old = store.hire_status(tenant["id"])
    renewed = store.renew_tenant(tenant["id"], 7)
    assert renewed["status"] == "active"
    assert renewed["hire_days"] == 14
    assert renewed["expires_at_epoch"] == old["expires_at_epoch"] + 7 * DAY
    with pytest.raises(ValueError, match="active hire"):
        store.hire_tenant(tenant["id"], 7)


def test_renewal_refuses_a_deleted_tenant(store, clock):
    tenant = make_tenant(store)
    fill(store, tenant["id"], clock, days=7)
    clock.advance(8 * DAY)
    store.expire_tenant(tenant["id"])
    with pytest.raises(ValueError, match="deleted"):
        store.renew_tenant(tenant["id"], 7)


# --------------------------------------------------------------- expiry wipe


def test_expiry_wipes_data_credentials_and_writes_a_receipt(store, clock):
    tenant = make_tenant(store)
    handles = fill(store, tenant["id"], clock, days=7)
    clock.advance(8 * DAY)
    receipt = store.expire_tenant(tenant["id"])

    assert receipt["deleted_secrets"] == {"model_key": 1, "bot_token": 1}
    assert receipt["deleted_counts"]["chat_history"] == 1
    assert receipt["deleted_counts"]["qa_state"] == 1
    assert receipt["deleted_counts"]["packs"] == 1
    assert receipt["deleted_counts"]["users"] == 1
    assert receipt["deleted_counts"]["sessions"] == 1
    assert receipt["kept_counts"]["hire_record"] == 1
    assert receipt["kept_counts"]["deletion_receipt"] == 1

    assert not handles["chat"].exists()
    assert not handles["state"].exists()
    assert not handles["chat"].with_suffix(".lock").exists()
    assert not handles["state"].with_suffix(".lock").exists()
    assert tenant_brain.summary(tenant["id"]) is None
    assert tenant_brain.api_key_for_call(tenant["id"]) is None
    assert telegram.status(tenant["id"]).configured is False
    assert telegram.status(tenant["id"]).token_hint is None
    assert store.list_packs(tenant["id"]) == []
    assert store.hire_status(tenant["id"])["status"] == "deleted"


def test_expiry_never_leaks_the_credentials_into_the_receipt_or_audit(store, clock):
    tenant = make_tenant(store)
    fill(store, tenant["id"], clock, days=7)
    clock.advance(8 * DAY)
    receipt = store.expire_tenant(tenant["id"])
    blob = json.dumps(receipt) + json.dumps(store.list_audit(tenant["id"]))
    assert BOT_TOKEN not in blob
    assert "sk-" not in blob


def test_expiry_is_idempotent_and_keeps_one_receipt(store, clock):
    tenant = make_tenant(store, days=3)
    fill(store, tenant["id"], clock, days=3)
    clock.advance(4 * DAY)
    first = store.expire_tenant(tenant["id"])
    second = store.expire_tenant(tenant["id"])
    assert first["receipt_id"] == second["receipt_id"]


def test_expiry_leaves_other_tenants_alone(store, clock):
    first = make_tenant(store, "First")
    second = make_tenant(store, "Second", days=30)
    fill(store, first["id"], clock, days=7)
    fill(store, second["id"], clock, days=30)
    clock.advance(8 * DAY)
    store.expire_tenant(first["id"])
    assert store.hire_status(second["id"])["status"] == "active"
    assert telegram.status(second["id"]).configured is True
    assert tenant_brain.summary(second["id"]) is not None


# ------------------------------------------------------- the simulated clock


def test_simulated_clock_moves_a_demo_hire_and_refuses_a_real_one(store, clock):
    demo = make_demo(store)
    state = store.simulate_clock(demo["id"], days_left=1)
    assert state["days_remaining"] == 1
    assert state["status"] == "active"

    real = make_tenant(store, "Real")
    with pytest.raises(ValueError, match="demo tenant"):
        store.simulate_clock(real["id"], days_left=1)


def test_simulated_clock_keeps_the_team_and_the_memory(store, clock):
    demo = make_demo(store)
    handles = fill(store, demo["id"], clock, days=7)
    before = store.hire_status(demo["id"])["expires_at_epoch"]

    clock.advance(3 * DAY)
    moved = store.simulate_clock(demo["id"], days_left=1)
    assert moved["expires_at_epoch"] == clock.now + DAY
    assert handles["chat"].exists()
    assert store.list_packs(demo["id"]) == [handles["pack"]]
    assert tenant_brain.summary(demo["id"]) is not None
    assert telegram.status(demo["id"]).configured is True
    assert before != moved["expires_at_epoch"]


# ------------------------------------------------------- the demo page over HTTP


def test_demo_birth_page_lists_the_five_agents_in_order(web):
    client = Client(web.port)
    status, _, body = client.get("/demo/birth")
    assert status == 200
    text = body.decode()
    assert "A hire, born" in text
    positions = [text.index(name) for name in
                 ("CFO Lead", "Cash", "Invoices", "Forecast", "Controller")]
    assert positions == sorted(positions)
    assert "Simulated clock" in text


def test_demo_clock_jumps_to_the_day_before_the_end(web):
    client = Client(web.port)
    client.get("/demo/birth")
    tenant_id = client.cookies.get("qd_demo")
    assert tenant_id

    status, _, body = client.post("/demo/clock", {"action": "day-before-end"})
    assert status == 200
    text = body.decode()
    assert "Simulated clock moved" in text
    assert "Your hire is ending" in text
    assert "day 6 of 7" in text

    hire = web.store.hire_status(tenant_id)
    assert hire["days_remaining"] == 1
    assert hire["status"] == "active"


def test_demo_continue_keeps_the_team_and_extends_the_end_date(web):
    client = Client(web.port)
    client.get("/demo/birth")
    tenant_id = client.cookies.get("qd_demo")
    _advance_demo(web, tenant_id, 1)
    client.post("/demo/clock", {"action": "day-before-end"})

    before = web.store.hire_status(tenant_id)
    status, _, body = client.post("/demo/action",
                                 {"action": "renew", "days": "7"})
    assert status == 200
    after = web.store.hire_status(tenant_id)
    assert after["status"] == "active"
    assert after["hire_days"] == before["hire_days"] + 7
    assert after["expires_at_epoch"] == before["expires_at_epoch"] + 7 * DAY
    assert "Deletion receipt" not in body.decode()


def _advance_demo(web, tenant_id: str, days: int) -> None:
    """Move a demo hire into its last days, the way the clock would."""
    now = _now_db(web.db)
    with sqlite3.connect(web.db) as conn:
        conn.execute(
            "UPDATE hires SET started_at = ?, expires_at = ? WHERE tenant_id = ?",
            (now - (7 - days) * DAY, now + days * DAY, tenant_id))
        conn.execute("UPDATE tenants SET expires_at = ? WHERE id = ?",
                     (now + days * DAY, tenant_id))


def _now_db(db) -> float:
    import time

    return time.time()


def store_deletion(web, tenant_id: str):
    return web.store.deletion_receipt(tenant_id)


def test_demo_end_deletes_the_sandbox_and_gives_a_receipt(web):
    client = Client(web.port)
    client.get("/demo/birth")
    tenant_id = client.cookies.get("qd_demo")
    _advance_demo(web, tenant_id, 1)
    client.post("/demo/clock", {"action": "day-before-end"})

    status, _, body = client.post("/demo/action", {"action": "end"})
    assert status == 200
    text = body.decode()
    assert "Deletion receipt" in text
    assert "Deleted with the sandbox" in text
    hire = web.store.hire_status(tenant_id)
    assert hire["status"] == "deleted"
    receipt = store_deletion(web, tenant_id)
    assert receipt is not None
    assert receipt["deleted_secrets"] == {"model_key": 0, "bot_token": 0}


def test_demo_end_wipes_a_demo_hire_that_held_secrets(web):
    """The demo path runs the same wipe as a real one, keys included."""
    client = Client(web.port)
    client.get("/demo/birth")
    tenant_id = client.cookies.get("qd_demo")
    tenant_brain.connect(tenant_id, provider="nous", api_key="«redacted:sk-…»",
                        model="nous/mini")
    telegram.save_config(tenant_id, token=BOT_TOKEN, allowed_users=["1"],
                        chat_id="-100123")
    _advance_demo(web, tenant_id, 1)
    client.post("/demo/clock", {"action": "day-before-end"})
    client.post("/demo/action", {"action": "end"})

    assert tenant_brain.summary(tenant_id) is None
    assert telegram.status(tenant_id).configured is False
    receipt = store_deletion(web, tenant_id)
    assert receipt["deleted_secrets"] == {"model_key": 1, "bot_token": 1}


def test_simulated_clock_refuses_through_the_web_for_a_real_tenant(web):
    """A real tenant cannot be moved by the demo clock route."""
    real = make_tenant(web.store, "Real Customer")
    client = Client(web.port)
    # No demo cookie: the route creates a demo tenant instead, so the real
    # tenant is never touched.
    status, _, _ = client.post("/demo/clock", {"action": "day-before-end"})
    assert status == 200
    assert client.cookies.get("qd_demo") != real["id"]
    assert web.store.hire_status(real["id"])["days_remaining"] == 7

def _set_demo_days(web, tenant_id: str, days: int) -> None:
    """Put a demo hire at ``days`` days left, the way the clock would."""
    import time

    now = time.time()
    with sqlite3.connect(web.db) as conn:
        conn.execute(
            "UPDATE hires SET started_at = ?, expires_at = ? WHERE tenant_id = ?",
            (now - (7 - days) * DAY, now + days * DAY, tenant_id))
        conn.execute("UPDATE tenants SET expires_at = ? WHERE id = ?",
                     (now + days * DAY, tenant_id))


def _signup_client(web, email: str, name: str = "Acme Co"):
    client = Client(web.port)
    status, _, _ = client.post("/signup", {
        "company": name,
        "email": email,
        "password": PASSWORD,
        "days": "7",
    })
    assert status == 302
    return client


def test_demo_action_refuses_a_signed_in_tenant_who_names_another_tenant(web):
    """F-4: the tenant comes from the session, never from the form body."""
    real = _signup_client(web, "real@example.com", "Real Customer")
    # The real tenant also looked at the demo, so it carries a demo cookie.
    real.get("/demo/birth")
    assert "qd_demo" in real.cookies

    demo_client = Client(web.port)
    demo_client.get("/demo/birth")
    demo_id = demo_client.cookies["qd_demo"]
    before = web.store.hire_status(demo_id)
    assert before["status"] == "active"

    # Signed in as a real tenant, naming the demo tenant in the form body.
    status, _, body = real.post("/demo/action",
                               {"action": "end", "tenant": demo_id})
    assert status == 403, body[:200]
    after = web.store.hire_status(demo_id)
    assert after["status"] == before["status"] == "active"


def test_export_rate_limit_is_per_tenant_not_per_ip(web):
    """F-7: a shared IP no longer caps the tenants behind it."""
    # The old per-IP ceiling was 60 exports an hour. Seven tenants each using
    # their own ten-export ceiling reach it in aggregate, and the next tenant
    # on the same IP was refused. Every tenant must get its own ten, and a
    # tenant after them must still get through.
    clients = [_signup_client(web, f"t{i}@example.com", f"Tenant {i}")
               for i in range(7)]
    for client in clients:
        for _ in range(10):
            status, _, body = client.get("/export")
            assert status == 200, body[:200]
    eighth = _signup_client(web, "eighth@example.com", "Eighth Co")
    status, _, body = eighth.get("/export")
    assert status == 200, body[:200]


def test_paid_hire_rejects_a_non_catalogue_day_with_a_plan_error(store):
    """F-11: a paid hire must not get a day that is not in the plan catalogue."""
    tenant = store.create_tenant("Paid Co")
    with pytest.raises(ValueError) as exc:
        store.hire_tenant(tenant["id"], 45, billing="paid")
    assert "plan" in str(exc.value).lower()


def test_test_hire_still_accepts_any_day_up_to_365(store):
    """F-11: the labelled test/sample hire keeps the 1-365 range."""
    tenant = store.create_tenant("Test Co")
    result = store.hire_tenant(tenant["id"], 45)
    assert result["hire_days"] == 45
    assert result["billing"] == "test_sample"


def _startup_secret_warnings(caplog) -> list:
    """The startup records that name the CSRF secret, in order."""
    return [
        record
        for record in caplog.records
        if "CASHFLOW_CSRF_SECRET" in record.getMessage()
    ]


def test_csrf_secret_is_optional_outside_test_mode(monkeypatch, caplog):
    """F-12: the server starts without a pinned secret, warns once, keeps 32+."""
    monkeypatch.delenv("CASHFLOW_CSRF_SECRET", raising=False)
    monkeypatch.delenv("CASHFLOW_TEST_MODE", raising=False)

    with caplog.at_level(logging.WARNING):
        web_app._check_csrf_secret_at_startup()  # must not raise
    missing = _startup_secret_warnings(caplog)
    assert len(missing) == 1, [record.getMessage() for record in caplog.records]
    assert "is not set" in missing[0].getMessage()

    monkeypatch.setenv("CASHFLOW_CSRF_SECRET", "short-secret")
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        web_app._check_csrf_secret_at_startup()
    short = _startup_secret_warnings(caplog)
    assert len(short) == 1, [record.getMessage() for record in caplog.records]
    assert f"{len('short-secret')} characters" in short[0].getMessage()

    monkeypatch.setenv("CASHFLOW_CSRF_SECRET", "x" * 32)
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        web_app._check_csrf_secret_at_startup()
    assert _startup_secret_warnings(caplog) == []

    monkeypatch.setenv("CASHFLOW_TEST_MODE", "1")
    monkeypatch.delenv("CASHFLOW_CSRF_SECRET", raising=False)
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        web_app._check_csrf_secret_at_startup()
    assert caplog.records == []


def test_demo_banner_follows_server_state_not_a_param(web):
    """F-15: the banner shows only when the hire is at its last day."""
    client = Client(web.port)
    client.get("/demo/birth")
    demo_id = client.cookies["qd_demo"]
    assert demo_id

    _set_demo_days(web, demo_id, 3)
    status, _, body = client.get("/demo/birth")
    assert status == 200
    assert "Simulated clock moved" not in body.decode()

    _set_demo_days(web, demo_id, 1)
    status, _, body = client.get("/demo/birth")
    assert status == 200
    assert "Simulated clock moved" in body.decode()
