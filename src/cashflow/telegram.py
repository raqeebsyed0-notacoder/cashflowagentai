"""Per-tenant Telegram credentials and the Telegram Bot API calls.

This is the Python port of the LeadJin Jin pattern
(work/leadjin/test-jin/app/src/services/jinTelegram.ts and
app/src/components/JinTelegramPanel.tsx, routes app/server.ts
/api/jin/telegram, /api/jin/telegram/test, /api/jin/telegram/send).

Storage
-------
One row per tenant in the tenant data store. The bot token is encrypted at
rest with the same Fernet key the model brain uses (see
cashflow.tenant_brain.encrypt_secret), so there is no plaintext token in the
table and no second key file. status() never carries the token: only its last
four characters are shown. No page, status, log or audit entry receives the
token.

The two Bot API calls this module makes are:
  * getMe       - who is this bot? Used by Test connection. Sends nothing.
  * sendMessage - one message to the stored chat id. Used only by Send test
                  message, an explicit button, and never on the demo tenant.

No webhook is registered or read. Qafloor never sets one, so the webhook state
reported to the page is always "Not set". The token is never used for anything
else: no polling, no edits, no forwarding, and never a founder or host key.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import tenant_brain

API_BASE = "https://api.telegram.org"
TABLE = "telegram_config"
MAX_TOKEN_CHARS = 200
MAX_CHAT_ID_CHARS = 64
MAX_ALLOWED_USERS_CHARS = 500
MAX_TEXT_CHARS = 4096
MAX_ERROR_CHARS = 300

Opener = Callable[..., Any]

#: The BotFather steps shown under the panel, in order. English only, per the
#: product UI rule.
SETUP_STEPS: tuple[str, ...] = (
    "Open Telegram and start a chat with @BotFather.",
    "Send /newbot, choose a name, then a username that ends in \"bot\".",
    "Copy the token BotFather replies with (it looks like 8123456789:AAF...).",
    "Start a chat with @userinfobot and copy your numeric user id. Add that "
    "id to the allowed users list so only your team can talk to Qa.",
)

#: A bot token is digits, a colon, then the secret part.
TOKEN_RE = re.compile(r"^\d{6,}:[A-Za-z0-9_-]{30,}$")
#: Telegram chat and user ids are whole numbers. Group and channel ids are
#: negative (-100...), which the optional sign allows. The source pattern is
#: three or more digits, which also keeps older small ids from being dropped.
ID_RE = re.compile(r"^-?\d{3,}$")


class TelegramError(Exception):
    """Base class for Telegram storage and validation errors."""


class TelegramConfigError(TelegramError):
    """The saved input is invalid. Nothing is stored."""


class TelegramNotConfigured(TelegramError):
    """No token or no chat id is stored for the tenant."""


@dataclass(frozen=True)
class TelegramStatus:
    """What a page or a status may show. Never carries the token."""

    configured: bool
    token_hint: str | None
    bot_username: str | None
    bot_name: str | None
    allowed_users: tuple[str, ...]
    chat_id: str | None
    last_test_at: str | None
    last_test_ok: bool | None
    last_error: str
    webhook: str
    steps: tuple[str, ...]
    polling: bool = True
    last_update_at: str | None = None
    pairing_waiting: bool = False
    read_error: bool = False
    allowed_users_rejected: tuple[str, ...] = ()

    def unavailable(self, reason: str) -> "TelegramStatus":
        return TelegramStatus(
            configured=False,
            token_hint=None,
            bot_username=None,
            bot_name=None,
            allowed_users=(),
            chat_id=None,
            last_test_at=None,
            last_test_ok=None,
            last_error="",
            webhook="Not set",
            steps=SETUP_STEPS,
            polling=False,
            last_update_at=None,
            pairing_waiting=False,
            read_error=True,
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_path() -> Path:
    override = os.environ.get("QAFLOOR_TELEGRAM_DB", "").strip()
    if override:
        return Path(override)
    return tenant_brain.data_dir() / "telegram.sqlite"


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            tenant_id TEXT PRIMARY KEY,
            token_blob BLOB,
            masked_token TEXT NOT NULL DEFAULT '',
            allowed_users TEXT NOT NULL DEFAULT '',
            chat_id TEXT,
            bot_username TEXT,
            bot_name TEXT,
            last_test_at TEXT,
            last_test_ok INTEGER,
            last_error TEXT,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.commit()
    _ensure_columns(conn)


#: Columns added by lane G on top of the panel table. SQLite cannot add a
#: column to a table that already has it, so each is checked first.
_EXTRA_COLUMNS = (
    ("poll_offset", "INTEGER NOT NULL DEFAULT 0"),
    ("polling", "INTEGER NOT NULL DEFAULT 1"),
    ("last_update_at", "TEXT"),
    ("pairing_id", "TEXT"),
    ("pairing_poll_token", "TEXT"),
    ("pairing_expires_at", "TEXT"),
    ("pairing_qr", "TEXT"),
    ("pairing_link", "TEXT"),
    #: Parts of the allowed ids the user typed that are not numeric ids.
    #: Stored so the Agent page can show them instead of dropping them
    #: silently.
    ("allowed_users_rejected", "TEXT NOT NULL DEFAULT ''"),
)


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Add the lane G columns to a table created before them.

    Existing installs keep their rows; a missing column is filled with its
    default and never rewritten.
    """
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    for name, ddl in _EXTRA_COLUMNS:
        if name not in existing:
            conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {name} {ddl}")
    conn.commit()


def _row(conn: sqlite3.Connection, tenant_id: str) -> sqlite3.Row | None:
    return conn.execute(
        f"SELECT * FROM {TABLE} WHERE tenant_id = ?", (tenant_id,)
    ).fetchone()


def _mask(secret: str) -> str:
    if len(secret) <= 8:
        return "ending ••••"
    return f"ending ••••{secret[-4:]}"


def looks_like_bot_token(token: str) -> bool:
    """A token has to look like BotFather's: digits, a colon, then the secret."""
    return TOKEN_RE.match(str(token or "").strip()) is not None


def parse_allowed_users_detailed(value: str | list[str] | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Split an allowed-users field into the ids kept and the parts rejected.

    Both lists keep the input order and drop duplicates inside themselves. A
    part is rejected when it is not a whole numeric id, so "abc" and "11a" are
    named to the person who typed them instead of vanishing.
    """
    if value is None:
        return (), ()
    parts = value if isinstance(value, list) else str(value).replace(";", ",").split(",")
    valid: list[str] = []
    rejected: list[str] = []
    for part in parts:
        candidate = str(part).strip()
        if not candidate:
            continue
        if not ID_RE.match(candidate):
            rejected.append(candidate)
            continue
        if candidate not in valid:
            valid.append(candidate)
    return tuple(valid), tuple(rejected)


def parse_allowed_users(value: str | list[str] | None) -> tuple[str, ...]:
    """Keep the numeric ids, drop everything else, keep the order.

    Kept for the callers that only need the ids. The Agent page and the save
    path use :func:`parse_allowed_users_detailed` so a rejected part is
    reported rather than dropped.
    """
    return parse_allowed_users_detailed(value)[0]


def _clean_chat_id(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if not ID_RE.match(text):
        raise TelegramConfigError("The chat id must be a number, with a leading minus for a group or channel.")
    if len(text) > MAX_CHAT_ID_CHARS:
        raise TelegramConfigError("The chat id is too long.")
    return text


#: save_config keeps a field it is not given and clears one it is given as an
#: empty string. The sentinel keeps those two cases apart from None.
_KEEP = object()


def save_config(
    tenant_id: str,
    *,
    token: str | None = None,
    allowed_users: str | list[str] | None = None,
    chat_id: str | None = None,
) -> dict[str, Any]:
    """Store one tenant's Telegram credentials. Does not verify the token.

    A blank token keeps the stored token. A new token clears the previous bot
    identity until it is tested again. A blank allowed-users or chat id field
    clears that field. Returns {"ok": True} or {"ok": False, "reason": ...}.
    """
    clean_token: str | None = None
    if token is not None and str(token).strip() != "":
        candidate = str(token).strip()
        if len(candidate) > MAX_TOKEN_CHARS:
            return {"ok": False, "reason": "The token is too long."}
        if not looks_like_bot_token(candidate):
            return {
                "ok": False,
                "reason": "That does not look like a BotFather token. It should "
                "start with digits, a colon, then a long secret.",
            }
        clean_token = candidate

    keep_allowed = allowed_users is None
    keep_chat = chat_id is None
    if not keep_allowed:
        clean_allowed, rejected_allowed = parse_allowed_users_detailed(allowed_users)
    else:
        clean_allowed = ()
        rejected_allowed = None
    if keep_chat:
        clean_chat: str | None | object = _KEEP
    elif str(chat_id).strip() == "":
        clean_chat = None
    else:
        try:
            clean_chat = _clean_chat_id(chat_id)
        except TelegramConfigError as exc:
            return {"ok": False, "reason": str(exc)}

    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            current = _row(conn, tenant_id)
            token_blob = current["token_blob"] if current is not None else None
            masked = current["masked_token"] if current is not None else ""
            if clean_token is not None:
                token_blob = tenant_brain.encrypt_secret(clean_token)
                masked = _mask(clean_token)
            allowed_text = (
                (",".join(clean_allowed) if clean_allowed is not None else "")
                if not keep_allowed
                else (current["allowed_users"] if current is not None else "")
            )
            rejected_text = (
                ",".join(rejected_allowed)
                if not keep_allowed
                else (current["allowed_users_rejected"]
                      if current is not None else "")
            )
            if clean_chat is _KEEP:
                chat_value = current["chat_id"] if current is not None else None
            else:
                chat_value = clean_chat  # None clears the stored chat id
            if current is None:
                conn.execute(
                    f"INSERT INTO {TABLE} "
                    "(tenant_id, token_blob, masked_token, allowed_users, "
                    "allowed_users_rejected, chat_id, "
                    " bot_username, bot_name, last_test_at, last_test_ok, last_error, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, '', ?)",
                    (tenant_id, token_blob, masked, allowed_text, rejected_text,
                     chat_value, _now()),
                )
            else:
                conn.execute(
                    f"UPDATE {TABLE} SET token_blob = ?, masked_token = ?, "
                    "allowed_users = ?, allowed_users_rejected = ?, chat_id = ?, "
                    "updated_at = ? WHERE tenant_id = ?",
                    (token_blob, masked, allowed_text, rejected_text, chat_value,
                     _now(), tenant_id),
                )
            if clean_token is not None:
                # A changed token invalidates the old identity until tested.
                conn.execute(
                    f"UPDATE {TABLE} SET bot_username = NULL, bot_name = NULL, "
                    "last_test_ok = NULL, last_error = '' WHERE tenant_id = ?",
                    (tenant_id,),
                )
            conn.commit()
        finally:
            conn.close()
    return {"ok": True}


def active_token(tenant_id: str) -> str | None:
    """The decrypted token for one tenant. Internal: never log or return it."""
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        if row is None or not row["token_blob"]:
            return None
        blob = row["token_blob"]
        try:
            return tenant_brain.decrypt_telegram_secret(blob)
        except tenant_brain.BrainError:
            # Rows written before the domain split used the shared key.
            plaintext = tenant_brain.decrypt_secret(blob)
            conn.execute(
                f"UPDATE {TABLE} SET token_blob = ?, updated_at = ? "
                "WHERE tenant_id = ?",
                (tenant_brain.encrypt_telegram_secret(plaintext), _now(), tenant_id),
            )
            conn.commit()
            return plaintext
    finally:
        conn.close()


def telegram_has_credential(tenant_id: str) -> bool:
    return active_token(tenant_id) is not None


def count_for_tenant(tenant_id: str) -> int:
    """How many credential rows exist for one tenant. 0 when the store has none.

    The wipe uses this before deleting, so it can report the count in the
    receipt and skip the delete when there was nothing to remove.
    """
    path = db_path()
    if not path.exists():
        return 0
    conn = _connect()
    try:
        _init_schema(conn)
        return conn.execute(
            f"SELECT COUNT(*) FROM {TABLE} WHERE tenant_id = ?",
            (tenant_id,)).fetchone()[0]
    finally:
        conn.close()


def remove_config(tenant_id: str) -> bool:
    """Delete one tenant's Telegram credentials. True when a row was removed.

    Used by the deletion wipe: the bot token, the allowed users and the chat
    id must not survive the hire ending. Removing the row is the whole
    deletion on our side; Bot API has no revoke call, so the customer should
    regenerate the token in BotFather before reusing the bot.
    """
    if not db_path().exists():
        return False
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            cur = conn.execute(
                f"DELETE FROM {TABLE} WHERE tenant_id = ?", (tenant_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def status(tenant_id: str) -> TelegramStatus:
    """Stored state for one tenant. The token is never included."""
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        if row is None:
            return TelegramStatus(
                configured=False,
                token_hint=None,
                bot_username=None,
                bot_name=None,
                allowed_users=(),
                chat_id=None,
                last_test_at=None,
                last_test_ok=None,
                last_error="",
                webhook="Not set",
                steps=SETUP_STEPS,
            )
        return TelegramStatus(
            configured=bool(row["token_blob"]),
            token_hint=row["masked_token"] or None,
            bot_username=row["bot_username"],
            bot_name=row["bot_name"],
            allowed_users=tuple(
                part for part in str(row["allowed_users"] or "").split(",") if part
            ),
            allowed_users_rejected=tuple(
                part for part in str(row["allowed_users_rejected"] or "").split(",")
                if part
            ),
            chat_id=row["chat_id"],
            last_test_at=row["last_test_at"],
            last_test_ok=(
                None if row["last_test_ok"] is None else bool(row["last_test_ok"])
            ),
            last_error=row["last_error"] or "",
            webhook="Not set",
            steps=SETUP_STEPS,
            polling=bool(row["polling"]),
            last_update_at=row["last_update_at"],
            pairing_waiting=bool(row["pairing_id"]),
        )
    finally:
        conn.close()


def _stored_chat_id(tenant_id: str) -> str | None:
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        return row["chat_id"] if row is not None else None
    finally:
        conn.close()


def _record_test(
    tenant_id: str,
    *,
    ok: bool,
    reason: str,
    username: str | None,
    name: str | None,
) -> None:
    checked_at = _now()
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            conn.execute(
                f"UPDATE {TABLE} SET last_test_at = ?, last_test_ok = ?, "
                "last_error = ?, bot_username = COALESCE(?, bot_username), "
                "bot_name = COALESCE(?, bot_name), updated_at = ? "
                "WHERE tenant_id = ?",
                (
                    checked_at,
                    1 if ok else 0,
                    "" if ok else reason[:MAX_ERROR_CHARS],
                    username,
                    name,
                    checked_at,
                    tenant_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()


def _safe_reason(payload: dict[str, Any], token: str, status_code: int) -> str:
    """A short reason for the page. Never carries the token or a URL."""
    if status_code == 0:
        return "The connection to Telegram could not be reached."
    description = str(payload.get("description") or "")
    description = " ".join(description.split())
    if token:
        description = description.replace(token, "…")
    description = description.strip()
    if not description:
        description = f"HTTP {status_code}"
    return description[:MAX_ERROR_CHARS]


def _api(
    token: str,
    method: str,
    *,
    payload: dict[str, Any] | None = None,
    opener: Opener | None = None,
    timeout: float = 20.0,
) -> tuple[int, dict[str, Any]]:
    """One Bot API call. Returns (http status, parsed body).

    The token travels only in the path, and a transport failure is reported as
    a status of 0 with no exception text, so a URL or a token cannot leak into
    a reason shown on the page.
    """
    url = f"{API_BASE}/bot{token}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with (opener or urllib.request.urlopen)(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        try:
            return exc.code, json.loads(body or "{}")
        except json.JSONDecodeError:
            return exc.code, {}
    except Exception:
        return 0, {}
    try:
        return 200, json.loads(body or "{}")
    except json.JSONDecodeError:
        return 200, {}


def test_connection(
    tenant_id: str,
    *,
    opener: Opener | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Ask Telegram who the bot is. getMe only: nothing is sent.

    The answer, not a hope, is the status. A failure keeps the stored token
    and records the reason without it.
    """
    token = active_token(tenant_id)
    if not token:
        return {"ok": False, "reason": "not_configured"}
    status_code, payload = _api(token, "getMe", opener=opener, timeout=timeout)
    if status_code != 200 or not payload.get("ok"):
        reason = _safe_reason(payload, token, status_code)
        _record_test(tenant_id, ok=False, reason=reason, username=None, name=None)
        return {"ok": False, "reason": reason}
    result = payload.get("result") or {}
    username = result.get("username") or None
    name = result.get("first_name") or None
    _record_test(tenant_id, ok=True, reason="", username=username, name=name)
    return {"ok": True, "bot_username": username, "bot_name": name}


def send_message(
    tenant_id: str,
    text: str,
    *,
    opener: Opener | None = None,
    timeout: float = 20.0,
    demo: bool = False,
) -> dict[str, Any]:
    """Send one message as the tenant's bot, to the stored chat id.

    Only the explicit Send test message button calls this, only with a stored
    chat id, and never on the demo tenant, which is read only.
    """
    if demo:
        return {"ok": False, "reason": "demo_read_only"}
    token = active_token(tenant_id)
    if not token:
        return {"ok": False, "reason": "not_configured"}
    chat_id = _stored_chat_id(tenant_id)
    if not chat_id:
        return {"ok": False, "reason": "chat_id_missing"}
    return _send_chat_id(tenant_id, chat_id, text, opener=opener, timeout=timeout)


def send_to_user(
    tenant_id: str,
    user_id: object,
    text: str,
    *,
    opener: Opener | None = None,
    timeout: float = 20.0,
    demo: bool = False,
) -> dict[str, Any]:
    """Send one message as the tenant's bot to one Telegram user.

    For a private conversation the user id is the chat id, so this answers
    the person who wrote to it. A group uses send_to_chat with the group id.
    """
    if demo:
        return {"ok": False, "reason": "demo_read_only"}
    candidate = str(user_id or "").strip()
    if not ID_RE.match(candidate):
        return {"ok": False, "reason": "bad_user_id"}
    return _send_chat_id(tenant_id, candidate, text, opener=opener, timeout=timeout)


def send_to_chat(
    tenant_id: str,
    chat_id: object,
    text: str,
    *,
    opener: Opener | None = None,
    timeout: float = 20.0,
    demo: bool = False,
) -> dict[str, Any]:
    """Send one message as the tenant's bot to one chat (user or group)."""
    if demo:
        return {"ok": False, "reason": "demo_read_only"}
    candidate = str(chat_id or "").strip()
    if not ID_RE.match(candidate):
        return {"ok": False, "reason": "bad_chat_id"}
    return _send_chat_id(tenant_id, candidate, text, opener=opener, timeout=timeout)


def _send_chat_id(
    tenant_id: str,
    chat_id: str,
    text: str,
    *,
    opener: Opener | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    token = active_token(tenant_id)
    if not token:
        return {"ok": False, "reason": "not_configured"}
    body = " ".join(str(text or "").split())[:MAX_TEXT_CHARS]
    if not body:
        return {"ok": False, "reason": "empty_message"}
    status_code, payload = _api(
        token,
        "sendMessage",
        payload={"chat_id": chat_id, "text": body},
        opener=opener,
        timeout=timeout,
    )
    if status_code != 200 or not payload.get("ok"):
        return {"ok": False, "reason": _safe_reason(payload, token, status_code)}
    message_id = (payload.get("result") or {}).get("message_id")
    return {"ok": True, "message_id": message_id}


def disabled_for_demo() -> str:
    """The reason a demo tenant sees when it asks to send."""
    return "The demo tenant is read only. No message can be sent from it."


# -- lane G: the bot side ------------------------------------------------ #

#: Long-poll wait in seconds. The poller thread owns this, not a request.
DEFAULT_POLL_TIMEOUT = 25
MAX_UPDATES_PER_CALL = 100


def list_configured() -> list[dict[str, object]]:
    """Every tenant row with a bot token, for the poller. Read-only.

    The token is never selected: a poller only needs to know a bot exists
    and whether it is allowed to poll.
    """
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            rows = conn.execute(
                f"SELECT tenant_id, polling, token_blob, pairing_id "
                f"FROM {TABLE}"
            ).fetchall()
        finally:
            conn.close()
    return [
        {
            "tenant_id": row["tenant_id"],
            "polling": bool(row["polling"]),
            "configured": bool(row["token_blob"]),
            "pairing_waiting": bool(row["pairing_id"]),
        }
        for row in rows
    ]


def set_polling(tenant_id: str, enabled: bool) -> None:
    """Stop or start polling for one tenant. Sends nothing."""
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            conn.execute(
                f"UPDATE {TABLE} SET polling = ?, updated_at = ? WHERE tenant_id = ?",
                (1 if enabled else 0, _now(), tenant_id),
            )
            conn.commit()
        finally:
            conn.close()


def get_pairing(tenant_id: str) -> tuple[str, str, str | None] | None:
    """The stored bot-creation pairing, if one is waiting. Never logs the token."""
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        if row is None or not row["pairing_id"]:
            return None
        blob = row["pairing_poll_token"]
        if isinstance(blob, str):
            blob = blob.encode()
        try:
            return (
                row["pairing_id"],
                tenant_brain.decrypt_telegram_secret(blob),
                row["pairing_expires_at"],
            )
        except tenant_brain.BrainError:
            # An unreadable pairing cannot be used. Return nothing so the
            # poller stops waiting instead of looping on a bad secret.
            return None
    finally:
        conn.close()


def pairing_view(tenant_id: str) -> dict[str, Any]:
    """What the customer's page can show while a bot is being created.

    The QR and the link are not secrets: they are the deep link that opens
    the bot creation flow. The poll token is never returned.
    """
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        if row is None or not row["pairing_id"]:
            return {"waiting": False, "qr": "", "link": "", "expires_at": None}
        return {
            "waiting": True,
            "qr": row["pairing_qr"] or "",
            "link": row["pairing_link"] or row["pairing_qr"] or "",
            "expires_at": row["pairing_expires_at"],
        }
    finally:
        conn.close()


def save_pairing(
    tenant_id: str,
    pairing_id: str,
    poll_token: str,
    expires_at: str | None,
    qr: str = "",
    link: str = "",
) -> None:
    """Remember a bot-creation pairing so the next page can poll it.

    Upsert: the tenant row may not exist yet, and a pairing must survive
    before the bot token is saved.
    """
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            conn.execute(
                f"INSERT INTO {TABLE} "
                f"(tenant_id, masked_token, allowed_users, updated_at, "
                f"pairing_id, pairing_poll_token, pairing_expires_at, pairing_qr, pairing_link) "
                f"VALUES (?, '', '', ?, ?, ?, ?, ?, ?) "
                f"ON CONFLICT(tenant_id) DO UPDATE SET "
                f"pairing_id = excluded.pairing_id, "
                f"pairing_poll_token = excluded.pairing_poll_token, "
                f"pairing_expires_at = excluded.pairing_expires_at, "
                f"pairing_qr = excluded.pairing_qr, "
                f"pairing_link = excluded.pairing_link, "
                f"updated_at = excluded.updated_at",
                (tenant_id, _now(), pairing_id,
                 tenant_brain.encrypt_telegram_secret(poll_token),
                 expires_at, qr, link),
            )
            conn.commit()
        finally:
            conn.close()


def clear_pairing(tenant_id: str) -> None:
    """Forget a bot-creation pairing. Keeps the bot token and the allowed ids."""
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            conn.execute(
                f"UPDATE {TABLE} SET pairing_id = NULL, pairing_poll_token = NULL, "
                f"pairing_expires_at = NULL, pairing_qr = NULL, pairing_link = NULL, "
                f"updated_at = ? WHERE tenant_id = ?",
                (_now(), tenant_id),
            )
            conn.commit()
        finally:
            conn.close()


def get_updates(
    tenant_id: str,
    *,
    offset: int | None = None,
    timeout: float = DEFAULT_POLL_TIMEOUT,
    opener: Opener | None = None,
) -> dict[str, Any]:
    """One long-poll for one tenant's bot.

    Returns the new updates and the offset to store next. A failed call is a
    reason, never an exception, so one bad bot cannot stop the poller.
    """
    token = active_token(tenant_id)
    if not token:
        return {"ok": False, "reason": "not_configured"}
    if offset is None:
        conn = _connect()
        try:
            _init_schema(conn)
            row = _row(conn, tenant_id)
            offset = int(row["poll_offset"] or 0) if row is not None else 0
        finally:
            conn.close()
    status_code, payload = _api(
        token,
        "getUpdates",
        payload={
            "offset": offset,
            "timeout": int(timeout),
            "allowed_updates": ["message"],
            "limit": MAX_UPDATES_PER_CALL,
        },
        opener=opener,
        timeout=timeout + 5.0,
    )
    if status_code != 200 or not payload.get("ok"):
        return {"ok": False, "reason": _safe_reason(payload, token, status_code)}
    updates = [u for u in (payload.get("result") or []) if isinstance(u, dict)]
    next_offset = offset
    if updates:
        next_offset = max(int(u.get("update_id") or 0) for u in updates) + 1
    return {"ok": True, "updates": updates, "next_offset": next_offset}


def refresh_identity(tenant_id: str, *, opener: Opener | None = None,
                    timeout: float = 20.0) -> dict[str, Any]:
    """Read the bot's own identity with getMe and store it.

    A successful getMe proves the stored token works, so it also records the
    last test as ok. It sends no message.
    """
    token = active_token(tenant_id)
    if not token:
        return {"ok": False, "reason": "not_configured"}
    status_code, payload = _api(token, "getMe", payload={}, opener=opener,
                               timeout=timeout)
    if status_code != 200 or not payload.get("ok"):
        return {"ok": False, "reason": _safe_reason(payload, token, status_code)}
    result = payload.get("result") or {}
    username = result.get("username")
    name = result.get("first_name")
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            conn.execute(
                f"UPDATE {TABLE} SET bot_username = ?, bot_name = ?, "
                f"last_test_at = ?, last_test_ok = 1, last_error = NULL, "
                f"updated_at = ? WHERE tenant_id = ?",
                (username, name, _now(), _now(), tenant_id),
            )
            conn.commit()
        finally:
            conn.close()
    return {"ok": True, "bot_username": username}


def save_offset(tenant_id: str, offset: int) -> None:
    """Store the poll offset and the time of the last update seen."""
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            conn.execute(
                f"UPDATE {TABLE} SET poll_offset = ?, last_update_at = ?, "
                f"updated_at = ? WHERE tenant_id = ?",
                (int(offset), _now(), _now(), tenant_id),
            )
            conn.commit()
        finally:
            conn.close()


def download_file(
    tenant_id: str,
    file_id: str,
    *,
    opener: Opener | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Download a Telegram file (a voice note) by file id.

    getFile then the file URL. The token is used only inside this call and
    never returned, logged or stored in the result.
    """
    token = active_token(tenant_id)
    if not token:
        return {"ok": False, "reason": "not_configured"}
    status_code, payload = _api(
        token, "getFile", payload={"file_id": file_id}, opener=opener, timeout=timeout
    )
    if status_code != 200 or not payload.get("ok"):
        return {"ok": False, "reason": _safe_reason(payload, token, status_code)}
    path = (payload.get("result") or {}).get("file_path")
    if not isinstance(path, str) or not path:
        return {"ok": False, "reason": "file_path_missing"}
    url = f"{API_BASE}/file/bot{token}/{path}"
    try:
        request = urllib.request.Request(url, method="GET")
        with (opener or urllib.request.urlopen)(request, timeout=timeout) as response:
            data = response.read()
    except Exception:
        return {"ok": False, "reason": "download_failed"}
    if not data:
        return {"ok": False, "reason": "empty_file"}
    return {"ok": True, "data": data}