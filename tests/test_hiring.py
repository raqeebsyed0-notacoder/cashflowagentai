"""Qafloor P3: per-day hire, the day N-1 warning, expiry deletion with receipt.

Every test uses a fake clock and a throwaway store; no real sleeps. The
acceptance is exercised end to end at the store level: hire N days, warn on
day N-1, delete the sandbox on expiry with a receipt of deleted vs kept, keep
the audit trail, and leave every other tenant untouched.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cashflow import mcp_server, qa_chat  # noqa: E402
from cashflow.tenancy import (  # noqa: E402
    Expired,
    InvalidToken,
    TenantStore,
)

T0 = 1_800_000_000.0
DAY = 86400


class Clock:
    def __init__(self, start: float = T0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture()
def store(clock, tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    s = TenantStore(tmp_path / "tenants.db", clock=clock)
    yield s
    s.close()


def make_tenant(store, name="Acme", quota=5):
    return store.create_tenant(name, daily_qa_quota=quota, ttl_days=30)


def join(store, tenant_id, email="owner@example.com", role="owner"):
    invite = store.invite_user(tenant_id, email, role)
    return store.accept_invite(invite["token"], password="tenant-password-123")


def fill_sandbox(store, tenant_id, clock, email="owner@example.com"):
    """Give a tenant real rows in every table plus its runtime files."""
    member = join(store, tenant_id, email)
    pack = store.create_pack(tenant_id, "Pack with money",
                            {"amount": 1234567, "customer": "Acme"})
    store.record_approval(tenant_id, member["session_token"], pack_id=pack["id"],
                         decision="approved", note="approved for the test")
    store.consume_quota(tenant_id, 2, session_token=member["session_token"])
    chat_key = f"tenant-{tenant_id}"
    qa_chat.save_conversation(chat_key, {
        "session_key": chat_key,
        "csrf": "csrf-token",
        "created_at": "2026-01-01T00:00:00+00:00",
        "messages": [{"at": "2026-01-01T00:00:00+00:00", "role": "tenant",
                      "text": "private chat history"}],
    })
    state = mcp_server.load_state(chat_key)
    state["packs"]["pack-in-runtime"] = {
        "pack_id": "pack-in-runtime",
        "figures": {"action": {"cost": "AED 999.00"}},
    }
    mcp_server.save_state(state, chat_key)
    return member, pack


# --------------------------------------------------------------------- hire


def test_hire_n_days_sets_expiry_and_reuses_tenant_expiry(store, clock):
    tenant = make_tenant(store)

    hired = store.hire_tenant(tenant["id"], 5)

    assert hired["hire_days"] == 5
    assert hired["status"] == "active"
    assert hired["billing"] == "test_sample"
    assert hired["payment"] == "none"
    assert hired["notice"] is None
    # Start is "now", expiry is start + 5 days, and the tenant expiry moved.
    assert datetime_epoch(hired["expires_at"]) - clock.now == 5 * DAY
    assert datetime_epoch(store.get_tenant(tenant["id"])["expires_at"]) \
        == hired["expires_at_epoch"]
    # First day to day N: one day in, still inside; N days in, expired.
    clock.advance(DAY)
    assert store.hire_status(tenant["id"])["status"] == "active"
    clock.advance(4 * DAY)
    assert store.hire_status(tenant["id"])["status"] == "expired"


def datetime_epoch(iso: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(iso).timestamp()


def test_hire_validation_and_no_payment_path(store):
    tenant = make_tenant(store)
    for bad in (0, -1, True, 2.5, "3"):
        with pytest.raises(ValueError):
            store.hire_tenant(tenant["id"], bad)
    with pytest.raises(ValueError):
        store.hire_tenant(tenant["id"], 3, billing="invoice")
    with pytest.raises(ValueError):
        store.hire_tenant(tenant["id"], 3, billing="monthly")
    # No amount or charge is stored anywhere in the hire record.
    hired = store.hire_tenant(tenant["id"], 4)
    assert "amount" not in json.dumps(hired).lower()
    assert "charge" not in json.dumps(hired).lower()


def test_second_hire_on_active_tenant_refused(store, clock):
    tenant = make_tenant(store)
    store.hire_tenant(tenant["id"], 3)
    with pytest.raises(ValueError):
        store.hire_tenant(tenant["id"], 2)


# ------------------------------------------------------------------- warning


def test_day_n_minus_one_warns_and_day_n_minus_two_does_not(store, clock):
    tenant = make_tenant(store)
    store.hire_tenant(tenant["id"], 4)
    clock.advance(2 * DAY)  # day 3 of 4, two days left
    assert store.hire_notice(tenant["id"]) is None
    clock.advance(DAY)  # day 4 of 4, one day left: day N-1
    notice = store.hire_notice(tenant["id"])
    assert notice is not None
    assert "day 3 of 4" in notice
    assert "sandbox is deleted" in notice
    assert "audit entries stay" in notice
    assert "No payment is taken" in notice
    # The same text is what the status endpoint shows.
    assert store.hire_status(tenant["id"])["notice"] == notice


def test_one_day_hire_warns_at_start(store, clock):
    tenant = make_tenant(store)
    hired = store.hire_tenant(tenant["id"], 1)
    assert hired["hire_days"] == 1
    notice = store.hire_notice(tenant["id"])
    assert notice is not None
    assert "one-day hire" in notice
    assert "sandbox is deleted" in notice


def test_no_notice_without_a_hire(store, clock):
    tenant = make_tenant(store)
    assert store.hire_status(tenant["id"])["status"] == "none"
    assert store.hire_notice(tenant["id"]) is None


# -------------------------------------------------------------------- expiry


def test_expiry_deletes_sandbox_and_writes_receipt(store, clock):
    tenant = make_tenant(store)
    member, pack = fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 3)

    clock.advance(3 * DAY)
    receipt = store.expire_tenant(tenant["id"])

    # The receipt states what was deleted and what was kept.
    assert receipt["hire_days"] == 3
    assert receipt["billing"] == "test_sample"
    assert receipt["payment"] == "none"
    assert receipt["deleted_counts"]["packs"] == 1
    assert receipt["deleted_counts"]["approvals"] == 1
    assert receipt["deleted_counts"]["users"] == 1
    assert receipt["deleted_counts"]["sessions"] == 1
    assert receipt["deleted_counts"]["quota_usage"] == 1
    assert receipt["deleted_counts"]["chat_history"] == 1
    assert receipt["deleted_counts"]["qa_state"] == 1
    assert receipt["kept_counts"]["audit_log_entries"] >= 4
    assert receipt["kept_for_audit"] == ["audit_log"]

    # Sandbox data is gone; the audit trail survives.
    assert store.list_packs(tenant["id"]) == []
    assert store.list_approvals(tenant["id"]) == []
    # The tenant row stays only as the anchor for its audit and receipt.
    gone = store.get_tenant(tenant["id"])
    assert gone["deleted_at"] is not None
    assert gone["status"] == "disabled"
    assert store.get_pack(tenant["id"], pack["id"]) is None
    actions = [entry["action"] for entry in store.list_audit(tenant["id"])]
    assert "hire.started" in actions
    assert "tenant.expired" in actions
    assert "deletion.receipt" in actions
    assert len(store.list_audit(tenant["id"])) == receipt["kept_counts"]["audit_log_entries"]

    # The receipt is readable again after the fact and is the same one.
    again = store.deletion_receipt(tenant["id"])
    assert again["receipt_id"] == receipt["receipt_id"]
    assert again["deleted_at"] == receipt["deleted_at"]

    # A deleted tenant cannot log in or use the bridge.
    with pytest.raises((InvalidToken, Expired)):
        store.authorize(member["session_token"], tenant["id"])
    assert store.hire_status(tenant["id"])["status"] == "deleted"
    assert store.hire_notice(tenant["id"]) is None


def test_receipt_contains_no_financial_content(store, clock):
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 2)
    clock.advance(2 * DAY)
    receipt = store.expire_tenant(tenant["id"])

    blob = json.dumps(receipt).lower()
    assert "1234567" not in blob
    assert "aed 999.00" not in blob
    assert "pack with money" not in blob
    assert "private chat history" not in blob
    # Only counts and the audit-only exception are kept.
    assert set(receipt["deleted_counts"]) <= {
        "users", "invites", "sessions", "quota_usage", "packs", "approvals",
        "system_flags", "chat_history", "qa_state",
    }


def test_expiry_is_idempotent_and_refuses_before_deadline(store, clock):
    tenant = make_tenant(store)
    store.hire_tenant(tenant["id"], 2)
    with pytest.raises(ValueError):
        store.expire_tenant(tenant["id"])
    clock.advance(2 * DAY)
    first = store.expire_tenant(tenant["id"])
    second = store.expire_tenant(tenant["id"])
    assert first["receipt_id"] == second["receipt_id"]
    assert len(store.list_audit(tenant["id"])) == second["kept_counts"]["audit_log_entries"]


def test_expire_due_tenants_only_touches_due_ones(store, clock):
    due = make_tenant(store, "Due")
    later = make_tenant(store, "Later")
    fill_sandbox(store, due["id"], clock)
    fill_sandbox(store, later["id"], clock)
    store.hire_tenant(due["id"], 1)
    store.hire_tenant(later["id"], 5)

    clock.advance(1 * DAY)
    receipts = store.expire_due_tenants()
    assert [r["tenant_id"] for r in receipts] == [due["id"]]
    assert store.deletion_receipt(due["id"]) is not None
    assert store.deletion_receipt(later["id"]) is None
    # The later tenant's sandbox is intact and usable.
    assert store.list_packs(later["id"])
    member = join(store, later["id"], "later@example.com")
    store.authorize(member["session_token"], later["id"])


def test_deleted_tenant_does_not_touch_other_tenants(store, clock):
    a = make_tenant(store, "A")
    b = make_tenant(store, "B")
    a_member, _ = fill_sandbox(store, a["id"], clock, email="a@example.com")
    fill_sandbox(store, b["id"], clock, email="b@example.com")
    store.hire_tenant(a["id"], 2)
    store.hire_tenant(b["id"], 30)
    b_member = join(store, b["id"], "b2@example.com")

    clock.advance(2 * DAY)
    receipt = store.expire_tenant(a["id"])

    assert receipt["tenant_id"] == a["id"]
    # B's pack, session, audit and hire all survive untouched.
    assert store.list_packs(b["id"])
    assert store.list_audit(b["id"])
    assert store.hire_status(b["id"])["status"] == "active"
    # A fresh session for B: the old one fell outside its 12 hour TTL.
    b_fresh = store.create_session(b["id"], b_member["user_id"], ttl_hours=1000)
    store.authorize(b_fresh["session_token"], b["id"])
    # A is gone; B's receipt does not exist.
    assert store.deletion_receipt(a["id"]) is not None
    assert store.deletion_receipt(b["id"]) is None
    # The old session is gone, and the tenant row itself refuses use.
    with pytest.raises((InvalidToken, Expired)):
        store.authorize(a_member["session_token"], a["id"])
    with pytest.raises(Expired):
        store.consume_quota(a["id"])


def test_receipt_survives_reopen(tmp_path, clock):
    db = tmp_path / "tenants.db"
    store = TenantStore(db, clock=clock)
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 1)
    clock.advance(DAY)
    receipt = store.expire_tenant(tenant["id"])
    store.close()

    reopened = TenantStore(db, clock=clock)
    try:
        assert reopened.deletion_receipt(tenant["id"])["receipt_id"] == receipt["receipt_id"]
        assert len(reopened.list_audit(tenant["id"])) == receipt["kept_counts"]["audit_log_entries"]
        assert reopened.list_packs(tenant["id"]) == []
    finally:
        reopened.close()