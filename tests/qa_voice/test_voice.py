"""Lane H voice: a Call button, speech to text, then the team, then text to speech.

What is pinned here, all against the real server process and real HTTP:

* the site allows the microphone for itself and nothing else
  (Permissions-Policy microphone=(self)), and its policy allows audio playback
  from a blob, which is how the page plays the answer;
* the page ships the voice client and its stylesheet, and the chat and room
  pages carry the Call button;
* the chain runs in the order STT, team, TTS, and the text the speech model
  reads is byte for byte the team answer, never the transcript and never a
  number a voice model produced;
* a silence, a missing key, a missing file, a hung-up client and a bad request
  all end cleanly, and the speech model is not called when there is nothing to
  say;
* no audio is written to disk: the pipeline passes bytes and returns bytes.

The two upstream calls are replaced by fakes in these tests, so the suite spends
no credit and needs no key. The live run with a real key is a separate check
whose raw output is kept in the evidence folder.

Run: .venv/bin/pytest -q -p no:warnings tests/qa_voice/test_voice.py
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import math
import threading
import wave
from pathlib import Path

import pytest

import cashflow.web.app as web_app
from cashflow import preflight
from cashflow.web import voice as voice_ui
from invite_flow import accept_invite, tenant_cookies

TEMPLATE_CSV = preflight.TEMPLATE_CSV
AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".webm", ".ogg", ".pcm", ".amr")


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

    def upload_basis(self) -> None:
        """Check the template file through the real route, as the chat page does."""
        boundary = "qafloor-voice-test-boundary"
        body = (
            f"--{boundary}\r\n"
            "Content-Disposition: form-data; name=\"csrf_token\"\r\n\r\n"
        ).encode() + self.csrf.encode() + (
            f"\r\n--{boundary}\r\n"
            "Content-Disposition: form-data; name=\"file\"; "
            "filename=\"ledger.csv\"\r\n"
            "Content-Type: text/csv\r\n\r\n"
        ).encode() + TEMPLATE_CSV.encode() + (
            f"\r\n--{boundary}--\r\n"
        ).encode()
        status, _headers, response = self.request(
            "POST", "/preflight/upload", body,
            {"Content-Type": f"multipart/form-data; boundary={boundary}",
             "Cookie": self.cookies})
        assert status == 200, response[:400]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """A real server, a real signed-in tenant, and the page's CSRF token."""
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.delenv("NOUS_PORTAL_API_KEY", raising=False)
    monkeypatch.setenv(voice_ui.KEY_ENV, "test-key-not-a-real-key")
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    web_app._RATE_HITS.clear()

    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        from cashflow.tenancy import TenantStore

        store = TenantStore(tmp_path / "tenants.db")
        tenant = store.create_tenant("voice-test", daily_qa_quota=20, ttl_days=30)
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
        yield server.server_address[1], client, tmp_path
    finally:
        server.shutdown()
        server.server_close()


def fake_upstream(monkeypatch, transcript: str, reply_text: str,
                  order: list[str] | None = None,
                  tts_input: list[str] | None = None,
                  audio: bytes | None = None):
    """Replace the two upstream calls with fakes that record the order."""
    calls: list[str] = order if order is not None else []

    def fake_transcribe(wav, api_key, **kwargs):
        calls.append("stt")
        assert wav[:4] == b"RIFF", "the server must send a WAV"
        return transcript

    def fake_synthesize(text, api_key, **kwargs):
        calls.append("tts")
        if tts_input is not None:
            tts_input.append(text)
        return audio if audio is not None else make_wav(0.2)

    monkeypatch.setattr(voice_ui, "transcribe_wav", fake_transcribe)
    monkeypatch.setattr(voice_ui, "synthesize", fake_synthesize)
    return calls


def post_voice(client: Client, wav: bytes, csrf: str | None = None):
    return client.request(
        "POST", "/voice/answer", wav,
        {"Content-Type": "audio/wav",
         "Cookie": client.cookies,
         "X-CSRF-Token": csrf if csrf is not None else client.csrf})


def prepare(client: Client) -> None:
    """A checked file, which is the gate the voice route carries."""
    client.upload_basis()


# -- the browser gate ---------------------------------------------------------

def test_microphone_is_allowed_for_this_site_only(env):
    _port, _client, _tmp = env
    status, headers, _body = Client(_port).get("/demo")
    assert status == 200
    policy = dict(headers).get("Permissions-Policy", "")
    assert "microphone=(self)" in policy, policy
    assert "microphone=()" not in policy, policy
    assert "camera=()" in policy
    csp = dict(headers).get("Content-Security-Policy", "")
    assert "media-src 'self' blob:" in csp, csp


def test_the_voice_client_and_styles_are_served(env):
    port, _client, _tmp = env
    client = Client(port)
    status, headers, body = client.get("/static/qafloor-voice/voice.js")
    assert status == 200
    assert "javascript" in dict(headers).get("Content-Type", "")
    js = body.decode()
    for needed in ("NotAllowedError", "NotFoundError", "AbortError",
                  "revokeObjectURL", "audio/wav", "/voice/answer"):
        assert needed in js, needed
    status, _headers, css = client.get("/static/qafloor-voice/voice.css")
    assert status == 200
    assert "text/css" in dict(_headers).get("Content-Type", "")
    assert b".voice-call" in css


def test_the_chat_and_room_pages_carry_the_call_button(env):
    _port, client, _tmp = env
    prepare(client)
    for path in ("/chat", "/room"):
        status, _headers, body = client.get(path)
        assert status == 200, (path, body[:300])
        assert b"data-voice-widget" in body, path
        assert b"Call Qa" in body, path
        assert b"/static/qafloor-voice/voice.js" in body, path


# -- the chain ----------------------------------------------------------------

def test_the_speech_model_is_the_one_that_answered_live():
    """openrouter answered a 400 'does not exist' for openai/tts-1 and for the
    elevenlabs and cartesia ids tried; this is the id that returned real WAV."""
    assert voice_ui.DEFAULT_TTS_MODEL == "google/gemini-2.5-flash-tts"
    assert voice_ui.DEFAULT_TTS_VOICE == "Zephyr"
    assert voice_ui.DEFAULT_STT_MODEL  # the transcription model that answered too


def test_the_chain_runs_stt_then_team_then_tts(env, monkeypatch):
    _port, client, _tmp = env
    prepare(client)
    order: list[str] = []
    tts_input: list[str] = []
    fake_upstream(monkeypatch, "what is the lowest balance",
                  "The lowest balance is AED 12,500.00 on 2026-03-04.",
                  order=order, tts_input=tts_input)

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True, payload
    # The team runs between the two upstream calls: the real qa_chat answered.
    assert order == ["stt", "tts"], order
    # The team is the real one: its answer is what the speech model reads.
    assert tts_input == [payload["reply"]]
    assert "AED" in payload["reply"]
    assert payload["transcript"] == "what is the lowest balance"
    assert payload["transcript"] not in tts_input[0]
    assert payload["audio_kept"] is False
    assert "audio_base64" in payload
    audio = base64.b64decode(payload["audio_base64"])
    assert audio[:4] == b"RIFF"


def test_the_speech_model_reads_exactly_the_team_answer(env, monkeypatch):
    """No number may reach the speech model except the one in the team answer."""
    _port, client, _tmp = env
    prepare(client)
    tts_input: list[str] = []
    # The transcript carries a number the team did not produce. If it leaked
    # into the speech request, this test fails.
    fake_upstream(monkeypatch, "what about 999999",
                  "The lowest balance is AED 12,500.00.",
                  tts_input=tts_input)

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True
    assert tts_input == [payload["reply"]]
    assert "999999" not in tts_input[0]
    assert payload["tts_input_sha256"] == hashlib.sha256(
        tts_input[0].encode()).hexdigest()
    assert payload["tts_input_chars"] == len(tts_input[0])


def test_silence_never_calls_the_speech_model(env, monkeypatch):
    _port, client, _tmp = env
    prepare(client)
    order: list[str] = []
    fake_upstream(monkeypatch, "", "This answer must never be spoken.", order=order)

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is False
    assert payload["reason"] == "silence"
    assert "audio_base64" not in payload
    assert order == ["stt"], order


def test_a_missing_key_ends_cleanly_without_a_call(env, monkeypatch):
    _port, client, _tmp = env
    prepare(client)
    order: list[str] = []
    monkeypatch.setattr(voice_ui, "key_from_env", lambda: "")
    fake_upstream(monkeypatch, "spoken words", "A spoken answer.", order=order)

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is False
    assert payload["reason"] == "not_configured"
    assert order == [], order
    assert "audio_base64" not in payload


def test_a_checked_file_is_required_before_any_call(env, monkeypatch):
    _port, client, _tmp = env
    order: list[str] = []
    fake_upstream(monkeypatch, "spoken words", "An answer.", order=order)

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is False
    assert payload["reason"] == "no_basis"
    assert "audio_base64" not in payload
    assert order == [], order
    assert "Still missing" in payload["reply"]


def test_no_audio_is_written_anywhere(env, monkeypatch):
    """Bytes in, bytes out, no recording or speech file on disk."""
    _port, client, _tmp = env
    prepare(client)
    source = Path(voice_ui.__file__).read_text(encoding="utf-8")
    for forbidden in ("tempfile", "NamedTemporaryFile", "mkstemp", "NamedTemporary"):
        assert forbidden not in source, forbidden
    tts_input: list[str] = []
    fake_upstream(monkeypatch, "what is the lowest balance",
                  "The lowest balance is AED 12,500.00.", tts_input=tts_input)

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True
    assert payload["audio_kept"] is False

    written = [p for p in _tmp.rglob("*") if p.is_file()
               and p.suffix.lower() in AUDIO_SUFFIXES]
    assert written == [], [str(p) for p in written]
    assert tts_input == [payload["reply"]]


# -- the HTTP edge ------------------------------------------------------------

def test_the_endpoint_requires_a_session(env):
    port, _client, _tmp = env
    status, _headers, body = Client(port).request(
        "POST", "/voice/answer", valid_wav(),
        {"Content-Type": "audio/wav", "X-CSRF-Token": "anything"})
    assert status == 401
    assert json.loads(body)["reason"] == "no_session"


def test_the_endpoint_requires_the_page_csrf(env):
    _port, client, _tmp = env
    status, _headers, body = post_voice(client, valid_wav(), csrf="not-the-token")
    assert status == 403
    assert json.loads(body)["reason"] == "csrf"


def test_the_endpoint_rejects_a_non_wav_body(env):
    _port, client, _tmp = env
    status, _headers, body = client.request(
        "POST", "/voice/answer", b"just some text",
        {"Content-Type": "text/plain", "Cookie": client.cookies,
         "X-CSRF-Token": client.csrf})
    assert status == 415
    assert json.loads(body)["reason"] == "not_audio"


def test_the_endpoint_rejects_an_empty_body(env):
    _port, client, _tmp = env
    status, _headers, body = client.request(
        "POST", "/voice/answer", b"",
        {"Content-Type": "audio/wav", "Cookie": client.cookies,
         "X-CSRF-Token": client.csrf})
    assert status == 400
    assert json.loads(body)["reason"] == "no_audio"


def test_a_hung_up_client_does_not_wedge_the_server(env, monkeypatch):
    """The client hangs up mid-flight; the next request still answers."""
    port, client, _tmp = env
    prepare(client)
    fake_upstream(monkeypatch, "what is the lowest balance",
                  "The lowest balance is AED 12,500.00.")

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {
        "Content-Type": "audio/wav",
        "Cookie": client.cookies,
        "X-CSRF-Token": client.csrf,
        "Content-Length": str(len(valid_wav()) + 5000),
    }
    conn.request("POST", "/voice/answer", body=None, headers=headers)
    conn.sock.sendall(b"RIFF" + b"x" * 64)
    conn.close()

    status, _headers, body = client.get("/health")
    assert status == 200, body[:300]

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    assert json.loads(body)["ok"] is True


def test_the_answer_is_the_same_text_the_screen_shows(env, monkeypatch):
    """The spoken string is the team answer, and the reply on screen is that string."""
    _port, client, _tmp = env
    prepare(client)
    tts_input: list[str] = []
    fake_upstream(monkeypatch, "when does cash go negative", "unused",
                  tts_input=tts_input)

    status, _headers, body = post_voice(client, valid_wav())
    assert status == 200
    payload = json.loads(body)
    assert payload["ok"] is True
    assert tts_input == [payload["reply"]]
    # The page shows the same string it plays; the endpoint does not reword it.
    assert payload["reply"] == payload["reply"].strip()
    assert len(payload["reply"]) == payload["tts_input_chars"]