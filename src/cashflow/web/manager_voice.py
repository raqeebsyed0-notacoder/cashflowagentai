"""The site's voice calls to the Manager. The site holds no model key.

The Manager holds the OpenRouter key and runs speech to text and text to
speech. The site sends one signed request and gets the transcript or the audio
back. Nothing here reads a key, prints one, logs one or puts one in a URL.

The Manager answers:

  GET  /v1/voice/status    {"configured": true, "stt_model": ..., "tts_model": ...}
  POST /v1/voice/transcribe {"wav_b64": ...}   -> {"transcript": "..."}
  POST /v1/voice/speak      {"text": ...}      -> audio/wav
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any

from .manager_client import ManagerClient, ManagerError
from .voice import VoiceError

CACHE_S = 60.0

_cache: tuple[float, "ManagerVoice | None"] | None = None


class ManagerVoice:
    """Signed calls to the Manager's voice endpoints. No key in this process."""

    def __init__(self, client: ManagerClient | None = None) -> None:
        self._client = client or ManagerClient()

    def status(self) -> dict[str, Any]:
        return self._client._request("GET", "/v1/voice/status")

    def transcribe(self, wav: bytes) -> str:
        if not wav:
            raise VoiceError("no_audio", "The recording was not received.")
        body = json.dumps(
            {"wav_b64": base64.b64encode(wav).decode("ascii")},
            separators=(",", ":"),
        ).encode("utf-8")
        try:
            raw = self._client.raw("POST", "/v1/voice/transcribe", body)
        except ManagerError as exc:
            raise VoiceError("manager", str(exc)) from exc
        try:
            data = json.loads(raw or b"{}")
        except ValueError as exc:
            raise VoiceError("manager", "The Manager answered with something that is not JSON.") from exc
        transcript = data.get("transcript")
        if not isinstance(transcript, str):
            raise VoiceError("manager", "The Manager answered without a transcript.")
        return transcript

    def synthesize(self, text: str) -> bytes:
        if not text or not text.strip():
            raise VoiceError("no_text", "There is nothing to read aloud.")
        body = json.dumps(
            {"text": text}, separators=(",", ":")
        ).encode("utf-8")
        try:
            raw = self._client.raw("POST", "/v1/voice/speak", body)
        except ManagerError as exc:
            raise VoiceError("manager", str(exc)) from exc
        if not raw.startswith(b"RIFF"):
            raise VoiceError("manager", "The Manager answered with something that is not a WAV.")
        return raw


def backend() -> "ManagerVoice | None":
    """The Manager voice backend, cached for a short time. None means off."""
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[0] < CACHE_S:
        return _cache[1]
    value: ManagerVoice | None = None
    try:
        if not os.environ.get("QAFLOOR_MANAGER_URL"):
            value = None
        else:
            voice = ManagerVoice()
            status = voice.status()
            if status.get("configured"):
                value = voice
    except Exception:  # noqa: BLE001 - a Manager that will not answer is not a backend
        value = None
    _cache = (now, value)
    return value


def configured() -> bool:
    return backend() is not None