"""Frozen-date demo consistency test for CashFlowEngine sample data.

Verifies that sample discount figures are stable and non-vacuous when
frozen to three distinct reference dates spanning a full year.
"""

import datetime as dt
from decimal import Decimal, ROUND_HALF_UP

import pytest

from cashflow.discount import compute_dynamic_discount


# Three frozen reference dates spanning a year, so the demonstration is non-vacuous.
FROZEN_WINTER = dt.date(2026, 1, 15)   # Winter: both samples freshly issued, minimal overdue
FROZEN_SUMMER = dt.date(2026, 7, 15)   # Midsummer: discount computation active
FROZEN_AUTUMN = dt.date(2026, 10, 15)  # Autumn: GCC SME ~10 days overdue; Saudi at 20% cap


def test_frozen_autumn_identical_figures():
    """Under the pinned reference date (2026-10-15), figures must match
    hand-computed expected values — the core acceptance criterion.

    One pinned reference date under which the documented story is TRUE:
    - Dubai (GCC SME): ~10 days overdue, discount = min(20.0, 2.0 + 10*0.1) = 3.00%
    - Riyadh (Saudi Enterprise): deep overdue (197 days), hitting the 20% cap
    """
    frozen = FROZEN_AUTUMN  # 2026-10-15

    # ----- GCC SME -----
    # due_date = 2026-10-05, frozen = 2026-10-15 -> 10 days overdue
    gcc_days = 10
    gcc_rate = min(Decimal("20"), Decimal("2") + Decimal(gcc_days) * Decimal("0.1"))
    gcc_rate = gcc_rate.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    gcc_discount_amount = (Decimal("45000") * gcc_rate / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    gcc_net = Decimal("45000") - gcc_discount_amount

    gcc_result = compute_dynamic_discount(
        "CMPD-DEMO-001", Decimal("45000"), dt.date.fromisoformat("2026-10-05"), today=frozen
    )
    assert gcc_result.discount_rate == gcc_rate, (
        f"GCC discount_rate: got {gcc_result.discount_rate}, expected {gcc_rate}"
    )
    assert gcc_result.discount_amount == gcc_discount_amount, (
        f"GCC discount_amount: got {gcc_result.discount_amount}, expected {gcc_discount_amount}"
    )
    assert gcc_result.days_overdue == gcc_days, (
        f"GCC days_overdue: got {gcc_result.days_overdue}, expected {gcc_days}"
    )
    assert gcc_result.net_amount == gcc_net, (
        f"GCC net_amount: got {gcc_result.net_amount}, expected {gcc_net}"
    )

    # ----- Saudi Enterprise -----
    # due_date = 2026-04-01, frozen = 2026-10-15 -> 197 days overdue
    saudi_days = 197
    saudi_rate = min(Decimal("20"), Decimal("2") + Decimal(saudi_days) * Decimal("0.1"))
    saudi_rate = saudi_rate.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    saudi_discount_amount = (Decimal("120000") * saudi_rate / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    saudi_net = Decimal("120000") - saudi_discount_amount

    saudi_result = compute_dynamic_discount(
        "CMPD-DEMO-002", Decimal("120000"), dt.date.fromisoformat("2026-04-01"), today=frozen
    )
    assert saudi_result.discount_rate == saudi_rate, (
        f"Saudi discount_rate: got {saudi_result.discount_rate}, expected {saudi_rate}"
    )
    assert saudi_result.discount_amount == saudi_discount_amount, (
        f"Saudi discount_amount: got {saudi_result.discount_amount}, expected {saudi_discount_amount}"
    )
    assert saudi_result.days_overdue == saudi_days, (
        f"Saudi days_overdue: got {saudi_result.days_overdue}, expected {saudi_days}"
    )
    assert saudi_result.net_amount == saudi_net, (
        f"Saudi net_amount: got {saudi_result.net_amount}, expected {saudi_net}"
    )


def test_frozen_winter_figures():
    """Under winter freeze (2026-01-15), both samples should have minimal overdue."""
    frozen = FROZEN_WINTER  # 2026-01-15

    # GCC SME: due 2026-10-05 is in the future from Jan 15, so 0 days overdue
    gcc_result = compute_dynamic_discount(
        "CMPD-DEMO-001", Decimal("45000"), dt.date.fromisoformat("2026-10-05"), today=frozen
    )
    assert gcc_result.days_overdue == 0
    assert gcc_result.discount_rate == Decimal("2.0")  # BASE_RATE, no overdue yet

    # Saudi Enterprise: due 2026-04-01 is in the future from Jan 15, so 0 days overdue
    saudi_result = compute_dynamic_discount(
        "CMPD-DEMO-002", Decimal("120000"), dt.date.fromisoformat("2026-04-01"), today=frozen
    )
    assert saudi_result.days_overdue == 0
    assert saudi_result.discount_rate == Decimal("2.0")  # BASE_RATE, no overdue yet


def test_frozen_summer_figures():
    """Under summer freeze (2026-07-15), GCC SME has moderate overdue, Saudi is deep."""
    frozen = FROZEN_SUMMER  # 2026-07-15

    # GCC SME: due 2026-10-05 is in the future from July 15, so 0 days overdue
    gcc_result = compute_dynamic_discount(
        "CMPD-DEMO-001", Decimal("45000"), dt.date.fromisoformat("2026-10-05"), today=frozen
    )
    assert gcc_result.days_overdue == 0
    # rate = min(20, 2.0 + 0*0.1) = 2.0

    # Saudi Enterprise: due 2026-04-01 is in the past from July 15
    # July 15 to April 1 = about 138 days (going from July 15 back to April 1 of same year)
    # Actually Apr 1 2026 -> July 15 2026 is about 105 days, but we want overdue = today - due
    # from July 15 looking at due April 1: 105+ days
    saudi_days = max(0, (frozen - dt.date.fromisoformat("2026-04-01")).days)
    saudi_rate = min(Decimal("20"), Decimal("2") + Decimal(saudi_days) * Decimal("0.1"))
    saudi_rate = saudi_rate.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    saudi_result = compute_dynamic_discount(
        "CMPD-DEMO-002", Decimal("120000"), dt.date.fromisoformat("2026-04-01"), today=frozen
    )
    assert saudi_result.days_overdue == saudi_days, (
        f"Saudi days_overdue: got {saudi_result.days_overdue}, expected {saudi_days}"
    )
    assert saudi_result.discount_rate == saudi_rate, (
        f"Saudi discount_rate: got {saudi_result.discount_rate}, expected {saudi_rate}"
    )