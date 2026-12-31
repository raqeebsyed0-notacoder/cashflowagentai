"""Section 3 demo case: synthetic Dubai trading SME, labelled sample data.

Dated ledger from the CTO report of 2026-12-23. Opening AED 145,000 on
2026-12-23, 90 day horizon to 2027-03-23. Money is integer fils, discount
percent is Decimal, no floats anywhere.

The story the numbers tell, honestly: base case never goes negative, so a
2 percent early discount only makes the worst day worse, 14,000 down to
12,080, at about 34 percent annualised for 22 days. The discount earns its
place only against late payment risk. If the AED 96,000 invoice arrives
30 days late, cash goes negative on 2027-02-15 and bottoms at minus
82,000 on 2027-03-05. Paying 1,920 then has a reason, provided the
customer accepts and pays.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .timeline import CashEvent, Invoice, Timeline, build_timeline, early_collection

__all__ = [
    "DemoResult", "build_demo_timeline", "START_DATE", "OPENING_FILS",
    "LARGE_INVOICE", "LARGE_INVOICE_DUE_DATE", "EARLY_PAYMENT_DATE",
    "CONFIRMATION_DEADLINE_DATE", "LATE_DAYS", "DIRECTOR_CAP_PERCENT",
]

AED = 100
START_DATE = date(2026, 12, 23)
OPENING_FILS = 145_000 * AED
HORIZON_DAYS = 90
LARGE_INVOICE_DUE_DATE = date(2027, 2, 6)
EARLY_PAYMENT_DATE = date(2027, 1, 15)
# Escalation point: no confirmation by here, director decides on the
# early payment offer before EARLY_PAYMENT_DATE. 2027-01-08.
CONFIRMATION_DEADLINE_DATE = EARLY_PAYMENT_DATE - timedelta(days=7)
LATE_DAYS = 30
DIRECTOR_CAP_PERCENT = Decimal("2")

# Dated ledger, section 3. The large invoice is handled per scenario.
_LEDGER = (
    (date(2026, 12, 28), 54_000, "AR-A collected, overdue", "AR-A"),
    (date(2026, 12, 28), -12_400, "VAT", "VAT-DEC"),
    (date(2026, 12, 31), -38_000, "Payroll", "PAYROLL-DEC"),
    (date(2027, 1, 5), -18_000, "Rent", "RENT-JAN"),
    (date(2027, 1, 10), 36_000, "AR-B collected", "AR-B"),
    (date(2027, 1, 10), -27_000, "Supplier AP-1", "AP-1"),
    (date(2027, 1, 15), -6_000, "Utilities and other", "UTIL-JAN"),
    (date(2027, 1, 20), -55_000, "Large order deposit", "ORDER-DEPOSIT"),
    (date(2027, 1, 31), -38_000, "Payroll", "PAYROLL-JAN"),
    (date(2027, 2, 5), -18_000, "Rent", "RENT-FEB"),
    (date(2027, 2, 15), -6_000, "Utilities and other", "UTIL-FEB"),
    (date(2027, 2, 15), -31_500, "Supplier AP-2", "AP-2"),
    (date(2027, 2, 28), -38_000, "Payroll", "PAYROLL-FEB"),
    (date(2027, 2, 28), -11_100, "VAT", "VAT-FEB"),
    (date(2027, 3, 5), -18_000, "Rent", "RENT-MAR"),
    (date(2027, 3, 10), 48_000, "AR-C collected", "AR-C"),
    (date(2027, 3, 15), -6_000, "Utilities and other", "UTIL-MAR"),
    (date(2027, 3, 15), -22_000, "Supplier AP-3", "AP-3"),
)

LARGE_INVOICE = Invoice(
    invoice_id="AR-LARGE",
    total_fils=96_000 * AED,
    due_day=(LARGE_INVOICE_DUE_DATE - START_DATE).days,
    line_items_fils=(96_000 * AED,),
)


@dataclass(frozen=True)
class DemoResult:
    scenario: str
    timeline: Timeline
    lowest_fils: int
    lowest_date: date
    first_negative_date: date | None


def _events() -> list[CashEvent]:
    return [
        CashEvent(
            day=(when - START_DATE).days,
            amount_fils=amount * AED,
            label=label,
            source_id=source_id,
        )
        for when, amount, label, source_id in _LEDGER
    ]


def _scenario(scenario: str) -> tuple[list[CashEvent], list[Invoice]]:
    """Return the dated events and invoices for one demo scenario."""
    events = _events()
    invoices: list[Invoice] = []
    if scenario == "base":
        invoices = [LARGE_INVOICE]
    elif scenario == "large_invoice_30_days_late":
        late = Invoice(
            invoice_id=LARGE_INVOICE.invoice_id,
            total_fils=LARGE_INVOICE.total_fils,
            due_day=LARGE_INVOICE.due_day + LATE_DAYS,
            line_items_fils=LARGE_INVOICE.line_items_fils,
        )
        invoices = [late]
    elif scenario == "early_payment_2_percent":
        offer = early_collection(
            LARGE_INVOICE,
            pay_day=(EARLY_PAYMENT_DATE - START_DATE).days,
            discount_percent=DIRECTOR_CAP_PERCENT,
            cap_percent=DIRECTOR_CAP_PERCENT,
        )
        if offer.blocked or offer.event is None:
            raise ValueError(f"Demo early payment blocked: {offer.block_reason}")
        events.append(offer.event)
    else:
        raise ValueError(f"Unknown demo scenario: {scenario!r}")
    return events, invoices


def build_demo_timeline(scenario: str = "base") -> DemoResult:
    """Run one demo scenario through the dated timeline engine.

    Scenarios: base, large_invoice_30_days_late, early_payment_2_percent.
    """
    events, invoices = _scenario(scenario)
    timeline = build_timeline(
        OPENING_FILS, events, invoices=invoices, horizon_days=HORIZON_DAYS
    )
    return DemoResult(
        scenario=scenario,
        timeline=timeline,
        lowest_fils=timeline.lowest_fils,
        lowest_date=START_DATE + timedelta(days=timeline.lowest_day),
        first_negative_date=(
            START_DATE + timedelta(days=timeline.first_negative_day)
            if timeline.first_negative_day is not None
            else None
        ),
    )


def demo_ledger(scenario: str = "base") -> list[dict[str, object]]:
    """Dated ledger rows for one demo scenario, oldest first.

    The invoice is a receipt on its due day, exactly as the timeline engine
    books it. Amounts are integer fils.
    """
    events, invoices = _scenario(scenario)
    rows: list[dict[str, object]] = [
        {
            "date": (START_DATE + timedelta(days=event.day)).isoformat(),
            "label": event.label,
            "amount_fils": event.amount_fils,
            "source_id": event.source_id,
        }
        for event in events
    ]
    rows.extend(
        {
            "date": (START_DATE + timedelta(days=invoice.due_day)).isoformat(),
            "label": f"Invoice {invoice.invoice_id} due",
            "amount_fils": invoice.total_fils,
            "source_id": invoice.invoice_id,
        }
        for invoice in invoices
    )
    rows.sort(key=lambda row: (str(row["date"]), -int(row["amount_fils"])))
    return rows


def demo_flow_totals(scenario: str = "base") -> dict[str, object]:
    """Opening, gross inflows and outflows, closing and low point for a scenario."""
    ledger = demo_ledger(scenario)
    inflows = sum(
        int(row["amount_fils"]) for row in ledger if int(row["amount_fils"]) > 0
    )
    outflows = -sum(
        int(row["amount_fils"]) for row in ledger if int(row["amount_fils"]) < 0
    )
    result = build_demo_timeline(scenario)
    return {
        "scenario": scenario,
        "events": ledger,
        "opening_fils": OPENING_FILS,
        "inflows_fils": inflows,
        "outflows_fils": outflows,
        "closing_fils": result.timeline.days[-1].closing_fils,
        "lowest_fils": result.lowest_fils,
        "lowest_date": result.lowest_date.isoformat(),
        "first_negative_date": (
            result.first_negative_date.isoformat()
            if result.first_negative_date is not None
            else None
        ),
    }
