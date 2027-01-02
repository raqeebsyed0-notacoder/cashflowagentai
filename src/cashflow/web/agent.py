"""The signed-in tenant's Agent page.

One place for the Qa assistant: its soul (identity and rules), the text of
its agent instructions (AGENTS.md), the skills it carries, the tenant's model
brain (provider, model, masked key and a Test button) and its Telegram
connect status.

The page is rendered server-side from the aurora design used by /demo and the
demo tenant's /room. It writes no chat record and no brain row, and it sends
nothing. The model brain is read from the tenant's own store; the key is never
read here, only the masked form tenant_brain exposes. A GET reads the tenant's
own brain row.
"""

from __future__ import annotations

import html
import logging
import re
from pathlib import Path
from typing import Any

from .. import tenant_brain
from .. import telegram as telegram_mod

log = logging.getLogger("qafloor.web.agent")

DASHBOARD_DIR = (
    Path(__file__).resolve().parent / "static" / "qafloor-dashboard" / "agent"
)
TEMPLATE_PATH = DASHBOARD_DIR / "index.html"

MAX_REASON = 300

#: The agent's identity and its hard rules. Kept as page content, not as a
#: file: there is no AGENTS.md or SOUL.md in this repository to serve, and the
#: page must not claim to read one.
SOUL_IDENTITY = (
    "Qa is Qafloor's cash and finance assistant. It answers the Director's "
    "questions about cash, timing, costs, risks and decisions using the "
    "tenant's own data and the Qafloor tools.",
    "Qa is not a person, a bank, an accountant or a legal adviser. It works "
    "inside one tenant and cannot see another tenant's data.",
)

SOUL_RULES = (
    ("Every figure is tool-owned", "Every figure comes from a Qafloor tool or an independent recomputation. Qa never types a number from memory."),
    ("No approval by chat", "Qa cannot approve, reject or send. A director approves a pack in the approval room, bound to a pack id and content hash."),
    ("No key exposure", "Qa never shows, logs or returns a model key. Only the last four characters may appear on a page."),
    ("No prediction claims", "Qa labels sample data as sample and never presents a scenario as a prediction."),
    ("No guessing", "Qa refuses an out-of-scope request and escalates it rather than guessing."),
    ("No approval in the chat path", "A chat message is never an approval. No chat path can approve, reject or send."),
    ("Brain is wording only", "Qa uses the tenant's own model brain for wording only. Every figure stays deterministic and tool-owned."),
    ("Stop and report", "Qa stops and reports when a figure cannot be recomputed, when a brain check fails or when an action is refused. It never fakes a result."),
)

#: The agent instructions, in the shape of an AGENTS.md file. This is the text
#: the page shows. It is content, not a file, so no AGENTS.md is created or
#: modified.
INSTRUCTIONS = """# Qafloor Qa agent

## Purpose
Answer the Director's cash and finance questions for one tenant, using the Qafloor tools and the tenant's own model brain for wording only.

## Tools
- forecast: base and late-payment scenarios.
- actions: the list of permitted decisions.
- prepare: prepare a director pack, unexecuted.
- simulate: simulate a send only after an unchanged approval.

There is no approve or reject tool. simulate_send runs only after a director approval and is simulated.

## Figure rule
Every number comes from a tool or a recomputation. If a figure cannot be recomputed, report it as missing. Do not estimate, round by hand or carry a number over from another tenant.

## Approval boundary
Qa cannot approve, reject or send. Approval is a director action in the approval room, bound to a pack id and a content hash. A chat message is never an approval.

## Model brain
Use the tenant's own Nous Portal or API key, encrypted at rest, for wording and reasoning. Never use a host or founder key. Never show, log or return the key. If the brain is missing or the check fails, answer deterministically and say so.

## Data and labels
Label sample data as sample. Do not present a scenario as a prediction. Do not read another tenant's data. Do not write a chat message that looks like a decision.

## Failures
Stop and report. A failed check, an unmatched approval or an unreadable state file is an error, not an empty result. Never retry a refused approval.

## Change control
No new tool, scope or action without the founder's approval. The agent's permissions are fixed by this text and by the Qafloor code.
"""

#: The fleet skills Qa carries. Kept here, and checked against
#: skills/cfo/*/SKILL.md by the test suite, so the page cannot drift from the
#: installed skills.
SKILLS: tuple[tuple[str, str, str], ...] = (
    ("cfo-cash-flow-analyst", "Cash Flow Analyst for the fleet: cash, timing and liquidity.", "1.0.0"),
    ("cfo-financial-analyst", "Financial Analyst for the fleet: revenue, costs and margins.", "1.0.0"),
    ("cfo-financial-strategy", "Financial Strategy Agent: expansion, hiring, investment, cost.", "1.0.0"),
    ("cfo-forecasting", "Forecasting Agent for the fleet: three compared scenarios.", "1.0.0"),
    ("cfo-lead", "CFO Lead for the CashFlowEngine AI fleet: plan, delegate, reconcile.", "1.0.0"),
    ("cfo-operations", "Operations Agent: runs permitted workflows only after approval.", "1.0.0"),
    ("cfo-payables", "Payables Agent for the fleet: supplier obligations and priorities.", "1.0.0"),
    ("cfo-receivables", "Receivables Agent for the fleet: overdue invoices and collections.", "1.0.0"),
    ("cfo-risk-analyst", "Risk Analyst for the fleet: exposure, anomalies, cash constraints.", "1.0.0"),
    ("cfo-verification", "Verification Agent: independent recomputation before conclusions.", "1.0.0"),
)


def _esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _one_line(value: Any, limit: int = MAX_REASON) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _notice_html(notice: str, error: bool) -> str:
    if not notice:
        return ""
    text = _one_line(notice, 400)
    if not text:
        return ""
    css = "notice notice--error" if error else "notice"
    role = "alert" if error else "status"
    return f"<p class='{css}' role='{role}'>{_esc(text)}</p>"


def _skill_card(name: str, description: str, version: str) -> str:
    return (
        "<article class='skill-card'>"
        f"<h4>{_esc(name)}</h4>"
        f"<p>{_esc(description)}</p>"
        f"<p class='ver'>v{_esc(version)}</p>"
        "</article>"
    )


def _status_item(label: str, value: str, sub: str, tone: str = "") -> str:
    value_class = f" {tone}" if tone else ""
    return (
        "<div class='status-item'>"
        f"<p class='k'>{_esc(label)}</p>"
        f"<p class='v{value_class}'>{_esc(value)}</p>"
        f"<p class='s'>{_esc(sub)}</p>"
        "</div>"
    )


def _status_rail(brain: tenant_brain.BrainSummary | None, brain_error: bool,
                 telegram: telegram_mod.TelegramStatus | None) -> str:
    if brain_error:
        brain_value, brain_sub, brain_tone = "Unavailable", "Brain store read failed", "warn"
    elif brain is not None and brain.connected:
        brain_value, brain_sub, brain_tone = "Connected", "Tenant model brain", "ok"
    elif brain is not None:
        brain_value, brain_sub, brain_tone = "Not connected", "Tenant model brain", ""
    else:
        brain_value, brain_sub, brain_tone = "Not connected", "No tenant brain", ""
    if telegram is None or telegram.read_error:
        telegram_value, telegram_sub, telegram_tone = "Unavailable", "Telegram store read failed", "warn"
    elif telegram.last_test_ok and telegram.bot_username:
        telegram_value, telegram_sub, telegram_tone = (
            f"Connected as @{telegram.bot_username}", "Telegram bot", "ok")
    elif telegram.configured:
        telegram_value, telegram_sub, telegram_tone = "Not tested yet", "Telegram bot stored", ""
    else:
        telegram_value, telegram_sub, telegram_tone = "Not connected", "No bot or chat bound", ""
    return "".join(
        (
            _status_item("Soul", "Identity and rules", "Fixed by the agent card", "ok"),
            _status_item("Instructions", "AGENTS.md text", "Read only", "ok"),
            _status_item("Skills", f"{len(SKILLS)} playbooks", "Loaded from the fleet", "ok"),
            _status_item("Model brain", brain_value, brain_sub, brain_tone),
            _status_item("Telegram", telegram_value, telegram_sub, telegram_tone),
        )
    )


def _soul_html() -> str:
    identity = "".join(f"<p>{_esc(part)}</p>" for part in SOUL_IDENTITY)
    rules = "".join(
        f"<li><b>{_esc(title)}.</b> {_esc(body)}</li>" for title, body in SOUL_RULES
    )
    return (
        "<div class='agent-grid'>"
        "<article class='panel agent-card'>"
        "<p class='label'>Identity</p>"
        "<h4>Qa, Qafloor's cash and finance assistant</h4>"
        f"{identity}"
        "</article>"
        "<article class='panel agent-card'>"
        "<p class='label'>Rules</p>"
        "<h4>What Qa must never do</h4>"
        f"<ol class='rules'>{rules}</ol>"
        "</article>"
        "</div>"
    )


def _skills_html() -> str:
    return "".join(_skill_card(*item) for item in SKILLS)


def _brain_card(brain: tenant_brain.BrainSummary | None, brain_error: bool, csrf: str) -> str:
    if brain_error:
        return (
            "<div class='empty-state'>"
            "<h4>Brain status unavailable</h4>"
            "<p>The model brain store could not be read, so the page cannot "
            "show a provider, a model or a key. Qa itself is unchanged.</p>"
            "<p class='brain-note'>The server logged the storage error. No key "
            "or connection detail was copied into this page.</p>"
            "</div>"
        )
    if brain is None:
        return (
            "<div class='empty-state'>"
            "<h4>No model brain is connected</h4>"
            "<p>Qa answers deterministically from the Qafloor tools. Qafloor "
            "never uses a host key or a founder key.</p>"
            "<p class='helper'><a class='btn ghost' href='/settings'>Connect a model brain</a></p>"
            "</div>"
        )

    result = "Connected" if brain.connected else _one_line(
        brain.reason or brain.last_error or "No successful check yet."
    )
    rows = (
        "<div class='brain-row'><dt>Provider</dt><dd>"
        f"{_esc(brain.provider_name or brain.provider)}</dd></div>"
        "<div class='brain-row'><dt>Model</dt><dd>"
        f"{_esc(brain.model)}</dd></div>"
        "<div class='brain-row'><dt>Key (masked)</dt><dd class='mono'>"
        f"{_esc(brain.masked_key)}</dd></div>"
        "<div class='brain-row'><dt>Base URL</dt><dd class='mono'>"
        f"{_esc(brain.base_url)}</dd></div>"
        "<div class='brain-row'><dt>Last checked</dt><dd class='mono'>"
        f"{_esc(brain.last_checked_at or 'never')}</dd></div>"
        "<div class='brain-row'><dt>Last result</dt><dd>"
        f"{_esc(result)}</dd></div>"
    )
    return (
        "<div class='brain-card'>"
        "<div class='brain-line'>"
        f"<p class='brain-state'><span class='chip'>"
        f"{'Connected' if brain.connected else 'Not connected'}</span> "
        f"Qa uses this brain for its model lane. "
        f"Last checked <span class='mono'>{_esc(brain.last_checked_at or 'never')}</span>.</p>"
        "<form method='post' action='/agent/test'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf)}'>"
        "<button class='btn primary' type='submit'>Test connection</button>"
        "</form>"
        "</div>"
        f"<dl class='brain-grid'>{rows}</dl>"
        "<p class='brain-note'>The key is encrypted at rest. Qafloor never shows, "
        "logs or returns it. Only the last four characters appear here. Use "
        "Test connection to run one small provider call and record the result.</p>"
        "</div>"
    )


def _telegram_row(label: str, value: str, mono: bool = False) -> str:
    value_class = " class='mono'" if mono else ""
    return (
        "<div class='brain-row'><dt>"
        f"{_esc(label)}</dt><dd{value_class}>{_esc(value)}</dd></div>"
    )


def _telegram_result(status: telegram_mod.TelegramStatus) -> str:
    if not status.configured:
        return "Not run"
    if status.last_test_ok is True:
        if status.bot_username:
            return f"Passed as @{status.bot_username}"
        return "Passed"
    if status.last_test_ok is False:
        detail = " ".join((status.last_error or "the check failed").split())[:200]
        return f"Failed: {detail}"
    return "Not tested yet"


_TELEGRAM_UNAVAILABLE = (
        "<div class='empty-state'>"
        "<h4>Telegram status unavailable</h4>"
        "<p>The Telegram store could not be read, so the page cannot show "
        "a bot, a chat id or a test result. Nothing was changed.</p>"
        "<p class='brain-note'>The server logged the storage error. No token "
        "or connection detail was copied into this page.</p>"
        "</div>"
    )


def _telegram_html(
    status: telegram_mod.TelegramStatus | None,
    csrf: str,
    demo: bool,
    tenant_id: str = "",
) -> str:
    """The R7 setup panel: create with QR or paste a token, save, test, check.

    Lane G adds the per-customer bot: the customer creates their own bot, the
    Lead answers there with the same memory, unknown ids are refused, and
    approval is only possible on the portal. Nothing here approves.
    """
    if status is None or status.read_error:
        return _TELEGRAM_UNAVAILABLE

    tone = _telegram_tone(status)
    configured = status.configured
    can_test = configured
    can_send = bool(
        configured
        and status.last_test_ok
        and status.chat_id
        and not demo
    )
    if not status.bot_username and configured and status.last_test_ok:
        can_test = True

    token_value = status.token_hint or "Not set"
    chat_value = status.chat_id or "Not set"
    allowed_value = ", ".join(status.allowed_users) if status.allowed_users else "Not set"
    allowed_note = ""
    if status.allowed_users_rejected:
        allowed_note = (
            "Ignored: " + ", ".join(status.allowed_users_rejected)
            + ". Only numeric Telegram user ids are kept."
        )
    if configured and not status.allowed_users:
        allowed_note += " Add the numeric id so only your team can talk to Qa."

    polling_value = "On" if status.polling else "Off"
    last_update_value = status.last_update_at or "No message yet"
    if status.pairing_waiting:
        polling_value = "Waiting for your bot"

    result = _telegram_result(status)
    pairing = telegram_mod.pairing_view(tenant_id) if tenant_id else {
        "waiting": False, "qr": "", "link": "", "expires_at": None}

    parts = [
        "<div class='telegram-card'>",
        "<div class='telegram-state'>",
        f"<span class='dot{(' ' + tone) if tone else ''}' aria-hidden='true'></span>",
        f"<p><b>{_esc(_telegram_badge(status))}</b> "
        + (
            "Qafloor stored the token for this tenant, encrypted at rest. "
            if configured
            else "No bot token, chat id or webhook is stored for this tenant. "
        )
        + "The bot answers in Telegram with the same Lead and the same memory "
        "as the portal. Only the user ids you added can use it; anyone else "
        "is refused. The bot cannot approve: it sends you a link to the portal. "
        "Test connection asks Telegram who the bot is and sends nothing. "
        "Send test message sends one message to the home chat id, and only "
        "after you press its button.",
        "</div>",
        "<dl class='telegram-grid'>",
        f"{_telegram_row('Bot token', token_value, mono=True)}",
        f"{_telegram_row('Chat id', chat_value, mono=True)}",
        f"{_telegram_row('Allowed ids', allowed_value + allowed_note)}",
        f"{_telegram_row('Polling', polling_value)}",
        f"{_telegram_row('Last message', last_update_value, mono=True)}",
        f"{_telegram_row('Webhook', status.webhook)}",
        f"{_telegram_row('Last test', status.last_test_at or 'Never run', mono=True)}",
        f"{_telegram_row('Last result', result)}",
        "</dl>",
    ]

    if not pairing.get("waiting"):
        parts.append(
            "<div class='telegram-actions'>"
            "<form method='post' action='/agent/telegram/create'>"
            "<input type='hidden' name='csrf_token' value='" + _esc(csrf) + "'>"
            "<button class='btn primary' type='submit'>"
            "Create your bot with the QR code</button></form>"
            "<p class='brain-note'>The QR opens the same bot creation flow as "
            "Hermes Desktop. You make a bot for this tenant, then press Check "
            "here. The token is stored encrypted and is never shown.</p>"
            "</div>"
        )

    if pairing.get("waiting"):
        parts.append(
            "<div class='telegram-pairing'>"
            "<h5>Create your bot with the QR code</h5>"
            "<p class='helper'>Scan this with your phone, or open the link. "
            "When Telegram asks you to create the bot, confirm it. Then press "
            "Check here. The token is stored encrypted and is never shown.</p>"
            f"<pre class='telegram-qr'>{_esc(pairing.get('qr') or '')}</pre>"
            f"<p class='helper'>Link: <a href='{_esc(pairing.get('link') or '')}'>"
            f"{_esc(pairing.get('link') or '')}</a></p>"
            "<form method='post' action='/agent/telegram/create/poll'>"
            f"<input type='hidden' name='csrf_token' value='{_esc(csrf)}'>"
            "<button class='btn primary' type='submit'>Check when the bot is created</button>"
            "</form>"
            "</div>"
        )

    parts.append(
        "<form method='post' action='/agent/telegram/save' class='telegram-form'>"
        "<input type='hidden' name='csrf_token' value="
        f"'{_esc(csrf)}'>"
        "<div class='telegram-grid'>"
        "<label class='telegram-field'><span>Bot token</span>"
        "<input type='password' name='token' autocomplete='off' "
        "placeholder='Paste a new token to replace the stored one'></label>"
        "<label class='telegram-field'><span>Allowed Telegram user ids</span>"
        f"<input name='allowed_users' value='{_esc(', '.join(status.allowed_users))}' "
        "placeholder='111, 222'></label>"
        "<label class='telegram-field'><span>Home chat id</span>"
        f"<input name='chat_id' value='{_esc(status.chat_id or '')}' inputmode='numeric' "
        "placeholder='123456789'></label>"
        "</div>"
        "<div class='telegram-actions'>"
        "<button class='btn primary' type='submit'>Save</button>"
        "<p class='brain-note'>Leave the token blank to keep the stored token. "
        "It is encrypted at rest and is never shown or returned again. "
        "A new token clears the old bot identity until it is tested.</p>"
        "</div>"
        "</form>"
    )

    parts.append(
        "<div class='telegram-actions'>"
        "<form method='post' action='/agent/telegram/test'>"
        "<input type='hidden' name='csrf_token' value='" + _esc(csrf) + "'>"
        f"<button class='btn ghost' type='submit'{' disabled' if not can_test else ''}>"
        "Test connection</button></form>"
        "<form method='post' action='/agent/telegram/send'>"
        "<input type='hidden' name='csrf_token' value='" + _esc(csrf) + "'>"
        f"<button class='btn ghost' type='submit'{' disabled' if not can_send else ''}>"
        "Send test message</button></form>"
        "<form method='post' action='/agent/telegram/check'>"
        "<input type='hidden' name='csrf_token' value='" + _esc(csrf) + "'>"
        "<button class='btn ghost' type='submit'>Check for new messages</button>"
        "</form>"
        "</div>"
    )

    parts.append(
        "<p class='brain-note'>Test connection calls getMe only and never sends "
        "anything. Send test message is one explicit click and is refused when "
        "no chat id is stored. Check for new messages runs one poll, and the "
        "background poller does the same every few seconds; the offset means a "
        "message already answered is not answered twice. "
        "The bot refuses any approval, reject or send request with a portal "
        "link, and refuses any user id not in the allowed list. Voice notes "
        "are transcribed and answered as text. "
        + (
            "The demo tenant is read only, so every send and check is disabled here."
            if demo
            else "No message is sent by the page load, by a status read or by "
            "a save. Only the buttons send."
        )
        + "</p>"
    )

    parts.append(
        "<div class='what-it-would-take'>"
        "<h5>How to get the token</h5>"
        "<ol>"
        + "".join(f"<li>{_esc(step)}</li>" for step in status.steps)
        + "</ol>"
        "<p class='helper'>@BotFather · t.me/BotFather · "
        "@userinfobot · t.me/userinfobot</p>"
        "<p class='helper'>To create the bot without BotFather, press "
        "Create with the QR code above. That uses the same Hermes Desktop "
        "flow the desktop app uses.</p>"
        "</div>"
        "</div>"
    )
    return "".join(parts)


def _telegram_tone(status: telegram_mod.TelegramStatus) -> str:
    if status.read_error:
        return "warn"
    if status.last_test_ok and status.bot_username:
        return "ok"
    return ""


def _memory_html(memory: dict | None) -> str:
    """The dashboard memory card: what the Lead knows, and since when."""
    from .. import tenant_memory

    memory = tenant_memory.normalize(memory)
    fact_rows = tenant_memory.fact_rows(memory)
    note_rows = tenant_memory.note_rows(memory)
    items = "".join(
        "<li>"
        f"<strong>{_esc(row['label'])}</strong>: {_esc(row['value'])}"
        f"<span class='helper'> since {_esc(row['since'])}</span>"
        "</li>"
        for row in fact_rows
    ) + "".join(
        "<li>"
        f"{_esc(row['text'])}"
        f"<span class='helper'> · {_esc(row['at'])}</span>"
        "</li>"
        for row in note_rows
    )
    if not items:
        items = ("<li>Nothing yet. When you tell Qa a fact about your company, "
                "it appears here with the date it was said.</li>")
    return (
        "<div class='memory-card'>"
        "<p class='eyebrow'>What I remember about your company</p>"
        "<h4>What the Lead knows</h4>"
        f"<ul class='memory-list'>{items}</ul>"
        f"<p class='helper'>Last updated "
        f"{_esc(memory.get('updated_at') or '')}. Kept for this tenant only. "
        "It is not visible to any other tenant.</p>"
        "</div>"
    )


def _telegram_badge(status: telegram_mod.TelegramStatus) -> str:
    if status.read_error:
        return "Status unavailable"
    if status.last_test_ok and status.bot_username:
        return f"Connected as @{status.bot_username}"
    if status.configured:
        return "Not tested yet"
    return "Not connected"


def _auth(logout_csrf: str) -> str:
    """The sidebar sign-out form. Uses the session token, like /settings."""
    return (
        "<form method='post' action='/logout' class='auth-form'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(logout_csrf)}'>"
        "<button class='auth-btn' type='submit'>Sign out</button></form>"
    )


def render_agent_page(
    *,
    brain: tenant_brain.BrainSummary | None,
    brain_error: bool,
    csrf: str,
    logout_csrf: str,
    notice: str = "",
    error: bool = False,
    tenant_id: str = "",
    demo: bool = False,
    memory: dict | None = None,
) -> str:
    """Render the Agent page for one signed-in tenant.

    The Telegram panel is read from the tenant's own row. A read failure is
    shown as unavailable: it never breaks the page and never writes anything.
    """
    try:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError("agent page template is missing") from exc
    telegram_status = None
    if tenant_id:
        try:
            telegram_status = telegram_mod.status(tenant_id)
        except Exception:
            log.exception("agent page: telegram status read failed for tenant %s", tenant_id)
            telegram_status = None
    values = {
        "PAGE_TITLE": "Qafloor agent: soul, instructions, skills, brain and Telegram setup",
        "CSRF": _esc(csrf),
        "AUTH": _auth(logout_csrf),
        "NOTICE": _notice_html(notice, error),
        "STATUS_RAIL": _status_rail(brain, brain_error, telegram_status),
        "SOUL": _soul_html(),
        "INSTRUCTIONS": _esc(INSTRUCTIONS),
        "SKILLS": _skills_html(),
        "SKILL_COUNT": str(len(SKILLS)),
        "BRAIN": _brain_card(brain, brain_error, csrf),
        "MEMORY": _memory_html(memory),
        "TELEGRAM": _telegram_html(telegram_status, csrf, demo, tenant_id),
        "TELEGRAM_BADGE": (
            _telegram_badge(telegram_status) if telegram_status is not None else "Status unavailable"
        ),
    }
    page = template
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", value)
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", page)
    if leftover:
        raise ValueError(f"unresolved agent page tokens: {sorted(set(leftover))}")
    return page
