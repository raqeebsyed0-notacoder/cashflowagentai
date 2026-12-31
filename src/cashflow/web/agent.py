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


def _status_rail(brain: tenant_brain.BrainSummary | None, brain_error: bool) -> str:
    if brain_error:
        brain_value, brain_sub, brain_tone = "Unavailable", "Brain store read failed", "warn"
    elif brain is not None and brain.connected:
        brain_value, brain_sub, brain_tone = "Connected", "Tenant model brain", "ok"
    elif brain is not None:
        brain_value, brain_sub, brain_tone = "Not connected", "Tenant model brain", ""
    else:
        brain_value, brain_sub, brain_tone = "Not connected", "No tenant brain", ""
    return "".join(
        (
            _status_item("Soul", "Identity and rules", "Fixed by the agent card", "ok"),
            _status_item("Instructions", "AGENTS.md text", "Read only", "ok"),
            _status_item("Skills", f"{len(SKILLS)} playbooks", "Loaded from the fleet", "ok"),
            _status_item("Model brain", brain_value, brain_sub, brain_tone),
            _status_item("Telegram", "Not connected", "No bot or chat bound"),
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


def _telegram_html() -> str:
    return (
        "<div class='telegram-card'>"
        "<div class='telegram-state'>"
        "<span class='dot' aria-hidden='true'></span>"
        "<p><b>Not connected.</b> Qafloor has no Telegram bot, chat or webhook "
        "wired in this build. No message can be sent or received through "
        "Telegram from this tenant room.</p>"
        "</div>"
        "<dl class='telegram-grid'>"
        "<div class='brain-row'><dt>Bot token</dt><dd>Not set</dd></div>"
        "<div class='brain-row'><dt>Chat id</dt><dd>Not set</dd></div>"
        "<div class='brain-row'><dt>Webhook</dt><dd>Not set</dd></div>"
        "<div class='brain-row'><dt>Last check</dt><dd>Never run</dd></div>"
        "</dl>"
        "<div class='what-it-would-take'>"
        "<h5>What it would take to connect</h5>"
        "<ol>"
        "<li>A bot token in the server environment, never in the page or the repository.</li>"
        "<li>A chat id, or a webhook route that can receive updates.</li>"
        "<li>A send and receive handler, then a test message that proves the path.</li>"
        "</ol>"
        "</div>"
        "<p class='brain-note'>This card reports what is wired, not what is hoped for. "
        "No connection is claimed until a handler exists and a test message succeeds.</p>"
        "</div>"
    )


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
) -> str:
    """Render the Agent page for one signed-in tenant."""
    try:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError("agent page template is missing") from exc
    values = {
        "PAGE_TITLE": "Qafloor agent: soul, instructions, skills, brain and Telegram",
        "CSRF": _esc(csrf),
        "AUTH": _auth(logout_csrf),
        "NOTICE": _notice_html(notice, error),
        "STATUS_RAIL": _status_rail(brain, brain_error),
        "SOUL": _soul_html(),
        "INSTRUCTIONS": _esc(INSTRUCTIONS),
        "SKILLS": _skills_html(),
        "SKILL_COUNT": str(len(SKILLS)),
        "BRAIN": _brain_card(brain, brain_error, csrf),
        "TELEGRAM": _telegram_html(),
    }
    page = template
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", value)
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", page)
    if leftover:
        raise ValueError(f"unresolved agent page tokens: {sorted(set(leftover))}")
    return page
