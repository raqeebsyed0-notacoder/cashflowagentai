"""Invite-only tenancy: isolation, expiry, quota, kill, roles, tokens.

Every test uses a fake clock and a throwaway store, so expiry and the daily
quota reset are exercised deterministically and nothing touches repo data.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cashflow.tenancy import (  # noqa: E402
    Expired,
    InvalidToken,
    KillSwitchActive,
    NotFound,
    PermissionDenied,
    QuotaExceeded,
    TenantInactive,
    TenantStore,
)

T0 = 1_800_000_000.0  # fixed epoch; fake clock advances from here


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


@pytest.fixture()
def store(clock):
    s = TenantStore(":memory:", clock=clock)
    yield s
    s.close()


def make_tenant(store, name="Acme", quota=3, ttl_days=30):
    return store.create_tenant(name, daily_qa_quota=quota, ttl_days=ttl_days)


def join(store, tenant_id, email, role):
    invite = store.invite_user(tenant_id, email, role)
    return store.accept_invite(invite["token"], password="tenant-password-123")


# --------------------------------------------------------------------- basics

def test_create_tenant_with_expiry_and_quota(store):
    tenant = make_tenant(store, quota=7, ttl_days=10)
    assert tenant["daily_qa_quota"] == 7
    assert tenant["status"] == "active"
    assert tenant["kill_switch"] is False
    assert tenant["expires_at"] > tenant["created_at"]
    with pytest.raises(ValueError):
        store.create_tenant("  ")
    with pytest.raises(ValueError):
        store.create_tenant("X", daily_qa_quota=-1)


def test_invite_accept_opens_session_and_auth_checks_tenant_and_role(store):
    tenant = make_tenant(store)
    member = join(store, tenant["id"], "Dir@Example.com", "director")
    assert member["email"] == "dir@example.com"  # normalized
    principal = store.authorize(member["session_token"], tenant["id"], "director")
    assert principal == {
        "user_id": member["user_id"], "tenant_id": tenant["id"],
        "email": "dir@example.com", "role": "director",
    }
    # Role ladder: director passes viewer, fails owner.
    store.authorize(member["session_token"], tenant["id"], "viewer")
    with pytest.raises(PermissionDenied):
        store.authorize(member["session_token"], tenant["id"], "owner")


def test_invite_validation(store):
    tenant = make_tenant(store)
    with pytest.raises(ValueError):
        store.invite_user(tenant["id"], "not-an-email", "viewer")
    with pytest.raises(ValueError):
        store.invite_user(tenant["id"], "a@example.com", "admin")
    with pytest.raises(NotFound):
        store.invite_user("nope", "a@example.com", "viewer")


def test_accept_invite_email_mismatch_denied_and_token_not_burned(store):
    tenant = make_tenant(store)
    invite = store.invite_user(tenant["id"], "a@example.com", "viewer")
    with pytest.raises(PermissionDenied):
        store.accept_invite(invite["token"], email="b@example.com", password="tenant-password-123")
    # Failed attempt did not consume the single-use token.
    member = store.accept_invite(invite["token"], email="a@example.com", password="tenant-password-123")
    assert member["role"] == "viewer"


# --------------------------------------------------------------- token safety

def test_invite_reuse_rejected(store):
    tenant = make_tenant(store)
    invite = store.invite_user(tenant["id"], "a@example.com", "owner")
    store.accept_invite(invite["token"], password="tenant-password-123")
    with pytest.raises(InvalidToken):
        store.accept_invite(invite["token"], password="tenant-password-123")
    with pytest.raises(InvalidToken):
        store.accept_invite("never-issued", password="tenant-password-123")


def test_invite_expiry(store, clock):
    tenant = make_tenant(store)
    invite = store.invite_user(tenant["id"], "a@example.com", "viewer", ttl_hours=1)
    clock.advance(3601)
    with pytest.raises(Expired):
        store.accept_invite(invite["token"], password="tenant-password-123")


def test_tokens_stored_hashed_only(tmp_path, clock):
    db = tmp_path / "tenancy.db"
    store = TenantStore(db, clock=clock)
    tenant = make_tenant(store)
    invite = store.invite_user(tenant["id"], "a@example.com", "owner")
    member = store.accept_invite(invite["token"], password="tenant-password-123")
    store.close()
    raw = sqlite3.connect(db)
    invite_hash = raw.execute("SELECT token_hash FROM invites").fetchone()[0]
    session_hash = raw.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert invite_hash == hashlib.sha256(invite["token"].encode()).hexdigest()
    assert session_hash == hashlib.sha256(member["session_token"].encode()).hexdigest()
    assert invite["token"] not in (invite_hash, session_hash)
    assert member["session_token"] not in (invite_hash, session_hash)


def test_session_expiry_and_revoke(store, clock):
    tenant = make_tenant(store)
    member = join(store, tenant["id"], "a@example.com", "viewer")
    assert store.revoke_session(member["session_token"]) is True
    assert store.revoke_session(member["session_token"]) is False  # already dead
    with pytest.raises(InvalidToken):
        store.authorize(member["session_token"], tenant["id"])

    fresh = store.create_session(tenant["id"], member["user_id"], ttl_hours=1)
    store.authorize(fresh["session_token"], tenant["id"])
    clock.advance(3601)
    with pytest.raises(Expired):
        store.authorize(fresh["session_token"], tenant["id"])


# ------------------------------------------------------------------ isolation

def test_pack_isolation_a_cannot_see_b(store):
    a, b = make_tenant(store, "A"), make_tenant(store, "B")
    pack_b = store.create_pack(b["id"], "B pack", {"secret": 1})
    pack_a = store.create_pack(a["id"], "A pack")
    assert store.get_pack(a["id"], pack_b["id"]) is None
    assert store.get_pack(b["id"], pack_a["id"]) is None
    assert [p["id"] for p in store.list_packs(a["id"])] == [pack_a["id"]]
    assert store.get_pack(b["id"], pack_b["id"])["data"] == {"secret": 1}


def test_session_from_a_denied_in_b(store):
    a, b = make_tenant(store, "A"), make_tenant(store, "B")
    member_a = join(store, a["id"], "a@example.com", "owner")
    with pytest.raises(PermissionDenied):
        store.authorize(member_a["session_token"], b["id"])
    with pytest.raises(PermissionDenied):
        store.record_approval(b["id"], member_a["session_token"])


def test_approval_on_other_tenants_pack_denied(store):
    a, b = make_tenant(store, "A"), make_tenant(store, "B")
    director_a = join(store, a["id"], "d@example.com", "director")
    pack_b = store.create_pack(b["id"], "B pack")
    with pytest.raises(NotFound):
        store.record_approval(a["id"], director_a["session_token"],
                              pack_id=pack_b["id"])
    assert store.list_approvals(a["id"]) == []
    assert store.list_approvals(b["id"]) == []


def test_export_and_audit_are_tenant_scoped(store):
    a, b = make_tenant(store, "A"), make_tenant(store, "B")
    join(store, a["id"], "a@example.com", "owner")
    join(store, b["id"], "b@example.com", "owner")
    store.create_pack(b["id"], "B pack")
    export_a = store.export_tenant(a["id"])
    assert [u["email"] for u in export_a["users"]] == ["a@example.com"]
    assert export_a["packs"] == []
    assert all(e["tenant_id"] == a["id"] for e in export_a["audit_log"])
    json.dumps(export_a)  # must be JSON-serializable as returned


# ---------------------------------------------------------------------- roles

def test_approval_director_and_owner_allowed_viewer_denied(store):
    tenant = make_tenant(store)
    viewer = join(store, tenant["id"], "v@example.com", "viewer")
    director = join(store, tenant["id"], "d@example.com", "director")
    owner = join(store, tenant["id"], "o@example.com", "owner")
    pack = store.create_pack(tenant["id"], "Qa pack")
    with pytest.raises(PermissionDenied):
        store.record_approval(tenant["id"], viewer["session_token"],
                              pack_id=pack["id"])
    ok = store.record_approval(tenant["id"], director["session_token"],
                               pack_id=pack["id"], decision="approved")
    assert ok["decision"] == "approved" and ok["pack_id"] == pack["id"]
    store.record_approval(tenant["id"], owner["session_token"],
                          decision="rejected", note="numbers do not tie")
    assert [r["decision"] for r in store.list_approvals(tenant["id"])] == [
        "approved", "rejected"]
    with pytest.raises(ValueError):
        store.record_approval(tenant["id"], director["session_token"],
                              decision="maybe")


# ----------------------------------------------------------- expiry and quota

def test_tenant_expiry_blocks_auth_invite_accept_and_quota(store, clock):
    tenant = make_tenant(store, ttl_days=1)
    member = join(store, tenant["id"], "a@example.com", "owner")
    late_invite = store.invite_user(tenant["id"], "b@example.com", "viewer",
                                    ttl_hours=72)
    clock.advance(86401)  # past tenant expiry, invite itself still valid
    with pytest.raises(Expired):
        store.authorize(member["session_token"], tenant["id"])
    with pytest.raises(Expired):
        store.accept_invite(late_invite["token"], password="tenant-password-123")
    with pytest.raises(Expired):
        store.consume_quota(tenant["id"])


def test_quota_consume_exhaust_and_daily_reset(store, clock):
    tenant = make_tenant(store, quota=2)
    assert store.consume_quota(tenant["id"])["remaining"] == 1
    assert store.consume_qa_run(tenant["id"])["remaining"] == 0
    with pytest.raises(QuotaExceeded):
        store.consume_quota(tenant["id"])
    # A multi-run consume that would overshoot is refused whole, not partial.
    clock.advance(86400)  # next UTC day
    assert store.quota_status(tenant["id"])["used"] == 0
    with pytest.raises(QuotaExceeded):
        store.consume_quota(tenant["id"], amount=3)
    assert store.quota_status(tenant["id"])["used"] == 0
    assert store.consume_quota(tenant["id"], amount=2)["used"] == 2


def test_quota_is_per_tenant(store):
    a, b = make_tenant(store, "A", quota=1), make_tenant(store, "B", quota=1)
    store.consume_quota(a["id"])
    with pytest.raises(QuotaExceeded):
        store.consume_quota(a["id"])
    assert store.consume_quota(b["id"])["remaining"] == 0


# ---------------------------------------------------------------- kill switch

def test_tenant_kill_switch_blocks_auth_and_quota_then_releases(store):
    a, b = make_tenant(store, "A"), make_tenant(store, "B")
    member = join(store, a["id"], "a@example.com", "owner")
    store.set_tenant_kill_switch(a["id"], True)
    with pytest.raises(KillSwitchActive):
        store.authorize(member["session_token"], a["id"])
    with pytest.raises(KillSwitchActive):
        store.consume_quota(a["id"])
    store.consume_quota(b["id"])  # other tenant unaffected
    store.set_tenant_kill_switch(a["id"], False)
    store.authorize(member["session_token"], a["id"])  # session survives kill
    store.consume_quota(a["id"])


def test_global_kill_switch_blocks_every_tenant(store):
    a, b = make_tenant(store, "A"), make_tenant(store, "B")
    member_b = join(store, b["id"], "b@example.com", "owner")
    assert store.set_global_kill_switch(True) is True
    assert store.global_kill_switch_on() is True
    with pytest.raises(KillSwitchActive):
        store.consume_quota(a["id"])
    with pytest.raises(KillSwitchActive):
        store.authorize(member_b["session_token"], b["id"])
    store.set_global_kill_switch(False)
    assert store.global_kill_switch_on() is False
    store.consume_quota(a["id"])


# --------------------------------------------------------- disable and delete

def test_disable_tenant_revokes_sessions_and_enable_does_not_resurrect(store):
    tenant = make_tenant(store)
    one = join(store, tenant["id"], "a@example.com", "owner")
    two = join(store, tenant["id"], "b@example.com", "viewer")
    store.disable_tenant(tenant["id"])
    for member in (one, two):
        with pytest.raises(InvalidToken):  # revoked, not merely inactive
            store.authorize(member["session_token"], tenant["id"])
    with pytest.raises(TenantInactive):
        store.consume_quota(tenant["id"])
    store.enable_tenant(tenant["id"])
    with pytest.raises(InvalidToken):  # old sessions stay dead
        store.authorize(one["session_token"], tenant["id"])
    fresh = store.create_session(tenant["id"], one["user_id"])
    store.authorize(fresh["session_token"], tenant["id"])


def test_export_excludes_token_hashes(store):
    tenant = make_tenant(store)
    member = join(store, tenant["id"], "a@example.com", "owner")
    store.create_pack(tenant["id"], "Pack", {"rows": 3},
                      session_token=member["session_token"])
    store.consume_quota(tenant["id"])
    export = store.export_tenant(tenant["id"])
    blob = json.dumps(export)
    assert "token_hash" not in blob
    assert member["session_token"] not in blob
    assert export["tenant"]["id"] == tenant["id"]
    assert export["quota_usage"][0]["used"] == 1
    assert export["packs"][0]["data"] == {"rows": 3}
    actions = [e["action"] for e in export["audit_log"]]
    assert "tenant.created" in actions and "tenant.exported" in actions


def test_export_includes_chat_hire_and_actor(store):
    tenant = make_tenant(store)
    member = join(store, tenant["id"], "owner@example.com", "owner")
    store.create_pack(tenant["id"], "Finance pack", {"rows": [1, 2, 3]})
    store.hire_tenant(tenant["id"], 5, actor=member["user_id"])
    chat = [
        {"at": "2026-01-01T00:00:00+00:00", "role": "tenant", "text": "hello"},
        {"at": "2026-01-01T00:00:01+00:00", "role": "qa", "text": "hi"},
    ]
    export = store.export_tenant(tenant["id"], actor=member["user_id"],
                                chat_history=chat)
    assert export["chat_history"] == chat
    assert export["hire"]["hire_days"] == 5
    assert export["hire"]["started_at"] and export["hire"]["expires_at"]
    assert export["packs"][0]["data"] == {"rows": [1, 2, 3]}
    entries = [e for e in export["audit_log"] if e["action"] == "tenant.exported"]
    assert entries, "the export entry must be in the exported audit log"
    assert entries[-1]["actor"] == member["user_id"]
    assert entries[-1]["details"] == {}
    assert entries[-1]["created_at"]
    json.dumps(export)


def test_export_defaults_hire_and_empty_chat(store):
    tenant = make_tenant(store)
    export = store.export_tenant(tenant["id"])
    assert export["chat_history"] == []
    assert export["hire"]["status"] == "none"
    assert export["hire"]["hire_days"] is None


def test_delete_tenant_cascades_and_spares_others(store):
    a, b = make_tenant(store, "A"), make_tenant(store, "B")
    member_a = join(store, a["id"], "a@example.com", "owner")
    pack_a = store.create_pack(a["id"], "A pack")
    pack_b = store.create_pack(b["id"], "B pack")
    store.delete_tenant(a["id"])
    with pytest.raises(NotFound):
        store.get_tenant(a["id"])
    assert store.get_pack(a["id"], pack_a["id"]) is None
    assert store.list_packs(a["id"]) == []
    with pytest.raises(InvalidToken):
        store.authorize(member_a["session_token"], a["id"])
    assert store.get_pack(b["id"], pack_b["id"]) is not None
    with pytest.raises(NotFound):
        store.delete_tenant(a["id"])


def test_audit_log_append_and_order(store):
    tenant = make_tenant(store)
    store.append_audit(tenant["id"], "qa.run", actor="qa",
                       details={"pack": "p1"})
    entries = store.list_audit(tenant["id"])
    assert [e["action"] for e in entries] == ["tenant.created", "qa.run"]
    assert entries[1]["details"] == {"pack": "p1"}


# ---------------------------------------------------------------- persistence

def test_persistence_across_reopen_with_wal(tmp_path, clock):
    db = tmp_path / "nested" / "tenancy.db"
    store = TenantStore(db, clock=clock)
    tenant = make_tenant(store)
    member = join(store, tenant["id"], "a@example.com", "director")
    pack = store.create_pack(tenant["id"], "Durable pack")
    store.consume_quota(tenant["id"])
    store.close()

    reopened = TenantStore(db, clock=clock)
    try:
        mode = reopened._conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert mode.lower() == "wal"
        reopened.authorize(member["session_token"], tenant["id"], "director")
        assert reopened.get_pack(tenant["id"], pack["id"])["title"] == "Durable pack"
        assert reopened.quota_status(tenant["id"])["used"] == 1
    finally:
        reopened.close()


# ------------------------------------------------------------- postgres schema

def test_postgres_schema_tenant_id_and_rls_on_every_table():
    sql = (REPO_ROOT / "db" / "schema_postgres.sql").read_text()
    tables = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);",
                        sql, flags=re.S)
    assert tables, "no tables parsed from schema"
    for name, body in tables:
        assert re.search(r"\btenant_id\b", body), f"{name} lacks tenant_id"
        assert re.search(rf"ALTER TABLE {name}\s+ENABLE ROW LEVEL SECURITY",
                         sql), name
        assert re.search(rf"ALTER TABLE {name}\s+FORCE\s+ROW LEVEL SECURITY",
                         sql), name
        assert re.search(rf"CREATE POLICY \w+ ON {name}\b", sql), name
    # Audit log stays append-only: no UPDATE/DELETE policy may target it.
    assert not re.search(r"CREATE POLICY \w+ ON audit_log\s+FOR (UPDATE|DELETE)",
                         sql)
    assert "current_setting('app.tenant_id', true)" in sql


# ------------------------------------------------------------- password required

def test_accept_invite_requires_a_password(store):
    """The invite token alone never opens a session without a password, and a
    missing password does not burn the token."""
    tenant = store.create_tenant("Acme", ttl_days=30)
    invite = store.invite_user(tenant["id"], "a@example.com", "director")

    with pytest.raises(ValueError):
        store.accept_invite(invite["token"])

    # The token is still unused, so a correct retry works.
    member = store.accept_invite(invite["token"], password="tenant-password-123")
    assert member["email"] == "a@example.com"
    assert member["role"] == "director"

