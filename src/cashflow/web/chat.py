"""Qa chat page: the signed-in tenant's thread and composer.

Renders from stored conversation records and from the Qa reply object, which
carries tool figures. Nothing here invents a number: the figures block is
built from the reply's figures, and the reply text is the deterministic
wording from qa_chat.answer.
"""

from __future__ import annotations

import html

from .. import preflight, qa_chat
from . import voice as voice_ui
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


def _basis_line(basis: dict) -> str:
    """The file a Qa answer used, with a short hash so the owner can see it."""
    if not basis:
        return ""
    filename = _esc(basis.get("filename") or "the uploaded file")
    rows = basis.get("row_count") or 0
    currency = basis.get("currency") or "no currency"
    digest = str(basis.get("sha256") or "")
    short = f" (sha256 {digest[:12]})" if digest else ""
    return (f"<p class='chat-meta'>Basis: {filename} "
            f"({rows} data row" + ("" if rows == 1 else "s") +
            f", {currency}{short})</p>")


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
        basis = _basis_line(message.get("basis"))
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
            f"{figures}{basis}{checks}{extra}</li>"
        )
    return (
        "<li class='chat-message chat-message--tenant'>"
        "<p class='chat-role'>You</p>"
        f"<p class='chat-text'>{_esc(message.get('text', ''))}</p></li>"
    )


def _input_rows() -> str:
    rows = []
    for metric in preflight.ALL_METRICS:
        item = preflight.METRICS[metric]
        status = "Required" if item["required"] else "Optional"
        rows.append(
            "<tr>"
            f"<th scope='row'>{_esc(item['label'])}</th>"
            f"<td>{_esc(status)}</td>"
            f"<td>{_esc(item['why'])}</td>"
            "</tr>"
        )
    return ("<table class='preflight-table'>"
            "<caption class='helper'>The minimum set is the four Required items. "
            "The two dates are optional.</caption>"
            "<thead><tr><th scope='col'>What to bring</th><th scope='col'>Status</th>"
            "<th scope='col'>Why it matters</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>")


def _report_block(report: dict | None, kept_previous: bool) -> str:
    if not report:
        return ""
    state = "is-ready" if report.get("status") == "ready" else "is-blocked"
    return (
        "<div class='preflight-report "
        + state + "' role='status'>"
        "<p class='eyebrow'>Check result</p>"
        f"<p><strong>What arrived:</strong> {_esc(report.get('arrived', ''))}</p>"
        f"<p><strong>What is missing:</strong> {_esc(report.get('missing', ''))}</p>"
        f"<p><strong>What looks wrong:</strong> {_esc(report.get('wrong', ''))}</p>"
        f"<p class='helper'>{_esc(report.get('note', ''))}</p>"
        "</div>"
    )


def chat_page(messages: list[dict], csrf_token: str,
              brain_status: dict | None = None, basis: dict | None = None,
              report: dict | None = None, kept_previous: bool = False) -> str:
    """The chat page body: transcript, pre-flight card and composer.

    ``basis`` is the saved file for this thread, or None. ``report`` is the
    result of the most recent check, when the owner just uploaded a file.
    The composer is disabled until the minimum set is in; the one sentence
    next to it names what is still missing.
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

    basis_obj = preflight.PreflightBasis.from_dict(basis) if basis else None
    ready = bool(basis_obj and basis_obj.ready)
    lock = preflight.lock_sentence(basis_obj)

    basis_status = ""
    if basis_obj:
        if basis_obj.ready:
            basis_status = (
                "<p class='preflight-basis'><strong>Basis in use:</strong> "
                f"{_esc(basis_obj.filename)} ({basis_obj.row_count} data "
                f"row" + ("" if basis_obj.row_count == 1 else "s") +
                f", {_esc(basis_obj.currency or 'no currency')}, "
                f"sha256 <code>{_esc((basis_obj.sha256 or '')[:12])}</code>)</p>"
            )
        else:
            basis_status = (
                "<p class='preflight-basis is-blocked'><strong>No usable basis.</strong> "
                + _esc(preflight.missing_labels(basis_obj.missing or ("file",))) + ".</p>"
            )

    items = "".join(_message_html(message) for message in messages)
    if not items:
        items = ("<li class='chat-message chat-message--tenant'>"
                 "<p class='chat-role'>Qa</p>"
                 "<p class='chat-text'>No messages yet. Bring the minimum set, "
                 "check your file, then ask Qa about the cash forecast, the "
                 "actions inside the director cap, or ask Qa to prepare a pack.</p></li>")

    if ready:
        composer_helper = (f"Ready. {_esc(basis_obj.filename if basis_obj else '')} "
                        f"is the basis. Max {MAX_MESSAGE_CHARS} characters per question. "
                        + brain_line)
        textarea_attrs = ""
        button = "<button class=\"btn btn--primary\" type=\"submit\">Ask Qa</button>"
    else:
        composer_helper = _esc(lock or "Qa is waiting for the minimum data set.")
        textarea_attrs = " disabled"
        button = "<button class=\"btn btn--primary\" type=\"submit\" disabled>Ask Qa</button>"

    return (
        "<section class='card card--chat'>"
        "<p class='eyebrow'>Qa chat</p>"
        "<h1>Ask Qa about the numbers</h1>"
        "<p class='lede'>Qa answers from Qafloor tools and recomputes six "
        "specialist checks in pure code on the fleet sample: cash position, "
        "receivables, payables, margin, risk and forecast. Every figure comes "
        "from that code, not from your chat text. The file you uploaded is the "
        "basis for the thread and is shown beside the answer. When "
        "your model brain is verified, Qa may phrase an answer with it, and it "
        "still writes no number: every figure is replaced from a tool value. "
        "Without a verified brain the answer is deterministic and labelled.</p>"
        "<p class='notice'>Qa cannot approve, reject or send. Only the director "
        "can approve a pack, in the Qafloor portal, and sending is simulated. "
        "No chat message, no form payload and no tool result can approve or send "
        "anything.</p>"
        "<section class='card card--preflight' aria-labelledby='preflight-h'>"
        "<p class='eyebrow' id='preflight-h'>Before the first question</p>"
        "<h2>What to bring</h2>"
        "<p class='lede'>Qa will not answer until the minimum set is in. "
        "The four Required items are the minimum; the two dates are optional. "
        "Use the exact columns in the template and one row per item.</p>"
        + _input_rows() +
        "<p class='helper'>Download the <a href='/preflight/template.csv'>CSV "
        "template</a>. It has the exact columns "
        "<code>metric, value, currency, date, note</code> and a small filled "
        "sample. Checking a file uses no credit.</p>"
        "<form method='post' action='/preflight/upload' "
        "enctype='multipart/form-data' class='preflight-form'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<label for='preflight-file'>Your CSV</label>"
        "<input id='preflight-file' name='file' type='file' accept='.csv,text/csv' required>"
        "<button class='btn' type='submit'>Check my file</button>"
        "</form>"
        + _report_block(report, kept_previous) +
        basis_status +
        "</section>"
        f"<ul class='chat-transcript'>{items}</ul>"
        "<form method=\"post\" action=\"/chat\" class=\"chat-form\">"
        f"<input type=\"hidden\" name=\"csrf_token\" value=\"{_esc(csrf_token)}\">"
        "<label for=\"chat-message\">Your question</label>"
        f"<textarea id=\"chat-message\" name=\"message\" rows=\"3\" "
        f"maxlength=\"{MAX_MESSAGE_CHARS}\" required{textarea_attrs} "
        "placeholder=\"e.g. what is the lowest balance, and when does cash go negative?\"></textarea>"
        f"{button}"
        f"<p class='helper'>{composer_helper}</p>"
        "</form>"
        "</section>"
        + voice_ui.widget_html(csrf_token)
        + "<p class='helper'><a href='/room'>Back to the approval room</a></p>"
    )