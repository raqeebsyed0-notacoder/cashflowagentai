"""Voice: microphone to text, then the team, then text to speech.

The chain is fixed in code and the order is not negotiable:

1. the browser sends one recorded WAV;
2. OpenRouter transcribes it (POST /api/v1/audio/transcriptions);
3. the transcript goes to the team, the same /chat pipeline the screen uses,
   which returns an answer built from tool values and a Controller pass;
4. the text to speech model is asked to read that exact answer string
   (POST /api/v1/audio/speech).

Nothing else reaches the speech model: not the transcript, not a number typed
by a voice model, not a number typed by the browser. The spoken numbers are
the team answer, and the same string is on the screen. The audio is held in
memory for the length of one request and is never written, logged or stored.

No key is read from disk here. The caller passes it; it is never logged, never
put in a URL, never returned in a response.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from cashflow import qa_chat, tenant_brain

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
TRANSCRIPTIONS_PATH = "/audio/transcriptions"
SPEECH_PATH = "/audio/speech"
DEFAULT_STT_MODEL = "openai/whisper-1"
DEFAULT_TTS_MODEL = "google/gemini-2.5-flash-tts"
DEFAULT_TTS_VOICE = "Zephyr"
KEY_ENV = "QAFLOOR_DEMO_OPENROUTER_KEY"
MAX_WAV_BYTES = 12 * 1024 * 1024
MAX_TTS_AUDIO_BYTES = 5 * 1024 * 1024
MAX_ANSWER_CHARS = qa_chat.MAX_MESSAGE_CHARS
UPSTREAM_TIMEOUT_S = 60


class VoiceError(Exception):
    """A voice step failed with a message safe to show a customer."""

    def __init__(self, reason: str, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.status = status


@dataclass(frozen=True)
class VoiceResult:
    """One voice turn. ``audio`` is bytes for this response and nothing else."""

    ok: bool
    reason: str
    transcript: str = ""
    reply: str = ""
    figures: dict[str, str] = field(default_factory=dict)
    mode: str = ""
    audio: bytes | None = None
    tts_input_sha256: str = ""
    tts_input_chars: int = 0


def key_from_env() -> str:
    """The demo key, read when a call is made. Never printed, never logged."""
    return (os.environ.get(KEY_ENV) or "").strip()


def key_for_tenant(tenant_id: str | None, fallback: str | None = None) -> str:
    """The tenant's own voice key, or the shared demo key as fallback.

    The tenant key is stored encrypted at rest and decrypted only here, for
    the call that needs it. It is never logged, never in a URL and never
    returned in a response.
    """
    if tenant_id:
        own = tenant_brain.get_voice_api_key(tenant_id)
        if own:
            return own
    return fallback if fallback is not None else key_from_env()


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def widget_html(csrf_token: str, signed_in: bool = True,
                configured: bool | None = None, readonly: bool = False) -> str:
    """The Call button and its panel, with the page's CSRF token inside it.

    The token is in the markup, never in a URL, a log or a response body of
    its own. When the instance has no key the button says so and stays
    disabled, so a visitor sees the reason rather than a failure.
    """
    if configured is None:
        configured = bool(key_from_env())
    reason = ("Sign in to call Qa." if not signed_in
              else "Voice is not set up on this instance yet.")
    if not signed_in or not configured:
        if readonly:
            # A public read-only page: no form, no token, no script, so the
            # page stays an artifact with no POST surface.
            return (
                "<div class='voice' data-voice-widget data-state='idle' "
                f"data-signed-in='{1 if signed_in else 0}' "
                f"data-configured='{1 if configured else 0}'>"
                f"<button class='voice-call' type='button' disabled>"
                f"<span class='voice-call__icon' aria-hidden='true'>&#10003;</span>"
                f"<span class='voice-call__label'>Call Qa</span></button>"
                f"<p class='voice-note'>{_esc(reason)}</p>"
                "</div>"
            )
        return (
            "<div class='voice' data-voice-widget data-state='idle' "
            f"data-signed-in='{1 if signed_in else 0}' "
            f"data-configured='{1 if configured else 0}'>"
            "<form class='voice-call-form' autocomplete='off'>"
            f"<button class='voice-call' type='button' disabled>"
            f"<span class='voice-call__icon' aria-hidden='true'>&#10003;</span>"
            f"<span class='voice-call__label'>Call Qa</span></button>"
            "</form>"
            f"<p class='voice-note'>{_esc(reason)}</p>"
            "</div>"
        )
    return (
        "<div class='voice' data-voice-widget data-state='idle' "
        f"data-csrf='{_esc(csrf_token)}' data-signed-in='1' data-configured='1'>"
        "<form class='voice-call-form' autocomplete='off'>"
        "<button class='voice-call' type='button' aria-label='Call Qa' data-voice-call>"
        "<span class='voice-call__icon' aria-hidden='true'>&#10003;</span>"
        "<span class='voice-call__label'>Call Qa</span></button>"
        "<div class='voice-panel' role='status' aria-live='polite' hidden>"
        "<p class='voice-state' data-voice-state></p>"
        "<div class='voice-levels' aria-hidden='true'>"
        "<span data-voice-level></span></div>"
        "<p class='voice-text' data-voice-text hidden></p>"
        "<p class='voice-answer' data-voice-answer hidden></p>"
        "<audio class='voice-audio' controls hidden data-voice-audio></audio>"
        "<button class='voice-hangup' type='button' data-voice-hangup>Hang up</button>"
        "</div>"
        "</form>"
        "<script src='/static/qafloor-voice/voice.js' defer></script>"
        "</div>"
    )


def _is_wav(blob: bytes) -> bool:
    return (
        len(blob) >= 12
        and blob[:4] == b"RIFF"
        and blob[8:12] == b"WAVE"
    )


def _post_multipart(
    url: str,
    fields: dict[str, str],
    files: dict[str, tuple[str, bytes, str]],
    api_key: str,
    *,
    timeout: int = UPSTREAM_TIMEOUT_S,
) -> bytes:
    boundary = "qafloor-voice-boundary-7f3a91"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\n".encode()
            + f"Content-Disposition: form-data; name=\"{name}\"\r\n\r\n".encode()
            + value.encode()
            + b"\r\n"
        )
    for name, (filename, data, content_type) in files.items():
        chunks.append(
            f"--{boundary}\r\n".encode()
            + f'Content-Disposition: form-data; name="{name}"; '
            f'filename="{filename}"\r\n'.encode()
            + f"Content-Type: {content_type}\r\n\r\n".encode()
            + data
            + b"\r\n"
        )
    chunks.append(f"--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        exc.read()[:400]
        raise VoiceError(
            "upstream",
            f"The speech service answered with HTTP {exc.code}.",
            status=exc.code,
        ) from exc
    except urllib.error.URLError as exc:
        raise VoiceError("upstream", "The speech service could not be reached.") from exc
    except TimeoutError as exc:
        raise VoiceError("upstream", "The speech service took too long.") from exc


def _post_json(
    url: str,
    payload: dict[str, Any],
    api_key: str,
    *,
    timeout: int = UPSTREAM_TIMEOUT_S,
) -> bytes:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "audio/wav, audio/*, application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        exc.read()[:400]
        raise VoiceError(
            "upstream",
            f"The speech service answered with HTTP {exc.code}.",
            status=exc.code,
        ) from exc
    except urllib.error.URLError as exc:
        raise VoiceError("upstream", "The speech service could not be reached.") from exc
    except TimeoutError as exc:
        raise VoiceError("upstream", "The speech service took too long.") from exc


def transcribe_wav(
    wav: bytes,
    api_key: str,
    *,
    model: str = DEFAULT_STT_MODEL,
    timeout: int = UPSTREAM_TIMEOUT_S,
) -> str:
    """Send one WAV to OpenRouter and return the text. No audio is kept."""
    if not _is_wav(wav):
        raise VoiceError("not_audio", "The recording is not a WAV file.")
    if len(wav) > MAX_WAV_BYTES:
        raise VoiceError("too_long", "The recording is too long.")
    raw = _post_multipart(
        OPENROUTER_BASE + TRANSCRIPTIONS_PATH,
        {"model": model},
        {"file": ("recording.wav", wav, "audio/wav")},
        api_key,
        timeout=timeout,
    )
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise VoiceError("upstream", "The speech service answered nothing usable.") from exc
    text = payload.get("text")
    if not isinstance(text, str):
        raise VoiceError("upstream", "The speech service answered nothing usable.")
    return text.strip()


def synthesize(
    text: str,
    api_key: str,
    *,
    model: str = DEFAULT_TTS_MODEL,
    voice: str = DEFAULT_TTS_VOICE,
    timeout: int = UPSTREAM_TIMEOUT_S,
) -> bytes:
    """Read one exact string aloud. The text is the caller's, never rebuilt."""
    if not text or not text.strip():
        raise VoiceError("no_text", "There is nothing to read aloud.")
    if len(text) > MAX_ANSWER_CHARS:
        raise VoiceError("too_long", "The answer is too long to read aloud.")
    raw = _post_json(
        OPENROUTER_BASE + SPEECH_PATH,
        {
            "model": model,
            "input": text,
            "voice": voice,
            "response_format": "wav",
            "speed": 1.0,
        },
        api_key,
        timeout=timeout,
    )
    if len(raw) > MAX_TTS_AUDIO_BYTES:
        raise VoiceError(
            "too_long",
            "The speech service returned audio that is too large to play.",
        )
    if not _is_wav(raw):
        raise VoiceError("upstream", "The speech service did not return a WAV.")
    return raw


def answer_voice(
    wav: bytes,
    *,
    session_key: str,
    brain=None,
    tenant_id: str | None = None,
    api_key: str | None = None,
    stt_model: str = DEFAULT_STT_MODEL,
    tts_model: str = DEFAULT_TTS_MODEL,
    voice: str = DEFAULT_TTS_VOICE,
    timeout: int = UPSTREAM_TIMEOUT_S,
    answer=None,
) -> VoiceResult:
    """Run the whole chain in order: STT, team, TTS.

    ``answer`` is the team callable; it defaults to ``qa_chat.answer`` so the
    voice answer is the same answer the screen gives. A silence or a missing
    key ends the chain before the speech model is ever called.
    """
    team = answer or qa_chat.answer
    key = api_key if api_key is not None else key_from_env()
    if not key:
        return VoiceResult(ok=False, reason="not_configured",
                          reply="Voice is not set up on this instance yet. "
                                "Ask the operator to switch it on.")
    if not wav:
        return VoiceResult(ok=False, reason="no_audio",
                          reply="I did not receive a recording. Press Call and try again.")
    try:
        transcript = transcribe_wav(wav, key, model=stt_model, timeout=timeout)
    except VoiceError as exc:
        return VoiceResult(ok=False, reason=exc.reason, reply=exc.message)
    if not transcript:
        # Silence, or the service heard nothing. No speech model call.
        return VoiceResult(
            ok=False,
            reason="silence",
            reply="I did not hear you. Press Call and speak when you hear the tone.",
        )
    # The team's own input limit is 4,000 characters. A longer transcript is
    # cut here, before the team call, so the model never pays to read it all.
    transcript = transcript[:MAX_ANSWER_CHARS]
    try:
        reply = team(
            transcript,
            session_key=session_key,
            brain=brain,
            tenant_id=tenant_id,
        )
    except Exception:
        # The team's own failure is not a voice failure and not a number.
        return VoiceResult(ok=False, reason="team",
                          reply="Qa could not work that one out. "
                                "Please try the same question in typing.")
    tts_input = reply.text
    if not tts_input.strip():
        return VoiceResult(ok=False, reason="team", reply=reply.text or "No answer.")
    try:
        audio = synthesize(tts_input, key, model=tts_model, voice=voice, timeout=timeout)
    except VoiceError as exc:
        # The answer is still true and still on screen; only the voice is missing.
        return VoiceResult(
            ok=False,
            reason="tts_unavailable",
            transcript=transcript,
            reply=reply.text,
            figures=dict(reply.figures),
            mode=reply.mode,
            audio=None,
            tts_input_sha256=hashlib.sha256(tts_input.encode("utf-8")).hexdigest(),
            tts_input_chars=len(tts_input),
        )
    return VoiceResult(
        ok=True,
        reason="ok",
        transcript=transcript,
        reply=reply.text,
        figures=dict(reply.figures),
        mode=reply.mode,
        audio=audio,
        tts_input_sha256=hashlib.sha256(tts_input.encode("utf-8")).hexdigest(),
        tts_input_chars=len(tts_input),
    )