"""Dated daily cash timeline, step 1 of the CashFlow portal build.

All money is integer fils. Code does every calculation. No model, no
network, no clock. The same inputs always produce the same figures, and
every day names the source rows that moved it, so a director or a verifier
can trace each balance back to its inputs.

This sits beside analysis.forecast, which spreads receivables evenly over
months and therefore cannot name a danger date. It also sits beside
discount.compute_dynamic_discount, whose cap is a fixed 20 percent. Here
the director sets the cap, and an offer above it is blocked, never clipped
silently.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

__all__ = [
    "CashEvent",
    "Invoice",
    "DayBalance",
    "Timeline",
    "EarlyCollection",
    "build_timeline",
    "early_collection",
    "invoice_approval_blockers",
]


@dataclass(frozen=True)
class CashEvent:
    """One dated cash movement. Positive is money in, negative is money out."""

    day: int
    amount_fils: int
    label: str
    source_id: str


@dataclass(frozen=True)
class Invoice:
    invoice_id: str
    total_fils: int
    due_day: int
    line_items_fils: tuple[int, ...] = ()


@dataclass(frozen=True)
class DayBalance:
    day: int
    net_fils: int
    closing_fils: int
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class Timeline:
    opening_fils: int
    horizon_days: int
    days: tuple[DayBalance, ...]
    first_negative_day: int | None
    lowest_fils: int
    lowest_day: int


@dataclass(frozen=True)
class EarlyCollection:
    invoice_id: str
    pay_day: int
    discount_percent: Decimal
    cap_percent: Decimal
    discount_fils: int
    receipt_fils: int
    blocked: bool
    block_reason: str | None
    event: CashEvent | None


def _check_int_fils(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be integer fils, got {type(value).__name__}")


def build_timeline(
    opening_fils: int,
    events,
    invoices=(),
    horizon_days: int = 30,
) -> Timeline:
    """Daily closing balances from day 0 to horizon_days, inclusive.

    Invoices are receipts on their due day, at full total, unless the caller
    leaves them out because an early collection event replaces them.
    Events outside the horizon are ignored, not moved.
    """
    _check_int_fils("opening_fils", opening_fils)
    if horizon_days < 0:
        raise ValueError("horizon_days must not be negative")

    by_day: dict[int, list[CashEvent]] = {}
    for event in events:
        _check_int_fils("amount_fils", event.amount_fils)
        if 0 <= event.day <= horizon_days:
            by_day.setdefault(event.day, []).append(event)
    for invoice in invoices:
        _check_int_fils("total_fils", invoice.total_fils)
        if 0 <= invoice.due_day <= horizon_days:
            by_day.setdefault(invoice.due_day, []).append(
                CashEvent(
                    day=invoice.due_day,
                    amount_fils=invoice.total_fils,
                    label=f"Invoice {invoice.invoice_id} due",
                    source_id=invoice.invoice_id,
                )
            )

    days: list[DayBalance] = []
    closing = opening_fils
    for day in range(horizon_days + 1):
        todays = by_day.get(day, [])
        net = sum(event.amount_fils for event in todays)
        closing += net
        days.append(
            DayBalance(
                day=day,
                net_fils=net,
                closing_fils=closing,
                source_ids=tuple(event.source_id for event in todays),
            )
        )

    first_negative = next((d.day for d in days if d.closing_fils < 0), None)
    lowest = min(days, key=lambda d: d.closing_fils)
    return Timeline(
        opening_fils=opening_fils,
        horizon_days=horizon_days,
        days=tuple(days),
        first_negative_day=first_negative,
        lowest_fils=lowest.closing_fils,
        lowest_day=lowest.day,
    )


def early_collection(
    invoice: Invoice,
    pay_day: int,
    discount_percent: Decimal,
    cap_percent: Decimal,
) -> EarlyCollection:
    """Price an early payment offer. Above the director cap it is blocked.

    The blocked result still shows the discount cost, so the director sees
    what was refused. It carries no event, so nothing can enter a timeline
    by accident.
    """
    _check_int_fils("total_fils", invoice.total_fils)
    discount_percent = Decimal(discount_percent)
    cap_percent = Decimal(cap_percent)
    if discount_percent < 0 or cap_percent < 0:
        raise ValueError("discount and cap percents must not be negative")

    discount_fils = int(
        (Decimal(invoice.total_fils) * discount_percent / Decimal("100")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    receipt_fils = invoice.total_fils - discount_fils
    blocked = discount_percent > cap_percent
    return EarlyCollection(
        invoice_id=invoice.invoice_id,
        pay_day=pay_day,
        discount_percent=discount_percent,
        cap_percent=cap_percent,
        discount_fils=discount_fils,
        receipt_fils=receipt_fils,
        blocked=blocked,
        block_reason=(
            f"Discount {discount_percent}% exceeds director cap {cap_percent}%"
            if blocked
            else None
        ),
        event=None
        if blocked
        else CashEvent(
            day=pay_day,
            amount_fils=receipt_fils,
            label=f"Invoice {invoice.invoice_id} paid early",
            source_id=invoice.invoice_id,
        ),
    )


def invoice_approval_blockers(invoice: Invoice) -> tuple[str, ...]:
    """Reasons an approval pack must not proceed for this invoice."""
    _check_int_fils("total_fils", invoice.total_fils)
    blockers: list[str] = []
    if invoice.line_items_fils:
        line_sum = sum(invoice.line_items_fils)
        if line_sum != invoice.total_fils:
            blockers.append(
                f"Invoice {invoice.invoice_id} total {invoice.total_fils} fils "
                f"differs from line item sum {line_sum} fils"
            )
    if invoice.total_fils <= 0:
        blockers.append(f"Invoice {invoice.invoice_id} total must be positive")
    return tuple(blockers)
