"""In-memory state machine: sample invoice INGESTED -> RECONCILED.

Run order (blueprint Task 6): ingest -> risk score -> draft -> hold for
approval -> approve -> dispatch -> pay -> reconcile. Rejection and the
unpaid-approval guard are enforced as explicit gates.
"""

from __future__ import annotations

import os
from datetime import date
from decimal import Decimal

from . import audit as audit_module
from . import discount as discount_module
from .gulf import render_draft
from .models import Invoice, Status, TRANSITIONS, InvariantError

__all__ = ["CashFlowEngine", "PaymentGuardError"]


class PaymentGuardError(RuntimeError):
    """Raised when a payment/reconcile step violates the approval guard."""


class CashFlowEngine:
    """Holds invoices and drives each through the approved lifecycle."""

    def __init__(self) -> None:
        self.invoices: dict[str, Invoice] = {}
        # Replace in-memory list with durable append-only audit log.
        # Path respects CASHFLOW_AUDIT_FILE env var; falls back to a default
        # under ~/.hermes that is writable when the directory exists and a
        # no-op when it does not (demo safety).
        self.audit = audit_module.AuditLog(
            path=os.environ.get(
                "CASHFLOW_AUDIT_FILE",
                os.path.join(
                    os.environ.get("HOME", "/home/euphoria"),
                    ".hermes",
                    "cashflow_audit.jsonl",
                ),
            )
        )

    # ---- lifecycle steps -------------------------------------------------

    def ingest(self, invoice: Invoice, actor: str = "demo") -> None:
        """Register the sample invoice (starts INGESTED on first intake)."""
        if invoice.id in self.invoices:
            raise InvariantError(f"invoice {invoice.id} already registered")
        if invoice.status != Status.INGESTED:
            raise InvariantError(
                f"invoice {invoice.id} must have status INGESTED, got {invoice.status}"
            )
        self.invoices[invoice.id] = invoice
        self.audit.append(audit_module.AuditEvent(
            invoice=invoice.id,
            from_status=invoice.status,
            to_status=Status.INGESTED,
            by=actor,
            detail="sample intake",
            seq=0,
        ))

    def risk_score(self, invoice: Invoice, actor: str = "risk_engine",
                   today: date | None = None) -> None:
        """Score risk and compute the dynamic discount."""
        res = discount_module.compute_dynamic_discount(
            invoice.id, invoice.base_amount, invoice.due_date, today=today
        )
        invoice.risk_score = res.days_overdue
        invoice.days_overdue = res.days_overdue
        invoice.discount_rate = res.discount_rate
        invoice.discount_amount = res.discount_amount
        invoice.net_amount = res.net_amount
        self._transition(invoice, Status.RISK_SCORED, actor,
                         "dynamic discount computed")

    def draft(self, invoice: Invoice, actor: str = "dialect_agent",
              today: date | None = None) -> None:
        """Produce the Gulf Arabic draft (payment link stays a placeholder)."""
        invoice.draft_text = render_draft(invoice, today=today)
        self._transition(invoice, Status.DRAFTED, actor, "Gulf Arabic draft")

    def hold(self, invoice: Invoice, actor: str = "manager") -> None:
        """Retain the draft for human approval."""
        self._transition(invoice, Status.PENDING_APPROVAL, actor,
                         "hold for approval")

    def approve(self, invoice: Invoice, by: str, actor: str = "manager") -> None:
        """Record approval. Required before any payment may touch the invoice."""
        self._transition(invoice, Status.APPROVED, actor, f"approved by {by}")
        invoice.approved_by = by

    def reject(self, invoice: Invoice, by: str, actor: str = "manager") -> None:
        """Reject from PENDING_APPROVAL. Terminal: never reaches dispatch."""
        self._transition(invoice, Status.REJECTED, actor,
                         f"rejected by {by}")

    def cancel(self, invoice: Invoice, reason: str, actor: str = "manager") -> None:
        """Cancel an invoice.

        Allowed transitions: APPROVED → CANCELLED, DISPATCHED → CANCELLED,
        PARTIALLY_PAID → CANCELLED. Payments are NOT reversed on cancel.
        """
        self._transition(invoice, Status.CANCELLED, actor, reason)
        invoice.cancelled_reason = reason

    def dispatch(self, invoice: Invoice, by: str, actor: str = "dispatcher") -> None:
        """Push an APPROVED invoice to the payment gateway."""
        self._transition(invoice, Status.DISPATCHED, actor,
                         f"dispatched by {by}")

    def pay(self, invoice: Invoice, by: str, actor: str = "operator", amount: Decimal = Decimal("500")) -> None:
        """Partial payment. Unpaid-approval guard: invoice must have been APPROVED.

        Keyword-only `amount` defaults to Decimal("500") so existing callers
        (e.g. `pay(inv, by="x")`) keep working without arity breakage.

        Instalments: paying from PARTIALLY_PAID status adds to the existing
        payments and keeps the invoice in PARTIALLY_PAID until reconcile().
        """
        if invoice.status not in {Status.APPROVED, Status.DISPATCHED, Status.PARTIALLY_PAID}:
            raise PaymentGuardError(
                f"cannot pay invoice {invoice.id}: status is {invoice.status}, "
                f"approval required before payment"
            )
        if invoice.approved_by == "":
            raise PaymentGuardError(
                f"cannot pay invoice {invoice.id}: no approved_by set"
            )
        invoice.payments.append(amount)
        self._transition(invoice, Status.PARTIALLY_PAID, actor,
                         f"paid partial by {by}")

    def reconcile(self, invoice: Invoice, actor: str = "recon") -> None:
        """Mark a PARTIALLY_PAID invoice RECONCILED in the ledger.

        Requires that total payments meet or exceed the net amount.
        Shortfall is recorded and reconciliation is refused.
        """
        if invoice.status != Status.PARTIALLY_PAID:
            raise PaymentGuardError(
                f"cannot reconcile invoice {invoice.id}: status is {invoice.status}, "
                f"payment required before reconciliation"
            )
        total_paid = sum(invoice.payments)
        if total_paid < invoice.net_amount:
            raise PaymentGuardError(
                f"cannot reconcile invoice {invoice.id}: "
                f"total payments {total_paid} < net amount {invoice.net_amount}, "
                f"shortfall of {invoice.net_amount - total_paid}"
            )
        self._transition(invoice, Status.RECONCILED, actor, "ledger reconciled")

    # ---- internals -------------------------------------------------------

    def _transition(self, invoice: Invoice, new_status: str,
                    actor: str, detail: str) -> None:
        before = invoice.status
        if new_status not in TRANSITIONS.get(before, set()):
            raise InvariantError(f"illegal transition {before} -> {new_status}")
        invoice.status = new_status
        self.audit.append(audit_module.AuditEvent(
            invoice=invoice.id,
            from_status=before,
            to_status=new_status,
            by=actor,
            detail=detail,
            seq=0,  # will be overwritten by AuditLog.append
        ))
