"""Forecasting basis: three deterministic cash scenarios over one horizon.

Every scenario shares the same inputs (``forecast_basis``): opening cash, total
receivables, monthly revenue, the cost of sales ratio and monthly operating
expenses. A scenario then differs only in its collection rate and its monthly
revenue and cost growth, which the dataset supplies.

For month i = 1..months:
  inflow = receivables_total * collection_rate / months
  revenue = monthly_revenue * (1 + revenue_growth_monthly * (i - 1))
  gross_margin = revenue * (1 - cogs_ratio)
  operating_expenses = base_expenses * (1 + cost_growth_monthly * (i - 1))
  net_cash_flow = inflow + gross_margin - operating_expenses - monthly_commitment
  closing_cash = previous closing cash + net_cash_flow

No model, no network, no clock: the same dataset always produces the same
figures, which is what lets a verifier recompute them.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from dataclasses import dataclass

from .cash_position import total_cash, receivable_total
from .dataset import money, as_of_date


@dataclass(frozen=True)
class ForecastMonth:
    month_index: int
    period_end: date
    inflow: Decimal
    revenue: Decimal
    gross_margin: Decimal
    operating_expenses: Decimal
    net_cash_flow: Decimal
    closing_cash: Decimal


@dataclass(frozen=True)
class ScenarioForecast:
    scenario: str
    months: int
    opening_cash: Decimal
    closing_cash: Decimal
    minimum_cash: Decimal
    monthly: tuple[ForecastMonth, ...]


def forecast_basis(dataset: dict) -> dict:
    """
    Return the shared inputs for every scenario forecast.

    Values are Decimal, quantized as specified.
    Returns a dict with: opening_cash, receivables_total, monthly_revenue,
    cogs_ratio (cost_of_sales / monthly_revenue, quantized 0.0001),
    operating_expenses, currency.
    """
    opening_cash = total_cash(dataset).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    receivables_total = receivable_total(dataset).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    monthly_revenue = money(dataset["costs"]["monthly_revenue"]).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    cost_of_sales = money(dataset["costs"]["cost_of_sales"]).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    operating_expenses = money(dataset["costs"]["operating_expenses"]).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    cogs_ratio = (cost_of_sales / monthly_revenue).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    currency = dataset["currency"]

    return {
        "opening_cash": opening_cash,
        "receivables_total": receivables_total,
        "monthly_revenue": monthly_revenue,
        "cogs_ratio": cogs_ratio,
        "operating_expenses": operating_expenses,
        "currency": currency,
    }


def scenario_forecast(
    dataset: dict,
    scenario: str,
    as_of: date | None = None,
    months: int | None = None,
    monthly_commitment: Decimal = Decimal("0"),
) -> ScenarioForecast:
    """
    Build a ScenarioForecast for a given scenario name.

    Raises ValueError for an unknown scenario name.
    """
    if scenario not in ("conservative", "expected", "optimistic"):
        raise ValueError(f"Unknown scenario name: {scenario!r}")

    basis = forecast_basis(dataset)
    opening_cash = basis["opening_cash"]
    receivables_total = basis["receivables_total"]
    monthly_revenue = basis["monthly_revenue"]
    cogs_ratio = basis["cogs_ratio"]
    operating_expenses_base = basis["operating_expenses"]

    if months is None:
        months = dataset["forecast_assumptions"]["horizon_months"]

    months = int(months)
    # Use provided as_of or dataset's as_of date
    ref_date = as_of_date(dataset, as_of)

    monthly_months: list[ForecastMonth] = []

    prev_closing = opening_cash

    for i in range(1, months + 1):
        period_end = ref_date + timedelta(days=30 * i)

        # inflow = receivables_total * collection_rate / months
        collection_rate = Decimal(
            dataset["forecast_assumptions"]["scenarios"][scenario]["collection_rate"]
        )
        inflow = (receivables_total * collection_rate / Decimal(str(months))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        # revenue = monthly_revenue * (1 + revenue_growth_monthly * (i-1))
        revenue_growth = Decimal(
            dataset["forecast_assumptions"]["scenarios"][scenario]["revenue_growth_monthly"]
        )
        revenue = (
            monthly_revenue * (1 + revenue_growth * (i - 1))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # gross_margin = revenue * (1 - cogs_ratio)
        gross_margin = (revenue * (1 - cogs_ratio)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        # operating_expenses = operating_expenses_base * (1 + cost_growth_monthly * (i-1))
        cost_growth = Decimal(
            dataset["forecast_assumptions"]["scenarios"][scenario]["cost_growth_monthly"]
        )
        operating_expenses = (
            operating_expenses_base * (1 + cost_growth * (i - 1))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # net_cash_flow = inflow + gross_margin - operating_expenses - monthly_commitment
        net_cash_flow = (
            inflow + gross_margin - operating_expenses - monthly_commitment
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # closing_cash = previous closing_cash + net_cash_flow
        closing_cash = (prev_closing + net_cash_flow).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        month = ForecastMonth(
            month_index=i,
            period_end=period_end,
            inflow=inflow,
            revenue=revenue,
            gross_margin=gross_margin,
            operating_expenses=operating_expenses,
            net_cash_flow=net_cash_flow,
            closing_cash=closing_cash,
        )
        monthly_months.append(month)
        prev_closing = closing_cash

    all_closing = [opening_cash] + [m.closing_cash for m in monthly_months]
    minimum_cash = min(all_closing)

    return ScenarioForecast(
        scenario=scenario,
        months=months,
        opening_cash=opening_cash,
        closing_cash=prev_closing,
        minimum_cash=minimum_cash,
        monthly=tuple(monthly_months),
    )


def forecast_scenarios(
    dataset: dict,
    as_of: date | None = None,
    monthly_commitment: Decimal = Decimal("0"),
) -> dict[str, ScenarioForecast]:
    """Return a dict mapping each scenario name to its ScenarioForecast."""
    result: dict[str, ScenarioForecast] = {}
    for name in ("conservative", "expected", "optimistic"):
        result[name] = scenario_forecast(dataset, name, as_of=as_of, monthly_commitment=monthly_commitment)
    return result
