"""Qa chat page: the signed-in tenant's thread and composer.

Renders from stored conversation records and from the Qa reply object, which
carries tool figures. Nothing here invents a number: the figures block is
built from the reply's figures, and the reply text is the deterministic
wording from qa_chat.answer.
"""

from __future__ import annotations

import html

from .. import qa_chat
from .checks_ui import checks_panel_html

MAX_MESSAGE_CHARS = qa_chat.MAX_MESSAGE_CHARS


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _figures_dl(figures: dict) -> str:
    if not figures:
        return ""
    rows = "".join(
        f"<div class='row'><dt>{_esc(key.replace('_', ' '))}</h3>"
        f"<dd>{_esc(value)}</dd></div>"
        for key, value in figures.items()
    )
    return f"<dl class='figures chat-figures'>{rows}</dl>"


def _message_html(message: dict) -> str:
    role = message.get("role", "")
    if role == "qa":
        classes = "chat-message chat-message--qa"
        if message.get("refused"):
            classes += " chat-refused"
        role_label = "Qa refused" if message.get("refused") else (
            "Qa · your model brain" if message.get("mode") == "brain"
            else "Qa · deterministic"
        )
        figures = _figures_dl(message.get("figures") or {})
        extra = ""
        if message.get("pack_id"):
            extra = (
                f"<p class='chat-meta'>Pack <code>{_esc(message['pack_id'])}</code>"
                f" prepared. Content hash <code>{_esc(message.get('content_hash', ''))}</code>"
                f"</p>"
            )
        elif message.get("mode") == "brain":
            brain_name = _esc(message.get("brain_provider") or "your brain")
            if message.get("brain_model"):
                brain_name += f" · {_esc(message['brain_model'])}"
            extra = f"<p class='chat-meta'>Answered with your model brain: {brain_name}</p>"
        checks = checks_panel_html(message.get("checks"))
        return (
            f"<li class='{classes}'>"
            f"<p class='chat-role'>{_esc(role_label)}</p>"
            f"<p class='chat-text'>{_esc(message.get('text', ''))}</p>"
            f"{figures}{checks}{extra}</li>"
        )
    return (
        "<li class='chat-message chat-message--tenant'>"
        "<p class='chat-role'>You</p>"
        f"<p class='chat-text'>{_esc(message.get('text', ''))}</p></li>"
    )


def chat_page(messages: list[dict], csrf_token: str,
              brain_status: dict | None = None) -> str:
    """The chat page body: transcript, plain-language limits, composer.

    ``brain_status`` is the tenant's model brain status (masked key only).
    It is display status, never a model call.
    """
    if brain_status is None:
        brain_line = ("No model brain is connected, so Qa answers "
                    "deterministically. Qa never uses a host or founder key.")
    elif brain_status.get("connected"):
        brain_line = (
            f"Your brain ({_esc(brain_status.get('provider_name', ''))}, "
            f"{_esc(brain_status.get('model', ''))}) is verified. Qa may phrase "
            f"an answer with it; if it cannot answer without inventing "
            f"a figure, Qa answers deterministically instead. Qa never uses a "
            f"host or founder key."
        )
    else:
        brain_line = ("Your brain is saved but not verified, so Qa answers "
                    "deterministically. Qa never uses a host or founder key.")
    items = "".join(_message_html(message) for message in messages)
    if not items:
        items = ("<li class='chat-message chat-message--tenant'>"
                 "<p class='chat-role'>Qa</p>"
                 "<p class='chat-text'>No messages yet. Ask a question about the "
                 "cash forecast, the actions inside the director cap, or ask Qa "
                 "to prepare a pack.</p></li>")
    return (
        "<section class='card card--chat'>"
        "<p class='eyebrow'>Qa chat</p>"
        "<h1>Ask Qa about the numbers</h1>"
        "<p class='lede'>Qa answers from Qafloor tools and recomputes six "
        "specialist checks in pure code on the fleet sample: cash position, "
        "receivables, payables, margin, risk and forecast. Every figure comes "
        "from that code, not from your chat data. When "
        "your model brain is verified, Qa may phrase an answer with it, and it "
        "still writes no number: every figure is replaced from a tool value. "
        "Without a verified brain the answer is deterministic and labelled.</p>"
        "<p class='notice'>Qa cannot approve, reject or send. Only the director "
        "can approve a pack, in the Qafloor portal, and sending is simulated. "
        "No chat message, no form payload and no tool result can approve or send "
        "anything.</p>"
        f"<ul class='chat-transcript'>{items}</ul>"
        '<form method="post" action="/chat" class="chat-form">'
        f'<input type="hidden" name="csrf_token" value="{_esc(csrf_token)}">'
        '<label for="chat-message">Your question</label>'
        f'<textarea id="chat-message" name="message" rows="3" '
        f'maxlength="{MAX_MESSAGE_CHARS}" required '
        'placeholder="e.g. what is the lowest balance, and when does cash go negative?"></textarea>'
        '<button class="btn btn--primary" type="submit">Ask Qa</button>'
        f"<p class='helper'>Max {MAX_MESSAGE_CHARS} characters per question. "
        f"{_esc(brain_line)}</p>"
        f"</form>"
        "</section>"
        "<p class='helper'><a href='/room'>Back to the approval room</a></p>"
    )