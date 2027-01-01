"""Lane F core: the plan catalogue, renewal and the expiry wipe.

The catalogue is the ruled price list and nothing here moves money. Renewal
adds days to the old end date and keeps the team and the memory. Expiry
wipes the tenant's data, its model key and its Telegram credentials, and
writes a receipt that proves the cleanup.

Every test uses a fake clock and throwaway stores, including the brain and
Telegram stores, so nothing reads or writes a real tenant's data.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cashflow import plans, telegram, tenant_brain  # noqa: E402
from cashflow.tenancy import TenantStore  # noqa: E402

T0 = 1_800_000_000.0  # fixed epoch; the fake clock advances from here
DAY = 86400.0
PASSWORD = "tenant-password-123"
BOT_TOKEN = "123456789:" + "B" * 40
MODEL_KEY = "sk-test-1234567890"


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture(autouse=True)
def secret_dirs(tmp_path, monkeypatch):
    """Point the brain, Telegram and chat stores at this test's files."""
    brain_dir = tmp_path / "brain"
    telegram_db = tmp_path / "telegram.sqlite"
    monkeypatch.setenv("QAFLOOR_BRAIN_DATA_DIR", str(brain_dir))
    monkeypatch.setenv("QAFLOOR_TELEGRAM_DB", str(telegram_db))
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp_state.json"))
    # The brain module caches its Fernet cipher. A new test directory needs a
    # fresh cipher, or the previous test's key would not decrypt these rows.
    monkeypatch.setattr(tenant_brain, "_fernet", None)
    return brain_dir, telegram_db, tmp_path / "mcp_state.json"


@pytest.fixture()
def store(clock):
    s = TenantStore(":memory:", clock=clock)
    yield s
    s.close()


def make_tenant(store, name="Acme", quota=20, ttl_days=30):
    return store.create_tenant(name, daily_qa_quota=quota, ttl_days=ttl_days)


def join(store, tenant_id, email="owner@example.com", role="owner"):
    invite = store.invite_user(tenant_id, email, role)
    return store.accept_invite(invite["token"], password=PASSWORD)


def fill(store, tenant_id, clock, days=7, with_secrets=True):
    """A live hire with a user, a pack, a chat, memory and (optionally) secrets.

    Returns the handles the wipe tests assert on.
    """
    from cashflow import mcp_server, qa_chat

    store.hire_tenant(tenant_id, days)
    member = join(store, tenant_id)
    pack = store.create_pack(tenant_id, "monthly pack", {"revenue": 1000})
    store.record_approval(tenant_id, member["session_token"],
                          decision="approved", note="checked")
    store.consume_quota(tenant_id)

    chat_path = qa_chat.resolve_chat_path(f"tenant-{tenant_id}")
    state_path = mcp_server.resolve_state_path(f"tenant-{tenant_id}")
    chat_path.write_text(json.dumps({"messages": [{"text": "hello"}]}),
                        encoding="utf-8")
    state_path.write_text(json.dumps({"memory": {"payday": 25}}),
                         encoding="utf-8")
    # The writers leave a lock file beside the data; the wipe must take it too.
    chat_path.with_suffix(chat_path.suffix + ".lock").write_text("", encoding="utf-8")
    state_path.with_suffix(state_path.suffix + ".lock").write_text("", encoding="utf-8")

    handles = {
        "member": member, "pack": pack, "chat": chat_path, "state": state_path,
        "brain": None, "telegram": None,
    }
    if with_secrets:
        handles["brain"] = tenant_brain.connect(
            tenant_id, provider="nous", api_key=MODEL_KEY, model="nous/mini")
        handles["telegram"] = telegram.save_config(
            tenant_id, token=BOT_TOKEN, allowed_users=["123456"],
            chat_id="-100123")
    return handles


# ------------------------------------------------------------------ plans


def test_plan_catalogue_is_the_ruled_price_list():
    catalogue = plans.plan_catalogue()
    assert [(entry["days"], entry["price_aed"]) for entry in catalogue] == [
        (3, 24), (7, 56), (15, 120), (30, 240),
    ]
    assert [entry["days"] for entry in catalogue] == [3, 7, 15, 30]
    assert all(entry["daily_qa_questions"] == 20 for entry in catalogue)
    assert all(entry["price_aed"] > 0 for entry in catalogue)


def test_plan_lookup_and_rejection():
    assert plans.plan_for_days(7)["price_aed"] == 56
    assert plans.plan_for_days(30)["price_aed"] == 240
    assert plans.is_catalogue_plan(3) is True
    assert plans.is_catalogue_plan(8) is False
    with pytest.raises(ValueError):
        plans.plan_for_days(4)
    with pytest.raises(ValueError):
        plans.plan_for_days(True)


def test_new_tenants_get_the_ruled_daily_quota(store):
    assert make_tenant(store)["daily_qa_quota"] == 20


# --------------------------------------------------------------- renewal


def test_renewal_is_allowed_while_the_hire_is_active(store, clock, secret_dirs):
    """Renewal adds days to the old end date while the team is still running.

    This is the fix the finish order asked for: renewal refused while a hire
    was active, which made the last day but one unusable. The same team, the
    same files and the same memory carry on; only the end date moves.
    """
    tenant = make_tenant(store)
    handles = fill(store, tenant["id"], clock, days=7)
    old = store.hire_status(tenant["id"])
    old_expires = old["expires_at_epoch"]

    renewed = store.renew_tenant(tenant["id"], 7)

    assert renewed["status"] == "active"
    assert renewed["hire_days"] == 14
    assert renewed["expires_at_epoch"] == old_expires + 7 * DAY
    assert renewed["started_at"] == old["started_at"]
    assert store.list_packs(tenant["id"]) == [handles["pack"]]
    assert handles["chat"].exists() and handles["state"].exists()
    assert tenant_brain.summary(tenant["id"]) is not None


def test_renewal_adds_days_to_the_old_end_date_and_keeps_team_and_memory(
        store, clock, secret_dirs):
    tenant = make_tenant(store)
    handles = fill(store, tenant["id"], clock, days=7)
    old = store.hire_status(tenant["id"])
    old_expires = old["expires_at_epoch"]
    old_started = old["started_at"]

    clock.advance(8 * DAY)  # past the end date, before any sweep
    renewed = store.renew_tenant(tenant["id"], 7)

    assert renewed["status"] == "active"
    assert renewed["hire_days"] == 14
    assert renewed["expires_at_epoch"] == old_expires + 7 * DAY
    assert renewed["started_at"] == old_started  # same hire, not a new one
    assert renewed["billing"] == "test_sample"
    assert renewed["payment"] == "none"

    # The team and the memory are still there.
    assert store.list_packs(tenant["id"]) == [handles["pack"]]
    assert store.list_approvals(tenant["id"])
    exported = store.export_tenant(tenant["id"])
    assert any(user["email"] == "owner@example.com" for user in exported["users"])
    assert handles["chat"].exists()
    assert handles["state"].exists()
    assert tenant_brain.summary(tenant["id"]) is not None
    assert telegram.status(tenant["id"]).configured is True

    actions = [row["action"] for row in store.list_audit(tenant["id"])]
    assert "hire.renewed" in actions
    renewal = [row for row in store.list_audit(tenant["id"])
               if row["action"] == "hire.renewed"][0]
    details = renewal["details"]
    assert details["added_days"] == 7
    assert details["total_days"] == 14
    assert details["previous_expires_at"] == old["expires_at"]
    assert details["expires_at"] == renewed["expires_at"]

    # A further renewal while the hire is still running stacks onto the same
    # end date, it does not start a new hire or reset the team.
    again = store.renew_tenant(tenant["id"], 3)
    assert again["hire_days"] == 17
    assert again["expires_at_epoch"] == old_expires + 10 * DAY


def test_renewal_after_the_wipe_is_refused(store, clock):
    tenant = make_tenant(store)
    fill(store, tenant["id"], clock, days=3)
    clock.advance(4 * DAY)
    receipt = store.expire_tenant(tenant["id"])
    assert receipt["hire_days"] == 3
    with pytest.raises(ValueError, match="deleted"):
        store.renew_tenant(tenant["id"], 7)


def test_renewal_validates_its_input(store, clock):
    tenant = make_tenant(store)
    store.hire_tenant(tenant["id"], 3)
    clock.advance(4 * DAY)
    for bad in (0, -1, True, 2.5, "7"):
        with pytest.raises(ValueError):
            store.renew_tenant(tenant["id"], bad)
    # An invalid call must not move the end date.
    state = store.hire_status(tenant["id"])
    assert state["expires_at_epoch"] == T0 + 3 * DAY


# ------------------------------------------------------------ expiry wipe


def test_expiry_clears_model_key_and_bot_token_and_writes_a_receipt(
        store, clock, secret_dirs):
    tenant = make_tenant(store)
    handles = fill(store, tenant["id"], clock, days=3, with_secrets=True)
    brain_before = tenant_brain.summary(tenant["id"])
    telegram_before = telegram.status(tenant["id"])
    assert brain_before is not None and brain_before.connected is False
    assert telegram_before.configured is True

    clock.advance(4 * DAY)
    receipt = store.expire_tenant(tenant["id"])

    # The model key and the bot token are gone, not just hidden.
    assert tenant_brain.summary(tenant["id"]) is None
    assert tenant_brain.api_key_for_call(tenant["id"]) is None
    assert telegram.status(tenant["id"]).configured is False
    assert telegram.status(tenant["id"]).token_hint is None

    # The runtime files and their locks are gone.
    assert not handles["chat"].exists()
    assert not handles["chat"].with_suffix(
        handles["chat"].suffix + ".lock").exists()
    assert not handles["state"].exists()
    assert not handles["state"].with_suffix(
        handles["state"].suffix + ".lock").exists()

    # The data rows are gone; the audit and the receipt survive.
    assert store.list_packs(tenant["id"]) == []
    assert store.list_approvals(tenant["id"]) == []
    assert store.list_invites(tenant["id"]) == []
    assert store.quota_status(tenant["id"])["used"] == 0
    assert store.hire_status(tenant["id"])["status"] == "deleted"

    # The receipt proves the credential cleanup by count.
    assert receipt["deleted_secrets"] == {"model_key": 1, "bot_token": 1}
    assert receipt["deleted_counts"]["packs"] == 1
    assert receipt["deleted_counts"]["approvals"] == 1
    assert receipt["deleted_counts"]["users"] == 1
    assert receipt["deleted_counts"]["sessions"] == 1
    assert receipt["deleted_counts"]["quota_usage"] == 1
    assert receipt["deleted_counts"]["chat_history"] == 1
    assert receipt["deleted_counts"]["qa_state"] == 1
    assert receipt["kept_counts"]["audit_log_entries"] >= 4
    assert receipt["kept_counts"]["hire_record"] == 1
    assert receipt["kept_counts"]["deletion_receipt"] == 1
    assert receipt["billing"] == "test_sample"
    assert receipt["payment"] == "none"
    assert "amount" not in receipt and "gateway" not in receipt

    # The receipt and the audit carry counts, never the credentials themselves.
    assert BOT_TOKEN not in json.dumps(receipt)
    assert MODEL_KEY not in json.dumps(receipt)
    assert BOT_TOKEN not in json.dumps(store.list_audit(tenant["id"]))
    assert MODEL_KEY not in json.dumps(store.list_audit(tenant["id"]))

    # The audit carries the same cleanup counts.
    expired = [row for row in store.list_audit(tenant["id"])
               if row["action"] == "tenant.expired"][0]
    audit_details = expired["details"]
    assert audit_details["deleted_counts"]["model_key"] == 1
    assert audit_details["deleted_counts"]["bot_token"] == 1

    # The receipt is readable again and is the same one.
    again = store.deletion_receipt(tenant["id"])
    assert again is not None
    assert again["receipt_id"] == receipt["receipt_id"]
    assert again["deleted_secrets"] == receipt["deleted_secrets"]


def test_expiry_writes_zero_secret_counts_when_none_were_stored(
        store, clock, secret_dirs):
    tenant = make_tenant(store)
    fill(store, tenant["id"], clock, days=2, with_secrets=False)
    clock.advance(3 * DAY)
    receipt = store.expire_tenant(tenant["id"])
    assert receipt["deleted_secrets"] == {"model_key": 0, "bot_token": 0}
    assert receipt["deleted_counts"]["chat_history"] == 1
    assert receipt["deleted_counts"]["qa_state"] == 1


def test_expiry_leaves_every_other_tenant_alone(store, clock, secret_dirs):
    first = make_tenant(store, "First")
    second = make_tenant(store, "Second")
    fill(store, first["id"], clock, days=3, with_secrets=True)
    fill(store, second["id"], clock, days=10, with_secrets=True)
    second_brain_before = tenant_brain.summary(second["id"])
    second_tg_before = telegram.status(second["id"])

    clock.advance(4 * DAY)
    store.expire_tenant(first["id"])

    assert tenant_brain.summary(first["id"]) is None
    assert telegram.status(first["id"]).configured is False
    second_brain = tenant_brain.summary(second["id"])
    assert second_brain is not None
    assert second_brain.masked_key == second_brain_before.masked_key
    assert second_brain.model == second_brain_before.model
    assert second_brain.provider == second_brain_before.provider
    assert telegram.status(second["id"]).configured is True
    assert telegram.status(second["id"]).token_hint == second_tg_before.token_hint
    assert store.list_packs(second["id"]) != []
    assert store.hire_status(second["id"])["status"] == "active"


def test_expiry_is_idempotent_and_keeps_the_same_receipt(store, clock):
    tenant = make_tenant(store)
    fill(store, tenant["id"], clock, days=2, with_secrets=True)
    clock.advance(3 * DAY)
    first = store.expire_tenant(tenant["id"])
    second = store.expire_tenant(tenant["id"])
    assert first["receipt_id"] == second["receipt_id"]
    assert second["deleted_secrets"] == first["deleted_secrets"]