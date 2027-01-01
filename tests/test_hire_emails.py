"""Qafloor P10: the day N-1 warning and the expiry receipt by email.

The sender is an injected fake SMTP (no network, no real mail, no spend). The
tests pin: the two messages' text, one send per notice, the skipped path when
SMTP or a contact is missing, a failed send being retried, and no credential
in logs, audit or messages.
"""

from __future__ import annotations

import json
import logging
import smtplib
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cashflow.expiry_sweep import ExpirySweep  # noqa: E402
from cashflow.notify import (  # noqa: E402
    HireNotifier,
    build_expiry_receipt,
    build_hire_warning,
)
from cashflow.tenancy import TenantStore  # noqa: E402

T0 = 1_800_000_000.0
DAY = 86400

SMTP_ENV = {
    "QAFLOOR_SMTP_HOST": "smtp.example.test",
    "QAFLOOR_SMTP_PORT": "2525",
    "QAFLOOR_SMTP_USER": "mailer",
    "QAFLOOR_SMTP_PASS": "s3cret-pass",
    "QAFLOOR_MAIL_FROM": "qafloor@example.test",
    "QAFLOOR_SMTP_TLS": "0",
}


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
def make_store(clock, tmp_path, monkeypatch):
    """A store with an optional notifier, on a throwaway file and clock."""
    created = []

    def _make(notifier_=None):
        monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
        monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
        store = TenantStore(tmp_path / "tenants.db", clock=clock,
                           notifier=notifier_)
        created.append(store)
        return store

    yield _make
    for store in created:
        store.close()


def make_tenant(store, name="Acme", quota=5):
    return store.create_tenant(name, daily_qa_quota=quota, ttl_days=30)


def join(store, tenant_id, email="owner@example.com", role="owner"):
    invite = store.invite_user(tenant_id, email, role)
    return store.accept_invite(invite["token"], password="tenant-password-123")


def fill_sandbox(store, tenant_id, clock):
    """Real rows in every table plus the tenant's runtime files."""
    member = join(store, tenant_id)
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


class FakeSMTP:
    """One connection to the capture; used as a context manager."""

    def __init__(self, capture, host, port, timeout=None) -> None:
        self.capture = capture
        self.host = host
        self.port = port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.capture.starttls = True

    def login(self, username, password):
        self.capture.logins.append((username, password))

    def send_message(self, message):
        if self.capture.fail:
            raise smtplib.SMTPException("capture refused")
        self.capture.messages.append({
            "from": message["From"],
            "to": message["To"],
            "subject": message["Subject"],
            "body": message.get_content(),
        })


class Capture:
    """A fake SMTP server that records what would have been sent."""

    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.logins: list[tuple[str, str]] = []
        self.fail = False
        self.starttls = False

    def factory(self, host, port, timeout=None):
        return FakeSMTP(self, host, port, timeout)


def notifier(capture: Capture, environ=None):
    # None means the production environment; an explicit mapping (including an
    # empty one) replaces it, so an empty mapping really means "no SMTP".
    return HireNotifier(environ=dict(SMTP_ENV if environ is None else environ),
                        smtp_factory=capture.factory)


def notice_actions(store, tenant_id, action):
    return [entry for entry in store.list_audit(tenant_id)
            if entry["action"] == action]


# --------------------------------------------------------------------- text


def test_warning_message_states_deletion_and_savings():
    subject, body = build_hire_warning(
        notice_text="This one-day hire ends at 2026-01-02T00:00:00+00:00. "
        "At expiry the sandbox is deleted (tenant state, chat history, packs "
        "and sessions) and a deletion receipt is kept. Your audit entries "
        "stay. No payment is taken.",
        expires_at="2026-01-02T00:00:00+00:00",
    )
    assert "ends tomorrow" in subject
    assert "sandbox deleted at expiry" in subject
    assert "ends tomorrow, at 2026-01-02T00:00:00+00:00" in body
    assert "sandbox is deleted" in body
    assert "Your audit entries stay" in body
    assert "save or download it before then" in body
    assert "no automatic export" in body
    assert "No payment" in body
    # No finance figures and no credentials in the copy.
    assert "AED" not in body and "SAR" not in body
    assert "s3cret-pass" not in body


def test_receipt_message_counts_deletion_and_kept_audit():
    receipt = {
        "receipt_id": "rcpt_abc123",
        "hire_days": 3,
        "expires_at": "2026-01-05T00:00:00+00:00",
        "deleted_at": "2026-01-05T00:00:04+00:00",
        "deleted_counts": {
            "chat_history": 1, "qa_state": 1, "users": 1, "invites": 2,
            "sessions": 3, "quota_usage": 4, "packs": 5, "approvals": 6,
            "system_flags": 7,
        },
        "kept_counts": {"audit_log_entries": 42, "hire_record": 1,
                        "deletion_receipt": 1},
    }
    subject, body = build_expiry_receipt(receipt=receipt)
    assert "rcpt_abc123" in subject
    assert "Deleted with the sandbox:" in body
    assert "- chat history files: 1" in body
    assert "- user accounts: 1" in body
    assert "- packs: 5" in body
    assert "- approvals: 6" in body
    assert "Kept for audit:" in body
    assert "- 42 audit log entries" in body
    assert "- the hire record" in body
    assert "- this deletion receipt" in body
    assert "The audit trail survives; the finance data does not" in body
    assert "No payment was taken" in body
    # Counts only: no amounts, no finance figures.
    assert "1234567" not in body
    assert "AED" not in body and "SAR" not in body


# ------------------------------------------------------- sweep sends both once


def test_sweep_sends_warning_once_and_receipt_once(make_store, clock):
    capture = Capture()
    store = make_store(notifier(capture))
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 3, contact_email="owner@example.com")
    clock.advance(2 * DAY)  # day N-1

    first = ExpirySweep(store, interval=300).tick()
    assert first.ok, first.errors
    assert first.warned == [tenant["id"]]
    assert first.deleted == []
    assert len(capture.messages) == 1
    warning = capture.messages[0]
    assert warning["to"] == "owner@example.com"
    assert warning["from"] == "qafloor@example.test"
    assert "ends tomorrow" in warning["body"]
    assert "At expiry the sandbox is deleted" in warning["body"]

    # The page text and the email text agree: the email carries the store's notice.
    assert store.hire_notice(tenant["id"]) in warning["body"]

    # A second tick in the same window must not send a second warning.
    again = ExpirySweep(store, interval=300).tick()
    assert again.warned == []
    assert len(capture.messages) == 1

    # Expiry: one receipt, with the counts.
    clock.advance(DAY)
    third = ExpirySweep(store, interval=300).tick()
    assert third.ok, third.errors
    assert third.deleted == [tenant["id"]]
    assert len(capture.messages) == 2
    receipt = capture.messages[1]
    assert "deletion receipt" in receipt["subject"].lower()
    assert "- packs: 1" in receipt["body"]
    assert "- user accounts: 1" in receipt["body"]
    assert "- chat history files: 1" in receipt["body"]
    assert "Kept for audit:" in receipt["body"]

    statuses = [row["details"]["status"] for row in notice_actions(
        store, tenant["id"], "hire.notice")]
    assert statuses == ["queued", "sent"]
    receipt_rows = notice_actions(store, tenant["id"], "expiry.receipt")
    assert len(receipt_rows) == 1
    assert receipt_rows[0]["details"]["status"] == "sent"
    assert receipt_rows[0]["details"].get("reason") is None


def test_no_smtp_records_skip_and_still_deletes(make_store, clock):
    capture = Capture()
    store = make_store(notifier(capture, environ={}))
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 2, contact_email="owner@example.com")
    clock.advance(DAY + 60)  # inside the last 24h

    report = ExpirySweep(store, interval=300).tick()
    assert report.ok, report.errors
    assert report.warned == [tenant["id"]]
    assert capture.messages == []
    skipped = notice_actions(store, tenant["id"], "hire.notice")
    assert skipped[-1]["details"]["status"] == "skipped"
    assert skipped[-1]["details"]["reason"] == "no_smtp"

    clock.advance(DAY)
    report = ExpirySweep(store, interval=300).tick()
    assert report.ok, report.errors
    assert report.deleted == [tenant["id"]]
    receipt = store.deletion_receipt(tenant["id"])
    assert receipt is not None
    # The receipt is written and the deletion happened; only the email is skipped.
    assert store.get_tenant(tenant["id"])["deleted_at"] is not None
    receipt_skipped = notice_actions(store, tenant["id"], "expiry.receipt")
    assert len(receipt_skipped) == 1
    assert receipt_skipped[0]["details"]["status"] == "skipped"
    assert receipt_skipped[0]["details"]["reason"] == "no_smtp"
    # The receipt still states the audit total accurately.
    assert receipt["kept_counts"]["audit_log_entries"] == len(
        store.list_audit(tenant["id"]))


def test_missing_contact_skips_without_sending(make_store, clock):
    capture = Capture()
    store = make_store(notifier(capture))
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 2)  # no contact email
    clock.advance(DAY + 60)

    report = ExpirySweep(store, interval=300).tick()
    assert report.ok, report.errors
    assert report.warned == [tenant["id"]]
    skipped = notice_actions(store, tenant["id"], "hire.notice")
    assert skipped[0]["details"]["status"] == "skipped"
    assert skipped[0]["details"]["reason"] == "no_recipient"
    assert capture.messages == []

    clock.advance(DAY)
    report = ExpirySweep(store, interval=300).tick()
    assert report.ok, report.errors
    assert report.deleted == [tenant["id"]]
    receipt_skipped = notice_actions(store, tenant["id"], "expiry.receipt")
    assert receipt_skipped[0]["details"]["status"] == "skipped"
    assert receipt_skipped[0]["details"]["reason"] == "no_recipient"


def test_failed_send_is_recorded_and_retried(make_store, clock):
    capture = Capture()
    store = make_store(notifier(capture))
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 3, contact_email="owner@example.com")
    clock.advance(2 * DAY)

    capture.fail = True
    first = ExpirySweep(store, interval=300).tick()
    assert first.ok, first.errors
    assert first.warned == [tenant["id"]]
    assert capture.messages == []
    failed = notice_actions(store, tenant["id"], "hire.notice")
    assert failed[-1]["details"]["status"] == "failed"
    assert failed[-1]["details"]["reason"] == "smtp_error"

    # The next pass retries the failed notice and does not re-delete anything.
    capture.fail = False
    second = ExpirySweep(store, interval=300).tick()
    assert second.ok, second.errors
    assert second.warned == []  # already warned; only the send is retried
    assert len(capture.messages) == 1
    assert "ends tomorrow" in capture.messages[0]["body"]
    sent = notice_actions(store, tenant["id"], "hire.notice")
    assert sent[-1]["details"]["status"] == "sent"

    # Expiry still sends exactly one receipt.
    clock.advance(DAY)
    third = ExpirySweep(store, interval=300).tick()
    assert third.ok, third.errors
    assert third.deleted == [tenant["id"]]
    assert len(capture.messages) == 2
    assert "deletion receipt" in capture.messages[1]["subject"].lower()


def test_no_credentials_in_logs_audit_or_messages(make_store, clock, caplog):
    capture = Capture()
    store = make_store(notifier(capture))
    tenant = make_tenant(store)
    fill_sandbox(store, tenant["id"], clock)
    store.hire_tenant(tenant["id"], 2, contact_email="owner@example.com")
    clock.advance(DAY + 60)

    capture.fail = True
    with caplog.at_level(logging.DEBUG):
        report = ExpirySweep(store, interval=300).tick()
    assert report.ok, report.errors
    assert "s3cret-pass" not in caplog.text
    for entry in store.list_audit(tenant["id"]):
        assert "s3cret-pass" not in json.dumps(entry["details"])
    for message in capture.messages:
        assert "s3cret-pass" not in json.dumps(message)

    # A successful send carries no credential either, though it did log in.
    capture.fail = False
    ExpirySweep(store, interval=300).tick()
    assert capture.logins, "the send must authenticate"
    assert capture.logins[-1] == ("mailer", "s3cret-pass")
    for message in capture.messages:
        assert "s3cret-pass" not in json.dumps(message)


def test_contact_email_is_stored_and_validated(make_store, clock):
    store = make_store()
    tenant = make_tenant(store)
    store.hire_tenant(tenant["id"], 2, contact_email=" Person@Example.ORG ")
    assert store._hire_contact(tenant["id"]) == "person@example.org"
    with pytest.raises(ValueError):
        store.hire_tenant(tenant["id"], 2, contact_email="not an email")
    # A hire without a contact leaves the column empty, not the string "None".
    other = make_tenant(store, "NoContact")
    store.hire_tenant(other["id"], 2)
    assert store._hire_contact(other["id"]) is None