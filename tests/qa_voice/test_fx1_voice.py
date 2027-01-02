"""FX-1 voice hardening: per-tenant spend cap and log, TTS size cap,
per-tenant voice key with encrypted storage, and transcript truncation.

Every test runs the real server and real HTTP. The two upstream calls are
faked, so the suite spends no credit and needs no key. The usage ledger is a
real SQLite file in the test's tmp path.

Run: .venv/bin/pytest -q -p no:warnings tests/qa_voice/test_fx1_voice.py
"""

from __future__ import annotations

import base64
import http.client
import io
import json
import math
import sqlite3
import threading
import time
import urllib.parse
import wave
from pathlib import Path

import pytest

import cashflow.web.app as web_app
from cashflow import preflight, qa_chat
from cashflow.web import manager_voice
from cashflow.web import voice as voice_ui
from invite_flow import accept_invite, tenant_cookies

TEMPLATE_CSV = preflight.TEMPLATE_CSV
TENANT_ID_COOKIE = "qafloor_tenant_id="


def make_wav(seconds: float = 0.3, rate: int = 16000, freq: float = 440.0) -> bytes:
    """A real, valid PCM WAV, the shape the browser sends."""
    frames = max(1, int(seconds * rate))
    data = bytearray()
    for i in range(frames):
        value = int(12000 * math.sin(2 * math.pi * freq * i / rate))
        data += value.to_bytes(2, "little", signed=True)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(bytes(data))
    return buffer.getvalue()


def valid_wav() -> bytes:
    return make_wav(0.3)


class Client:
    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies = ""
        self.csrf = ""

    def request(self, method: str, path: str, body: bytes | None = None,
                headers: dict | None = None) -> tuple[int, list[tuple[str, str]], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp.getheaders(), resp.read()
        finally:
            conn.close()

    def get(self, path: str) -> tuple[int, list[tuple[str, str]], bytes]:
        return self.request("GET", path, headers={"Cookie": self.cookies})

    def csrf_from(self, body: bytes) -> str:
        marker = b'name="csrf_token" value="'
        start = body.find(marker)
        assert start != -1, "the page carries no CSRF token"
        start += len(marker)
        end = body.find(b'"', start)
        return body[start:end].decode()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """A real server, a real signed-in tenant, and the page's CSRF token."""
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("QAFLOOR_BRAIN_DATA_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("QAFLOOR_VOICE_USAGE_DB", str(tmp_path / "voice_usage.sqlite"))
    monkeypatch.setenv("VOICE_DAILY_COST_USD", "2.00")
    monkeypatch.delenv("NOUS_PORTAL_API_KEY", raising=False)
    # The site holds no model key. Nothing here sets one.
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    web_app._RATE_HITS.clear()

    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        from cashflow.tenancy import TenantStore

        store = TenantStore(tmp_path / "tenants.db")
        tenant = store.create_tenant("voice-fx1-test", daily_qa_quota=20, ttl_days=30)
        invite = store.invite_user(tenant["id"], "owner@example.com", "owner")
        store.close()

        client = Client(server.server_address[1])
        status, _headers, cookies = accept_invite(
            server.server_address[1], "owner@example.com", invite["token"])
        assert status == 302, status
        client.cookies = tenant_cookies(cookies)
        status, _headers, body = client.get("/chat")
        assert status == 200, body[:400]
        client.csrf = client.csrf_from(body)
        tenant_id = ""
        for part in client.cookies.split("; "):
            if part.startswith(TENANT_ID_COOKIE):
                tenant_id = part.split("=", 1)[1]
        assert tenant_id, "the tenant id cookie is missing"
        yield server.server_address[1], client, tmp_path, tenant_id
    finally:
        server.shutdown()
        server.server_close()


def upload_basis(client: Client) -> None:
    """Check the template file through the real route, as the chat page does."""
    boundary = "qafloor-fx1-boundary"
    body = (
        f"--{boundary}\r\n"
        "Content-Disposition: form-data; name=\"csrf_token\"\r\n\r\n"
    ).encode() + client.csrf.encode() + (
        f"\r\n--{boundary}\r\n"
        "Content-Disposition: form-data; name=\"file\"; "
        "filename=\"ledger.csv\"\r\n"
        "Content-Type: text/csv\r\n\r\n"
    ).encode() + TEMPLATE_CSV.encode() + (
        f"\r\n--{boundary}--\r\n"
    ).encode()
    status, _headers, response = client.request(
        "POST", "/preflight/upload", body,
        {"Content-Type": f"multipart/form-data; boundary={boundary}",
         "Cookie": client.cookies})
    assert status == 200, response[:400]


def post_voice(client: Client, wav: bytes):
    return client.request(
        "POST", "/voice/answer", wav,
        {"Content-Type": "audio/wav",
         "Cookie": client.cookies,
         "X-CSRF-Token": client.csrf})


class FakeBackend:
    """The Manager's two steps, faked. No key, no upstream call."""

    def __init__(self, transcript: str, reply_text: str, audio: bytes | None = None):
        self.transcript = transcript
        self.reply_text = reply_text
        self.audio = audio if audio is not None else make_wav(0.2)

    def transcribe(self, wav: bytes) -> str:
        assert wav[:4] == b"RIFF", "the server must send a WAV"
        return self.transcript

    def synthesize(self, text: str) -> bytes:
        return self.audio


def fake_upstream(monkeypatch, transcript: str, reply_text: str,
                  audio: bytes | None = None):
    """Put a fake Manager in front of the site. Returns the backend."""
    backend = FakeBackend(transcript, reply_text, audio=audio)
    monkeypatch.setattr(manager_voice, "backend", lambda: backend)
    return backend


def fake_answer_factory(text: str, seen: list | None = None):
    class Reply:
        def __init__(self) -> None:
            self.text = text
            self.figures = {}
            self.tools: list[str] = []
            self.refused = False
            self.mode = "deterministic"

    def answer(message, *, session_key, brain=None, tenant_id=None, opener=None,
               memory=None):
        if seen is not None:
            seen.append(message)
        return Reply()

    return answer


def usage_rows(tmp_path: Path) -> list[sqlite3.Row]:
    """Read the ledger. A short retry covers a writer just closing its socket."""
    last: Exception | None = None
    for _ in range(5):
        conn = sqlite3.connect(tmp_path / "voice_usage.sqlite", timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(
                "SELECT * FROM voice_usage ORDER BY id"
            ).fetchall()
        except sqlite3.OperationalError as exc:
            last = exc
            time.sleep(0.2)
        finally:
            conn.close()
    assert last is not None
    raise last


# -- F-1: the per-tenant cap and the ledger ----------------------------------


def test_the_13th_call_in_a_minute_is_refused_with_a_quota_reason(env, monkeypatch):
    _port, client, tmp, tenant_id = env
    upload_basis(client)
    monkeypatch.setattr(qa_chat, "answer",
                        fake_answer_factory("A short answer."))
    fake_upstream(monkeypatch, "what is the lowest balance", "unused")

    statuses: list[int] = []
    last_body = b""
    for _ in range(13):
        status, _headers, body = post_voice(client, valid_wav())
        statuses.append(status)
        last_body = body
        if status == 200:
            assert json.loads(body)["ok"] is True

    assert statuses[:12] == [200] * 12, statuses
    assert statuses[12] == 429, statuses
    refused = json.loads(last_body)
    assert refused["ok"] is False
    assert refused["reason"] == "quota"
    assert refused["limit"] == "per_minute"

    rows = usage_rows(tmp)
    assert len(rows) == 13, len(rows)  # 12 allowed + 1 refused attempt
    assert sum(1 for r in rows if r["ok"] == 1) == 12
    assert all(r["tenant_id"] == tenant_id for r in rows)
    assert all(r["reason"].startswith("quota:per_minute")
               for r in rows if r["ok"] == 0)


def test_the_daily_voice_cap_refuses_the_next_call(env, monkeypatch):
    _port, client, tmp, tenant_id = env
    monkeypatch.setenv("VOICE_DAILY_COST_USD", "0.01")
    upload_basis(client)
    monkeypatch.setattr(qa_chat, "answer",
                        fake_answer_factory("x" * 10000))
    fake_upstream(monkeypatch, "what is the lowest balance", "unused")

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200, body[:400]
    assert json.loads(body)["ok"] is True

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 429
    refused = json.loads(body)
    assert refused["ok"] is False
    assert refused["reason"] == "quota"
    assert refused["limit"] == "per_day"

    rows = usage_rows(tmp)
    assert len(rows) == 2
    assert rows[0]["ok"] == 1
    assert rows[0]["estimated_cost_usd"] > 0.01
    assert rows[1]["ok"] == 0


def test_every_call_is_logged_with_tenant_models_chars_bytes_and_cost(env, monkeypatch):
    _port, client, tmp, tenant_id = env
    upload_basis(client)
    monkeypatch.setattr(qa_chat, "answer",
                        fake_answer_factory("The answer is AED 12,500.00."))
    transcript = "what is the lowest balance"

    fake_upstream(monkeypatch, transcript, "unused")
    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True

    rows = usage_rows(tmp)
    assert len(rows) == 1
    row = rows[0]
    assert row["tenant_id"] == tenant_id
    assert row["stt_model"] == voice_ui.DEFAULT_STT_MODEL
    assert row["tts_model"] == voice_ui.DEFAULT_TTS_MODEL
    assert row["input_chars"] == len(transcript)
    assert row["output_bytes"] == len(base64.b64decode(payload["audio_base64"]))
    assert row["estimated_cost_usd"] > 0
    assert row["ok"] == 1
    assert row["reason"] == "ok"


# -- F-6: the Manager's audio is checked before it reaches the browser ------


def test_a_manager_that_returns_not_audio_is_refused_but_keeps_the_reply(env, monkeypatch):
    _port, client, _tmp, _tenant_id = env
    upload_basis(client)
    monkeypatch.setattr(qa_chat, "answer",
                        fake_answer_factory("The lowest balance is AED 12,500.00."))

    class NotAudio:
        def transcribe(self, wav):
            return "what is the lowest balance"

        def synthesize(self, text):
            raise voice_ui.VoiceError("manager", "the Manager answered with something that is not a WAV")

    monkeypatch.setattr(manager_voice, "backend", lambda: NotAudio())

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is False
    assert payload["reason"] == "tts_unavailable"
    assert payload["reply"] == "The lowest balance is AED 12,500.00."
    assert "audio_base64" not in payload


# -- F-10: the site holds no voice key ---------------------------------------


def _post_settings_form(client: Client, fields: dict[str, str]) -> tuple[int, bytes]:
    body = urllib.parse.urlencode(fields).encode()
    return client.request(
        "POST", "/settings", body,
        {"Content-Type": "application/x-www-form-urlencoded",
         "Cookie": client.cookies,
         "X-CSRF-Token": client.csrf})


def test_the_settings_page_has_no_voice_key_field_and_refuses_to_store_one(env, monkeypatch):
    _port, client, _tmp, _tenant_id = env
    upload_basis(client)
    monkeypatch.setattr(qa_chat, "answer",
                        fake_answer_factory("A short answer."))
    fake_upstream(monkeypatch, "spoken words", "unused")

    status, _headers, body = client.get("/settings")
    assert status == 200
    assert b"Save voice key" not in body
    assert b"OpenRouter key for voice" not in body
    assert b"no field for one" in body

    # The old save mode is refused, not stored.
    csrf = client.csrf_from(body)
    status, headers, body = _post_settings_form(client, {
        "csrf_token": csrf,
        "mode": "voice_key",
        "api_key": "tenant-voice-key-123",
    })
    assert status == 303, body[:300]
    location = dict(headers).get("Location", "")
    assert "no longer used" in urllib.parse.unquote(location), location

    # The next call works through the Manager with no site key at all.
    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    assert json.loads(body)["ok"] is True


# -- F-14: the transcript cap ----------------------------------------------


def test_a_long_transcript_is_truncated_before_the_team_call(env, monkeypatch):
    _port, client, _tmp, _tenant_id = env
    upload_basis(client)
    long_transcript = "word " * 3000  # 15,000 characters
    seen: list[str] = []
    monkeypatch.setattr(qa_chat, "answer",
                        fake_answer_factory("Short answer.", seen=seen))
    fake_upstream(monkeypatch, long_transcript, "unused")

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True
    assert len(seen) == 1
    assert len(seen[0]) == voice_ui.MAX_ANSWER_CHARS == 4000
    assert seen[0] == long_transcript[:4000]
    assert payload["transcript"] == long_transcript[:4000]