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

    def __init__(self, audit_path: "str | os.PathLike[str] | None" = None) -> None:
        self.invoices: dict[str, Invoice] = {}
        # Durable append-only audit trail (L11).  Path precedence:
        # constructor argument -> CASHFLOW_AUDIT_FILE env var -> home default
        # ($HOME/.hermes/cashflow/audit.jsonl, outside the repository so the
        # working tree never gets dirty).  Tests inject tmp_path.
        self.audit = audit_module.AuditTrail(
            str(audit_path) if audit_path is not None else audit_module.default_audit_path()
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
        self.audit.append(
            kind=audit_module.KIND_TRANSITION,
            invoice=invoice.id,
            from_status=invoice.status,
            to_status=Status.INGESTED,
            by=actor,
            detail="sample intake",
        )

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
        self.audit.append(
            kind=audit_module.KIND_TRANSITION,
            invoice=invoice.id,
            from_status=before,
            to_status=new_status,
            by=actor,
            detail=detail,
        )

    # ---- audit hooks -----------------------------------------------------

    def restore_decision(
        self,
        invoice: Invoice,
        status: str,
        approved_by: str = "",
        source: str = "approvals-store",
    ) -> dict:
        """Re-apply a decision saved by an earlier process, and record it.

        The restore path used to mutate ``invoice.status`` directly, leaving
        no engine audit entry.  It now writes an explicit ``restore`` record
        naming the source, so a restored decision is as visible as the live
        transition that produced it.
        """
        before = invoice.status
        invoice.status = status
        if approved_by:
            invoice.approved_by = approved_by
        return self.audit.append(
            kind=audit_module.KIND_RESTORE,
            invoice=invoice.id,
            from_status=before,
            to_status=status,
            by=approved_by or "system",
            detail=f"restored decision from {source}",
            source=source,
        )

    def record_event(self, kind: str, invoice_id: str, detail: str,
                     actor: str = "engine", **fields: str) -> dict:
        """Phase-4 recording point for agent delegation and verification.

        Reserved kinds only (``agent_delegation``, ``verification``); nothing
        in this phase acts on the record.  The extra ``fields`` (agent, task
        id, verdict, evidence) pass straight through to the store.
        """
        if kind not in audit_module.RESERVED_KINDS:
            raise ValueError(
                f"record_event only accepts reserved Phase-4 kinds "
                f"{sorted(audit_module.RESERVED_KINDS)}, got {kind!r}"
            )
        return self.audit.append(
            kind=kind,
            invoice=invoice_id,
            by=actor,
            detail=detail,
            **fields,
        )

