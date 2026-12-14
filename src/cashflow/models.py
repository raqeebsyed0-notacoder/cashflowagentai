"""Invoice data model and status domain for the CashFlowEngine demo core."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

__all__ = ["Status", "Invoice", "TRANSITIONS", "InvariantError"]


class InvariantError(RuntimeError):
    """A violated state-transition rule."""


class Status:
    """Invoice lifecycle states (blueprint Task 6 / EUP-503)."""

    INGESTED = "INGESTED"
    RISK_SCORED = "RISK_SCORED"
    DRAFTED = "DRAFTED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    DISPATCHED = "DISPATCHED"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    RECONCILED = "RECONCILED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"

    @classmethod
    def values(cls) -> set[str]:
        return {
            cls.INGESTED,
            cls.RISK_SCORED,
            cls.DRAFTED,
            cls.PENDING_APPROVAL,
            cls.APPROVED,
            cls.DISPATCHED,
            cls.PARTIALLY_PAID,
            cls.RECONCILED,
            cls.REJECTED,
            cls.CANCELLED,
        }


# Allowed forward transitions (each set is the strict successors of the key).
# REJECTED, RECONCILED and CANCELLED are terminal; nothing may leave them.
# PARTIALLY_PAID can transition to RECONCILED (full/partial paid) or CANCELLED,
# and can also accept additional payments staying in PARTIALLY_PAID.
TRANSITIONS: dict[str, set[str]] = {
    Status.INGESTED: {Status.RISK_SCORED},
    Status.RISK_SCORED: {Status.DRAFTED},
    Status.DRAFTED: {Status.PENDING_APPROVAL},
    Status.PENDING_APPROVAL: {Status.APPROVED, Status.REJECTED},
    Status.APPROVED: {Status.DISPATCHED, Status.CANCELLED},
    Status.DISPATCHED: {Status.PARTIALLY_PAID, Status.CANCELLED},
    Status.PARTIALLY_PAID: {Status.RECONCILED, Status.CANCELLED, Status.PARTIALLY_PAID},
    Status.RECONCILED: set(),
    Status.REJECTED: set(),
    Status.CANCELLED: set(),
}


@dataclass
class Invoice:
    """A single receivables invoice carried through the demo engine."""

    id: str
    supplier: str
    client: str
    currency: str = "SAR"
    base_amount: Decimal = Decimal("0")
    due_date: date = field(default_factory=date.today)
    status: str = Status.INGESTED
    risk_score: int = 0
    days_overdue: int = 0
    discount_rate: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")
    net_amount: Decimal = Decimal("0")
    draft_text: str = ""
    approved_by: str = ""
    cancelled_reason: str = ""
    payments: list[Decimal] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)

    def is_terminal(self) -> bool:
        return self.status in {Status.REJECTED, Status.RECONCILED, Status.CANCELLED}

    def __str__(self) -> str:
        return f"Invoice({self.id}, status={self.status})"
