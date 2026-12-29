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

The same module carries the per-day hire notices: ``HireNotifier`` sends the
day N-1 warning and the deletion receipt through the same environment
configuration (QAFLOOR_SMTP_HOST/PORT/USER/PASS and QAFLOOR_MAIL_FROM). When
SMTP is not configured it returns a skipped result and sends nothing, so the
expiry sweep and the tenant store record the skip instead of failing. See
``build_hire_warning`` and ``build_expiry_receipt`` for the two messages.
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

from cashflow.paths import notify_outbox_path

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
        outbox = Path(env.get("QAFLOOR_OUTBOX_FILE") or notify_outbox_path())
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

    settings = _smtp_settings(env)
    try:
        _send_smtp(to, subject, body, settings, smtp_factory=smtp_factory,
                   timeout=30)
    except NotifyError:
        raise

    return NotifyResult("sent", pack_id, to)


# --------------------------------------------------------------- hire notices
#
# The day N-1 warning and the deletion receipt are the two messages a per-day
# hire owes the customer. Both are plain text, English, and honest about what
# happens at expiry: the sandbox is deleted, the audit rows survive, and no
# payment is taken. They carry no finance figures and never a credential.

SMTP_TIMEOUT_SECONDS = 15.0

# Counts that can appear in a deletion receipt, with the label a customer
# should read. Any other key is printed with its underscores replaced.
_DELETED_LABELS = {
    "chat_history": "chat history files",
    "qa_state": "Qa state files",
    "users": "user accounts",
    "invites": "invite tokens",
    "sessions": "sessions",
    "quota_usage": "quota rows",
    "packs": "packs",
    "approvals": "approvals",
    "system_flags": "system flag rows",
}


@dataclass(frozen=True)
class NoticeResult:
    """Outcome of one hire notice: sent, skipped or failed."""

    status: str  # "sent" | "skipped" | "failed"
    reason: str | None = None  # no_smtp, no_recipient, smtp_config, smtp_error
    recipient: str | None = None


@dataclass(frozen=True)
class _SmtpSettings:
    host: str
    port: int
    username: str
    password: str
    sender: str
    use_tls: bool


def _smtp_settings(environ: Mapping[str, str]) -> _SmtpSettings | None:
    """Read the SMTP configuration, or None when it is not configured.

    The hire notices use QAFLOOR_SMTP_HOST, QAFLOOR_SMTP_PORT,
    QAFLOOR_SMTP_USER, QAFLOOR_SMTP_PASS and QAFLOOR_MAIL_FROM. The older
    QAFLOOR_SMTP_USERNAME / QAFLOOR_SMTP_PASSWORD / QAFLOOR_SMTP_FROM names
    still work as a fallback, so the pack-ready hook keeps working.
    """
    host = environ.get("QAFLOOR_SMTP_HOST", "").strip()
    sender = (environ.get("QAFLOOR_MAIL_FROM", "").strip()
              or environ.get("QAFLOOR_SMTP_FROM", "").strip())
    if not host or not sender:
        return None
    try:
        port = int(environ.get("QAFLOOR_SMTP_PORT", "587"))
    except ValueError:
        raise NotifyError("QAFLOOR_SMTP_PORT must be a number") from None
    username = (environ.get("QAFLOOR_SMTP_USER", "").strip()
                or environ.get("QAFLOOR_SMTP_USERNAME", "").strip())
    password = (environ.get("QAFLOOR_SMTP_PASS", "").strip()
                or environ.get("QAFLOOR_SMTP_PASSWORD", "").strip())
    use_tls = (environ.get("QAFLOOR_SMTP_TLS", "1").strip()
              not in ("0", "false", "no"))
    return _SmtpSettings(host, port, username, password, sender, use_tls)


def _send_smtp(to: str, subject: str, body: str, settings: _SmtpSettings, *,
               smtp_factory=None, timeout: float = SMTP_TIMEOUT_SECONDS) -> None:
    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    factory = smtp_factory or smtplib.SMTP
    try:
        with factory(settings.host, settings.port, timeout=timeout) as smtp:
            if settings.use_tls:
                smtp.starttls()
            if settings.username:
                smtp.login(settings.username, settings.password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        # Class name only: server replies can echo credentials or addresses.
        raise NotifyError(f"SMTP send failed ({type(exc).__name__})") from None


def build_hire_warning(*, notice_text: str, expires_at: str) -> tuple[str, str]:
    """Return (subject, body) for the day N-1 warning.

    ``notice_text`` is the store's own ``hire_notice`` text, so the page and
    the email say the same thing.
    """
    subject = "Qafloor: your hire ends tomorrow - sandbox deleted at expiry"
    lines = [
        "Hello,",
        "",
        f"Your Qafloor hire ends tomorrow, at {expires_at}.",
        "",
        notice_text.strip(),
        "",
        "If you need your work first, save or download it before then. This "
        "build has no automatic export, and the sandbox is deleted at expiry.",
        "",
        "After expiry a deletion receipt is kept. It lists what was deleted "
        "and which audit rows remain. Nothing is charged: this hire is a "
        "labelled test/sample with no payment.",
        "",
        "Qafloor",
    ]
    return subject, "\n".join(lines) + "\n"


def build_expiry_receipt(*, receipt: dict) -> tuple[str, str]:
    """Return (subject, body) for the deletion receipt sent at the sweep."""
    deleted = receipt.get("deleted_counts") or {}
    kept = receipt.get("kept_counts") or {}
    lines = ["Deleted with the sandbox:"]
    for key, label in _DELETED_LABELS.items():
        if key in deleted:
            lines.append(f"- {label}: {deleted[key]}")
    for key in sorted(deleted):
        if key not in _DELETED_LABELS:
            lines.append(f"- {key.replace('_', ' ')}: {deleted[key]}")

    subject = ("Qafloor: deletion receipt for your sandbox "
               f"({receipt.get('receipt_id', '')})")
    body_lines = [
        "Hello,",
        "",
        f"Your hire ended at {receipt.get('expires_at')} and your sandbox "
        f"was deleted at {receipt.get('deleted_at')}.",
        "",
        *lines,
        "",
        "Kept for audit:",
        f"- {kept.get('audit_log_entries', 0)} audit log entries",
        "- the hire record",
        "- this deletion receipt",
        "",
        "The audit trail survives; the finance data does not. This receipt "
        "contains no financial content. No payment was taken.",
        "",
        "Qafloor",
    ]
    return subject, "\n".join(body_lines) + "\n"


class HireNotifier:
    """Sends Qafloor hire notices through the configured SMTP server.

    Configuration is read from the environment at call time:

        QAFLOOR_SMTP_HOST, QAFLOOR_SMTP_PORT (default 587),
        QAFLOOR_SMTP_USER, QAFLOOR_SMTP_PASS,
        QAFLOOR_MAIL_FROM, QAFLOOR_SMTP_TLS (default on)

    When the host or the from address is not configured, or the recipient is
    missing, the result is "skipped" with reason "no_smtp" or
    "no_recipient" and nothing is sent. A transport failure is "failed" with
    reason "smtp_error". Neither path raises, so a sweep or a request can
    keep going. Credentials are read from the environment only and are never
    logged or written to an audit entry.
    """

    def __init__(self, environ: Mapping[str, str] | None = None,
                 smtp_factory=None) -> None:
        self._environ = environ
        self._smtp_factory = smtp_factory

    def _env(self) -> Mapping[str, str]:
        return os.environ if self._environ is None else self._environ

    def send(self, *, recipient: str | None, subject: str,
             body: str) -> NoticeResult:
        if not recipient or "@" not in recipient:
            return NoticeResult("skipped", "no_recipient", recipient or None)
        try:
            settings = _smtp_settings(self._env())
        except NotifyError:
            return NoticeResult("failed", "smtp_config", recipient)
        if settings is None:
            return NoticeResult("skipped", "no_smtp", recipient)
        try:
            _send_smtp(recipient, subject, body, settings,
                       smtp_factory=self._smtp_factory)
        except NotifyError:
            return NoticeResult("failed", "smtp_error", recipient)
        return NoticeResult("sent", None, recipient)

    def warning(self, *, recipient: str | None, notice_text: str,
                expires_at: str) -> NoticeResult:
        subject, body = build_hire_warning(notice_text=notice_text,
                                          expires_at=expires_at)
        return self.send(recipient=recipient, subject=subject, body=body)

    def receipt(self, *, recipient: str | None, receipt: dict) -> NoticeResult:
        subject, body = build_expiry_receipt(receipt=receipt)
        return self.send(recipient=recipient, subject=subject, body=body)
