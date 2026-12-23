"""Acceptance tests for the dated cash timeline, step 1.

Hand case, AED. Day 0 cash 180,000. Payments: payroll 160,000 day 8,
rent 45,000 day 10, suppliers 30,000 day 15, VAT 38,000 day 28.
Receipt 70,000 day 20. Invoice 96,000 due day 52.
All money is integer fils, 100 fils to the dirham.
Expected values are fixed by the brief. Do not change them to pass.
"""

from decimal import Decimal

from cashflow.timeline import (
    CashEvent,
    Invoice,
    build_timeline,
    early_collection,
    invoice_approval_blockers,
)

AED = 100  # fils


def base_events():
    return [
        CashEvent(day=8, amount_fils=-160_000 * AED, label="Payroll", source_id="payroll"),
        CashEvent(day=10, amount_fils=-45_000 * AED, label="Rent", source_id="rent"),
        CashEvent(day=15, amount_fils=-30_000 * AED, label="Suppliers", source_id="suppliers"),
        CashEvent(day=20, amount_fils=70_000 * AED, label="Receipt", source_id="receipt"),
        CashEvent(day=28, amount_fils=-38_000 * AED, label="VAT", source_id="vat"),
    ]


def invoice():
    return Invoice(
        invoice_id="INV-1",
        total_fils=96_000 * AED,
        due_day=52,
        line_items_fils=(96_000 * AED,),
    )


def test_base_first_negative_day_10_lowest_minus_55000_day_15():
    result = build_timeline(180_000 * AED, base_events(), invoices=[invoice()], horizon_days=30)
    assert result.first_negative_day == 10
    assert result.lowest_fils == -55_000 * AED
    assert result.lowest_day == 15


def test_invoice_paid_day_7_at_2_percent():
    offer = early_collection(invoice(), pay_day=7, discount_percent=Decimal("2"), cap_percent=Decimal("2"))
    assert offer.blocked is False
    assert offer.receipt_fils == 94_080 * AED
    assert offer.discount_fils == 1_920 * AED
    events = base_events() + [offer.event]
    result = build_timeline(180_000 * AED, events, invoices=[], horizon_days=30)
    assert result.lowest_fils == 39_080 * AED
    assert result.first_negative_day is None


def test_early_collection_plus_order_deposit_day_12():
    offer = early_collection(invoice(), pay_day=7, discount_percent=Decimal("2"), cap_percent=Decimal("2"))
    deposit = CashEvent(day=12, amount_fils=-60_000 * AED, label="Order deposit", source_id="order-deposit")
    result = build_timeline(180_000 * AED, base_events() + [offer.event, deposit], horizon_days=30)
    assert result.lowest_fils == -20_920 * AED
    assert result.lowest_day == 15


def test_early_collection_deposit_plus_customer_25000_day_11():
    offer = early_collection(invoice(), pay_day=7, discount_percent=Decimal("2"), cap_percent=Decimal("2"))
    deposit = CashEvent(day=12, amount_fils=-60_000 * AED, label="Order deposit", source_id="order-deposit")
    customer = CashEvent(day=11, amount_fils=25_000 * AED, label="Customer payment", source_id="customer")
    result = build_timeline(
        180_000 * AED, base_events() + [offer.event, deposit, customer], horizon_days=30
    )
    assert result.lowest_fils == 4_080 * AED
    assert result.first_negative_day is None


def test_discount_edited_to_10_percent_with_2_percent_cap_blocked():
    offer = early_collection(invoice(), pay_day=7, discount_percent=Decimal("10"), cap_percent=Decimal("2"))
    assert offer.blocked is True
    assert offer.discount_fils == 9_600 * AED
    assert offer.event is None


def test_invoice_total_differs_from_line_sum_blocks_approval():
    bad = Invoice(
        invoice_id="INV-2",
        total_fils=96_000 * AED,
        due_day=52,
        line_items_fils=(90_000 * AED,),
    )
    blockers = invoice_approval_blockers(bad)
    assert blockers
    assert invoice_approval_blockers(invoice()) == ()


def test_90_day_view_no_discount_includes_96000_on_day_52():
    result = build_timeline(180_000 * AED, base_events(), invoices=[invoice()], horizon_days=90)
    day_52 = result.days[52]
    assert day_52.net_fils == 96_000 * AED
    assert "INV-1" in day_52.source_ids
    # Day 51 closing is base closing minus 23,000. Day 52 adds the invoice.
    assert result.days[51].closing_fils == -23_000 * AED
    assert day_52.closing_fils == 73_000 * AED


def test_error_paths_reject_non_integer_fils_and_negative_inputs():
    import pytest

    with pytest.raises(TypeError):
        build_timeline(180_000.0, base_events(), horizon_days=30)
    with pytest.raises(ValueError):
        build_timeline(180_000 * AED, base_events(), horizon_days=-1)
    with pytest.raises(ValueError):
        early_collection(invoice(), pay_day=7, discount_percent=Decimal("-1"), cap_percent=Decimal("2"))
