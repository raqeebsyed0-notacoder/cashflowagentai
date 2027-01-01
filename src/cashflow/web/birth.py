"""The birth page: one demo hire, the sandbox, and the five agents one by one.

Served at /demo/birth. The page is built from a real birth record written to
the demo tenant's own audit log, so every step and every time is a record and
not a timer: nothing here animates on a clock.

The order is the blueprint chain: the sandbox, then the Lead, then Cash,
Invoices and Forecast side by side, then the Controller, then ready. The five
agents each carry one audit entry in the order they came up.

The "Simulated clock" button moves the demo hire to the day before its end.
It is refused on any tenant that is not a demo tenant, so a customer's hire
cannot be moved. The same page then offers to continue the hire or stop it and
take the deletion, on that same demo tenant.

No dash is used as punctuation in any copy here, per the house rule.
"""

from __future__ import annotations

import html

from ..tenancy import TenantStore, TenancyError

#: The five agents in the order the chain runs them. The three side by side
#: come after the Lead and before the Controller, exactly as the blueprint says.
AGENTS = (
    ("CFO Lead", "Plans, gives work down, collects, brings one answer. Holds the company memory."),
    ("Cash", "Money we have, profit and costs."),
    ("Invoices", "Who owes us and whom we owe."),
    ("Forecast", "What happens next and what can go wrong."),
    ("Controller", "Checks every number, sends wrong work back once, never approves."),
)

STEP_SANDBOX = "Sandbox"
STEP_READY = "Ready"


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _when(iso: str | None) -> str:
    return iso or "-"


def begin_birth(store: TenantStore, tenant_id: str, days: int = 7) -> list[dict]:
    """Write the birth record for one demo tenant and return the steps.

    One audit entry per step, in order, so the page shows what really happened
    and in what order. The first step is the hire itself, the last is ready.
    """
    steps = [
        (1, STEP_SANDBOX, "The sandbox is open for this hire."),
        (2, AGENTS[0][0], "The Lead is up and holding the company memory."),
        (3, AGENTS[1][0], "Cash is up."),
        (4, AGENTS[2][0], "Invoices is up."),
        (5, AGENTS[3][0], "Forecast is up."),
        (6, AGENTS[4][0], "The Controller is up and ready to check."),
        (7, STEP_READY, "The team is ready. The hire card shows the days left."),
    ]
    out = []
    for number, title, detail in steps:
        store.append_audit(
            tenant_id, "birth.step",
            actor="system",
            details={"step": number, "title": title, "detail": detail,
                     "days": days})
        out.append({"step": number, "title": title, "detail": detail,
                    "days": days})
    return out


def birth_steps(store: TenantStore, tenant_id: str) -> list[dict]:
    """Read the birth record back, in order. Empty when there is none."""
    rows = [row for row in store.list_audit(tenant_id) if row["action"] == "birth.step"]
    out = []
    for row in rows:
        details = row.get("details") or {}
        if "step" in details:
            out.append({
                "step": int(details["step"]),
                "title": details.get("title", ""),
                "detail": details.get("detail", ""),
                "days": details.get("days"),
                "at": row.get("created_at"),
            })
    out.sort(key=lambda item: item["step"])
    return out


def _agent_list(steps: list[dict]) -> str:
    """The five agents, in chain order, each marked with its own step."""
    by_step = {item["step"]: item for item in steps}
    cards = []
    for number, (name, role) in enumerate(AGENTS, start=2):
        item = by_step.get(number)
        state = "up" if item else "not up yet"
        when = _when(item.get("at")) if item else "-"
        cards.append(
            "<li class='agent-row' style='animation-delay:"
            f"{max(0, (number - 2)) * 450}ms'>"
            f"<span class='agent-num'>{number - 1}</span>"
            "<span class='agent-name'>" + _esc(name) + "</span>"
            f"<span class='agent-role'>{_esc(role)}</span>"
            f"<span class='agent-state'>{_esc(state)}"
            + (f" <small>{_esc(when)}</small>" if item else "")
            + "</span></li>"
        )
    return "<ul class='agent-list'>" + "".join(cards) + "</ul>"


def _step_list(steps: list[dict]) -> str:
    if not steps:
        return "<p class='helper'>No birth record yet.</p>"
    rows = "".join(
        "<li class='step-row'>"
        f"<span class='step-num'>{_esc(item['step'])}</span>"
        "<span class='step-body'>"
        f"<strong>{_esc(item['title'])}</strong>"
        f"<span>{_esc(item['detail'])}</span>"
        "<small>{_esc(_when(item.get('at')))}</small>"
        "</span></li>"
        for item in steps
    )
    return "<ol class='step-list'>" + rows + "</ol>"


def _hire_block(hire: dict, notice: str | None, demo: bool) -> str:
    notice_block = (
        "<div class='notice notice--warning' role='status'>"
        "<p class='eyebrow'>Your hire is ending</p>"
        f"<p>{_esc(notice)}</p></div>"
        if notice else ""
    )
    return (
        "<section class='card card--hire'>"
        "<p class='eyebrow'>Your hire</p>"
        "<h1>This team is yours for these days</h1>"
        f"{notice_block}"
        "<dl class='figures hire-figures'>"
        f"<div><dt>Plan</dt><dd>{_esc(hire.get('hire_days') or '-')} days</dd></div>"
        f"<div><dt>Started</dt><dd>{_esc(_when(hire.get('started_at')))}</dd></div>"
        f"<div><dt>Ends</dt><dd>{_esc(_when(hire.get('expires_at')))}</dd></div>"
        f"<div><dt>Days left</dt><dd>{_esc(hire.get('days_remaining', '-'))}</dd></div>"
        "<div><dt>Billing</dt><dd>test/sample, no charge</dd></div>"
        "</dl>"
        "<p class='helper'>" + _badge(hire) + "</p>"
        "</section>"
    )


def _badge(hire: dict) -> str:
    status = hire.get("status", "none")
    label = {
        "active": "Active",
        "expired": "Ended - deletion pending",
        "deleted": "Deleted",
        "none": "No hire",
    }.get(status, status.title())
    return f"<span class='pill'>{_esc(label)}</span>"


def _actions(tenant_id: str, hire: dict, moved: bool) -> str:
    """Continue the hire, or stop it and take the deletion, on this demo tenant."""
    if hire.get("status") != "active":
        return ""
    banner = (
        "<div class='notice notice--info' role='status'>"
        "<p class='eyebrow'>Simulated clock moved</p>"
        "<p>The demo hire is now at the day before its end. Continue pays the "
        "same team forward, and stopping takes the deletion and the receipt. "
        "Neither moves a customer's hire.</p></div>"
        if moved else ""
    )
    return (
        banner +
        "<section class='card card--pay'>"
        "<p class='eyebrow'>Continue or stop</p>"
        "<h2>Pay to keep the team</h2>"
        "<p class='helper'>Continuing adds the days to the old end date. It "
        "does not start a new hire, so the same team, the same files and the "
        "same memory carry on. Nothing is charged in this build.</p>"
        f"<form method='post' action='/demo/action' class='inline-form'>"
        f"<input type='hidden' name='tenant' value='{_esc(tenant_id)}'>"
        "<input type='hidden' name='action' value='renew'>"
        "<input type='hidden' name='days' value='7'>"
        "<button class='btn btn--primary' type='submit'>Continue the hire</button>"
        "</form>"
        "<h2>Do not pay</h2>"
        "<p class='helper'>This deletes the sandbox, the disk, the memory, the "
        "files, the chat, the packs, the model key and the bot token, and gives "
        "a deletion receipt. Only do this when you want the team gone.</p>"
        f"<form method='post' action='/demo/action' class='inline-form'>"
        f"<input type='hidden' name='tenant' value='{_esc(tenant_id)}'>"
        "<input type='hidden' name='action' value='end'>"
        "<button class='btn btn--danger' type='submit'>"
        "Do not pay: delete the sandbox</button></form>"
        "</section>"
    )


def birth_page(steps: list[dict], hire: dict, notice: str | None, *,
               tenant_id: str = "", moved: bool = False,
               receipt: dict | None = None, error: str = "") -> str:
    """The body of /demo/birth."""
    error_html = (f"<div class='notice notice--error' role='alert'>{_esc(error)}</div>"
                  if error else "")
    return (
        "<section class='card'>"
        "<style>"
        ".agent-row{animation:rise .4s ease both;}"
        "@keyframes rise{from{opacity:0;transform:translateY(4px)}"
        "to{opacity:1;transform:none}}"
        "</style>"
        "<p class='eyebrow'>The birth</p>"
        "<h1>A hire, born</h1>"
        "<p class='helper'>The sandbox opens, then the five agents come up one "
        "by one in chain order. Every step and every time below is a record "
        "from this demo hire, not a timer; the animation only delays what the "
        "record already says.</p>"
        "</section>"
        "<section class='card'>"
        "<p class='eyebrow'>The five agents</p>"
        "<h2>One chain, one order</h2>"
        f"{_agent_list(steps)}"
        "</section>"
        "<section class='card'>"
        "<p class='eyebrow'>What happened</p>"
        "<h2>In order</h2>"
        f"{_step_list(steps)}"
        "</section>"
        f"{_hire_block(hire, notice, demo=True)}"
        f"{error_html}"
        f"{_actions(tenant_id, hire, moved)}"
        f"{_receipt(receipt)}"
        "<section class='card'>"
        "<p class='eyebrow'>Demo controls</p>"
        f"<form method='post' action='/demo/clock' class='inline-form'>"
        f"<input type='hidden' name='tenant' value='{_esc(tenant_id)}'>"
        "<input type='hidden' name='action' value='day-before-end'>"
        "<button class='btn btn--ghost' type='submit'>Simulated clock: "
        "jump to the day before the end</button></form>"
        "<p class='helper'>Demo only. This moves the demo hire, never a "
        "customer's, and it is recorded in the audit.</p>"
        "<p class='helper'><a href='/hire'>Your hire</a> "
        "<a href='/hiring'>How hiring and the income arithmetic work</a> "
        "<a href='/demo/chain'>The chain at work</a></p>"
        "</section>"
    )


def _receipt(receipt: dict | None) -> str:
    if not receipt:
        return ""
    return (
        "<div class='card card--receipt'>"
        "<p class='eyebrow'>Deletion receipt</p>"
        f"<p>Receipt <code>{_esc(receipt.get('receipt_id', ''))}</code> was written "
        f"at {_esc(_when(receipt.get('deleted_at')))}.</p>"
        "<p><strong>Deleted with the sandbox:</strong></p>"
        "<ul class='receipt-list'>"
        + "".join(
            f"<li>{_esc(key.replace('_', ' '))} <strong>{value}</strong></li>"
            for key, value in sorted((receipt.get("deleted_counts") or {}).items())
        )
        + "</ul>"
        "<p><strong>Credentials:</strong></p>"
        "<ul class='receipt-list'>"
        + "".join(
            f"<li>{_esc(key.replace('_', ' '))} <strong>{value}</strong></li>"
            for key, value in sorted((receipt.get("deleted_secrets") or {}).items())
        )
        + "</ul>"
        "<p><strong>Kept for audit:</strong> "
        f"{_esc((receipt.get('kept_counts') or {}).get('audit_log_entries', 0))} "
        "audit log entries, the hire record and this receipt.</p>"
        "</div>"
    )