"""Per-tenant voice spend accounting and the guard that sits in front of it.

One row per voice call: the tenant, both upstream models, the input characters,
the output audio bytes and an estimated cost. The daily cap is read from these
same rows, so the number the guard enforces is the number that was recorded.

The cost is an estimate, not a bill: STT is charged by recording duration and
TTS by the characters it reads. The cap is a guard rail against one tenant
draining the shared OpenRouter key, not a pricing engine.

A refusal is recorded too, with zero cost, so a caller can see that the
guard is what stopped it and not the upstream service.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cashflow import tenant_brain

# Conservative planning rates. They only need to be in the right order of
# magnitude to make a shared-key drain visible in one day.
STT_USD_PER_SECOND = 0.0002
TTS_USD_PER_CHAR = 0.00002

DEFAULT_DAILY_LIMIT_USD = 2.00
DEFAULT_PER_TENANT_PER_MINUTE = 12
PROVISIONAL_REPLY_CHARS = 400

_lock = threading.Lock()


def _db_path() -> Path:
    override = os.environ.get("QAFLOOR_VOICE_USAGE_DB", "").strip()
    if override:
        return Path(override)
    return tenant_brain.db_path().parent / "voice_usage.sqlite"


def _connect() -> sqlite3.Connection:
    path = _db_path()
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
        CREATE TABLE IF NOT EXISTS voice_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            stt_model TEXT NOT NULL,
            tts_model TEXT NOT NULL,
            input_chars INTEGER NOT NULL,
            output_bytes INTEGER NOT NULL,
            estimated_cost_usd REAL NOT NULL,
            ok INTEGER NOT NULL,
            reason TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS voice_usage_tenant_time
            ON voice_usage (tenant_id, created_at);
        """
    )
    conn.commit()


def daily_limit_usd() -> float:
    raw = os.environ.get("VOICE_DAILY_COST_USD", "").strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DEFAULT_DAILY_LIMIT_USD


def per_tenant_per_minute() -> int:
    raw = os.environ.get("VOICE_PER_TENANT_PER_MINUTE", "").strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_PER_TENANT_PER_MINUTE


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _day_start() -> str:
    return datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).isoformat(timespec="seconds")


def wav_duration(wav: bytes) -> float:
    """Seconds of audio in a RIFF/WAVE blob, from its own chunks."""
    if len(wav) < 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        return 0.0
    pos = 12
    fmt: bytes | None = None
    data_size = 0
    while pos + 8 <= len(wav):
        chunk_id = wav[pos:pos + 4]
        size = int.from_bytes(wav[pos + 4:pos + 8], "little")
        body = pos + 8
        if chunk_id == b"fmt " and size >= 16:
            fmt = wav[body:body + 16]
        elif chunk_id == b"data":
            data_size = size if size != 0xFFFFFFFF else max(0, len(wav) - body)
            break
        pos = body + size + (size & 1)
    if fmt is None:
        return 0.0
    channels = int.from_bytes(fmt[2:4], "little")
    rate = int.from_bytes(fmt[4:8], "little")
    width = int.from_bytes(fmt[12:14], "little")
    if rate <= 0 or channels <= 0 or width <= 0:
        return 0.0
    return data_size / float(rate * channels * width)


def estimate_cost_usd(wav_seconds: float, input_chars: int, output_chars: int) -> float:
    """Estimated cost of one call: STT by duration, TTS by characters."""
    return round(
        STT_USD_PER_SECOND * max(0.0, wav_seconds)
        + TTS_USD_PER_CHAR * (max(0, input_chars) + max(0, output_chars)),
        8,
    )


def record(
    tenant_id: str,
    *,
    stt_model: str,
    tts_model: str,
    input_chars: int,
    output_bytes: int,
    estimated_cost_usd: float,
    ok: bool,
    reason: str,
) -> None:
    """Append one call. A refusal is recorded with zero usage and a reason."""
    with _lock:
        conn = _connect()
        try:
            _init_schema(conn)
            conn.execute(
                "INSERT INTO voice_usage (tenant_id, created_at, stt_model, tts_model,"
                " input_chars, output_bytes, estimated_cost_usd, ok, reason)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    tenant_id,
                    _now(),
                    stt_model,
                    tts_model,
                    max(0, int(input_chars)),
                    max(0, int(output_bytes)),
                    max(0.0, float(estimated_cost_usd)),
                    1 if ok else 0,
                    reason[:200],
                ),
            )
            conn.commit()
        finally:
            conn.close()


def attempts_last_minute(tenant_id: str, window_s: float = 60.0) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=window_s)).isoformat(
        timespec="seconds"
    )
    conn = _connect()
    try:
        _init_schema(conn)
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM voice_usage"
            " WHERE tenant_id = ? AND created_at >= ?",
            (tenant_id, cutoff),
        ).fetchone()
        return int(row["n"])
    finally:
        conn.close()


def spent_today_usd(tenant_id: str) -> float:
    conn = _connect()
    try:
        _init_schema(conn)
        row = conn.execute(
            "SELECT COALESCE(SUM(estimated_cost_usd), 0) AS total FROM voice_usage"
            " WHERE tenant_id = ? AND ok = 1 AND created_at >= ?",
            (tenant_id, _day_start()),
        ).fetchone()
        return round(float(row["total"]), 8)
    finally:
        conn.close()


def pre_call(tenant_id: str, wav: bytes) -> dict[str, Any]:
    """May this tenant make one voice call now?

    Two guards, both before any upstream call: twelve calls per minute per
    tenant, and the daily spend cap. The daily check projects this call's
    cost from the recording duration plus a fixed reply allowance, because
    the answer does not exist until the team has run.
    """
    limit = daily_limit_usd()
    ceiling = per_tenant_per_minute()
    attempts = attempts_last_minute(tenant_id)
    if attempts >= ceiling:
        return {
            "allowed": False,
            "reason": "quota",
            "limit": "per_minute",
            "used": attempts,
            "max": ceiling,
            "reply": (
                "Too many voice calls in a minute. "
                "Wait a moment and press Call again."
            ),
        }
    spent = spent_today_usd(tenant_id)
    projected = estimate_cost_usd(wav_duration(wav), 0, PROVISIONAL_REPLY_CHARS)
    if spent + projected >= limit:
        return {
            "allowed": False,
            "reason": "quota",
            "limit": "per_day",
            "used": spent,
            "max": limit,
            "projected": round(spent + projected, 8),
            "reply": (
                "Today's voice allowance is used up. "
                "Try again tomorrow or in typing."
            ),
        }
    return {
        "allowed": True,
        "reason": "",
        "limit": "",
        "used": attempts,
        "max": ceiling,
        "spent": spent,
        "projected": round(spent + projected, 8),
    }


def record_refusal(tenant_id: str, *, stt_model: str, tts_model: str,
                   decision: dict[str, Any]) -> None:
    """Record a blocked attempt so the guard is visible in the ledger."""
    record(
        tenant_id,
        stt_model=stt_model,
        tts_model=tts_model,
        input_chars=0,
        output_bytes=0,
        estimated_cost_usd=0.0,
        ok=False,
        reason=f"{decision.get('reason', 'quota')}:{decision.get('limit', '')}",
    )