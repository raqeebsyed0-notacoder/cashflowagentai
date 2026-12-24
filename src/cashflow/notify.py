"""Pack-ready email notification hook.

Sends one short email when an approval pack is ready for the director.
The message carries only the pack id, its content hash, the portal URL and
an optional floor label (for example "below floor"). It never carries
finance figures: a floor label containing digits or a currency code is
refused, so amounts cannot leak into email by accident.

SMTP is configured purely through environment variables:

    QAFLOOR_SMTP_HOST, QAFLOOR_SMTP_PORT (default 587),
    QAFLOOR_SMTP_USERNAME, QAFLOOR_SMTP_PASSWORD,
    QAFLOOR_SMTP_FROM, QAFLOOR_SMTP_TLS (default on),
    QAFLOOR_NOTIFY_TO, QAFLOOR_PORTAL_URL, QAFLOOR_OUTBOX_FILE

When SMTP is not configured the hook runs dry: the message is appended as
one JSON line to the outbox file instead of being sent. Secrets are read
from the environment only and are never logged or written to the outbox.
"""

from __future__ import annotations

import json
import os
import re
import smtplib
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

__all__ = ["NotifyResult", "NotifyError", "notify_pack_ready", "build_message"]

_CURRENCY_RE = re.compile(r"\b(AED|SAR|QAR|KWD|BHD|OMR|USD|EUR|GBP)\b", re.IGNORECASE)


class NotifyError(RuntimeError):
    """Notification could not be built or sent. Never carries secrets."""


@dataclass(frozen=True)
class NotifyResult:
    status: str  # "sent" or "dry_run"
    pack_id: str
    recipient: str
    outbox_path: str | None = None


def _validate_floor_label(floor_label: str | None) -> str | None:
    if floor_label is None:
        return None
    label = " ".join(floor_label.split())
    if not label:
        return None
    if any(ch.isdigit() for ch in label) or _CURRENCY_RE.search(label):
        raise NotifyError(
            "floor_label must be a plain label with no figures, e.g. 'below floor'"
        )
    if len(label) > 60:
        raise NotifyError("floor_label is too long")
    return label


def build_message(
    *,
    pack_id: str,
    content_hash: str,
    portal_url: str,
    floor_label: str | None = None,
) -> tuple[str, str]:
    """Return (subject, body). Contains no finance figures by construction."""
    if not pack_id.strip() or not content_hash.strip():
        raise NotifyError("pack_id and content_hash are required")
    parsed = urlparse(portal_url)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise NotifyError("portal_url must be an http(s) URL")
    label = _validate_floor_label(floor_label)

    subject = f"Qafloor pack ready for review: {pack_id}"
    lines = [
        "An approval pack is ready for your review in the Qafloor portal.",
        "",
        f"Pack: {pack_id}",
        f"Content hash: {content_hash}",
    ]
    if label:
        lines.append(f"Floor status: {label}")
    lines += [
        "",
        f"Review and decide here: {portal_url}",
        "",
        "Nothing has been approved or sent. Approval happens only in the portal.",
    ]
    return subject, "\n".join(lines) + "\n"


def notify_pack_ready(
    *,
    pack_id: str,
    content_hash: str,
    portal_url: str | None = None,
    floor_label: str | None = None,
    recipient: str | None = None,
    environ: Mapping[str, str] | None = None,
    smtp_factory=None,
) -> NotifyResult:
    """Email the director that a pack is ready, or dry-run to the outbox."""
    env = os.environ if environ is None else environ
    portal = portal_url or env.get("QAFLOOR_PORTAL_URL", "")
    to = recipient or env.get("QAFLOOR_NOTIFY_TO", "")
    if not to or "@" not in to:
        raise NotifyError("recipient is required (argument or QAFLOOR_NOTIFY_TO)")

    subject, body = build_message(
        pack_id=pack_id,
        content_hash=content_hash,
        portal_url=portal,
        floor_label=floor_label,
    )

    host = env.get("QAFLOOR_SMTP_HOST", "").strip()
    sender = env.get("QAFLOOR_SMTP_FROM", "").strip()
    if not host or not sender:
        outbox = Path(env.get("QAFLOOR_OUTBOX_FILE", "data/notify-outbox.jsonl"))
        outbox.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "status": "dry_run",
            "queued_at": datetime.now(timezone.utc).isoformat(),
            "to": to,
            "subject": subject,
            "body": body,
            "pack_id": pack_id,
            "content_hash": content_hash,
        }
        with outbox.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
        return NotifyResult("dry_run", pack_id, to, str(outbox))

    try:
        port = int(env.get("QAFLOOR_SMTP_PORT", "587"))
    except ValueError:
        raise NotifyError("QAFLOOR_SMTP_PORT must be a number") from None

    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    factory = smtp_factory or smtplib.SMTP
    try:
        with factory(host, port, timeout=30) as smtp:
            if env.get("QAFLOOR_SMTP_TLS", "1").strip() not in ("0", "false", "no"):
                smtp.starttls()
            username = env.get("QAFLOOR_SMTP_USERNAME", "")
            password = env.get("QAFLOOR_SMTP_PASSWORD", "")
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        # Class name only: server replies can echo credentials or addresses.
        raise NotifyError(f"SMTP send failed ({type(exc).__name__})") from None

    return NotifyResult("sent", pack_id, to)
