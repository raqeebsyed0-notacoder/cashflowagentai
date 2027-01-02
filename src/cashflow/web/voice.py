"""Voice: microphone to text, then the team, then text to speech.

The chain is fixed in code and the order is not negotiable:

1. the browser sends one recorded WAV;
2. the Manager transcribes it (POST /v1/voice/transcribe);
3. the transcript goes to the team, the same /chat pipeline the screen uses,
   which returns an answer built from tool values and a Controller pass;
4. the Manager reads that exact answer string aloud (POST /v1/voice/speak).

The Manager holds the model key. The website and the browser hold none: the
site sends a signed request and receives text or audio, never a key. Nothing
else reaches the speech model: not the transcript, not a number typed by a
voice model, not a number typed by the browser. The spoken numbers are the
team answer, and the same string is on the screen. The audio is held in memory
for the length of one request and is never written, logged or stored.
"""

from __future__ import annotations

import hashlib
import html
from dataclasses import dataclass, field
from typing import Any, Protocol

from cashflow import qa_chat

DEFAULT_STT_MODEL = "openai/whisper-1"
DEFAULT_TTS_MODEL = "google/gemini-2.5-flash-tts"
DEFAULT_TTS_VOICE = "Zephyr"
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


class VoiceBackend(Protocol):
    """The two things this module asks of whoever holds the model key."""

    def transcribe(self, wav: bytes) -> str: ...

    def synthesize(self, text: str) -> bytes: ...


@dataclass(frozen=True)
class VoiceResult:
    """One voice turn. ``audio`` is bytes for this response and nothing else."""

    ok: bool
    reason: str
    transcript: str = ""
    reply: str = ""
    figures: dict[str, str] = field(default_factory=dict)
    tools: list[str] = field(default_factory=list)
    refused: bool = False
    mode: str = ""
    audio: bytes | None = None
    tts_input_sha256: str = ""
    tts_input_chars: int = 0


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def widget_html(csrf_token: str, signed_in: bool = True,
                configured: bool | None = None, readonly: bool = False) -> str:
    """The Call button and its panel, with the page's CSRF token inside it.

    The token is in the markup, never in a URL, a log or a response body of
    its own. When the instance has no Manager to hold the voice key the button
    says so and stays disabled, so a visitor sees the reason rather than a
    failure.
    """
    if configured is None:
        # Lazy import: manager_voice imports this module for VoiceError.
        from . import manager_voice

        configured = manager_voice.configured()
    reason = ("Sign in to call Qa." if not signed_in
              else "Voice is not set up on this instance yet. "
                   "The Manager is not answering.")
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


def answer_voice(
    wav: bytes,
    *,
    session_key: str,
    brain=None,
    tenant_id: str | None = None,
    backend: VoiceBackend | None,
    answer=None,
    memory=None,
) -> VoiceResult:
    """Run the whole chain in order: STT, team, TTS.

    ``backend`` is the object that holds the model key. It is the Manager in
    production; a test passes a fake. The team callable defaults to
    ``qa_chat.answer`` so the voice answer is the same answer the screen gives.
    A silence or a missing backend ends the chain before the speech model is
    ever called.
    """
    team = answer or qa_chat.answer
    if backend is None:
        return VoiceResult(ok=False, reason="not_configured",
                          reply="Voice is not set up on this instance yet. "
                                "Ask the operator to switch it on.")
    if not wav:
        return VoiceResult(ok=False, reason="no_audio",
                          reply="I did not receive a recording. Press Call and try again.")
    try:
        transcript = backend.transcribe(wav)
    except VoiceError as exc:
        return VoiceResult(ok=False, reason=exc.reason, reply=exc.message)
    except Exception:
        # A speech failure is not a team failure and not a number.
        return VoiceResult(ok=False, reason="stt_unavailable",
                          reply="The speech service did not answer. Nothing was invented.")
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
            memory=memory,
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
        audio = backend.synthesize(tts_input)
    except VoiceError:
        # The answer is still true and still on screen; only the voice is missing.
        return VoiceResult(
            ok=False,
            reason="tts_unavailable",
            transcript=transcript,
            reply=reply.text,
            figures=dict(reply.figures),
            tools=list(reply.tools),
            refused=reply.refused,
            mode=reply.mode,
            audio=None,
            tts_input_sha256=hashlib.sha256(tts_input.encode("utf-8")).hexdigest(),
            tts_input_chars=len(tts_input),
        )
    except Exception:
        return VoiceResult(
            ok=False,
            reason="tts_unavailable",
            transcript=transcript,
            reply=reply.text,
            figures=dict(reply.figures),
            tools=list(reply.tools),
            refused=reply.refused,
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
        tools=list(reply.tools),
        refused=reply.refused,
        mode=reply.mode,
        audio=audio,
        tts_input_sha256=hashlib.sha256(tts_input.encode("utf-8")).hexdigest(),
        tts_input_chars=len(tts_input),
    )