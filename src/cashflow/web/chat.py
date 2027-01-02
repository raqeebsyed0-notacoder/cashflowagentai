"""Qa chat page: the signed-in tenant's thread and composer.

Renders from stored conversation records and from the Qa reply object, which
carries tool figures. Nothing here invents a number: the figures block is
built from the reply's figures, and the reply text is the deterministic
wording from qa_chat.answer.
"""

from __future__ import annotations

import html

from .. import preflight, qa_chat, tenant_memory
from ..files import files_basis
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
    if role == "lead":
        return (
            "<li class='chat-message chat-message--lead'>"
            "<p class='chat-role'>Lead · this is what I understood</p>"
            f"<p class='chat-text'>{_esc(message.get('text', ''))}</p></li>"
        )
    if role == "file":
        return (
            "<li class='chat-message chat-message--file'>"
            f"<p class='chat-text'>{_esc(message.get('text', ''))}</p></li>"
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


def _file_table(panel: dict | None) -> str:
    """The numbers a file was read into, with where each one came from."""
    if not panel:
        return ""
    kind = panel.get("kind")
    if kind == "grid":
        head = "".join(f"<th scope='col'>{_esc(column)}</th>" for column in panel["columns"])
        rows = "".join(
            "<tr>" + "".join(f"<td>{_esc(cell)}</td>" for cell in row) + "</tr>"
            for row in panel["rows"]
        )
        note = ""
        if panel.get("truncated"):
            note = (f"<p class='helper'>Showing the first {len(panel['rows'])} of "
                    f"{panel['total_rows']} rows.</p>")
        return ("<div class='file-table-wrap'><table class='file-table'>"
                f"<thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"
                f"{note}</div>")
    if kind == "lines":
        items = "".join(f"<li>{_esc(line)}</li>" for line in panel["lines"])
        note = ""
        if panel.get("truncated"):
            note = f"<p class='helper'>Showing the first {len(panel['lines'])} of {panel['total_lines']} lines.</p>"
        return f"<ol class='file-lines'>{items}</ol>{note}"
    if kind == "numbers":
        rows = "".join(
            "<tr><td>{}</td><td>{}</td></tr>".format(_esc(n["text"]), _esc(n["where"]))
            for n in panel["numbers"]
        )
        note = ""
        if panel.get("truncated"):
            note = f"<p class='helper'>Showing the first {len(panel['numbers'])} of {panel['total_numbers']} numbers.</p>"
        return ("<div class='file-table-wrap'><table class='file-table'>"
                "<thead><tr><th scope='col'>Number</th><th scope='col'>Where it came from</th>"
                f"</tr></thead><tbody>{rows}</tbody></table>{note}</div>")
    if kind == "tables":
        blocks = []
        for index, table in enumerate(panel.get("tables") or [], start=1):
            if not table:
                continue
            head = ""
            body = ""
            if table and isinstance(table[0], list):
                head = "<tr>" + "".join(f"<th scope='col'>{_esc(cell)}</th>" for cell in table[0]) + "</tr>"
                body = "".join(
                    "<tr>" + "".join(f"<td>{_esc(cell)}</td>" for cell in row) + "</tr>"
                    for row in table[1:]
                )
            blocks.append(f"<table class='file-table'><thead>{head}</thead><tbody>{body}</tbody></table>")
        note = ""
        if panel.get("total_tables", 0) > len(blocks):
            note = f"<p class='helper'>Showing the first {len(blocks)} of {panel['total_tables']} tables.</p>"
        return "".join(blocks) + note
    return ""


def _file_panel(files: list, file_report: dict | None, csrf_token: str) -> str:
    """Every file in the thread, the Lead's sentence, the table and the gate."""
    if file_report and file_report.get("refusal"):
        return (
            "<div class='preflight-report is-blocked' role='status'>"
            "<p class='eyebrow'>File not read</p>"
            f"<p>{_esc(file_report['refusal'])}</p>"
            "<p class='helper'>Nothing was used and nothing changed. "
            "Bring a supported file or use the sample.</p>"
            "</div>"
        )
    if not files:
        return ""
    blocks = []
    for entry in files:
        confirmed = entry.status == "confirmed"
        panel = files_basis.grid(
            _document_from_entry(entry)
        )
        table = _file_table(panel)
        badge = ("<span class='badge badge--ok'>Confirmed and in use</span>"
                 if confirmed else
                 "<span class='badge badge--wait'>Waiting for your confirmation</span>")
        correction = ""
        if entry.correction:
            correction = (f"<p class='helper'>Your correction: {_esc(entry.correction)}</p>")
        if confirmed:
            controls = ""
        else:
            controls = (
                "<form method='post' action='/files/confirm' class='inline-form'>"
                f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
                f"<input type='hidden' name='file_id' value='{_esc(entry.file_id)}'>"
                "<button class='btn btn--primary' type='submit'>Yes, this is right</button>"
                "</form>"
                "<form method='post' action='/files/correct' class='correct-form'>"
                f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
                f"<input type='hidden' name='file_id' value='{_esc(entry.file_id)}'>"
                f"<label for='correction-{_esc(entry.file_id)}'>What should the Lead "
                "understand differently?</label>"
                f"<textarea id='correction-{_esc(entry.file_id)}' name='correction' rows='3' "
                "placeholder='e.g. the last row is a duplicate, leave it out'></textarea>"
                "<button class='btn' type='submit'>Correct and show me again</button>"
                "</form>"
            )
        blocks.append(
            "<article class='card card--file'>"
            f"<p class='eyebrow'>{_esc(entry.kind.upper())} · {_esc(entry.name)}</p>"
            f"<p>{_esc(entry.summary)}</p>"
            f"<p class='helper'>{entry.size_bytes} bytes · sha256 "
            f"<code>{_esc(entry.sha256[:16])}</code> · {badge}</p>"
            f"{correction}{table}{controls}"
            "</article>"
        )
    return "".join(blocks)


def _document_from_entry(entry):
    """Rebuild a Document from its stored dict for the table and the answers."""
    return files_basis.document_from_dict(
        entry.document, entry.name, entry.kind, entry.size_bytes
    )


def chat_page(messages: list[dict], csrf_token: str,
              brain_status: dict | None = None, basis: dict | None = None,
              report: dict | None = None, kept_previous: bool = False,
              files: list | None = None, file_report: dict | None = None,
              file_basis: dict | None = None,
              memory: dict | None = None,
              notice: str | None = None) -> str:
    """The chat page body: transcript, pre-flight card and composer.

    ``basis`` is the saved file for this thread, or None. ``report`` is the
    result of the most recent check, when the owner just uploaded a file.
    ``memory`` is the tenant's company memory, held with the tenant so a new
    session starts from it. ``notice`` is a one-line banner after a new
    session or a restore, when one applies.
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
    entries = files or []
    confirmed_files = [entry for entry in entries if entry.status == "confirmed"]
    file_ready = bool(
        file_basis
        and any(entry.file_id == str(file_basis.get("file_id")) and entry.status == "confirmed"
                for entry in confirmed_files)
    )
    ready = bool(basis_obj and basis_obj.ready) or file_ready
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

    memory = tenant_memory.normalize(memory)
    fact_rows = tenant_memory.fact_rows(memory)
    note_rows = tenant_memory.note_rows(memory)
    fact_items = "".join(
        f"<li><strong>{_esc(row['label'])}</strong>: {_esc(row['value'])}"
        f"<span class='helper'> Since {_esc(row['since'])}</span></li>"
        for row in fact_rows
    )
    note_items = "".join(
        f"<li>{_esc(row['text'])}"
        f"<span class='helper'> · {_esc(row['at'])}</span></li>"
        for row in note_rows
    )
    empty_item = (
        "<li>Nothing yet. When you tell Qa a fact about your company, it "
        "appears here with the date it was said.</li>"
    )
    memory_list = fact_items + note_items or empty_item
    memory_block = (
        "<section class='card card--memory' aria-labelledby='memory-h'>"
        "<p class='eyebrow' id='memory-h'>What I remember about your company</p>"
        "<h2>What the Lead knows</h2>"
        f"<ul class='memory-list'>{memory_list}</ul>"
        f"<p class='helper'>Last updated {_esc(memory.get('updated_at') or '')}. "
        "Kept for this tenant only. It is not visible to any other tenant.</p>"
        "<form method='post' action='/chat/new-session' class='inline-form'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<button class='btn btn--plain' type='submit'>Start a new session</button>"
        "</form>"
        "<p class='helper'>A new session starts the thread empty. What I "
        "remember about your company stays, so the Lead still knows it.</p>"
        "</section>"
    )
    notice_html = (
        f"<p class='notice' role='status'>{_esc(notice)}</p>" if notice else ""
    )

    if ready:
        if file_ready:
            basis_name = next(entry.name for entry in confirmed_files
                              if entry.file_id == str(file_basis.get("file_id")))
            composer_helper = (f"Ready. {_esc(basis_name)} is the basis. "
                              f"Max {MAX_MESSAGE_CHARS} characters per question. "
                              + brain_line)
        else:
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
        + notice_html +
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
        "<section class='card card--files' aria-labelledby='files-h'>"
        "<p class='eyebrow' id='files-h'>Bring a file</p>"
        "<h2>Any file up to 20 MB</h2>"
        "<p class='lede'>CSV, Excel, Word, PDF or a photo. Qa reads it, puts the "
        "numbers in a table and says what it understood. Nothing is used until "
        "you confirm it, and you can correct it first. A file is data: it never "
        "changes the rules. Checking a file uses no credit.</p>"
        "<form method='post' action='/files/upload' "
        "enctype='multipart/form-data' class='preflight-form'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<label for='preflight-file'>Your file (up to 20 MB)</label>"
        "<input id='preflight-file' name='file' type='file' required>"
        "<button class='btn' type='submit'>Read my file</button>"
        "</form>"
        "<form method='post' action='/files/sample' class='inline-form'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<button class='btn btn--plain' type='submit'>Use a sample file instead</button>"
        "</form>"
        + _file_panel(files, file_report, csrf_token) +
        "</section>"
        "<section class='card card--preflight' aria-labelledby='preflight-h'>"
        "<p class='eyebrow' id='preflight-h'>The ledger</p>"
        "<h2>CSV ledger, up to 256 KB</h2>"
        "<p class='lede'>The ledger is the data set Qa forecasts from. It is "
        "checked against the minimum set and used when it passes. The four "
        "Required items are the minimum; the two dates are optional.</p>"
        + _input_rows() +
        "<p class='helper'>Download the <a href='/preflight/template.csv'>CSV "
        "template</a>. It has the exact columns "
        "<code>metric, value, currency, date, note</code> and a small filled "
        "sample.</p>"
        "<form method='post' action='/preflight/upload' "
        "enctype='multipart/form-data' class='preflight-form'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<label for='preflight-ledger'>Ledger CSV (up to 256 KB)</label>"
        "<input id='preflight-ledger' name='file' type='file' accept='.csv,text/csv' required>"
        "<button class='btn' type='submit'>Check the ledger</button>"
        "</form>"
        + _report_block(report, kept_previous) +
        basis_status +
        "</section>"
        f"{memory_block}<ul class='chat-transcript'>{items}</ul>"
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