"""Cost and margin: the monthly cost base, margins and break-even revenue.

gross_margin = monthly_revenue - cost_of_sales
gross_margin_pct = gross_margin / monthly_revenue * 100
operating_profit = gross_margin - operating_expenses
operating_margin_pct = operating_profit / monthly_revenue * 100
break_even_revenue = operating_expenses / (gross_margin_pct / 100)

Money is Decimal, quantized to 0.01 with ROUND_HALF_UP; percentages to 0.01.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from .dataset import money


@dataclass(frozen=True)
class MarginReport:
    """Margin report for a business dataset.

    Formulas:
        gross_margin = monthly_revenue - cost_of_sales
        gross_margin_pct = gross_margin / monthly_revenue * 100
        operating_profit = gross_margin - operating_expenses
        operating_margin_pct = operating_profit / monthly_revenue * 100
        total_cost = cost_of_sales + operating_expenses
        cost_of_sales_share_pct = cost_of_sales / total_cost * 100
        operating_expenses_share_pct = operating_expenses / total_cost * 100
        break_even_revenue = operating_expenses / (gross_margin_pct / 100)
    """

    currency: str
    monthly_revenue: Decimal
    cost_of_sales: Decimal
    operating_expenses: Decimal
    gross_margin: Decimal
    gross_margin_pct: Decimal
    operating_profit: Decimal
    operating_margin_pct: Decimal
    break_even_revenue: Decimal
    cost_of_sales_share_pct: Decimal
    operating_expenses_share_pct: Decimal


def break_even_revenue(fixed_costs: Decimal, gross_margin_pct: Decimal) -> Decimal:
    """Compute break-even revenue from fixed costs and gross margin percentage.

    Args:
        fixed_costs: The fixed costs (operating_expenses).
        gross_margin_pct: The gross margin percentage (e.g. 40.00).

    Returns:
        Break-even revenue quantized to 0.01.

    Raises:
        ValueError: If gross_margin_pct <= 0.
    """
    if gross_margin_pct <= 0:
        raise ValueError("gross_margin_pct must be > 0")
    return (fixed_costs / (gross_margin_pct / 100)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def margin_report(dataset: dict) -> MarginReport:
    """Build a MarginReport from a dataset dict.

    The dataset must have:
        - dataset['currency': str]
        - dataset['costs': dict with keys 'monthly_revenue', 'cost_of_sales', 'operating_expenses']
          where each amount is a decimal string compatible with the ``money()`` function.
    """
    monthly_revenue = money(dataset["costs"]["monthly_revenue"])
    cost_of_sales = money(dataset["costs"]["cost_of_sales"])
    operating_expenses = money(dataset["costs"]["operating_expenses"])
    currency = dataset["currency"]

    gross_margin = monthly_revenue - cost_of_sales
    gross_margin_pct = (gross_margin / monthly_revenue * 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    operating_profit = gross_margin - operating_expenses
    operating_margin_pct = (operating_profit / monthly_revenue * 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    total_cost = cost_of_sales + operating_expenses
    cost_of_sales_share_pct = (cost_of_sales / total_cost * 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    operating_expenses_share_pct = (operating_expenses / total_cost * 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    be_revenue = break_even_revenue(operating_expenses, gross_margin_pct)

    return MarginReport(
        currency=currency,
        monthly_revenue=monthly_revenue,
        cost_of_sales=cost_of_sales,
        operating_expenses=operating_expenses,
        gross_margin=gross_margin.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        gross_margin_pct=gross_margin_pct,
        operating_profit=operating_profit.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        operating_margin_pct=operating_margin_pct,
        break_even_revenue=be_revenue,
        cost_of_sales_share_pct=cost_of_sales_share_pct,
        operating_expenses_share_pct=operating_expenses_share_pct,
    )