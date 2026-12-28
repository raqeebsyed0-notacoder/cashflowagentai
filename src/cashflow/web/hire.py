"""Qafloor per-day hire page: status, the day N-1 warning, and the receipt.

Rendered for a signed-in tenant from TenantStore.hire_status,
hire_notice and deletion_receipt. No number is invented here: every value
comes from the store, and the notice is the store's own text. The deletion
promise is stated factually: what is deleted, what stays as audit.
"""

from __future__ import annotations

import html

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
        "<p class='eyebrow'>Your hire is ending</p>"
        f"<p>{_esc(notice)}</p>"
        "</div>"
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


def _receipt_block(receipt: dict | None) -> str:
    if not receipt:
        return ""
    deleted = receipt.get("deleted_counts") or {}
    kept = receipt.get("kept_counts") or {}
    rows = "".join(
        f"<li>{_esc(table.replace('_', ' '))} <strong>{count}</strong></li>"
        for table, count in sorted(deleted.items())
    )
    return (
        "<div class='card card--receipt'>"
        "<p class='eyebrow'>Deletion receipt</p>"
        f"<p>Receipt <code>{_esc(receipt.get('receipt_id', ''))}</code> was written "
        f"at {_esc(_when(receipt.get('deleted_at')))}.</p>"
        "<p><strong>Deleted with the sandbox:</strong></p>"
        f"<ul class='receipt-list'>{rows}</ul>"
        "<p><strong>Kept for audit:</strong> "
        f"{_esc(kept.get('audit_log_entries', 0))} audit log entries, the hire record "
        "and this receipt. The audit trail survives; the finance data does not.</p>"
        "<p class='helper'>This receipt contains no financial content. It belongs to "
        "your operator: a deleted tenant is signed out when it is written, so "
        "it is not shown to them.</p>"
        "</div>"
    )


def hire_page(state: dict, notice: str | None, receipt: dict | None,
              error: str = "") -> str:
    """The body of /hire for one signed-in tenant."""
    error_html = (f"<div class='notice notice--error' role='alert'>{_esc(error)}</div>"
                  if error else "")
    can_hire = state.get("status") in ("none", "expired") and not state.get("deleted_at")
    if can_hire:
        form = (
            "<form method='post' action='/hire' class='hire-form'>"
            "<label for='hire-days'>Hire for how many days?</label>"
            f"<input id='hire-days' type='number' name='days' min='1' max='365' "
            f"value='1' required>"
            "<button class='btn btn--primary' type='submit'>Start test hire</button>"
            "<p class='helper'>Per day, never monthly. This is a labelled "
            f"{_esc(BILLING_LABEL)}.</p>"
            "</form>"
        )
    else:
        form = ("<p class='helper'>This tenant has no active hire to change. "
                "After an ending hire the sandbox is deleted and a new tenant "
                "starts over.</p>")
    return (
        "<section class='card card--hire'>"
        "<p class='eyebrow'>Your hire</p>"
        "<h1>Qafloor CFO, per day</h1>"
        f"{_notice_block(notice)}"
        f"{_export_block(state)}"
        f"{error_html}"
        "<dl class='figures hire-figures'>"
        f"<div><dt>Hire</dt><dd>{_esc(state.get('hire_days') or '-')} days</dd></div>"
        f"<div><dt>Started</dt><dd>{_esc(_when(state.get('started_at')))}</dd></div>"
        f"<div><dt>Ends</dt><dd>{_esc(_when(state.get('expires_at')))}</dd></div>"
        f"<div><dt>Days left</dt><dd>{_esc(state.get('days_remaining', '-'))}</dd></div>"
        f"<div><dt>Billing</dt><dd>{_esc(BILLING_LABEL)}</dd></div>"
        "</dl>"
        f"<p>{_badge(state)}</p>"
        f"{form}"
        "</section>"
        f"{_receipt_block(receipt)}"
        "<p class='helper'><a href='/chat'>Back to Qa chat</a> "
        "<a href='/room'>Back to the approval room</a></p>"
    )