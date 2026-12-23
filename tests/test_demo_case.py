"""Demo case tests from CTO report section 3, dated ledger.

Synthetic Dubai trading SME, AED, opening 145,000 on 2026-12-23.
Expected values fixed by the brief. Do not change them to pass.
"""

from datetime import date

from cashflow.demo_case import build_demo_timeline

AED = 100


def test_demo_base_lowest_14000_on_5_march():
    result = build_demo_timeline("base")
    assert result.lowest_fils == 14_000 * AED
    assert result.lowest_date == date(2027, 3, 5)
    assert result.first_negative_date is None


def test_demo_large_invoice_30_days_late_goes_negative():
    result = build_demo_timeline("large_invoice_30_days_late")
    assert result.first_negative_date == date(2027, 2, 15)
    assert result.lowest_fils == -82_000 * AED
    assert result.lowest_date == date(2027, 3, 5)


def test_demo_2_percent_early_payment_15_january_lowest_12080():
    result = build_demo_timeline("early_payment_2_percent")
    assert result.lowest_fils == 12_080 * AED
    assert result.lowest_date == date(2027, 3, 5)
