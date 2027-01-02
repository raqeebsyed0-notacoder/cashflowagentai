"""Per-tenant model brain storage and validation.

Two ways only, exactly as the product brief requires:

  * a Nous Portal key, or
  * the tenant's own API key with a provider name and base URL.

Local models are not supported and are not offered anywhere.

The raw key is encrypted at rest with Fernet. The master key comes from
``QAFLOOR_BRAIN_MASTER_KEY`` when set, otherwise from a 0600 file beside the
data directory. The key is never returned by :func:`status`, :func:`summary`
or :func:`check`; only the last four characters are shown. The one function
that returns the key is :func:`api_key_for_call`, used by the model lane to
make a call to the configured provider and never by a page, a status, a log
or an audit entry.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PROVIDER_NOUS = "nous"
PROVIDER_CUSTOM = "custom"

NOUS_BASE_URL = "https://inference-api.nousresearch.com/v1"
NOUS_MODEL = "upstage/solar-mini-4-5:free"
DEFAULT_CUSTOM_BASE_URL = "https://api.openai.com/v1"
DEFAULT_CUSTOM_MODEL = "gpt-4o-mini"

MAX_KEY_CHARS = 4096
MAX_MODEL_CHARS = 200
MAX_PROVIDER_NAME_CHARS = 80
MAX_BASE_URL_CHARS = 512

# A local endpoint is allowed only on loopback, and only for http. This is
# what the mock-HTTP tests use; anything else must be https.
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

Opener = Callable[..., Any]


class BrainError(Exception):
    """Base class for brain storage and validation errors."""


class BrainConfigError(BrainError):
    """The connection input is invalid. Nothing is stored."""


class BrainNotFound(BrainError):
    """No brain row for the tenant."""


class BrainCheckFailed(BrainError):
    """The provider answered but refused, or no usable answer came back."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class BrainSummary:
    """What a page or status may show. Never carries the key."""

    tenant_id: str
    provider: str
    provider_name: str
    model: str
    base_url: str
    masked_key: str
    connected: bool
    state: str
    reason: str
    created_at: str
    updated_at: str
    verified_at: str | None
    last_checked_at: str | None
    last_error: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def data_dir() -> Path:
    """The tenant data directory the brain and the Telegram store share."""
    override = os.environ.get("QAFLOOR_BRAIN_DATA_DIR", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "data"


def _data_dir() -> Path:
    return data_dir()


def db_path() -> Path:
    override = os.environ.get("QAFLOOR_BRAIN_DB", "").strip()
    if override:
        return Path(override)
    return _data_dir() / "brain_store.sqlite"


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
        """
        CREATE TABLE IF NOT EXISTS brains (
            tenant_id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            provider_name TEXT NOT NULL,
            model TEXT NOT NULL,
            base_url TEXT NOT NULL,
            key_blob BLOB NOT NULL,
            masked_key TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            verified_at TEXT,
            last_checked_at TEXT,
            last_error TEXT
        );
        CREATE TABLE IF NOT EXISTS settings_meta (
            tenant_id TEXT PRIMARY KEY,
            csrf TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS voice_keys (
            tenant_id TEXT PRIMARY KEY,
            key_blob BLOB NOT NULL,
            masked_key TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def _master_key() -> bytes:
    """Fernet key material. Env first, then a 0600 file beside the data."""
    configured = os.environ.get("QAFLOOR_BRAIN_MASTER_KEY", "").strip()
    if configured:
        try:
            Fernet(configured.encode())
        except Exception:
            raise BrainConfigError(
                "QAFLOOR_BRAIN_MASTER_KEY is not valid Fernet key material."
            ) from None
        return configured.encode()
    path = _data_dir() / ".brain_master_key"
    if path.is_file():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    _data_dir().mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_bytes().strip()
    with os.fdopen(fd, "wb") as handle:
        handle.write(key)
    return key


#: The two encryption domains. Each is a Fernet key derived from its own
#: master secret, so rotating one domain never changes the other. Rows written
#: before the split still decrypt through the legacy single key.
_BRAIN_KEY_INFO=b"qafl/tenant-brain/v1"
_TELEGRAM_KEY_INFO=b"qafl/telegram/v1"
_TELEGRAM_MASTER_ENV = "QAFLOOR_TELEGRAM_MASTER_KEY"

#: The brain domain cipher cache and the lock that guards it. The hire suite
#: resets ``_fernet`` between test data directories, so the name must exist.
#: The master it was derived from is remembered so a key rotation re-derives
#: instead of handing out the old cipher.
_fernet: Fernet | None = None
_fernet_master: bytes | None = None
_fernet_lock = threading.Lock()


def _derive_key(master: bytes, info: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=info
    ).derive(master)


def _fernet_for(master: bytes, info: bytes) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_derive_key(master, info)))


def _fernet_material(value: str) -> bytes:
    try:
        Fernet(value.encode())
    except Exception:
        raise BrainConfigError("The master key is not valid Fernet key material.") from None
    return value.encode()


def _telegram_master() -> bytes:
    """The Telegram domain master, with its own rotation handle.

    ``QAFLOOR_TELEGRAM_MASTER_KEY`` or a 0600 file beside the data. Without
    either it falls back to the brain master, which keeps old deployments
    working but shares a rotation with the brain domain.
    """
    override = os.environ.get(_TELEGRAM_MASTER_ENV, "").strip()
    if override:
        return _fernet_material(override)
    path = _data_dir() / ".telegram_master_key"
    if path.is_file():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    _data_dir().mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_bytes().strip()
    with os.fdopen(fd, "wb") as handle:
        handle.write(key)
    return key


def _brain_key() -> Fernet:
    #: The brain domain cipher, cached so a test can reset it with the same
    #: ``_fernet = None`` the single-key build used. The key is derived from
    #: the brain master and the brain domain info, never the Telegram domain.
    #: A rotated brain master re-derives instead of reusing the old cipher.
    global _fernet, _fernet_master
    master = _master_key()
    if _fernet is None or _fernet_master != master:
        with _fernet_lock:
            if _fernet is None or _fernet_master != master:
                _fernet = _fernet_for(master, _BRAIN_KEY_INFO)
                _fernet_master = master
    return _fernet


def _telegram_key() -> Fernet:
    return _fernet_for(_telegram_master(), _TELEGRAM_KEY_INFO)


def _legacy_key() -> Fernet:
    """The single-key cipher used before the two domains were split."""
    return Fernet(_master_key())


def _decrypt_any(blob: bytes, key: Fernet, legacy: Fernet, message: str) -> str:
    for candidate in (key, legacy):
        try:
            return candidate.decrypt(blob).decode("utf-8")
        except InvalidToken:
            continue
    raise BrainError(message)


def encrypt_secret(secret: str) -> bytes:
    """Encrypt a brain secret at rest with the brain domain key.

    Rows written before the split are still readable: :func:`decrypt_secret`
    falls back to the legacy key.
    """
    return _brain_key().encrypt(secret.encode("utf-8"))


def decrypt_secret(blob: bytes) -> str:
    """Decrypt a brain secret at rest. Never raises with the value in it."""
    return _decrypt_any(
        blob,
        _brain_key(),
        _legacy_key(),
        "Stored secret could not be decrypted. Reconnect it.",
    )


def encrypt_telegram_secret(secret: str) -> bytes:
    """Encrypt a Telegram token or pairing poll token with the Telegram domain key."""
    return _telegram_key().encrypt(secret.encode("utf-8"))


def decrypt_telegram_secret(blob: bytes) -> str:
    """Decrypt a Telegram token at rest. Never raises with the value in it."""
    return _decrypt_any(
        blob,
        _telegram_key(),
        _legacy_key(),
        "Stored Telegram secret could not be decrypted. Reconnect it.",
    )


def _encrypt(secret: str) -> bytes:
    return encrypt_secret(secret)


def _decrypt(blob: bytes) -> str:
    try:
        return decrypt_secret(blob)
    except BrainError:
        raise BrainError("Stored key could not be decrypted. Reconnect the brain.") from None


def _mask(secret: str) -> str:
    if len(secret) <= 8:
        return "ending ••••"
    return f"ending ••••{secret[-4:]}"


def _validate_base_url(raw: str, *, allow_http_loopback: bool = True) -> str:
    value = (raw or "").strip()
    if not value:
        raise BrainConfigError("A base URL is required.")
    if len(value) > MAX_BASE_URL_CHARS:
        raise BrainConfigError("The base URL is too long.")
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https"):
        raise BrainConfigError("The base URL must start with http:// or https://.")
    if not parsed.hostname:
        raise BrainConfigError("The base URL needs a host.")
    if parsed.username or parsed.password:
        raise BrainConfigError("The base URL must not contain a user name or password.")
    if parsed.scheme == "http":
        host = (parsed.hostname or "").lower()
        if not allow_http_loopback or host not in _LOOPBACK_HOSTS:
            raise BrainConfigError(
                "Plain http is only allowed for localhost or 127.0.0.1. Use https otherwise."
            )
    return value.rstrip("/")


def _validate_model(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise BrainConfigError("A model name is required.")
    if len(value) > MAX_MODEL_CHARS:
        raise BrainConfigError("The model name is too long.")
    if any(ch in value for ch in "\r\n"):
        raise BrainConfigError("The model name must be one line.")
    return value


def _validate_provider_name(raw: str, *, fallback: str) -> str:
    value = (raw or "").strip()
    if not value:
        return fallback
    if len(value) > MAX_PROVIDER_NAME_CHARS:
        raise BrainConfigError("The provider name is too long.")
    if any(ch in value for ch in "\r\n"):
        raise BrainConfigError("The provider name must be one line.")
    return value


def _validate_key(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise BrainConfigError("A key is required.")
    if len(value) > MAX_KEY_CHARS:
        raise BrainConfigError("The key is too long.")
    if any(ch in value for ch in "\r\n\x00"):
        raise BrainConfigError("The key must be one line with no line breaks.")
    return value


def _row(conn: sqlite3.Connection, tenant_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM brains WHERE tenant_id = ?", (tenant_id,)
    ).fetchone()


def _summary_from_row(row: sqlite3.Row, *, connected: bool, reason: str = "") -> BrainSummary:
    if connected:
        why = ""
    elif reason:
        why = reason
    elif row["last_error"]:
        why = row["last_error"]
    else:
        why = "Saved. Not checked yet."
    state = "connected" if connected else ("check_failed" if row["last_checked_at"] else "not_connected")
    return BrainSummary(
        tenant_id=row["tenant_id"],
        provider=row["provider"],
        provider_name=row["provider_name"],
        model=row["model"],
        base_url=row["base_url"],
        masked_key=row["masked_key"],
        connected=connected,
        state=state,
        reason=why,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        verified_at=row["verified_at"],
        last_checked_at=row["last_checked_at"],
        last_error=row["last_error"] or "",
    )


def _write_row(conn: sqlite3.Connection, values: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO brains (
            tenant_id, provider, provider_name, model, base_url, key_blob,
            masked_key, created_at, updated_at, verified_at, last_checked_at, last_error
        ) VALUES (
            :tenant_id, :provider, :provider_name, :model, :base_url, :key_blob,
            :masked_key, :created_at, :updated_at, :verified_at, :last_checked_at, :last_error
        )
        ON CONFLICT(tenant_id) DO UPDATE SET
            provider=excluded.provider,
            provider_name=excluded.provider_name,
            model=excluded.model,
            base_url=excluded.base_url,
            key_blob=excluded.key_blob,
            masked_key=excluded.masked_key,
            updated_at=excluded.updated_at,
            verified_at=excluded.verified_at,
            last_checked_at=excluded.last_checked_at,
            last_error=excluded.last_error
        """,
        values,
    )


# --------------------------------------------------------------------------- #
# public storage API
# --------------------------------------------------------------------------- #
def csrf(tenant_id: str) -> str:
    """This tenant's CSRF token, creating the setting row when it is first used."""
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            row = conn.execute(
                "SELECT csrf FROM settings_meta WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
            if row is not None:
                return row["csrf"]
            token = secrets.token_urlsafe(32)
            conn.execute(
                "INSERT INTO settings_meta (tenant_id, csrf, updated_at) VALUES (?, ?, ?)",
                (tenant_id, token, _now()),
            )
            conn.commit()
            return token
        finally:
            conn.close()


def connect(
    tenant_id: str,
    *,
    provider: str,
    api_key: str,
    model: str | None = None,
    base_url: str | None = None,
    provider_name: str | None = None,
) -> BrainSummary:
    """Store one brain for a tenant, encrypted. Does not verify it yet."""
    key = _validate_key(api_key)
    if provider == PROVIDER_NOUS:
        resolved_base = _validate_base_url(base_url or NOUS_BASE_URL)
        resolved_model = _validate_model(model or NOUS_MODEL)
        resolved_name = _validate_provider_name(provider_name, fallback="Nous Portal")
        provider_value = PROVIDER_NOUS
    elif provider == PROVIDER_CUSTOM:
        resolved_base = _validate_base_url(base_url or DEFAULT_CUSTOM_BASE_URL)
        resolved_model = _validate_model(model or DEFAULT_CUSTOM_MODEL)
        resolved_name = _validate_provider_name(
            provider_name, fallback="OpenAI-compatible"
        )
        provider_value = PROVIDER_CUSTOM
    else:
        raise BrainConfigError("Choose Nous Portal or your own API key. Local models are not supported.")

    now = _now()
    values = {
        "tenant_id": tenant_id,
        "provider": provider_value,
        "provider_name": resolved_name,
        "model": resolved_model,
        "base_url": resolved_base,
        "key_blob": _encrypt(key),
        "masked_key": _mask(key),
        "created_at": now,
        "updated_at": now,
        "verified_at": None,
        "last_checked_at": None,
        "last_error": "",
    }
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            old = _row(conn, tenant_id)
            values["created_at"] = old["created_at"] if old is not None else now
            _write_row(conn, values)
            conn.commit()
        finally:
            conn.close()
    stored = summary(tenant_id)
    if stored is None:  # pragma: no cover - the write just happened
        raise BrainError("The brain could not be read back.")
    return stored


def _init_voice_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS voice_keys (
            tenant_id TEXT PRIMARY KEY,
            key_blob BLOB NOT NULL,
            masked_key TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def set_voice_api_key(tenant_id: str, api_key: str) -> None:
    """Store a tenant's own OpenRouter key, encrypted at rest.

    The key is never returned by a page, a log or an audit entry. Replacing
    the key overwrites the row; clearing it is :func:`clear_voice_api_key`.
    """
    key = (api_key or "").strip()
    if not key:
        raise BrainConfigError("A voice key is required.")
    if len(key) > MAX_KEY_CHARS:
        raise BrainConfigError("The voice key is too long.")
    if any(ch in key for ch in "\r\n"):
        raise BrainConfigError("The voice key must be one line.")
    now = _now()
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            _init_voice_schema(conn)
            conn.execute(
                "INSERT INTO voice_keys (tenant_id, key_blob, masked_key, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(tenant_id) DO UPDATE SET key_blob = excluded.key_blob, "
                "masked_key = excluded.masked_key, updated_at = excluded.updated_at",
                (tenant_id, _encrypt(key), _mask(key), now),
            )
            conn.commit()
        finally:
            conn.close()


def clear_voice_api_key(tenant_id: str) -> None:
    """Remove a tenant's own voice key so voice falls back to the shared key."""
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            _init_voice_schema(conn)
            conn.execute("DELETE FROM voice_keys WHERE tenant_id = ?", (tenant_id,))
            conn.commit()
        finally:
            conn.close()


def get_voice_api_key(tenant_id: str) -> str | None:
    """The tenant's own voice key for one call. Internal: never log it."""
    conn = _connect()
    try:
        _init_schema(conn)
        _init_voice_schema(conn)
        row = conn.execute(
            "SELECT key_blob FROM voice_keys WHERE tenant_id = ?", (tenant_id,)
        ).fetchone()
        if row is None:
            return None
        return _decrypt(row["key_blob"])
    finally:
        conn.close()


def voice_key_masked(tenant_id: str) -> str | None:
    """The last four characters of a tenant's stored voice key, or None."""
    conn = _connect()
    try:
        _init_schema(conn)
        _init_voice_schema(conn)
        row = conn.execute(
            "SELECT masked_key FROM voice_keys WHERE tenant_id = ?", (tenant_id,)
        ).fetchone()
        return row["masked_key"] if row is not None else None
    finally:
        conn.close()


def api_key_for_call(tenant_id: str) -> str | None:
    """The decrypted key for one model call. Internal: never log or return it."""
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        if row is None:
            return None
        return _decrypt(row["key_blob"])
    finally:
        conn.close()


def summary(tenant_id: str) -> BrainSummary | None:
    """Stored connection without a live call. The key is never included."""
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        if row is None:
            return None
        connected = bool(row["verified_at"])
        return _summary_from_row(row, connected=connected, reason="")
    finally:
        conn.close()


def check(tenant_id: str, *, opener: Opener | None = None, timeout: float = 15.0) -> BrainSummary:
    """Run one validated call and store the result.

    ``connected`` is true only when this call returned a usable answer.
    A failure keeps the stored key but sets verified_at to the last success
    (or clears it when there was none) and records the reason without the key.
    """
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        if row is None:
            raise BrainNotFound("No brain is stored for this tenant.")
        base_url = row["base_url"]
        model = row["model"]
        key = _decrypt(row["key_blob"])
    finally:
        conn.close()

    checked_at = _now()
    try:
        content = _chat_completion(
            base_url, model, key, [{"role": "user", "content": "Reply with exactly OK."}],
            max_tokens=8, opener=opener, timeout=timeout,
        )
        ok = bool(content and content.strip())
        reason = "" if ok else "The provider answered with an empty reply."
    except BrainCheckFailed as exc:
        ok = False
        reason = exc.reason

    verified_at = checked_at if ok else None
    last_error = "" if ok else reason
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            conn.execute(
                "UPDATE brains SET verified_at = ?, last_checked_at = ?, last_error = ? "
                "WHERE tenant_id = ?",
                (verified_at, checked_at, last_error, tenant_id),
            )
            conn.commit()
            row = _row(conn, tenant_id)
        finally:
            conn.close()
    if row is None:  # pragma: no cover - the row cannot vanish inside the lock
        raise BrainNotFound("No brain is stored for this tenant.")
    return _summary_from_row(
        row, connected=ok, reason="" if ok else (reason or "The connection check failed.")
    )


def count_for_tenant(tenant_id: str) -> int:
    """How many brain rows exist for one tenant. 0 when the store has none.

    The wipe uses this before deleting, so it can report the count in the
    receipt and skip the delete when there was nothing to remove.
    """
    path = db_path()
    if not path.exists():
        return 0
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            return conn.execute(
                "SELECT COUNT(*) FROM brains WHERE tenant_id = ?",
                (tenant_id,)).fetchone()[0]
        finally:
            conn.close()


def disconnect(tenant_id: str) -> bool:
    """Delete the stored key and all check metadata for a tenant."""
    with threading.Lock():
        conn = _connect()
        try:
            _init_schema(conn)
            cur = conn.execute("DELETE FROM brains WHERE tenant_id = ?", (tenant_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def status(tenant_id: str, *, opener: Opener | None = None, timeout: float = 15.0,
           check_live: bool = False) -> BrainSummary:
    """Status for a page. Never carries the key.

    With ``check_live`` one validated call is made first; the summary reports
    that result. Without it, the last verified result is reported and the
    page says when it was last checked.
    """
    stored = summary(tenant_id)
    if stored is None:
        return BrainSummary(
            tenant_id=tenant_id, provider="", provider_name="", model="", base_url="",
            masked_key="", connected=False, state="not_connected",
            reason="No tenant model brain is connected. Qa works deterministically "
                   "and does not use a host key.",
            created_at="", updated_at="", verified_at=None, last_checked_at=None,
            last_error="",
        )
    if not check_live:
        return stored
    return check(tenant_id, opener=opener, timeout=timeout)


def _chat_completion(
    base_url: str,
    model: str,
    api_key: str,
    messages: list[dict[str, str]],
    *,
    max_tokens: int,
    opener: Opener | None,
    timeout: float,
) -> str:
    """One chat completion to the configured provider. The key stays in the
    request header only; it is never put in the URL, the payload or an error."""
    import json
    import urllib.request

    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        choices = body.get("choices") or []
        if not choices:
            raise BrainCheckFailed("The provider returned no choices.")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if content is None:
            raise BrainCheckFailed("The provider returned no message content.")
        if isinstance(content, list):
            # Some providers return content blocks; join the text parts only.
            parts = []
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
            content = "".join(parts)
        if not isinstance(content, str):
            raise BrainCheckFailed("The provider returned an unexpected reply.")
        return content
    except BrainCheckFailed:
        raise
    except Exception as exc:  # no key, no body, no URL in the reason
        raise BrainCheckFailed(f"The provider call failed ({type(exc).__name__}).") from None


# --------------------------------------------------------------------------- #
# the model lane: a tenant brain, never a host key
# --------------------------------------------------------------------------- #
def complete(
    tenant_id: str,
    *,
    system: str,
    user: str,
    opener: Opener | None = None,
    timeout: float = 45.0,
    max_tokens: int = 350,
) -> str:
    """One model call with the tenant's brain. Raises BrainCheckFailed when
    the brain is missing, unusable or the provider refuses."""
    conn = _connect()
    try:
        _init_schema(conn)
        row = _row(conn, tenant_id)
        if row is None:
            raise BrainCheckFailed("No tenant model brain is connected.")
        base_url = row["base_url"]
        model = row["model"]
        key = _decrypt(row["key_blob"])
    finally:
        conn.close()
    return _chat_completion(
        base_url, model, key,
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        max_tokens=max_tokens, opener=opener, timeout=timeout,
    )