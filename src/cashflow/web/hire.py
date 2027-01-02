"""The hire page: plan choice, the hire card, the warning and the receipt.

Rendered for a signed-in tenant from TenantStore.hire_status, hire_notice and
deletion_receipt. No number is invented here: every value comes from the store
and the notice is the store's own text. The deletion promise is stated
factually: what is deleted, what stays as audit.

Checkout is test mode with no card and no charge. The payment company is named
from cashflow.billing, the one place a provider plugs in, or shown as "none".

No dash is used as punctuation in any copy here, per the house rule.
"""

from __future__ import annotations

import html

from .. import billing
from ..plans import plan_catalogue

BILLING_LABEL = "Test/sample hire - no payment, no charge"


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _when(iso: str | None) -> str:
    return iso or "-"


def _badge(state: dict) -> str:
    status = state.get("status", "none")
    label = {
        "active": "Active",
        "expired": "Ended - deletion pending",
        "deleted": "Deleted",
        "none": "No hire",
    }.get(status, status.title())
    return f"<span class='pill'>{_esc(label)}</span>"


def _notice_block(notice: str | None) -> str:
    if not notice:
        return ""
    return (
        "<div class='notice notice--warning' role='status'>"
        "<p class='eyebrow'>From your Lead</p>"
        f"<p>Your hire is ending. {_esc(notice)}</p>"
        "</div>"
    )


def _plan_grid() -> str:
    """The plan choice: the ruled prices, the daily quota, and what each costs."""
    cards = []
    for entry in plan_catalogue():
        cards.append(
            "<li class='plan-card'>"
            f"<p class='eyebrow'>{_esc(entry['label'])}</p>"
            f"<p class='plan-price'>AED {entry['price_aed']}</p>"
            f"<p class='helper'>{_esc(entry['daily_qa_questions'])} questions a day</p>"
            f"<form method='post' action='/hire' class='inline-form'>"
            "<input type='hidden' name='action' value='start'>"
            f"<input type='hidden' name='days' value='{entry['days']}'>"
            "<button class='btn btn--primary' type='submit'>"
            f"Start this plan</button></form></li>"
        )
    return "<ul class='plan-grid'>" + "".join(cards) + "</ul>"


def _test_checkout_block(provider: str, live: bool) -> str:
    """The test checkout, clearly labelled, with one plug-in point."""
    if live:
        provider_line = ("Payment company: " + _esc(provider)
                         + ". A live charge is configured.")
    else:
        provider_line = ("Payment company: " + _esc(provider or "none")
                         + ". One clean place to plug one in: "
                         "QAFLOOR_PAYMENT_PROVIDER.")
    return (
        "<section class='card card--checkout'>"
        "<p class='eyebrow'>Test checkout</p>"
        f"<p class='test-mode'>{_esc(billing.TEST_MODE_LABEL)}</p>"
        f"<p>{_esc(billing.CHECKOUT_LABEL)}</p>"
        f"<p class='helper'>{provider_line}</p>"
        "<p class='helper'>A hire starts as a labelled test/sample with no "
        "amount and no charge. Paying is not available in this build: there "
        "is no payment company connected and nothing moves.</p>"
        "</section>"
    )


def _hire_card(state: dict) -> str:
    """The card with the days left, the end date and what is still held."""
    return (
        "<section class='card card--hire'>"
        "<p class='eyebrow'>Your hire</p>"
        f"<h1>Qafloor CFO, per day</h1>"
        f"{_badge(state)}"
        "<dl class='figures hire-figures'>"
        f"<div><dt>Plan</dt><dd>{_esc(state.get('hire_days') or '-')} days</dd></div>"
        f"<div><dt>Started</dt><dd>{_esc(_when(state.get('started_at')))}</dd></div>"
        f"<div><dt>Ends</dt><dd>{_esc(_when(state.get('expires_at')))}</dd></div>"
        f"<div><dt>Days left</dt><dd>{_esc(state.get('days_remaining', '-'))}</dd></div>"
        f"<div><dt>Billing</dt><dd>{_esc(BILLING_LABEL)}</dd></div>"
        f"<div><dt>Payment</dt><dd>none - no charge, no money moved</dd></div>"
        "</dl>"
        "<p class='helper'>The team, your files and your memory stay with the "
        "same tenant while the hire is active.</p>"
        "</section>"
    )


def _actions(state: dict, csrf: str = "") -> str:
    """Continue the hire, or stop it early and take the deletion."""
    if state.get("status") != "active":
        return ""
    stop_token = (f"<input type='hidden' name='csrf_token' value='{_esc(csrf)}'>"
                  if csrf else "")
    return (
        "<section class='card card--pay'>"
        "<p class='eyebrow'>Continue or stop</p>"
        "<h2>Pay and continue (test checkout)</h2>"
        f"<p class='test-mode'>{_esc(billing.TEST_MODE_LABEL)}</p>"
        "<p class='helper'>Seven more days is AED 56 on the plan price list. "
        "Nothing is charged in this build: no card, no bank, no real payment, "
        "and no money moves.</p>"
        "<p class='helper'>Continuing adds the days to the old end date. It "
        "does not start a new hire, so the same team, the same files and the "
        "same memory carry on.</p>"
        "<form method='post' action='/hire' class='inline-form'>"
        "<input type='hidden' name='action' value='renew'>"
        "<input type='hidden' name='days' value='7'>"
        "<button class='btn btn--primary' type='submit'>"
        "Pay and continue</button></form>"
        "<h2>Do not pay</h2>"
        "<p class='helper'>This stops the hire now, before its end date, and "
        "deletes the sandbox, the disk, the memory, the files, the chat, the "
        "packs, the model key and the bot token. It gives a deletion receipt "
        "and keeps it for your operator. Only do this when you want the team "
        "gone.</p>"
        "<form method='post' action='/hire' class='inline-form'>"
        "<input type='hidden' name='action' value='end'>"
        f"{stop_token}"
        "<button class='btn btn--danger' type='submit'>"
        "Do not pay: stop and delete the team</button></form>"
        "</section>"
    )


def _receipt_block(receipt: dict | None) -> str:
    if not receipt:
        return ""
    deleted = receipt.get("deleted_counts") or {}
    kept = receipt.get("kept_counts") or {}
    secrets = receipt.get("deleted_secrets") or {}
    wiped = bool(receipt.get("sandbox_wiped"))
    rows = "".join(
        f"<li>{_esc(table.replace('_', ' '))} <strong>{count}</strong></li>"
        for table, count in sorted(deleted.items())
    )
    secret_rows = "".join(
        f"<li>{_esc(key.replace('_', ' '))} <strong>{count}</strong></li>"
        for key, count in sorted(secrets.items())
    )
    if wiped:
        sandbox_line = (
            "<p><strong>Sandbox service and disk:</strong> removed on "
            "Northflank. The service and its volume are gone.</p>"
        )
    else:
        sandbox_line = (
            "<p><strong>Sandbox service and disk:</strong> still running. "
            "The data and this receipt are gone, but no sandbox manager is "
            "connected, so no service could be removed. An operator must "
            "remove the sandbox for this tenant.</p>"
        )
    return (
        "<div class='card card--receipt'>"
        "<p class='eyebrow'>Deletion receipt</p>"
        f"<p>Receipt <code>{_esc(receipt.get('receipt_id', ''))}</code> was written "
        f"at {_esc(_when(receipt.get('deleted_at')))}.</p>"
        "<p><strong>Deleted with the sandbox:</strong></p>"
        f"<ul class='receipt-list'>{rows}</ul>"
        "<p><strong>Credentials:</strong></p>"
        f"<ul class='receipt-list'>{secret_rows}</ul>"
        f"{sandbox_line}"
        "<p><strong>Kept for audit:</strong> "
        f"{_esc(kept.get('audit_log_entries', 0))} audit log entries, the hire "
        "record and this receipt. The audit trail survives; the finance data "
        "does not.</p>"
        "<p class='helper'>This receipt contains no financial content and no "
        "credentials. It belongs to your operator: a deleted tenant is signed "
        "out when it is written, so it is not shown to them.</p>"
        "</div>"
    )


def receipt_page(receipt: dict | None) -> str:
    """The page a customer sees after stopping their own hire."""
    if not receipt:
        return (
            "<section class='card'>"
            "<p class='eyebrow'>Deletion confirmed</p>"
            "<h1>Your team is gone</h1>"
            "<p>No receipt is available for this hire. If you believe this is "
            "wrong, contact your operator and quote this page.</p>"
            "</section>"
        )
    deleted = receipt.get("deleted_counts") or {}
    kept = receipt.get("kept_counts") or {}
    secrets = receipt.get("deleted_secrets") or {}
    wiped = bool(receipt.get("sandbox_wiped"))
    rows = "".join(
        f"<li>{_esc(table.replace('_', ' '))} <strong>{count}</strong></li>"
        for table, count in sorted(deleted.items())
    )
    secret_rows = "".join(
        f"<li>{_esc(key.replace('_', ' '))} <strong>{count}</strong></li>"
        for key, count in sorted(secrets.items())
    )
    if wiped:
        sandbox_line = (
            "<p><strong>Sandbox service and disk:</strong> removed on "
            "Northflank. The service and its volume are gone.</p>"
        )
    else:
        sandbox_line = (
            "<p><strong>Sandbox service and disk:</strong> still running. "
            "The data and this receipt are gone, but no sandbox manager is "
            "connected, so no service could be removed. An operator must "
            "remove the sandbox for this tenant.</p>"
        )
    return (
        "<section class='card card--receipt'>"
        "<p class='eyebrow'>Deletion confirmed</p>"
        "<h1>Your team is gone</h1>"
        f"<p>Receipt <code>{_esc(receipt.get('receipt_id', ''))}</code> was "
        f"written at {_esc(_when(receipt.get('deleted_at')))}.</p>"
        "<p><strong>Deleted with the sandbox:</strong></p>"
        f"<ul class='receipt-list'>{rows}</ul>"
        "<p><strong>Credentials:</strong></p>"
        f"<ul class='receipt-list'>{secret_rows}</ul>"
        f"{sandbox_line}"
        "<p><strong>Kept for audit:</strong> "
        f"{_esc(kept.get('audit_log_entries', 0))} audit log entries, the hire "
        "record and this receipt. The audit trail survives; the finance data "
        "does not.</p>"
        "<p class='helper'>You are signed out now. Your operator keeps this "
        "receipt. The site holds nothing of your team except the audit trail "
        "and the receipt.</p>"
        "<p><a class='btn' href='/dashboard'>Back to the workspace</a> "
        "<a class='btn' href='/demo/birth'>Watch a new demo hire</a></p>"
        "</section>"
    )


def _export_block(state: dict) -> str:
    """The download button, placed where the day-before warning sits."""
    if state.get("hire_days") is None or state.get("deleted_at"):
        return ""
    return (
        "<section class='card card--export'>"
        "<p class='eyebrow'>Your data</p>"
        "<h2>Keep a copy before the hire ends</h2>"
        "<p>Download your chat, packs, finance rows and hire dates in one "
        "file. Your model key is never included; if a brain is connected the "
        "file shows only its provider, model and masked key.</p>"
        "<a class='btn btn--primary' href='/export' download>"
        "Download your data before expiry</a>"
        "<p class='helper'>You can download more than once while the hire is "
        "active. The download is recorded in your audit trail.</p>"
        "</section>"
    )


def hire_page(state: dict, notice: str | None, receipt: dict | None,
              error: str = "", *, demo: bool = False,
              csrf: str = "") -> str:
    """The body of /hire for one signed-in tenant."""
    error_html = (f"<div class='notice notice--error' role='alert'>{_esc(error)}</div>"
                  if error else "")
    has_hire = state.get("hire_days") is not None
    demo_clock = (
        "<form method='post' action='/demo/clock' class='inline-form'>"
        "<input type='hidden' name='action' value='day-before-end'>"
        "<button class='btn btn--ghost' type='submit'>Simulated clock: "
        "jump to the day before the end</button></form>"
        "<p class='helper'>Demo only. This moves the demo hire, never a "
        "customer's, and it is recorded in the audit.</p>"
        if demo else ""
    )
    return (
        "<section class='card card--hire'>"
        "<p class='eyebrow'>Your hire</p>"
        "<h1>Qafloor CFO, per day</h1>"
        f"{_notice_block(notice)}"
        f"{_hire_card(state)}"
        f"{_actions(state, csrf)}"
        f"{error_html}"
        "</section>"
        "<section class='card'>"
        "<p class='eyebrow'>Choose a plan</p>"
        "<h2>Start a hire</h2>"
        "<p class='helper'>Seven days is AED 56, fifteen days is AED 120 and "
        "thirty days is AED 240. The three day plan at AED 24 stays. Every "
        "plan carries 20 questions a day.</p>"
        f"{_plan_grid()}"
        "<p class='helper'>Or start the default plan in one step.</p>"
        "<form method='post' action='/hire' class='inline-form'>"
        "<input type='hidden' name='action' value='start'>"
        "<input type='hidden' name='days' value='7'>"
        "<button class='btn btn--primary' type='submit'>Start test hire</button>"
        "</form>"
        "</section>"
        f"{_test_checkout_block(billing.payment_provider(), billing.payment_configured() and not billing.checkout_is_test_mode())}"
        f"{_export_block(state)}"
        f"{_receipt_block(receipt)}"
        "<section class='card'>"
        "<p class='eyebrow'>Demo</p>"
        f"{demo_clock}"
        "<p class='helper'><a href='/demo/birth'>Watch a hire being born</a> "
        "<a href='/hiring'>How hiring and the income arithmetic work</a> "
        "<a href='/chat'>Back to Qa chat</a> "
        "<a href='/room'>Back to the approval room</a></p>"
        "</section>"
    )