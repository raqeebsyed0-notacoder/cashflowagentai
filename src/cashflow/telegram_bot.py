"""The Telegram bot side of Qafloor: one customer's own bot, answered by the Lead.

Design rules, fixed here and asserted by the tests:

* The bot is the tenant's own. Its token is stored encrypted per tenant and
  never appears in a page, a log, a card or a reply.
* Only the user ids the tenant added can use it. Anyone else gets a refusal
  and is never answered.
* The Lead answers with the same memory as the portal: the same tenant thread
  and the same tenant brain, through the same answer path.
* Nobody can approve through Telegram. An approval request is refused and
  gets a link to the portal, where a director approves a bound pack.
* A voice note is downloaded, transcribed and treated as the text it is.
* Nothing here approves, rejects or sends a pack. The answer path in the portal
  refuses those actions, and this module refuses them before it even calls it.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
import time
from typing import Any, Callable

from . import telegram as telegram_mod

log = logging.getLogger("qafloor.telegram_bot")

#: The words that would be an approval if they came from anywhere else. They
#: are refused in Telegram, never acted on, and answered with the portal link.
_APPROVAL_RE = re.compile(
    r"\b(approve|approved|approval|reject|rejected|authori[sz]e|authori[sz]ed|"
    r"dispatch|execute|release funds|simulate|"
    r"send (it|the|an|a|this|message|email|invoice|of|the|prepared)|"
    r"pay (it|the|them|this|in full))\b",
    re.IGNORECASE,
)

_UNKNOWN_USER_TEXT = (
    "Sorry, this chat is not connected to your team. Only the Telegram user "
    "ids your team added can use Qa. If you are on the team, ask your director "
    "to add your user id in the Qafloor Agent page."
)

_VOICE_FAILED_TEXT = (
    "I could not read that voice note. Please send it again as text, or record "
    "a shorter note. Nothing was answered."
)

_NO_TEXT_TEXT = "Please send a question as text, or a voice note."

_GROUP_IGNORED = "group_ignored"


def portal_url(path: str = "/portal") -> str:
    """An absolute portal URL for a bot message.

    The public base comes from the environment the portal runs under. Without
    it the path is returned, which a bot cannot turn into a link; the caller
    then says so in words.
    """
    base = (os.environ.get("QAFLOOR_PUBLIC_BASE_URL") or "").strip().rstrip("/")
    return f"{base}{path}" if base else path


def approval_reply(pack_id: str | None = None) -> str:
    """The refusal sent when someone asks the bot to approve something.

    It names the portal and never claims a decision was made.
    """
    link = portal_url("/portal")
    where = f" Open {link} and approve the pack there as a director." if link.startswith("http") else " Open the Qafloor portal and approve the pack there as a director."
    pack = f" Pack {pack_id}." if pack_id else ""
    return (
        "I cannot approve, reject or send anything. Approval belongs to a "
        f"director in the Qafloor portal, and it is bound to one pack and its "
        f"content hash.{pack}{where} This message did not approve anything."
    )


def _allowed(status: telegram_mod.TelegramStatus, user_id: object) -> bool:
    if user_id is None:
        return False
    return str(user_id) in {str(part) for part in status.allowed_users}


def _text_of(message: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return (text, voice_file_id) for one Telegram message."""
    text = message.get("text")
    if isinstance(text, str) and text.strip():
        return text, None
    voice = message.get("voice")
    if isinstance(voice, dict):
        file_id = voice.get("file_id")
        if isinstance(file_id, str) and file_id:
            return None, file_id
    audio = message.get("audio")
    if isinstance(audio, dict):
        file_id = audio.get("file_id")
        if isinstance(file_id, str) and file_id:
            return None, file_id
    return None, None


def transcribe_audio(
    data: bytes,
    *,
    transcriber: Callable[[bytes], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Transcribe downloaded voice audio.

    A test or a deployment can pass its own transcriber. The default uses the
    Hermes voice transcriber when the deployment has it, and says so plainly
    when it does not. It never guesses a transcript.
    """
    if transcriber is not None:
        result = transcriber(data)
        if not isinstance(result, dict):
            return {"ok": False, "reason": "transcriber_bad_result"}
        if result.get("ok") is False:
            return {"ok": False, "reason": str(result.get("reason") or "transcriber_failed")}
        text = str(result.get("text") or result.get("transcript") or "").strip()
        if not text:
            return {"ok": False, "reason": "empty_transcript"}
        return {"ok": True, "text": text}

    try:
        from tools.voice_mode import transcribe_recording  # type: ignore
    except Exception:
        return {"ok": False, "reason": "transcriber_unavailable"}

    path = ""
    try:
        with tempfile.NamedTemporaryFile(prefix="qafloor-voice-", suffix=".wav",
                                         delete=False) as handle:
            handle.write(data)
            path = handle.name
        result = transcribe_recording(path)
    except Exception:
        log.exception("telegram voice transcription failed")
        return {"ok": False, "reason": "transcriber_error"}
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
    if not isinstance(result, dict) or not result.get("success"):
        reason = ""
        if isinstance(result, dict):
            reason = str(result.get("error") or "transcription_failed")
        return {"ok": False, "reason": reason[:200] or "transcription_failed"}
    text = str(result.get("transcript") or "").strip()
    if not text:
        return {"ok": False, "reason": "empty_transcript"}
    return {"ok": True, "text": text}


def handle_update(
    tenant_id: str,
    update: dict[str, Any],
    *,
    opener=None,
    answer: Callable[[str, str], str],
    send: Callable[..., dict[str, Any]] | None = None,
    transcriber: Callable[[bytes], dict[str, Any]] | None = None,
    demo: bool = False,
) -> dict[str, Any]:
    """Handle one update from one tenant's bot.

    `answer(text, tenant_id)` must be the portal answer path, so the reply and
    the memory are the same. `send` defaults to sending as this tenant's bot.
    The return value is a small report for the poller and the logs; it never
    contains the token or the transcript.
    """
    if send is None:
        def send(tid, chat_id, text, **kw):
            # The default sends as this tenant's bot; a caller-supplied send
            # keeps whatever kwargs it was given.
            kw.pop("demo", None)
            return telegram_mod.send_to_chat(tid, chat_id, text, opener=opener,
                                            demo=demo, **kw)

    message = update.get("message")
    if not isinstance(message, dict):
        return {"ok": True, "handled": False, "reason": "not_a_message"}

    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    chat_type = chat.get("type")
    if chat_type not in (None, "private"):
        # Groups are not a lane G surface. The bot does not answer there, so a
        # group member cannot use a tenant's bot by accident.
        return {"ok": True, "handled": False, "reason": _GROUP_IGNORED}

    user = message.get("from") if isinstance(message.get("from"), dict) else {}
    user_id = user.get("id")
    chat_id = chat.get("id", user_id)

    status = telegram_mod.status(tenant_id)
    if not status.configured:
        return {"ok": True, "handled": False, "reason": "not_configured"}
    if not _allowed(status, user_id):
        sent = send(tenant_id, chat_id, _UNKNOWN_USER_TEXT, demo=demo)
        return {
            "ok": bool(sent.get("ok")),
            "handled": True,
            "reason": "refused_unknown_user",
            "sent": bool(sent.get("ok")),
        }

    text, voice_file_id = _text_of(message)
    if voice_file_id is not None:
        downloaded = telegram_mod.download_file(tenant_id, voice_file_id,
                                               opener=opener)
        if not downloaded.get("ok"):
            sent = send(tenant_id, chat_id, _VOICE_FAILED_TEXT, demo=demo)
            return {"ok": True, "handled": True, "reason": "voice_download_failed",
                    "sent": bool(sent.get("ok"))}
        transcribed = transcribe_audio(downloaded["data"], transcriber=transcriber)
        if not transcribed.get("ok"):
            sent = send(tenant_id, chat_id, _VOICE_FAILED_TEXT, demo=demo)
            return {"ok": True, "handled": True, "reason": "voice_transcribe_failed",
                    "sent": bool(sent.get("ok"))}
        text = transcribed["text"]

    if not text or not text.strip():
        sent = send(tenant_id, chat_id, _NO_TEXT_TEXT, demo=demo)
        return {"ok": True, "handled": True, "reason": "empty_text",
                "sent": bool(sent.get("ok"))}

    if _APPROVAL_RE.search(text):
        sent = send(tenant_id, chat_id, approval_reply(), demo=demo)
        return {"ok": True, "handled": True, "reason": "refused_approval",
                "sent": bool(sent.get("ok"))}

    reply = answer(text, tenant_id)
    if not isinstance(reply, str) or not reply.strip():
        reply = "Qa could not produce an answer. Nothing was approved, rejected or sent."
    sent = send(tenant_id, chat_id, reply, demo=demo)
    return {
        "ok": True,
        "handled": True,
        "reason": "answered",
        "sent": bool(sent.get("ok")),
        "reply_length": len(reply),
    }


def poll_once(
    tenant_id: str,
    *,
    opener=None,
    answer: Callable[[str, str], str],
    send: Callable[..., dict[str, Any]] | None = None,
    transcriber: Callable[[bytes], dict[str, Any]] | None = None,
    demo: bool = False,
    timeout: float = telegram_mod.DEFAULT_POLL_TIMEOUT,
) -> dict[str, Any]:
    """Poll one bot once, handle each new message in order, and advance the
    offset only after the update has been dealt with.

    A message that raises is logged and skipped; its offset still advances so
    one bad update cannot block the bot forever. The next poll picks up the
    rest.
    """
    status = telegram_mod.status(tenant_id)
    if not status.configured:
        return {"ok": False, "reason": "not_configured"}
    if not status.polling:
        return {"ok": False, "reason": "polling_off"}
    if demo:
        return {"ok": False, "reason": "demo_read_only"}

    fetched = telegram_mod.get_updates(tenant_id, timeout=timeout, opener=opener)
    if not fetched.get("ok"):
        return {"ok": False, "reason": str(fetched.get("reason"))}

    updates = fetched.get("updates") or []
    done = 0
    errors = 0
    for update in updates:
        try:
            result = handle_update(
                tenant_id,
                update,
                opener=opener,
                answer=answer,
                send=send,
                transcriber=transcriber,
                demo=demo,
            )
            if result.get("handled"):
                done += 1
            else:
                log.info("telegram: update %s ignored for tenant %s (%s)",
                         update.get("update_id"), tenant_id, result.get("reason"))
        except Exception:
            errors += 1
            log.exception("telegram: update failed for tenant %s", tenant_id)
        # Advance past every update we have seen, whether it was answered,
        # refused or skipped, so the bot cannot re-read the same queue.
        telegram_mod.save_offset(tenant_id, int(fetched.get("next_offset") or 0))

    return {
        "ok": True,
        "handled": done,
        "errors": errors,
        "updates": len(updates),
        "offset": int(fetched.get("next_offset") or 0),
    }


# -- bot creation with the Hermes Desktop pairing flow ---------------------- #

def _managed_bot_module():
    """The Hermes onboarding client, imported once per call so a test can
    replace it. It lives with Hermes, not with Qafloor."""
    try:
        from hermes_cli import telegram_managed_bot as mod  # type: ignore
    except Exception:
        return None
    return mod


def start_bot_creation(tenant_id: str, bot_name: str = "Qa") -> dict[str, Any]:
    """Start creating this tenant's own bot through the Hermes Desktop flow.

    The QR and the link go back to the page; the token stays with the portal
    and is stored encrypted only when the customer has created the bot.
    """
    mod = _managed_bot_module()
    if mod is None:
        return {"ok": False,
                "reason": "The bot creation service is not available in this "
                          "deployment. Paste a token instead."}
    try:
        pairing = mod.create_pairing(timeout=10.0)
    except Exception:
        log.exception("telegram: pairing creation failed for tenant %s", tenant_id)
        return {"ok": False, "reason": "The bot creation service could not be reached. Nothing was created."}
    if pairing is None:
        return {"ok": False,
                "reason": "The bot creation service did not answer. Nothing was created."}
    telegram_mod.save_pairing(tenant_id, pairing.pairing_id, pairing.poll_token,
                             pairing.expires_at, qr=pairing.qr_payload,
                             link=pairing.deep_link)
    return {"ok": True, "qr": pairing.qr_payload, "link": pairing.deep_link,
            "expires_at": pairing.expires_at}


def poll_bot_creation(tenant_id: str) -> dict[str, Any]:
    """Poll one stored bot-creation pairing once and store the token if ready."""
    pairing = telegram_mod.get_pairing(tenant_id)
    if pairing is None:
        return {"ok": False, "reason": "no_pairing"}
    pairing_id, poll_token, _expires = pairing
    mod = _managed_bot_module()
    if mod is None:
        return {"ok": False,
                "reason": "The bot creation service is not available in this "
                          "deployment. Paste a token instead."}
    try:
        stub = mod.TelegramPairing(
            pairing_id=pairing_id,
            poll_token=poll_token,
            suggested_username="",
            deep_link="",
            qr_payload="",
        )
        result = mod.poll_pairing_result_once(None, stub, timeout=10.0)
    except Exception:
        log.exception("telegram: pairing poll failed for tenant %s", tenant_id)
        return {"ok": False, "reason": "The bot creation check could not run."}
    if result is None:
        return {"ok": False, "reason": "still_waiting"}
    telegram_mod.save_config(tenant_id, token=result.token)
    identity = telegram_mod.refresh_identity(tenant_id)
    if not identity.get("ok"):
        # Keep the pairing so the customer can press Check again; the token is
        # stored, but a bad identity is not reported as a finished setup.
        return {"ok": False,
                "reason": "The bot was created, but its identity could not be read. "
                          "Press Check again."}
    telegram_mod.clear_pairing(tenant_id)
    return {"ok": True, "bot_username": identity.get("bot_username")}


def _poll_tenant(
    tenant_id: str,
    *,
    answer: Callable[[str, str], str],
    send: Callable[..., dict[str, Any]] | None,
    transcriber: Callable[[bytes], dict[str, Any]] | None,
    timeout: float,
) -> None:
    """Poll one tenant. Runs in its own thread so a hang stays local.

    Every exception is caught here: the loop's other tenants must not depend
    on this tenant's response, and one bad tenant must not end the process.
    """
    try:
        poll_once(
            tenant_id,
            answer=answer,
            send=send,
            transcriber=transcriber,
            timeout=timeout,
        )
    except Exception:
        log.exception("telegram: poll failed for tenant %s", tenant_id)


def poll_loop(
    stop: "object",
    *,
    answer: Callable[[str, str], str],
    send: Callable[..., dict[str, Any]] | None = None,
    transcriber: Callable[[bytes], dict[str, Any]] | None = None,
    is_demo: Callable[[str], bool] | None = None,
    interval: float = 3.0,
    timeout: float = telegram_mod.DEFAULT_POLL_TIMEOUT,
) -> None:
    """Poll every tenant that has a bot, until `stop` is set.

    Each tenant polls in its own thread, so one tenant that never returns
    cannot hold the others. A tenant that outlives its poll by twice the
    timeout is logged once and left running; it is skipped next cycle rather
    than blocking the loop.
    """
    busy: dict[str, threading.Thread] = {}
    started_at: dict[str, float] = {}
    warned: set[str] = set()
    hang_after = max(timeout * 2, 10.0)
    while True:
        stopped = stop.is_set() if hasattr(stop, "is_set") else False
        if stopped:
            return
        try:
            rows = [
                row for row in telegram_mod.list_configured()
                if row.get("configured") and row.get("polling")
                and not (is_demo is not None and is_demo(str(row["tenant_id"])))
            ]
            for row in rows:
                tenant_id = str(row["tenant_id"])
                worker = busy.get(tenant_id)
                if worker is not None:
                    if worker.is_alive():
                        continue
                    busy.pop(tenant_id, None)
                    started_at.pop(tenant_id, None)
                    warned.discard(tenant_id)
                busy[tenant_id] = threading.Thread(
                    target=_poll_tenant,
                    args=(tenant_id,),
                    kwargs={
                        "answer": answer,
                        "send": send,
                        "transcriber": transcriber,
                        "timeout": timeout,
                    },
                    name=f"telegram-poll-{tenant_id}",
                    daemon=True,
                )
                started_at[tenant_id] = time.monotonic()
                busy[tenant_id].start()
        except Exception:
            log.exception("telegram: poll loop iteration failed")
        for tenant_id, worker in list(busy.items()):
            if not worker.is_alive():
                busy.pop(tenant_id, None)
                started_at.pop(tenant_id, None)
                warned.discard(tenant_id)
            elif tenant_id not in warned and time.monotonic() - started_at.get(tenant_id, 0) > hang_after:
                warned.add(tenant_id)
                log.warning(
                    "telegram: tenant %s polling longer than %.0fs; it does not "
                    "block the other tenants",
                    tenant_id, hang_after,
                )
        if hasattr(stop, "wait"):
            stop.wait(interval)
        else:
            time.sleep(interval)