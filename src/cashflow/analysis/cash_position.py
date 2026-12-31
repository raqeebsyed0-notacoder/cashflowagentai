"""Cash position: available cash against the inflows and outflows in a window.

Pure arithmetic over the labelled sample dataset. A receivable or payable
counts when its due date falls on or before ``as_of + horizon_days``, so
overdue items always count. ``coverage_ratio`` is (cash + expected inflows)
divided by due outflows; ``months_covered`` is cash divided by the monthly
operating outflow (cost of sales plus operating expenses).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from dataclasses import dataclass

from .dataset import (
    as_of_date,
    money,
    quantize_money,
    require_single_currency,
    record_currency,
    dataset_currencies,
)


def currency_totals(dataset: dict) -> dict[str, dict[str, Decimal]]:
    """Totals grouped by currency, never combined into one number.

    Each currency gets its own cash, receivables and payables totals. A
    mixed-currency dataset therefore returns several entries instead of one
    blended figure; the caller decides whether to present them separately or
    convert them with a stated, shown rate.
    """
    default = str(dataset.get("currency") or "").upper()
    totals: dict[str, dict[str, Decimal]] = {
        currency: {"cash": Decimal("0"), "receivables": Decimal("0"),
                   "payables": Decimal("0")}
        for currency in dataset_currencies(dataset)
    }

    def add(collection: str, field: str, group: str) -> None:
        for record in dataset.get(collection) or []:
            currency = record_currency(record, default)
            if not currency:
                continue
            bucket = totals.setdefault(
                currency,
                {"cash": Decimal("0"), "receivables": Decimal("0"),
                 "payables": Decimal("0")},
            )
            bucket[group] += money(record.get(field, record.get("balance", 0)))

    add("cash_accounts", "balance", "cash")
    add("receivables", "amount", "receivables")
    add("payables", "amount", "payables")
    return totals


def total_cash(dataset: dict) -> Decimal:
    """Sum of cash_accounts balances."""
    return sum(money(r["balance"]) for r in dataset["cash_accounts"])


def receivable_total(dataset: dict) -> Decimal:
    """Sum of receivables amounts."""
    return sum(money(r["amount"]) for r in dataset["receivables"])


def payable_total(dataset: dict) -> Decimal:
    """Sum of payables amounts."""
    return sum(money(r["amount"]) for r in dataset["payables"])


@dataclass(frozen=True)
class CashPosition:
    as_of: date
    horizon_days: int
    currency: str
    available_cash: Decimal
    expected_inflows: Decimal
    due_outflows: Decimal
    net_position: Decimal
    coverage_ratio: Decimal
    monthly_operating_outflow: Decimal
    months_covered: Decimal


def cash_position(
    dataset: dict,
    as_of: date | None = None,
    horizon_days: int = 30,
) -> CashPosition:
    """Compute a CashPosition for the given dataset.

    Refuses a dataset that mixes currencies: one figure in two currencies
    means nothing. Use currency_totals for per-currency totals, or convert
    with a stated rate that is shown.
    """
    currency = require_single_currency(dataset)

    ref_date = as_of_date(dataset, as_of)

    # Cash & horizon-bound receivables/payables
    avail = quantize_money(total_cash(dataset), currency)

    # Records count when due_date <= ref_date + timedelta(days=horizon_days)
    # so overdue records always count
    cutoff = ref_date + timedelta(days=horizon_days)

    inflows = quantize_money(sum(
        money(r["amount"])
        for r in dataset["receivables"]
        if date.fromisoformat(r["due_date"]) <= cutoff
    ), currency)
    outflows = quantize_money(sum(
        money(r["amount"])
        for r in dataset["payables"]
        if date.fromisoformat(r["due_date"]) <= cutoff
    ), currency)

    monthly_outflow = quantize_money(
        money(dataset["costs"]["cost_of_sales"])
        + money(dataset["costs"]["operating_expenses"]),
        currency,
    )

    net = quantize_money(avail + inflows - outflows, currency)

    if outflows == Decimal("0"):
        coverage = Decimal("0")
    else:
        coverage = ((avail + inflows) / outflows).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )

    months = (avail / monthly_outflow).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )

    return CashPosition(
        as_of=ref_date,
        horizon_days=horizon_days,
        currency=currency,
        available_cash=avail,
        expected_inflows=inflows,
        due_outflows=outflows,
        net_position=net,
        coverage_ratio=coverage,
        monthly_operating_outflow=monthly_outflow,
        months_covered=months,
    )
