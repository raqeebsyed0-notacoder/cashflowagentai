"""Dynamic early-settlement discount calculation.

Formula (blueprint Task 3): discount_rate = min(CAP, BASE_RATE + days_overdue * 0.1)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

__all__ = [
    "BASE_RATE",
    "DISCOUNT_CAP",
    "DiscountResult",
    "days_overdue",
    "compute_dynamic_discount",
]

BASE_RATE = Decimal("2.0")     # base early-settlement rate (%)
DISCOUNT_CAP = Decimal("20")   # hard cap (%), per blueprint Task 3


@dataclass(frozen=True)
class DiscountResult:
    invoice_id: str
    base_amount: Decimal
    due_date: date
    days_overdue: int
    discount_rate: Decimal
    discount_amount: Decimal
    net_amount: Decimal


def days_overdue(due_date: date, today: date | None = None) -> int:
    """Days an invoice is overdue; never negative."""
    today = today or date.today()
    return 0 if due_date > today else (today - due_date).days


def compute_dynamic_discount(invoice_id: str, base_amount: Decimal, due_date: date,
                             today: date | None = None) -> DiscountResult:
    """Compute the dynamic discount and the net payable amount.

    The rate grows daily from BASE_RATE but is floored/floored at DISCOUNT_CAP
    (credit for the demo: never pass 20% however late the invoice is).
    """
    days = days_overdue(due_date, today)
    rate = BASE_RATE + (Decimal(days) * Decimal("0.1"))
    rate = min(rate, DISCOUNT_CAP)
    rate = rate.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    discount_amount = (base_amount * rate / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    net_amount = (base_amount - discount_amount).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return DiscountResult(
        invoice_id=invoice_id,
        base_amount=base_amount,
        due_date=due_date,
        days_overdue=days,
        discount_rate=rate,
        discount_amount=discount_amount,
        net_amount=net_amount,
    )
