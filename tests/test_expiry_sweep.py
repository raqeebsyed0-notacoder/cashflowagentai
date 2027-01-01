"""Qafloor P8: the automatic expiry sweep.

The scheduler is a plain object with ``tick()``; tests drive it with a fake
clock and a throwaway store, so no test sleeps. The loop and the real thread
are tested with an injected wait that stops after the first tick.

Pinned:
* a due tenant is deleted by the scheduler itself, with no GET /hire and a
  receipt written;
* a tenant whose hire has not expired is left completely alone;
* the day N-1 warning is recorded in the audit once, not once per tick;
* a second tick after a deletion writes nothing;
* the loop repeats and stops, and the started thread ticks and exits;
* QAFLOOR_SWEEP_SECONDS is read with a logged fallback.
"""

from __future__ import annotations

import logging
import threading
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cashflow.expiry_sweep import (  # noqa: E402
    ExpirySweep,
    interval_from_env,
    start_sweep_thread,
)
from cashflow.tenancy import TenantStore  # noqa: E402

T0 = 1_800_000_000.0
DAY = 86400


class Clock:
    def __init__(self, start: float = T0) -> None:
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
    from cashflow import mcp_server, qa_chat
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


def _audit_actions(store, tenant_id):
    return [entry["action"] for entry in store.list_audit(tenant_id)]


# --------------------------------------------------------------- deletion


def test_tick_deletes_due_tenant_without_any_visit(store, clock):
    due = make_tenant(store, "Due")
    later = make_tenant(store, "Later")
    due_member, _ = fill_sandbox(store, due["id"], clock)
    later_member, _ = fill_sandbox(store, later["id"], clock)
    store.hire_tenant(due["id"], 1)
    store.hire_tenant(later["id"], 30)
    # Long-lived sessions: the default 12h TTL would expire on the fake clock
    # before the sweep runs and hide the result.
    due_session = store.create_session(due["id"], due_member["user_id"], ttl_hours=1000)
    later_session = store.create_session(later["id"], later_member["user_id"],
                                       ttl_hours=1000)

    clock.advance(DAY + 1)  # the due hire is past; the other is not

    report = ExpirySweep(store, interval=300).tick()

    assert report.ok, report.errors
    assert report.deleted == [due["id"]]
    # The receipt exists and states the deletion.
    receipt = store.deletion_receipt(due["id"])
    assert receipt is not None
    assert receipt["deleted_counts"]["packs"] == 1
    assert receipt["deleted_counts"]["chat_history"] == 1
    assert receipt["deleted_counts"]["qa_state"] == 1
    # Sandbox rows and files are gone; the audit and hire record survive.
    assert store.list_packs(due["id"]) == []
    assert store.list_approvals(due["id"]) == []
    assert store.get_tenant(due["id"])["deleted_at"] is not None
    actions = _audit_actions(store, due["id"])
    assert "tenant.expired" in actions
    assert "deletion.receipt" in actions
    # The other tenant is untouched: rows, files, session and hire.
    assert store.list_packs(later["id"])
    assert store.hire_status(later["id"])["status"] == "active"
    assert store.deletion_receipt(later["id"]) is None
    store.authorize(later_session["session_token"], later["id"])
    # The expired tenant's old session no longer works.
    with pytest.raises(Exception):
        store.authorize(due_session["session_token"], due["id"])


def test_tick_twice_deletes_nothing_more(store, clock):
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 1)
    clock.advance(DAY + 1)

    first = ExpirySweep(store, interval=300).tick()
    after_first = len(store.list_audit(tenant["id"]))
    receipt = store.deletion_receipt(tenant["id"])
    assert first.deleted == [tenant["id"]]
    receipt_id = receipt["receipt_id"]

    second = ExpirySweep(store, interval=300).tick()

    assert first.ok and second.ok
    assert second.deleted == []
    assert second.warned == []
    assert len(store.list_audit(tenant["id"])) == after_first
    assert store.deletion_receipt(tenant["id"])["receipt_id"] == receipt_id


# ---------------------------------------------------------------- warning


def test_day_before_warning_is_recorded_once(store, clock):
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 3)
    clock.advance(2 * DAY)  # day N-1: one day left

    sweep = ExpirySweep(store, interval=300)
    first = sweep.tick()
    assert first.ok
    assert first.warned == [tenant["id"]]
    assert first.deleted == []
    entries = [e for e in store.list_audit(tenant["id"])
               if e["action"] == "hire.warning"]
    assert len(entries) == 1
    assert "day 2 of 3" in entries[0]["details"]["notice"]
    assert entries[0]["details"]["expires_at"] is not None

    # A second tick in the same window must not add a second warning.
    second = sweep.tick()
    assert second.warned == []
    assert second.deleted == []
    assert len([e for e in store.list_audit(tenant["id"])
               if e["action"] == "hire.warning"]) == 1

    # The window closing deletes it, and the warning is still in the audit.
    clock.advance(DAY)
    third = sweep.tick()
    assert third.deleted == [tenant["id"]]
    assert "hire.warning" in _audit_actions(store, tenant["id"])


def test_no_warning_outside_the_last_day(store, clock):
    tenant = make_tenant(store)
    store.hire_tenant(tenant["id"], 5)
    clock.advance(2 * DAY)  # three days left
    report = ExpirySweep(store, interval=300).tick()
    assert report.warned == []
    assert "hire.warning" not in _audit_actions(store, tenant["id"])


# ------------------------------------------------------------------- loop


def test_loop_repeats_with_the_fake_clock_and_stops(store, clock):
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 2)

    stop = threading.Event()
    waits = {"n": 0}

    def fake_wait(seconds: float) -> bool:
        clock.advance(seconds)
        waits["n"] += 1
        return waits["n"] >= 3

    ExpirySweep(store, interval=DAY).run_forever(stop, wait=fake_wait)

    assert waits["n"] == 3, "the loop must tick again after the first pass"
    assert store.deletion_receipt(tenant["id"]) is not None
    actions = _audit_actions(store, tenant["id"])
    assert "hire.warning" in actions, "the second tick must warn on day N-1"
    assert "tenant.expired" in actions, "the third tick must delete"


def test_started_thread_ticks_and_stops(store, clock):
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 1)
    clock.advance(DAY + 1)

    thread, stop = start_sweep_thread(store, interval=3600,
                                      wait=lambda seconds: True)
    try:
        thread.join(timeout=5)
        assert not thread.is_alive(), "the sweep thread must exit when it is told to"
        assert store.deletion_receipt(tenant["id"]) is not None
        assert store.list_packs(tenant["id"]) == []
    finally:
        stop.set()


# ------------------------------------------------------------------ env


def test_interval_from_env(monkeypatch):
    monkeypatch.delenv("QAFLOOR_SWEEP_SECONDS", raising=False)
    assert interval_from_env() == 300.0

    monkeypatch.setenv("QAFLOOR_SWEEP_SECONDS", "120")
    assert interval_from_env() == 120.0

    monkeypatch.setenv("QAFLOOR_SWEEP_SECONDS", "2.5")
    assert interval_from_env() == 2.5

    monkeypatch.setenv("QAFLOOR_SWEEP_SECONDS", "0")
    assert interval_from_env() == 300.0

    monkeypatch.setenv("QAFLOOR_SWEEP_SECONDS", "not-a-number")
    assert interval_from_env() == 300.0


def test_interval_from_env_warns_on_a_bad_value(monkeypatch, caplog):
    monkeypatch.setenv("QAFLOOR_SWEEP_SECONDS", "soon")
    with caplog.at_level(logging.WARNING, logger="qafloor.expiry_sweep"):
        assert interval_from_env() == 300.0
    assert "not a number" in caplog.text