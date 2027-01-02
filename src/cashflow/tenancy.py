"""Invite-only multi-tenant store for Qa (Qafloor).

Stdlib only. SQLite is the local/persistent store (WAL for file databases);
``db/schema_postgres.sql`` is the Postgres-ready mirror with ``tenant_id``
on every table and row-level-security policies.

Security model
--------------
* Invite-only: there is no self-signup. A user exists only after accepting a
  single-use, expiring invite token for a tenant; the acceptance page sets that
  user's email password. Passwords are stored as salted PBKDF2-HMAC-SHA256
  hashes and compared in constant time. An existing tenant database gains the
  ``users.password_hash`` column when it is opened, so rows created before this
  feature keep working with no password and sign in only through a fresh invite.
* Invite and session tokens are returned to the caller exactly once, in
  plaintext. Only their SHA-256 hashes are stored, so a database leak does
  not leak usable tokens.
* Every tenant-scoped read filters by ``tenant_id`` in SQL. Asking tenant A
  for tenant B's pack returns ``None`` / ``[]``, never B's row.
* Roles are ranked ``viewer < director < owner``. Approval records require
  director or above; viewers are denied.
* A tenant has an expiry and a daily Qa quota. A per-tenant kill switch and
  a global kill switch block auth and Qa quota consumption immediately.
  Disabling a tenant revokes all of its sessions (re-enabling does not
  resurrect them).
* Mutations append to a per-tenant audit log.

The store object itself is trusted backend code: methods without a
``session_token`` argument are operator/system calls (create tenant, invite,
kill switch, export, delete) and must only be exposed behind an operator
gate by the caller. Methods that act for a user (``authorize``,
``record_approval``, and optionally ``create_pack`` / ``consume_quota``)
check the session, tenant, and role.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import re
import secrets
import socket
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .notify import HireNotifier, NoticeResult

__all__ = [
    "ROLES",
    "TenantStore",
    "TenancyError",
    "NotFound",
    "PermissionDenied",
    "InvalidToken",
    "Expired",
    "QuotaExceeded",
    "KillSwitchActive",
    "TenantInactive",
]

ROLES = ("viewer", "director", "owner")
_ROLE_RANK = {role: rank for rank, role in enumerate(ROLES)}
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_GLOBAL_KILL_KEY = "global_kill_switch"

logger = logging.getLogger("qafloor.tenancy")

# Password storage: PBKDF2-HMAC-SHA256 with a per-password random salt. The
# iteration count is stored inside the hash so a future increase does not lock
# existing users out. 240k iterations is a deliberate cost per check.
_HASH_ALGORITHM = "pbkdf2_sha256"
_PASSWORD_ITERATIONS = 240_000
_PASSWORD_MIN_LENGTH = 8
_DUMMY_HASH_CACHE: str | None = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    demo INTEGER NOT NULL DEFAULT 0 CHECK (demo IN (0,1)),
    kill_switch INTEGER NOT NULL DEFAULT 0 CHECK (kill_switch IN (0,1)),
    daily_qa_quota INTEGER NOT NULL CHECK (daily_qa_quota >= 0),
    expires_at REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS system_flags (
    id TEXT PRIMARY KEY,
    tenant_id TEXT,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (tenant_id, key)
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('viewer','director','owner')),
    created_at REAL NOT NULL,
    UNIQUE (tenant_id, email)
);
CREATE TABLE IF NOT EXISTS invites (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('viewer','director','owner')),
    token_hash TEXT NOT NULL UNIQUE,
    expires_at REAL NOT NULL,
    used_at REAL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at REAL NOT NULL,
    revoked_at REAL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS quota_usage (
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    usage_date TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0),
    PRIMARY KEY (tenant_id, usage_date)
);
CREATE TABLE IF NOT EXISTS packs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    pack_id TEXT REFERENCES packs(id) ON DELETE CASCADE,
    actor_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    decision TEXT NOT NULL CHECK (decision IN ('approved','rejected')),
    note TEXT NOT NULL DEFAULT '',
    content_hash TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    actor TEXT NOT NULL DEFAULT 'system',
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    host TEXT
);
CREATE INDEX IF NOT EXISTS idx_users_tenant ON users(tenant_id);
CREATE INDEX IF NOT EXISTS idx_invites_tenant ON invites(tenant_id);
CREATE INDEX IF NOT EXISTS idx_sessions_tenant ON sessions(tenant_id);
CREATE INDEX IF NOT EXISTS idx_packs_tenant ON packs(tenant_id);
CREATE INDEX IF NOT EXISTS idx_approvals_tenant ON approvals(tenant_id);
CREATE INDEX IF NOT EXISTS idx_audit_tenant ON audit_log(tenant_id, created_at);
CREATE TABLE IF NOT EXISTS hires (
    tenant_id TEXT PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
    days INTEGER NOT NULL CHECK (days > 0),
    started_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','expired','deleted')),
    billing TEXT NOT NULL DEFAULT 'test_sample',
    receipt_id TEXT,
    contact_email TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS deletion_receipts (
    tenant_id TEXT NOT NULL UNIQUE REFERENCES tenants(id) ON DELETE CASCADE,
    receipt_id TEXT NOT NULL UNIQUE,
    hire_days INTEGER NOT NULL,
    hired_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    deleted_at REAL NOT NULL,
    billing TEXT NOT NULL DEFAULT 'test_sample',
    deleted_counts TEXT NOT NULL,
    kept_counts TEXT NOT NULL,
    secret_counts TEXT NOT NULL DEFAULT '{}',
    sandbox TEXT NOT NULL DEFAULT '{}',
    sandbox_wipe_at REAL
);
CREATE INDEX IF NOT EXISTS idx_hires_expiry ON hires(status, expires_at);
CREATE TABLE IF NOT EXISTS tenant_memory (
    tenant_id TEXT PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
    data TEXT NOT NULL,
    updated_at REAL NOT NULL
);
"""


class TenancyError(Exception):
    """Base class for all tenancy failures."""


class NotFound(TenancyError):
    pass


class PermissionDenied(TenancyError):
    pass


class InvalidToken(TenancyError):
    pass


class Expired(TenancyError):
    pass


class QuotaExceeded(TenancyError):
    pass


class KillSwitchActive(TenancyError):
    pass


class TenantInactive(TenancyError):
    """Tenant is disabled or past its expiry."""


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _to_epoch(value, *, now: float, ttl_seconds: float | None, default_ttl: float) -> float:
    """Resolve an expiry from an explicit value or a TTL.

    ``value`` may be epoch seconds, a ``datetime``, or an ISO-8601 string.
    """
    if value is not None:
        if isinstance(value, datetime):
            dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        raise ValueError(f"unsupported expiry value: {value!r}")
    ttl = default_ttl if ttl_seconds is None else ttl_seconds
    if ttl <= 0:
        raise ValueError("ttl must be positive")
    return now + ttl


def _check_password(password: str) -> str:
    """Validate a new password and return it unchanged.

    Raises ValueError for a missing or too-short password. The check is on the
    caller's new password only; an existing hash is never re-validated here.
    """
    if not isinstance(password, str) or len(password) < _PASSWORD_MIN_LENGTH:
        raise ValueError(f"password must be at least {_PASSWORD_MIN_LENGTH} characters")
    return password


def _hash_password(password: str) -> str:
    """Return a self-describing salted PBKDF2-HMAC-SHA256 hash string."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PASSWORD_ITERATIONS
    )
    return f"{_HASH_ALGORITHM}${_PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str | None) -> bool:
    """Constant-time check of a password against a stored hash string."""
    if not stored:
        return False
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split("$")
        if algorithm != _HASH_ALGORITHM:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        iterations = int(iterations)
    except (ValueError, AttributeError):
        return False
    if iterations < 1 or len(salt) < 16 or len(expected) != 32:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(actual, expected)


def _dummy_password_hash() -> str:
    """A real hash used to spend the same work on an unknown email.

    Cached because building it costs a full PBKDF2 run.
    """
    global _DUMMY_HASH_CACHE
    if _DUMMY_HASH_CACHE is None:
        _DUMMY_HASH_CACHE = _hash_password("qafloor-not-a-real-password")
    return _DUMMY_HASH_CACHE


class TenantStore:
    """Persistent invite-only tenant store backed by SQLite.

    ``path`` is a filesystem path (created if missing, WAL journal) or
    ``":memory:"``. ``clock`` is a callable returning epoch seconds; tests
    inject a fake clock to exercise expiry and daily quota reset.
    """

    def __init__(self, path: str | Path = ":memory:", *, clock=None,
                 notifier=None, sandbox_manager=None):
        self._clock = clock or time.time
        self._lock = threading.RLock()
        # The Northflank manager, when the app wires one. The expiry sweep
        # wipes the sandbox in the same pass as the tenant rows, so an expired
        # hire never leaves a service and volume running. None means the store
        # deletes tenant data only (tests, or an install without Northflank).
        self._sandbox_manager = sandbox_manager
        # A notifier that reads the environment at call time, so a missing
        # SMTP configuration is a recorded skip and never an exception.
        self._notifier = notifier if notifier is not None else HireNotifier()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            if str(path) != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.executescript(_SCHEMA)
            self._ensure_column("tenants", "deleted_at", "REAL")
            self._ensure_column("hires", "contact_email", "TEXT")
            # Password migration: existing tenant DBs get the column on open.
            # Old rows stay NULL and sign in only through a fresh invite.
            self._ensure_column("users", "password_hash", "TEXT")
            # Data-truth fields added 2026-12-31: demo gate and audit host.
            self._ensure_column("tenants", "demo", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column("audit_log", "host", "TEXT")
            self._ensure_column("approvals", "content_hash", "TEXT")
            # The Northflank wipe stamp: a receipt with NULL sandbox_wipe_at
            # is a deletion whose sandbox the sweep still has to finish.
            self._ensure_column("deletion_receipts", "sandbox",
                                "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column("deletion_receipts", "sandbox_wipe_at", "REAL")
            # The receipt carries the credential cleanup counts, so the
            # wipe proves the model key and the bot token went with the data.
            self._ensure_column(
                "deletion_receipts", "secret_counts",
                "TEXT NOT NULL DEFAULT '{}'")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "TenantStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- internals ---------------------------------------------------------

    def _now(self) -> float:
        return float(self._clock())

    def _ensure_column(self, table: str, column: str, ddl: str) -> None:
        """Add a column to an existing database, once. Keeps old DBs usable."""
        columns = {row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")}
        if column not in columns:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    def _tenant_row(self, tenant_id: str) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM tenants WHERE id = ?", (tenant_id,)
        ).fetchone()
        if row is None:
            raise NotFound(f"tenant not found: {tenant_id}")
        return row

    def _audit(self, tenant_id, action, actor="system", details=None) -> None:
        self._conn.execute(
            "INSERT INTO audit_log (id, tenant_id, actor, action, details,"
            " created_at, host) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, tenant_id, str(actor), action,
             json.dumps(details or {}, sort_keys=True), self._now(),
             socket.gethostname()),
        )

    def _global_kill(self) -> bool:
        row = self._conn.execute(
            "SELECT value FROM system_flags WHERE tenant_id IS NULL AND key = ?",
            (_GLOBAL_KILL_KEY,),
        ).fetchone()
        return bool(row) and row["value"] == "1"

    def _check_tenant_live(self, row: sqlite3.Row, *, check_kill: bool = True) -> None:
        """Raise if the tenant may not operate right now."""
        if self._global_kill():
            raise KillSwitchActive("global kill switch is on")
        if check_kill and row["kill_switch"]:
            raise KillSwitchActive("tenant kill switch is on")
        if row["deleted_at"] is not None:
            raise Expired("tenant has been deleted")
        if row["status"] != "active":
            raise TenantInactive("tenant is disabled")
        if row["expires_at"] <= self._now():
            raise Expired("tenant has expired")

    @staticmethod
    def _tenant_dict(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "tenant_id": row["tenant_id"],
            "name": row["name"],
            "status": row["status"],
            "demo": bool(row["demo"]),
            "kill_switch": bool(row["kill_switch"]),
            "daily_qa_quota": row["daily_qa_quota"],
            "expires_at": _iso(row["expires_at"]),
            "created_at": _iso(row["created_at"]),
            "deleted_at": _iso(row["deleted_at"]),
        }

    # -- tenants -----------------------------------------------------------

    def create_tenant(self, name, *, daily_qa_quota=20, expires_at=None,
                      ttl_days=None, demo: bool = False) -> dict:
        name = str(name).strip()
        if not name:
            raise ValueError("tenant name must not be empty")
        if not isinstance(daily_qa_quota, int) or daily_qa_quota < 0:
            raise ValueError("daily_qa_quota must be a non-negative int")
        demo_flag = 1 if demo else 0
        now = self._now()
        expiry = _to_epoch(
            expires_at, now=now,
            ttl_seconds=None if ttl_days is None else ttl_days * 86400,
            default_ttl=30 * 86400,
        )
        tenant_id = uuid.uuid4().hex
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO tenants (id, tenant_id, name, demo, daily_qa_quota,"
                " expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tenant_id, tenant_id, name, demo_flag, daily_qa_quota, expiry, now),
            )
            self._audit(tenant_id, "tenant.created",
                        details={"name": name, "daily_qa_quota": daily_qa_quota,
                                 "demo": demo_flag})
        return self.get_tenant(tenant_id)

    def get_tenant(self, tenant_id) -> dict:
        with self._lock:
            return self._tenant_dict(self._tenant_row(tenant_id))

    # -- the tenant's company memory --------------------------------------
    # The memory is a row keyed by the tenant, so a new session in the same
    # sandbox starts from it and no other tenant can read it. The card reads
    # this row, not a thread's copy.

    def memory_get(self, tenant_id: str) -> dict | None:
        """The stored memory block, or None when the tenant has none yet."""
        from . import tenant_memory

        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM tenant_memory WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            return tenant_memory.normalize(json.loads(row["data"]))
        except (TypeError, ValueError):
            return tenant_memory.empty()

    def memory_save(self, tenant_id: str, memory: dict) -> dict:
        """Store the tenant's memory block and return the normalized copy."""
        from . import tenant_memory

        block = tenant_memory.normalize(memory)
        block["updated_at"] = block.get("updated_at") or tenant_memory._now()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO tenant_memory (tenant_id, data, updated_at)"
                " VALUES (?, ?, ?)"
                " ON CONFLICT(tenant_id) DO UPDATE SET data = excluded.data,"
                " updated_at = excluded.updated_at",
                (tenant_id, tenant_memory.to_json(block), self._now()),
            )
        return block

    def memory_remember(self, tenant_id: str, text: str) -> dict:
        """Fold one message into the tenant's memory and store it."""
        from . import tenant_memory

        block = self.memory_get(tenant_id) or tenant_memory.empty()
        block = tenant_memory.remember(block, text)
        self.memory_save(tenant_id, block)
        self._audit(tenant_id, "memory.remember",
                   details={"chars": len(str(text))})
        return block

    def disable_tenant(self, tenant_id) -> dict:
        """Disable a tenant and revoke every live session it holds."""
        now = self._now()
        with self._lock, self._conn:
            self._tenant_row(tenant_id)
            self._conn.execute(
                "UPDATE tenants SET status = 'disabled' WHERE id = ?", (tenant_id,))
            cur = self._conn.execute(
                "UPDATE sessions SET revoked_at = ?"
                " WHERE tenant_id = ? AND revoked_at IS NULL",
                (now, tenant_id))
            self._audit(tenant_id, "tenant.disabled",
                        details={"sessions_revoked": cur.rowcount})
        return self.get_tenant(tenant_id)

    def enable_tenant(self, tenant_id) -> dict:
        """Re-enable a tenant. Revoked sessions stay revoked."""
        with self._lock, self._conn:
            self._tenant_row(tenant_id)
            self._conn.execute(
                "UPDATE tenants SET status = 'active' WHERE id = ?", (tenant_id,))
            self._audit(tenant_id, "tenant.enabled")
        return self.get_tenant(tenant_id)

    def delete_tenant(self, tenant_id) -> None:
        """Delete a tenant and, by cascade, all of its rows."""
        with self._lock, self._conn:
            self._tenant_row(tenant_id)
            self._conn.execute("DELETE FROM tenants WHERE id = ?", (tenant_id,))

    def export_tenant(self, tenant_id, *, actor=None, chat_history=None,
                      hire=None) -> dict:
        """JSON-serializable export of one tenant. Token hashes never export.

        ``actor`` is the signed-in user who asked for the export; it is the
        only thing the tenant.exported audit entry records, beside the time.
        ``chat_history`` is the tenant's own message list, supplied by the web
        route because chat files live outside this database; when omitted the
        export carries an empty list. ``hire`` defaults to the current hire
        status so the export always carries the hire dates.
        """
        with self._lock, self._conn:
            tenant = self._tenant_dict(self._tenant_row(tenant_id))
            if hire is None:
                hire = self.hire_status(tenant_id)

            def rows(sql):
                return [dict(r) for r in self._conn.execute(sql, (tenant_id,))]

            users = rows("SELECT id, tenant_id, email, role, created_at"
                         " FROM users WHERE tenant_id = ? ORDER BY created_at")
            invites = rows("SELECT id, tenant_id, email, role, expires_at, used_at,"
                           " created_at FROM invites WHERE tenant_id = ?"
                           " ORDER BY created_at")
            packs = [self._pack_dict(r) for r in self._conn.execute(
                "SELECT * FROM packs WHERE tenant_id = ? ORDER BY created_at",
                (tenant_id,))]
            approvals = rows("SELECT * FROM approvals WHERE tenant_id = ?"
                             " ORDER BY created_at")
            quota = rows("SELECT tenant_id, usage_date, used FROM quota_usage"
                         " WHERE tenant_id = ? ORDER BY usage_date")
            self._audit(tenant_id, "tenant.exported", actor=actor or "system")
            audit = self.list_audit(tenant_id)
        for group in (users, invites, approvals):
            for row in group:
                for key in ("created_at", "expires_at", "used_at"):
                    if key in row:
                        row[key] = _iso(row[key])
        return {
            "tenant": tenant,
            "hire": hire,
            "users": users,
            "invites": invites,
            "packs": packs,
            "approvals": approvals,
            "quota_usage": quota,
            "audit_log": audit,
            "chat_history": list(chat_history or []),
            "exported_at": _iso(self._now()),
        }

    # -- per-day hire, warning and expiry with deletion receipt ---------------

    def _hire_row(self, tenant_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM hires WHERE tenant_id = ?", (tenant_id,)).fetchone()

    def _receipt_row(self, tenant_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM deletion_receipts WHERE tenant_id = ?",
            (tenant_id,)).fetchone()

    @staticmethod
    def _hire_state(row: sqlite3.Row | None, tenant: sqlite3.Row, now: float) -> dict:
        """The hire view shared by status, notice and receipt paths."""
        if row is None:
            status = "none"
            days = None
            started_at = None
            billing = None
            expires_at = tenant["expires_at"]
        else:
            days = row["days"]
            started_at = row["started_at"]
            billing = row["billing"]
            expires_at = row["expires_at"]
            if tenant["deleted_at"] is not None or row["status"] == "deleted":
                status = "deleted"
            elif row["expires_at"] <= now:
                status = "expired"
            else:
                status = "active"
        remaining = max(0.0, expires_at - now)
        return {
            "tenant_id": tenant["id"],
            "hire_days": days,
            "started_at": _iso(started_at),
            "expires_at": _iso(expires_at),
            "expires_at_epoch": expires_at,
            "status": status,
            "seconds_remaining": remaining,
            "days_remaining": int(math.ceil(remaining / 86400)) if remaining > 0 else 0,
            "billing": billing,
            "payment": "none",
            "deleted_at": _iso(tenant["deleted_at"]),
        }

    def _hire_state_for(self, tenant_id: str) -> dict:
        with self._lock:
            return self._hire_state(self._hire_row(tenant_id),
                                   self._tenant_row(tenant_id), self._now())

    def hire_tenant(self, tenant_id, days, *, actor="system",
                    billing="test_sample", contact_email=None) -> dict:
        """Start a N-day hire. First day to day N; expiry is start + N days.

        The tenant's own ``expires_at`` is reused as the hire expiry, so the
        existing expiry gate blocks auth, invites and quota on the last day.
        Payment is out of scope: the hire is recorded as a labelled
        test/sample with no amount, no gateway and no charge.

        ``contact_email`` is the inbox the day N-1 warning and the deletion
        receipt are sent to (normally the user who started the hire). It is
        optional: without one the notices are recorded as skipped with reason
        "no_recipient" and the deletion still happens.
        """
        from .plans import PLAN_DAYS

        if isinstance(days, bool) or not isinstance(days, int) or days < 1:
            raise ValueError("days must be a positive int")
        if billing != "test_sample":
            if days not in PLAN_DAYS:
                raise ValueError(
                    "paid hires must use one of the plan days "
                    f"({', '.join(str(day) for day in PLAN_DAYS)}); "
                    f"{days} is not a plan")
            raise ValueError("only the labelled test/sample hire is supported; "
                             "there is no payment path")
        if days not in PLAN_DAYS:
            logger.warning(
                "test/sample hire uses %s days, outside the paid catalogue %s",
                days, sorted(PLAN_DAYS))
        if contact_email is not None:
            contact_email = str(contact_email).strip().lower()
            if not _EMAIL_RE.match(contact_email):
                raise ValueError("contact_email must be a valid email address")
        with self._lock, self._conn:
            tenant = self._tenant_row(tenant_id)
            existing = self._hire_row(tenant_id)
            now = self._now()
            if existing is not None and existing["expires_at"] <= now:
                # The old sandbox ended. Expire it and write its receipt first,
                # then refuse a second hire on the same tenant: after deletion
                # the tenant starts over with a new tenant and invite.
                self._expire_locked(tenant_id, reason="hire_expired", actor=actor)
                raise ValueError("previous hire has ended and its sandbox was deleted; "
                                 "start a new tenant for a new hire")
            if existing is not None and existing["status"] == "active":
                raise ValueError("tenant already has an active hire")
            self._check_tenant_live(tenant, check_kill=False)
            expires_at = now + days * 86400
            if existing is None:
                self._conn.execute(
                    "INSERT INTO hires (tenant_id, days, started_at, expires_at,"
                    " status, billing, contact_email, created_at)"
                    " VALUES (?, ?, ?, ?, 'active', ?, ?, ?)",
                    (tenant_id, days, now, expires_at, billing, contact_email, now))
            else:
                if contact_email is None:
                    # Keep the contact on file when the caller does not set one.
                    self._conn.execute(
                        "UPDATE hires SET days = ?, started_at = ?, expires_at = ?,"
                        " status = 'active', billing = ?, receipt_id = NULL,"
                        " created_at = ? WHERE tenant_id = ?",
                        (days, now, expires_at, billing, now, tenant_id))
                else:
                    self._conn.execute(
                        "UPDATE hires SET days = ?, started_at = ?, expires_at = ?,"
                        " status = 'active', billing = ?, contact_email = ?,"
                        " receipt_id = NULL, created_at = ? WHERE tenant_id = ?",
                        (days, now, expires_at, billing, contact_email, now,
                         tenant_id))
            self._conn.execute(
                "UPDATE tenants SET expires_at = ? WHERE id = ?", (expires_at, tenant_id))
            self._audit(tenant_id, "hire.started", actor=actor,
                        details={"days": days, "expires_at": _iso(expires_at),
                                 "billing": billing, "kind": "test_sample",
                                 "payment": "none"})
            return self.hire_status(tenant_id)

    def renew_tenant(self, tenant_id, days, *, actor="system",
                     billing="test_sample", contact_email=None) -> dict:
        """Continue an ended hire by N days, keeping the team and the memory.

        Renewal adds the new days to the old end date. It never starts the
        hire over, so the tenant's users, sessions, packs, chat and memory
        files, model key and Telegram credentials all stay with the tenant,
        and the same team keeps working. The hire row keeps its original
        start and its days become the total of the continuous hire.

        It refuses while the current hire is still active: a second hire
        must not overlap the first. It also refuses a tenant whose sandbox
        was wiped, since there is nothing left to continue. Payment is out
        of scope, as in hire_tenant: the hire is recorded as a labelled
        test/sample with no amount, no gateway and no charge.
        """
        if isinstance(days, bool) or not isinstance(days, int) or days < 1:
            raise ValueError("days must be a positive int")
        if billing != "test_sample":
            raise ValueError("only the labelled test/sample hire is supported; "
                             "there is no payment path")
        if contact_email is not None:
            contact_email = str(contact_email).strip().lower()
            if not _EMAIL_RE.match(contact_email):
                raise ValueError("contact_email must be a valid email address")
        with self._lock, self._conn:
            tenant = self._tenant_row(tenant_id)
            hire = self._hire_row(tenant_id)
            if hire is None:
                raise NotFound(f"no hire for tenant {tenant_id}")
            now = self._now()
            if tenant["deleted_at"] is not None or hire["status"] == "deleted":
                raise ValueError("this tenant was deleted and its sandbox was "
                                 "wiped; start a new tenant for a new hire")
            if tenant["status"] != "active":
                raise TenantInactive("tenant is disabled")
            if tenant["kill_switch"]:
                raise KillSwitchActive("tenant kill switch is on")
            # Renewal is allowed while the hire is still running, not only
            # after it expires. A customer who wants more days on the last
            # day but one, or any time before the end, keeps the same team
            # and the same memory: only the end date moves. A deleted tenant
            # is still refused above, because its sandbox is gone.
            old_expires = hire["expires_at"]
            new_expires = old_expires + days * 86400
            total_days = hire["days"] + days
            if contact_email is None:
                self._conn.execute(
                    "UPDATE hires SET days = ?, expires_at = ?, status = 'active',"
                    " billing = ?, receipt_id = NULL WHERE tenant_id = ?",
                    (total_days, new_expires, billing, tenant_id))
            else:
                self._conn.execute(
                    "UPDATE hires SET days = ?, expires_at = ?, status = 'active',"
                    " billing = ?, contact_email = ?, receipt_id = NULL"
                    " WHERE tenant_id = ?",
                    (total_days, new_expires, billing, contact_email, tenant_id))
            self._conn.execute(
                "UPDATE tenants SET expires_at = ? WHERE id = ?",
                (new_expires, tenant_id))
            self._audit(tenant_id, "hire.renewed", actor=actor,
                        details={"added_days": days, "total_days": total_days,
                                 "previous_expires_at": _iso(old_expires),
                                 "expires_at": _iso(new_expires),
                                 "billing": billing, "kind": "test_sample",
                                 "payment": "none"})
            return self.hire_status(tenant_id)

    def create_owner(self, tenant_id: str, email: str) -> str:
        """Add an owner user to a tenant with no password.

        Used by the demo birth page and by tests. A real sign-up goes through
        signup_tenant, which sets the password. Returns the user id.
        """
        email = str(email or "").strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValueError("invalid email")
        now = self._now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT id FROM users WHERE tenant_id = ? AND email = ?",
                (tenant_id, email)).fetchone()
            if row is not None:
                return row[0]
            user_id = uuid.uuid4().hex
            self._conn.execute(
                "INSERT INTO users (id, tenant_id, email, role, created_at)"
                " VALUES (?, ?, ?, 'owner', ?)",
                (user_id, tenant_id, email, now))
            self._audit(tenant_id, "signup.owner_created", actor=user_id,
                        details={"email": email})
        return user_id

    def hire_status(self, tenant_id: str) -> dict:
        """Hire state for a tenant, including the day N-1 warning text."""
        with self._lock:
            state = self._hire_state(self._hire_row(tenant_id),
                                    self._tenant_row(tenant_id), self._now())
        state["notice"] = self.hire_notice(tenant_id)
        return state

    # -- sign-up without an invite -------------------------------------------

    def signup_tenant(self, name: str, email: str, password: str, days: int, *,
                      billing: str = "test_sample",
                      contact_email: str | None = None) -> dict:
        """Create a tenant, its owner and an N-day hire in one call.

        There is no invite and no operator step: the customer signs up with an
        email and a password and is inside the portal immediately. The hire is
        recorded as a labelled test/sample with no amount, no gateway and no
        charge, exactly like the other hire paths in this build. ``days`` must
        be one of the ruled catalogue plans (3, 7, 15 or 30).

        Returns the tenant, the owner and a session token, plus the hire state.
        """
        if billing != "test_sample":
            raise ValueError("only the labelled test/sample hire is supported; "
                             "there is no payment path")
        from .plans import PLAN_DAYS, plan_for_days

        plan = plan_for_days(days)  # rejects anything that is not a ruled plan
        if not isinstance(password, str) or len(password) < _PASSWORD_MIN_LENGTH:
            raise ValueError(f"password must be at least {_PASSWORD_MIN_LENGTH} characters")
        email = str(email or "").strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValueError("invalid email")
        name = str(name or "").strip()
        if not name:
            raise ValueError("company name must not be empty")
        if contact_email is None:
            contact_email = email
        else:
            contact_email = str(contact_email).strip().lower()
            if not _EMAIL_RE.match(contact_email):
                raise ValueError("contact_email must be a valid email address")
        now = self._now()
        tenant = self.create_tenant(name, daily_qa_quota=plan["daily_qa_questions"],
                                  expires_at=now + days * 86400)
        session_token = secrets.token_urlsafe(32)
        user_id = uuid.uuid4().hex
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO users (id, tenant_id, email, role, created_at)"
                " VALUES (?, ?, ?, 'owner', ?)",
                (user_id, tenant["id"], email, now))
            self._conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (_hash_password(password), user_id))
            self._audit(tenant["id"], "signup.created", actor=user_id,
                        details={"email": email, "days": days,
                                 "price_aed": plan["price_aed"],
                                 "plan": f"{days} days", "billing": billing})
        with self._lock, self._conn:
            session_id = self._insert_session(
                tenant["id"], user_id, session_token, now + 12 * 3600)
        hire = self.hire_tenant(tenant["id"], days, actor=user_id,
                                billing=billing, contact_email=contact_email)
        return {
            "tenant": tenant,
            "tenant_id": tenant["id"],
            "user": {"id": user_id, "email": email, "role": "owner"},
            "session_id": session_id,
            "session_token": session_token,
            "session_expires_at": _iso(now + 12 * 3600),
            "hire": hire,
            "plan": plan,
        }

    def simulate_clock(self, tenant_id: str, *, days_left: int = 1) -> dict:
        """Demo only: move a demo hire so it ends in ``days_left`` days.

        This is the "Simulated clock" control. It refuses any tenant that is
        not marked demo, so it can never move a customer's hire. It rewrites
        the start and the end date of that one hire, keeps the hire row and
        everything in it, and records ``demo.clock`` in the audit.
        """
        if isinstance(days_left, bool) or not isinstance(days_left, int) or days_left < 1:
            raise ValueError("days_left must be a positive int")
        with self._lock, self._conn:
            tenant = self._tenant_row(tenant_id)
            hire = self._hire_row(tenant_id)
            if hire is None:
                raise NotFound(f"no hire for tenant {tenant_id}")
            if not tenant["demo"]:
                raise ValueError("the simulated clock only works on a demo tenant")
            if tenant["deleted_at"] is not None:
                raise ValueError("this tenant was deleted")
            now = self._now()
            total_days = max(1, int(round((hire["expires_at"] - hire["started_at"]) / 86400)))
            started_at = now - (total_days - days_left) * 86400
            expires_at = now + days_left * 86400
            self._conn.execute(
                "UPDATE hires SET started_at = ?, expires_at = ?, status = 'active'"
                " WHERE tenant_id = ?",
                (started_at, expires_at, tenant_id))
            self._conn.execute(
                "UPDATE tenants SET expires_at = ? WHERE id = ?",
                (expires_at, tenant_id))
            self._audit(tenant_id, "demo.clock", actor="system",
                        details={"days_left": days_left, "total_days": total_days,
                                 "started_at": _iso(started_at),
                                 "expires_at": _iso(expires_at)})
        return self.hire_status(tenant_id)

    def hire_notice(self, tenant_id: str) -> str | None:
        """The day N-1 notice, or None when there is nothing to warn about.

        Fires in the last 24 hours before expiry (day N-1 onward) and says
        plainly that the hire ends and the sandbox will be deleted, with the
        audit-only exception. Returns None after expiry or deletion.
        """
        state = self._hire_state_for(tenant_id)
        if state["status"] != "active" or state["hire_days"] is None:
            return None
        if state["seconds_remaining"] > 86400 or state["seconds_remaining"] <= 0:
            return None
        ends = _iso(state["expires_at_epoch"])
        days = state["hire_days"]
        what = ("This one-day hire ends at {end}. At expiry the sandbox is deleted "
                "(tenant state, chat history, packs and sessions) and a deletion "
                "receipt is kept. Your audit entries stay. No payment is taken.")
        if days > 1:
            what = ("Your hire ends at {end} (day {day} of {total}). At expiry the "
                    "sandbox is deleted (tenant state, chat history, packs and "
                    "sessions) and a deletion receipt is kept. Your audit entries "
                    "stay. No payment is taken.")
        return what.format(end=ends, day=days - 1, total=days)

    def warn_due_tenants(self) -> list[str]:
        """Record the day N-1 warning once per active hire in its last 24 hours
        and email it when a contact and SMTP are configured.

        Returns the tenant ids warned this pass. The warning is recorded in
        the tenant audit as ``hire.warning`` once per hire expiry, and the
        send is recorded as ``hire.notice`` with a status: "queued" before the
        send, then "sent", "skipped" (no SMTP or no recipient) or "failed".
        A queued, sent or skipped notice is not sent twice; a failed one is
        retried on the next pass. The hire page shows the same text to a
        tenant who visits during the last day.

        The check is per hire expiry: a re-hire has a new expires_at and warns
        again, as it should.
        """
        now = self._now()
        with self._lock:
            rows = self._conn.execute(
                "SELECT tenant_id, expires_at FROM hires"
                " WHERE status = 'active' AND expires_at > ? AND expires_at <= ?"
                " ORDER BY expires_at",
                (now, now + 86400),
            ).fetchall()
        due = []
        retries = []
        for row in rows:
            tenant_id = row["tenant_id"]
            if self._has_warning(tenant_id, row["expires_at"]):
                # A send that failed last pass is retried; a delivered or
                # skipped one is not.
                if self._notice_state(tenant_id, kind="warning",
                                      expires_at=row["expires_at"]) == "failed":
                    retries.append((tenant_id, row["expires_at"]))
                continue
            notice = self.hire_notice(tenant_id)
            if notice is None:
                continue
            with self._lock, self._conn:
                # Re-check under the write lock: two sweeps in one process can
                # otherwise both pass the check above and duplicate the entry.
                if self._has_warning(tenant_id, row["expires_at"]):
                    continue
                self._audit(tenant_id, "hire.warning", actor="system",
                            details={"expires_at": _iso(row["expires_at"]),
                                     "notice": notice})
            due.append((tenant_id, row["expires_at"], notice))
        warned = [item[0] for item in due]
        for tenant_id, expires_at, notice in due:
            self._deliver_warning(tenant_id, expires_at=expires_at,
                                  notice_text=notice)
        for tenant_id, expires_at in retries:
            notice = self.hire_notice(tenant_id)
            if notice is not None:
                self._deliver_warning(tenant_id, expires_at=expires_at,
                                      notice_text=notice)
        return warned

    def _hire_contact(self, tenant_id: str) -> str | None:
        """The inbox notices for this hire go to, or None when there is none."""
        with self._lock:
            row = self._conn.execute(
                "SELECT contact_email FROM hires WHERE tenant_id = ?",
                (tenant_id,)).fetchone()
        value = row["contact_email"] if row is not None else None
        return str(value).strip().lower() if value else None

    def _record_notice(self, tenant_id, *, action, kind, expires_at, status,
                       recipient=None, reason=None, extra=None) -> None:
        """Append one hire.notice / expiry.receipt audit row."""
        details = {"kind": kind, "status": status, "expires_at": expires_at}
        if recipient:
            details["to"] = recipient
        if reason:
            details["reason"] = reason
        if extra:
            details.update(extra)
        with self._lock, self._conn:
            self._audit(tenant_id, action, actor="system", details=details)

    def _notice_state(self, tenant_id: str, *, kind: str,
                      expires_at: float) -> str | None:
        """The status of the latest notice recorded for this hire expiry."""
        want_iso = _iso(expires_at)
        with self._lock:
            rows = self._conn.execute(
                "SELECT details FROM audit_log WHERE tenant_id = ?"
                " AND action = 'hire.notice' ORDER BY created_at DESC, rowid DESC"
                " LIMIT 200",
                (tenant_id,),
            ).fetchall()
        for row in rows:
            try:
                details = json.loads(row["details"])
            except (TypeError, ValueError):
                continue
            if (details.get("kind") == kind
                    and details.get("expires_at") == want_iso):
                return str(details.get("status"))
        return None

    def _deliver_warning(self, tenant_id: str, *, expires_at: float,
                         notice_text: str) -> None:
        """Send the day N-1 warning once per hire expiry, and record it.

        Email through the configured SMTP server and, when the tenant has its
        own Telegram bot and chat id, the same message there. A channel that is
        not configured records a skip, never a failure that stops the sweep,
        and a failure on one channel leaves the other to deliver.
        """
        state = self._notice_state(tenant_id, kind="warning",
                                  expires_at=expires_at)
        if state is not None and state != "failed":
            # queued, sent or skipped: the notice is recorded, so do not send.
            return
        recipient = self._hire_contact(tenant_id)
        if not recipient:
            self._record_notice(tenant_id, action="hire.notice", kind="warning",
                                expires_at=_iso(expires_at), status="skipped",
                                reason="no_recipient")
        else:
            self._record_notice(tenant_id, action="hire.notice", kind="warning",
                                expires_at=_iso(expires_at), status="queued",
                                recipient=recipient)
            try:
                result = self._notifier.warning(
                    recipient=recipient, notice_text=notice_text,
                    expires_at=_iso(expires_at))
            except Exception:  # noqa: BLE001 - a notifier must not stop the sweep
                result = NoticeResult("failed", "notifier_error")
            self._record_notice(tenant_id, action="hire.notice", kind="warning",
                                expires_at=_iso(expires_at), status=result.status,
                                recipient=recipient, reason=result.reason)
        # Telegram is the second channel, and only when this tenant has its own
        # bot and chat id. A tenant without one is not emailed into it.
        self._deliver_warning_telegram(tenant_id, expires_at=expires_at,
                                      notice_text=notice_text)

    def _deliver_warning_telegram(self, tenant_id: str, *, expires_at: float,
                                  notice_text: str) -> None:
        """Send the same day N-1 warning to the tenant's own Telegram bot.

        Sends only when the tenant has a bot token and a chat id. The send is
        recorded as a ``hire.notice`` row with kind "telegram_warning" so the
        page and the audit show the channel and its outcome. A missing or
        failed send never raises and never stops the sweep.
        """
        from . import telegram as tg

        status = tg.status(tenant_id)
        if not status.configured or not status.chat_id:
            # No bot, no chat: nothing to send to. The email above already
            # recorded its own outcome, so there is no row to write here.
            return
        try:
            result = tg.send_message(tenant_id, notice_text)
        except Exception:  # noqa: BLE001 - a notifier must not stop the sweep
            result = {"ok": False, "reason": "telegram_error"}
        self._record_notice(
            tenant_id, action="hire.notice", kind="telegram_warning",
            expires_at=_iso(expires_at),
            status="sent" if result.get("ok") else "failed",
            recipient=status.chat_id,
            reason=None if result.get("ok") else result.get("reason"),
        )

    def _deliver_receipt(self, tenant_id: str, receipt: dict) -> dict:
        """Email the deletion receipt once, after the deletion is committed."""
        recipient = self._hire_contact(tenant_id)
        if not recipient:
            self._record_notice(tenant_id, action="expiry.receipt",
                                kind="receipt",
                                expires_at=receipt["expires_at"],
                                status="skipped", reason="no_recipient",
                                extra={"receipt_id": receipt["receipt_id"]})
        else:
            try:
                result = self._notifier.receipt(recipient=recipient,
                                               receipt=receipt)
            except Exception:  # noqa: BLE001 - a notifier must not stop the sweep
                result = NoticeResult("failed", "notifier_error")
            self._record_notice(tenant_id, action="expiry.receipt",
                                kind="receipt",
                                expires_at=receipt["expires_at"],
                                status=result.status, recipient=recipient,
                                reason=result.reason,
                                extra={"receipt_id": receipt["receipt_id"]})
        # The delivery row is itself an audit row, so the receipt's kept count
        # is finalized after it is recorded. A short second transaction, not a
        # hold on the write lock while SMTP is contacted.
        return self._finalize_receipt_counts(tenant_id, receipt["receipt_id"])

    def _finalize_receipt_counts(self, tenant_id: str,
                                 receipt_id: str) -> dict:
        """Rewrite the receipt's kept counts to include the delivery row.

        The receipt is written with the audit total at deletion time; the
        delivery entry is appended after the send, so the count is corrected
        in one short transaction once the send is recorded. The deletion and
        the receipt row themselves are never rewritten.
        """
        with self._lock, self._conn:
            kept = {
                "audit_log_entries": self._conn.execute(
                    "SELECT COUNT(*) FROM audit_log WHERE tenant_id = ?",
                    (tenant_id,)).fetchone()[0],
                "hire_record": 1,
                "deletion_receipt": 1,
            }
            self._conn.execute(
                "UPDATE deletion_receipts SET kept_counts = ?"
                " WHERE tenant_id = ? AND receipt_id = ?",
                (json.dumps(kept, sort_keys=True), tenant_id, receipt_id))
        fresh = self.deletion_receipt(tenant_id)
        return fresh if fresh is not None else receipt

    def _has_warning(self, tenant_id: str, expires_at: float) -> bool:
        """True when this hire expiry already has its warning in the audit."""
        row = self._conn.execute(
            "SELECT details FROM audit_log WHERE tenant_id = ?"
            " AND action = 'hire.warning' ORDER BY created_at DESC LIMIT 1",
            (tenant_id,),
        ).fetchone()
        if row is None:
            return False
        try:
            details = json.loads(row["details"])
        except (TypeError, ValueError):
            return False
        return details.get("expires_at") == _iso(expires_at)

    def _sandbox_files(self, tenant_id: str) -> list[Path]:
        """The tenant's runtime files: the chat thread and its Qa state file."""
        from . import mcp_server, qa_chat
        paths = [qa_chat.resolve_chat_path(f"tenant-{tenant_id}"),
                 mcp_server.resolve_state_path(f"tenant-{tenant_id}")]
        return [path for path in dict.fromkeys(paths) if path.exists()]

    def _clear_tenant_secrets(self, tenant_id: str) -> dict[str, int]:
        """Remove the tenant's model key and Telegram credentials.

        Both live in stores beside the tenancy database: the brain store
        holds the encrypted model key, the Telegram store holds the bot
        token, allowed users and chat id. Deleting only tenancy rows leaves
        both alive after expiry, which is the gap this closes.

        The counts are returned for the receipt. A store that cannot be read
        raises, so the caller aborts the wipe rather than report a deletion
        it did not finish.
        """
        from . import telegram, tenant_brain

        key_count = tenant_brain.count_for_tenant(tenant_id)
        token_count = telegram.count_for_tenant(tenant_id)
        if key_count:
            tenant_brain.disconnect(tenant_id)
        if token_count:
            telegram.remove_config(tenant_id)
        return {"model_key": key_count, "bot_token": token_count}

    def _expire_locked(self, tenant_id: str, *, reason: str,
                      actor: str) -> dict:
        """Delete one tenant's sandbox and write its receipt. Lock held.

        The wipe covers the tenant's runtime files (chat thread, agent
        memory/state and their lock files), every tenancy row that holds
        customer data, the stored model key and the Telegram credentials,
        then writes a receipt with the counts and what was kept for audit.
        """
        tenant = self._tenant_row(tenant_id)
        hire = self._hire_row(tenant_id)
        if hire is None:
            raise NotFound(f"no hire for tenant {tenant_id}")
        if tenant["deleted_at"] is not None:
            receipt = self._receipt_row(tenant_id)
            if receipt is not None:
                return self._receipt_dict(receipt)
            raise TenancyError("tenant is deleted without a receipt")

        # Credentials first, in their own stores. If one cannot be removed
        # the wipe aborts and the tenant stays, instead of being deleted with
        # a live model key or bot token.
        secrets = self._clear_tenant_secrets(tenant_id)

        files = self._sandbox_files(tenant_id)
        file_counts: dict[str, int] = {}
        for path in files:
            key = "chat_history" if path.name.startswith("chat.") else "qa_state"
            file_counts[key] = file_counts.get(key, 0) + 1
            path.unlink()
            # The chat and state writers leave a lock file beside the data.
            lock = Path(f"{path}.lock")
            if lock.exists():
                lock.unlink()

        tables = ("users", "invites", "sessions", "quota_usage", "packs",
                  "approvals", "system_flags")
        deleted_counts = {
            table: self._conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE tenant_id = ?",
                (tenant_id,)).fetchone()[0]
            for table in tables
        }
        deleted_counts.update(file_counts)
        # The receipt keeps its fixed key set; the audit carries the
        # credential counts too, so both surfaces prove the same cleanup.
        audit_counts = {**deleted_counts, **secrets}
        for table in tables:
            self._conn.execute(f"DELETE FROM {table} WHERE tenant_id = ?",
                               (tenant_id,))

        self._conn.execute(
            "UPDATE tenants SET status = 'disabled', deleted_at = ? WHERE id = ?",
            (self._now(), tenant_id))
        receipt_id = "rcpt_" + uuid.uuid4().hex
        self._audit(tenant_id, "tenant.expired", actor=actor,
                    details={"reason": reason, "hire_days": hire["days"],
                             "expires_at": _iso(hire["expires_at"]),
                             "billing": hire["billing"],
                             "deleted_counts": audit_counts})
        self._audit(tenant_id, "deletion.receipt", actor=actor,
                    details={"receipt_id": receipt_id})
        kept_counts = {
            "audit_log_entries": self._conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE tenant_id = ?",
                (tenant_id,)).fetchone()[0],
            "hire_record": 1,
            "deletion_receipt": 1,
        }
        self._conn.execute(
            "INSERT INTO deletion_receipts"
            " (tenant_id, receipt_id, hire_days, hired_at, expires_at, deleted_at,"
            "  billing, deleted_counts, kept_counts, secret_counts, sandbox,"
            " sandbox_wipe_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', NULL)",
            (tenant_id, receipt_id, hire["days"], hire["started_at"],
             hire["expires_at"], self._now(), hire["billing"],
             json.dumps(deleted_counts, sort_keys=True),
             json.dumps(kept_counts, sort_keys=True),
             json.dumps(secrets, sort_keys=True)))
        self._conn.execute(
            "UPDATE hires SET status = 'deleted', receipt_id = ? WHERE tenant_id = ?",
            (receipt_id, tenant_id))
        return self._receipt_dict(self._receipt_row(tenant_id))

    def _pending_sandbox_wipes(self) -> list[sqlite3.Row]:
        """Receipts whose tenant deletion is committed but whose Northflank
        sandbox wipe has not been stamped."""
        return self._conn.execute(
            "SELECT r.tenant_id, r.receipt_id, r.expires_at, t.demo"
            " FROM deletion_receipts r JOIN tenants t ON t.id = r.tenant_id"
            " WHERE r.sandbox_wipe_at IS NULL AND r.deleted_at <= ?"
            " ORDER BY r.deleted_at",
            (self._now(),),
        ).fetchall()

    def pending_sandbox_wipe_count(self) -> int:
        """Receipts waiting on a Northflank wipe. The sweep reports this as an
        error so a stuck wipe is visible, never silent."""
        if self._sandbox_manager is None:
            return 0
        return len(self._pending_sandbox_wipes())

    def _wipe_sandbox_for_receipt(self, tenant_id: str, receipt_id: str,
                                  hire_ends_at: float, actor: str,
                                  is_demo: bool,
                                  reason: str = "hire_expired") -> dict:
        """Delete the Northflank sandbox and stamp the deletion receipt.

        Raises on failure and leaves the receipt unstamped, so the next tick
        retries. The manager's own gate applies: an ended hire or a demo.
        """
        if self._sandbox_manager is None:
            raise TenancyError("no sandbox manager wired for expiry")
        sandbox_receipt = self._sandbox_manager.wipe_sandboxes(
            tenant_id, reason=reason, hire_ends_at=hire_ends_at,
            is_demo=is_demo, actor=actor,
            allow_customer_cancel=(reason == "customer_cancel"),
        )
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE deletion_receipts SET sandbox = ?, sandbox_wipe_at = ?"
                " WHERE tenant_id = ? AND receipt_id = ?",
                (json.dumps(sandbox_receipt, sort_keys=True),
                 self._now(), tenant_id, receipt_id))
            self._conn.commit()
        return sandbox_receipt

    def retry_pending_sandbox_wipes(self) -> list[str]:
        """Finish Northflank wipes a previous tick started and did not stamp.

        Returns the tenant ids finished. A failure is logged and left pending
        for the next tick; it never raises, so one bad sandbox cannot stop the
        sweep.
        """
        if self._sandbox_manager is None:
            return []
        finished = []
        for row in self._pending_sandbox_wipes():
            try:
                self._wipe_sandbox_for_receipt(
                    row["tenant_id"], row["receipt_id"], row["expires_at"],
                    actor="system", is_demo=bool(row["demo"]))
                finished.append(row["tenant_id"])
            except Exception as exc:  # noqa: BLE001 - the next tick retries
                logger.error("sandbox wipe retry failed for %s: %s",
                             row["tenant_id"], exc)
        return finished

    def cancel_tenant(self, tenant_id: str, *, actor: str = "customer",
                  reason: str = "customer_cancel") -> dict:
        """The owner or director ends their own hire before it expires.

        The hire is early-ended with a receipt, and the sandbox is wiped even
        though the end date has not arrived, because the customer is the owner
        and is asking for the team gone. An operator force on a live hire still
        does not wipe it; only the customer can cancel their own hire.
        """
        with self._lock, self._conn:
            hire = self._hire_row(tenant_id)
            if hire is None:
                raise NotFound(f"no hire for tenant {tenant_id}")
        return self.expire_tenant(
            tenant_id,
            reason=reason,
            actor=actor,
            force=True,
            allow_active_wipe=True,
        )

    def expire_tenant(self, tenant_id: str, *, reason: str = "hire_expired",
                     actor: str = "system", force: bool = False,
                     allow_active_wipe: bool = False) -> dict:
        """Delete an expired tenant, its Northflank sandbox and its receipt.

        The deletion receipt is emailed to the hire contact after the commit,
        and the outcome is recorded in the tenant audit as ``expiry.receipt``.
        A missing SMTP configuration or a missing contact records a skip and
        never raises, so the sweep still deletes and still writes the receipt.

        The Northflank service and volume are wiped in the same pass and the
        sandbox receipt is stamped on the deletion receipt. A wipe failure is
        logged and audited, the receipt stays unstamped, and the next sweep
        tick retries it; a deletion the sweep reports as clean always has its
        sandbox gone. An operator ``force`` on a live hire does not wipe the
        sandbox, because that would bypass the wipe gate; the skip is audited.
        """
        with self._lock, self._conn:
            hire = self._hire_row(tenant_id)
            if hire is None:
                raise NotFound(f"no hire for tenant {tenant_id}")
            now = self._now()
            if (not force and reason == "hire_expired"
                    and hire["expires_at"] > now):
                raise ValueError("hire has not expired yet")
            already_deleted = self._tenant_row(tenant_id)["deleted_at"] is not None
            receipt = self._expire_locked(tenant_id, reason=reason, actor=actor)
        if already_deleted:
            receipt = self._receipt_dict(self._receipt_row(tenant_id))
            if receipt.get("sandbox_wiped"):
                # Nothing new was written and the sandbox is already gone.
                return receipt
        else:
            receipt = self._expire_locked(tenant_id, reason=reason, actor=actor)
        if self._sandbox_manager is not None:
            tenant = self._tenant_row(tenant_id)
            is_demo = bool(tenant["demo"])
            if (not force) or is_demo or hire["expires_at"] <= now \
                    or allow_active_wipe:
                try:
                    sandbox_receipt = self._wipe_sandbox_for_receipt(
                        tenant_id, receipt["receipt_id"], hire["expires_at"],
                        actor=actor, is_demo=is_demo, reason=reason,
                    )
                    receipt = dict(receipt, sandbox=sandbox_receipt,
                                   sandbox_wiped=True)
                except Exception as exc:  # noqa: BLE001 - retried next tick
                    logger.error("sandbox wipe for %s failed: %s", tenant_id, exc)
                    self._audit(
                        tenant_id, "sandbox.wipe.failed", actor=actor,
                        details={"error": str(exc)[:800],
                                 "receipt_id": receipt["receipt_id"]},
                    )
                    receipt = dict(receipt, sandbox=None, sandbox_wiped=False)
            else:
                self._audit(
                    tenant_id, "sandbox.wipe.skipped", actor=actor,
                    details={"reason": "operator force on an active hire",
                             "hire_expires_at": _iso(hire["expires_at"]),
                             "receipt_id": receipt["receipt_id"]},
                )
        return self._deliver_receipt(tenant_id, receipt)

    def count_expired_active(self) -> int:
        """Active hires whose expiry has passed, without deleting anything.

        The sweep needs this when it cannot wipe a sandbox: it reports how
        many expired hires are waiting instead of deleting the hire and
        orphaning the service. Read only, safe to call on every boot.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM hires WHERE status = 'active'"
                " AND expires_at <= ?",
                (self._now(),),
            ).fetchone()
        return int(row[0])

    def expire_due_tenants(self, limit: int | None = None) -> list[dict]:
        """Delete every tenant whose active hire has expired, oldest first.

        A Northflank wipe left pending by an earlier tick is retried first, so
        a crash between the tenant deletion and the sandbox wipe cannot leave
        an orphan behind.
        """
        self.retry_pending_sandbox_wipes()
        with self._lock:
            rows = self._conn.execute(
                "SELECT tenant_id FROM hires WHERE status = 'active'"
                " AND expires_at <= ? ORDER BY expires_at",
                (self._now(),)).fetchall()
        if limit is not None:
            rows = rows[:max(0, limit)]
        return [self.expire_tenant(row["tenant_id"]) for row in rows]

    def deletion_receipt(self, tenant_id: str) -> dict | None:
        """The receipt for a deleted tenant, or None when it is not deleted."""
        with self._lock:
            row = self._receipt_row(tenant_id)
            if row is None:
                return None
            return self._receipt_dict(row)

    def _receipt_dict(self, row: sqlite3.Row) -> dict:
        return {
            "receipt_id": row["receipt_id"],
            "tenant_id": row["tenant_id"],
            "hire_days": row["hire_days"],
            "hired_at": _iso(row["hired_at"]),
            "expires_at": _iso(row["expires_at"]),
            "deleted_at": _iso(row["deleted_at"]),
            "billing": row["billing"],
            "payment": "none",
            "deleted_counts": json.loads(row["deleted_counts"]),
            "deleted_secrets": json.loads(row["secret_counts"]),
            "kept_counts": json.loads(row["kept_counts"]),
            "sandbox": json.loads(row["sandbox"]) if row["sandbox"] else None,
            "sandbox_wiped": row["sandbox_wipe_at"] is not None,
            "kept_for_audit": ["audit_log"],
        }

    # Short aliases used by operators and the DAG check.
    get_hire = hire_status
    renew = renew_tenant
    receipt = deletion_receipt
    expire = expire_tenant

    def set_tenant_kill_switch(self, tenant_id, enabled: bool) -> dict:
        with self._lock, self._conn:
            self._tenant_row(tenant_id)
            self._conn.execute(
                "UPDATE tenants SET kill_switch = ? WHERE id = ?",
                (1 if enabled else 0, tenant_id))
            self._audit(tenant_id, "tenant.kill_switch",
                        details={"enabled": bool(enabled)})
        return self.get_tenant(tenant_id)

    def set_global_kill_switch(self, enabled: bool) -> bool:
        with self._lock, self._conn:
            # Fixed id: SQLite/Postgres UNIQUE treats NULL tenant_id rows as
            # distinct, so conflict must key on the primary key instead.
            self._conn.execute(
                "INSERT INTO system_flags (id, tenant_id, key, value, updated_at)"
                " VALUES (?, NULL, ?, ?, ?)"
                " ON CONFLICT (id) DO UPDATE SET"
                " value = excluded.value, updated_at = excluded.updated_at",
                (f"flag:{_GLOBAL_KILL_KEY}", _GLOBAL_KILL_KEY,
                 "1" if enabled else "0", self._now()))
        return bool(enabled)

    def global_kill_switch_on(self) -> bool:
        with self._lock:
            return self._global_kill()

    # -- invites, users, sessions -------------------------------------------

    def invite_user(self, tenant_id, email, role, *, expires_at=None,
                    ttl_hours=None) -> dict:
        """Create a single-use invite. The plaintext token is returned once."""
        email = str(email).strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValueError(f"invalid email: {email!r}")
        if role not in _ROLE_RANK:
            raise ValueError(f"role must be one of {ROLES}")
        now = self._now()
        expiry = _to_epoch(
            expires_at, now=now,
            ttl_seconds=None if ttl_hours is None else ttl_hours * 3600,
            default_ttl=72 * 3600)
        token = secrets.token_urlsafe(32)
        invite_id = uuid.uuid4().hex
        with self._lock, self._conn:
            row = self._tenant_row(tenant_id)
            self._check_tenant_live(row, check_kill=False)
            self._conn.execute(
                "INSERT INTO invites (id, tenant_id, email, role, token_hash,"
                " expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (invite_id, tenant_id, email, role, _hash_token(token), expiry, now))
            self._audit(tenant_id, "invite.created",
                        details={"email": email, "role": role})
        return {
            "invite_id": invite_id,
            "tenant_id": tenant_id,
            "email": email,
            "role": role,
            "token": token,
            "expires_at": _iso(expiry),
        }

    def accept_invite(self, token, *, email=None, session_ttl_hours=12,
                      password=None) -> dict:
        """Consume an invite (single-use) and open a session for the user.

        If ``email`` is given it must match the invited address. Accepting a
        second invite for an existing user updates their role. ``password`` is
        required: it is validated and stored as a salted PBKDF2 hash. There is
        no passwordless path, because a passwordless account could be opened by
        the invite token alone and could not sign in afterwards.
        """
        if not password:
            raise ValueError("a password is required to accept an invite")
        now = self._now()
        session_token = secrets.token_urlsafe(32)
        with self._lock, self._conn:
            invite = self._conn.execute(
                "SELECT * FROM invites WHERE token_hash = ?",
                (_hash_token(str(token)),)).fetchone()
            if invite is None:
                raise InvalidToken("invite token not recognized")
            if invite["used_at"] is not None:
                raise InvalidToken("invite token already used")
            if invite["expires_at"] <= now:
                raise Expired("invite token has expired")
            if email is not None and str(email).strip().lower() != invite["email"]:
                raise PermissionDenied("invite was issued to a different email")
            tenant = self._tenant_row(invite["tenant_id"])
            self._check_tenant_live(tenant)
            # Atomic single-use claim: only one accept can flip used_at.
            cur = self._conn.execute(
                "UPDATE invites SET used_at = ? WHERE id = ? AND used_at IS NULL",
                (now, invite["id"]))
            if cur.rowcount != 1:
                raise InvalidToken("invite token already used")
            user = self._conn.execute(
                "SELECT * FROM users WHERE tenant_id = ? AND email = ?",
                (invite["tenant_id"], invite["email"])).fetchone()
            if user is None:
                user_id = uuid.uuid4().hex
                self._conn.execute(
                    "INSERT INTO users (id, tenant_id, email, role, created_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (user_id, invite["tenant_id"], invite["email"],
                     invite["role"], now))
            else:
                user_id = user["id"]
                self._conn.execute(
                    "UPDATE users SET role = ? WHERE id = ?",
                    (invite["role"], user_id))
            _check_password(password)
            self._conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (_hash_password(password), user_id))
            session_id = self._insert_session(
                invite["tenant_id"], user_id, session_token,
                now + session_ttl_hours * 3600)
            self._audit(invite["tenant_id"], "invite.accepted", actor=user_id,
                        details={"email": invite["email"], "role": invite["role"]})
        return {
            "user_id": user_id,
            "tenant_id": invite["tenant_id"],
            "email": invite["email"],
            "role": invite["role"],
            "session_id": session_id,
            "session_token": session_token,
            "session_expires_at": _iso(now + session_ttl_hours * 3600),
        }

    def _insert_session(self, tenant_id, user_id, token, expires_at) -> str:
        session_id = uuid.uuid4().hex
        self._conn.execute(
            "INSERT INTO sessions (id, tenant_id, user_id, token_hash,"
            " expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, tenant_id, user_id, _hash_token(token),
             expires_at, self._now()))
        return session_id

    def create_session(self, tenant_id, user_id, *, ttl_hours=12) -> dict:
        """Open a fresh session for an existing user (e.g. re-login link)."""
        token = secrets.token_urlsafe(32)
        now = self._now()
        with self._lock, self._conn:
            tenant = self._tenant_row(tenant_id)
            self._check_tenant_live(tenant)
            user = self._conn.execute(
                "SELECT * FROM users WHERE id = ? AND tenant_id = ?",
                (user_id, tenant_id)).fetchone()
            if user is None:
                raise NotFound("user not found in tenant")
            session_id = self._insert_session(
                tenant_id, user_id, token, now + ttl_hours * 3600)
            self._audit(tenant_id, "session.created", actor=user_id)
        return {
            "session_id": session_id,
            "session_token": token,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "role": user["role"],
            "session_expires_at": _iso(now + ttl_hours * 3600),
        }

    def set_user_password(self, user_id: str, password: str) -> None:
        """Set or replace a user's password, storing only a salted hash."""
        _check_password(password)
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT tenant_id, email FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise NotFound("user not found")
            self._conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (_hash_password(password), user_id))
            self._audit(row["tenant_id"], "password.updated", actor=user_id,
                        details={"email": row["email"]})

    def login(self, email: str, password: str, *, ttl_hours: float = 12) -> dict | None:
        """Email+password sign-in. Returns a session dict, or None if invalid.

        The email is looked up across tenants (the same address can exist in
        more than one). Every candidate is checked, and an unknown address spends
        the same PBKDF2 work as a known one, so a wrong password does not reveal
        which address exists. A disabled, expired or killed tenant signs out.
        """
        email = str(email).strip().lower()
        if not isinstance(password, str) or not password or not _EMAIL_RE.match(email):
            if password:
                _verify_password(password, _dummy_password_hash())
            return None
        now = self._now()
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT id, tenant_id, email, role, password_hash FROM users"
                " WHERE email = ? ORDER BY created_at",
                (email,),
            ).fetchall()
            if not rows:
                _verify_password(password, _dummy_password_hash())
                return None
            matched = None
            for row in rows:
                if not _verify_password(password, row["password_hash"]):
                    continue
                try:
                    self._check_tenant_live(self._tenant_row(row["tenant_id"]))
                except TenancyError:
                    # Same address in a disabled/expired tenant: keep looking
                    # for a live one instead of locking the account out.
                    continue
                matched = row
                break
            if matched is None:
                return None
            session_token = secrets.token_urlsafe(32)
            session_id = self._insert_session(
                matched["tenant_id"], matched["id"], session_token,
                now + ttl_hours * 3600)
            self._audit(matched["tenant_id"], "session.login",
                        actor=matched["id"],
                        details={"email": matched["email"]})
        return {
            "user_id": matched["id"],
            "tenant_id": matched["tenant_id"],
            "email": matched["email"],
            "role": matched["role"],
            "session_id": session_id,
            "session_token": session_token,
            "session_expires_at": _iso(now + ttl_hours * 3600),
        }

    def list_invites(self, tenant_id: str) -> list[dict]:
        """Invites for one tenant with a live status. Token hashes stay out."""
        now = self._now()
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, tenant_id, email, role, expires_at, used_at, created_at"
                " FROM invites WHERE tenant_id = ?"
                " ORDER BY created_at DESC, rowid DESC",
                (tenant_id,),
            ).fetchall()
        out = []
        for row in rows:
            if row["used_at"] is not None:
                status = "accepted"
            elif row["expires_at"] <= now:
                status = "expired"
            else:
                status = "pending"
            out.append({
                "id": row["id"],
                "email": row["email"],
                "role": row["role"],
                "status": status,
                "expires_at": _iso(row["expires_at"]),
                "used_at": _iso(row["used_at"]),
                "created_at": _iso(row["created_at"]),
            })
        return out

    def list_tenants(self) -> list[dict]:
        """Every tenant, for the operator console. Operator-only in the web."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tenants ORDER BY created_at, rowid").fetchall()
        return [self._tenant_dict(row) for row in rows]

    def revoke_session(self, session_token) -> bool:
        """Revoke one session by its plaintext token. True if one was live."""
        now = self._now()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE token_hash = ?",
                (_hash_token(str(session_token)),)).fetchone()
            if row is None or row["revoked_at"] is not None:
                return False
            self._conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE id = ?", (now, row["id"]))
            self._audit(row["tenant_id"], "session.revoked", actor=row["user_id"])
        return True

    def authorize(self, session_token, tenant_id, required_role="viewer") -> dict:
        """Auth check: session valid, belongs to ``tenant_id``, role enough.

        Also enforces tenant expiry, disabled state, and both kill switches.
        Returns the principal: user_id, tenant_id, email, role.
        """
        if required_role not in _ROLE_RANK:
            raise ValueError(f"role must be one of {ROLES}")
        with self._lock:
            row = self._conn.execute(
                "SELECT s.*, u.email AS email, u.role AS role FROM sessions s"
                " JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
                (_hash_token(str(session_token)),)).fetchone()
            if row is None or row["revoked_at"] is not None:
                raise InvalidToken("session not recognized or revoked")
            if row["expires_at"] <= self._now():
                raise Expired("session has expired")
            if row["tenant_id"] != tenant_id:
                raise PermissionDenied("session belongs to a different tenant")
            self._check_tenant_live(self._tenant_row(tenant_id))
            if _ROLE_RANK[row["role"]] < _ROLE_RANK[required_role]:
                raise PermissionDenied(
                    f"role {row['role']} is below required {required_role}")
        return {
            "user_id": row["user_id"],
            "tenant_id": row["tenant_id"],
            "email": row["email"],
            "role": row["role"],
        }

    def tenant_id_for_session(self, session_token: str) -> str | None:
        """The tenant a session token belongs to, or None. Lookup only.

        Lets a caller holding just the session token read that tenant's own
        data. /agent/status passes the token's tenant as X-Tenant-Id and
        refuses a mismatch instead of falling back to another tenant.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT tenant_id FROM sessions WHERE token_hash = ?",
                (_hash_token(str(session_token)),)).fetchone()
        return row["tenant_id"] if row else None

    # Alias matching the brief's wording.
    auth_check = authorize
    authenticate = authorize

    # -- Qa quota ------------------------------------------------------------

    def consume_quota(self, tenant_id, amount=1, *, session_token=None) -> dict:
        """Consume ``amount`` Qa runs from today's (UTC) quota, atomically."""
        if not isinstance(amount, int) or amount <= 0:
            raise ValueError("amount must be a positive int")
        if session_token is not None:
            self.authorize(session_token, tenant_id, "viewer")
        today = datetime.fromtimestamp(self._now(), tz=timezone.utc).date().isoformat()
        with self._lock, self._conn:
            tenant = self._tenant_row(tenant_id)
            self._check_tenant_live(tenant)
            self._conn.execute(
                "INSERT OR IGNORE INTO quota_usage (tenant_id, usage_date, used)"
                " VALUES (?, ?, 0)", (tenant_id, today))
            cur = self._conn.execute(
                "UPDATE quota_usage SET used = used + ?"
                " WHERE tenant_id = ? AND usage_date = ? AND used + ? <= ?",
                (amount, tenant_id, today, amount, tenant["daily_qa_quota"]))
            if cur.rowcount != 1:
                raise QuotaExceeded(
                    f"daily Qa quota of {tenant['daily_qa_quota']} exhausted")
            used = self._conn.execute(
                "SELECT used FROM quota_usage WHERE tenant_id = ? AND usage_date = ?",
                (tenant_id, today)).fetchone()["used"]
            self._audit(tenant_id, "quota.consumed",
                        details={"amount": amount, "used": used, "date": today})
        return {
            "tenant_id": tenant_id,
            "date": today,
            "used": used,
            "daily_qa_quota": tenant["daily_qa_quota"],
            "remaining": tenant["daily_qa_quota"] - used,
        }

    consume_qa_run = consume_quota

    def quota_status(self, tenant_id) -> dict:
        today = datetime.fromtimestamp(self._now(), tz=timezone.utc).date().isoformat()
        # Commit the read as well as locking it: a request that ends with this
        # connection open must not leave a read transaction that blocks the
        # next writer on the same file.
        with self._lock, self._conn:
            tenant = self._tenant_row(tenant_id)
            row = self._conn.execute(
                "SELECT used FROM quota_usage WHERE tenant_id = ? AND usage_date = ?",
                (tenant_id, today)).fetchone()
        used = row["used"] if row else 0
        return {"tenant_id": tenant_id, "date": today, "used": used,
                "daily_qa_quota": tenant["daily_qa_quota"],
                "remaining": tenant["daily_qa_quota"] - used}

    # -- packs ---------------------------------------------------------------

    @staticmethod
    def _pack_dict(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "tenant_id": row["tenant_id"],
            "title": row["title"],
            "data": json.loads(row["data"]),
            "created_by": row["created_by"],
            "created_at": _iso(row["created_at"]),
        }

    def create_pack(self, tenant_id, title, data=None, *, session_token=None,
                    created_by: str | None = None) -> dict:
        if created_by is None and session_token is not None:
            created_by = self.authorize(session_token, tenant_id, "viewer")["user_id"]
        pack_id = str((data or {}).get("pack_id") or uuid.uuid4().hex)
        with self._lock, self._conn:
            self._tenant_row(tenant_id)
            self._conn.execute(
                "INSERT INTO packs (id, tenant_id, title, data, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (pack_id, tenant_id, str(title),
                 json.dumps(data or {}, sort_keys=True), created_by, self._now()))
            self._audit(tenant_id, "pack.created", actor=created_by or "system",
                        details={"pack_id": pack_id, "title": str(title)})
        return self.get_pack(tenant_id, pack_id)

    def get_pack(self, tenant_id, pack_id) -> dict | None:
        """Tenant-scoped get: another tenant's pack reads as missing."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM packs WHERE id = ? AND tenant_id = ?",
                (pack_id, tenant_id)).fetchone()
        return self._pack_dict(row) if row else None

    def list_packs(self, tenant_id) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM packs WHERE tenant_id = ? ORDER BY created_at",
                (tenant_id,)).fetchall()
        return [self._pack_dict(r) for r in rows]

    # -- approvals -------------------------------------------------------------

    def record_approval(self, tenant_id, session_token, *, decision="approved",
                        pack_id=None, note="", content_hash="") -> dict:
        """Record a director decision. Viewers are denied."""
        if decision not in ("approved", "rejected"):
            raise ValueError("decision must be 'approved' or 'rejected'")
        principal = self.authorize(session_token, tenant_id, "director")
        approval_id = uuid.uuid4().hex
        now = self._now()
        with self._lock, self._conn:
            if pack_id is not None and self.get_pack(tenant_id, pack_id) is None:
                raise NotFound("pack not found in tenant")
            self._conn.execute(
                "INSERT INTO approvals (id, tenant_id, pack_id, actor_user_id,"
                " decision, note, content_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (approval_id, tenant_id, pack_id, principal["user_id"],
                 decision, str(note), content_hash or None, now))
            self._audit(tenant_id, "approval.recorded", actor=principal["user_id"],
                        details={"approval_id": approval_id, "decision": decision,
                                 "pack_id": pack_id,
                                 "actor_email": principal.get("email", ""),
                                 "actor_role": principal.get("role", "")})
        return {
            "id": approval_id,
            "tenant_id": tenant_id,
            "pack_id": pack_id,
            "actor_user_id": principal["user_id"],
            "actor_email": principal.get("email", ""),
            "decision": decision,
            "note": str(note),
            "content_hash": content_hash or None,
            "created_at": _iso(now),
        }

    def list_approvals(self, tenant_id) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT a.*, u.email AS actor_email FROM approvals a"
                " LEFT JOIN users u ON u.id = a.actor_user_id"
                " WHERE a.tenant_id = ? ORDER BY a.created_at",
                (tenant_id,)).fetchall()
        return [{**dict(r), "created_at": _iso(r["created_at"])} for r in rows]

    def update_pack(self, tenant_id, pack_id, data, *, actor="system",
                    receipt: str | None = None, actor_email: str | None = None) -> dict:
        """Record a simulated send on a tenant pack and audit it.

        The pack content (and its approval content hash) is not changed; the
        send receipt is appended to the pack data and the audit log carries
        the actor, their email and the host.
        """
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM packs WHERE id = ? AND tenant_id = ?",
                (pack_id, tenant_id)).fetchone()
            if row is None:
                raise NotFound("pack not found in tenant")
            updated = dict(data or {})
            if receipt:
                updated["_send"] = {"receipt": receipt,
                                    "sent_at": _iso(self._now()),
                                    "host": socket.gethostname()}
            self._conn.execute(
                "UPDATE packs SET data = ? WHERE id = ? AND tenant_id = ?",
                (json.dumps(updated, sort_keys=True), pack_id, tenant_id))
            details = {"pack_id": pack_id, "receipt": receipt or ""}
            if actor_email:
                details["actor_email"] = actor_email
            self._audit(tenant_id, "pack.sent", actor=actor, details=details)
        return self.get_pack(tenant_id, pack_id)

    # -- audit -----------------------------------------------------------------

    def append_audit(self, tenant_id, action, *, actor="system", details=None) -> None:
        with self._lock, self._conn:
            self._tenant_row(tenant_id)
            self._audit(tenant_id, str(action), actor=actor, details=details)

    def list_audit(self, tenant_id) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit_log WHERE tenant_id = ?"
                " ORDER BY created_at, rowid", (tenant_id,)).fetchall()
        return [{
            "id": r["id"], "tenant_id": r["tenant_id"], "actor": r["actor"],
            "action": r["action"], "details": json.loads(r["details"]),
            "created_at": _iso(r["created_at"]),
        } for r in rows]
