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
from .dataset import (
    money,
    as_of_date,
    quantize_money,
    require_single_currency,
)
from .vat import DEFAULT_VAT_RATE, vat_breakdown
from .reconciliation import reconcile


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
    # VAT is shown on revenue, not added to the cash forecast: VAT is a
    # pass-through, so net cash flow stays on the net revenue figure.
    vat_on_revenue: Decimal = Decimal("0")
    vat_inclusive_revenue: Decimal = Decimal("0")


@dataclass(frozen=True)
class ScenarioForecast:
    scenario: str
    months: int
    opening_cash: Decimal
    closing_cash: Decimal
    minimum_cash: Decimal
    monthly: tuple[ForecastMonth, ...]
    # One-line warning when the opening balance plus the monthly movements do
    # not tie to the closing balance. Empty when the ledger reconciles.
    warnings: tuple[str, ...] = ()


def forecast_basis(
    dataset: dict,
    vat_rate: Decimal = DEFAULT_VAT_RATE,
) -> dict:
    """
    Return the shared inputs for every scenario forecast.

    Values are Decimal, quantized to the currency's minor unit (0.01 for
    most currencies, 0.001 for KWD/BHD/OMR). A mixed-currency dataset is
    refused rather than summed.

    Returns a dict with: opening_cash, receivables_total, monthly_revenue,
    cogs_ratio (cost_of_sales / monthly_revenue, quantized 0.0001),
    operating_expenses, currency, vat_rate.
    """
    currency = require_single_currency(dataset)
    rate = Decimal(str(vat_rate))
    if rate < 0 or rate > 100:
        raise ValueError(f"VAT rate must be between 0 and 100, got {rate}")

    opening_cash = quantize_money(total_cash(dataset), currency)
    receivables_total = quantize_money(receivable_total(dataset), currency)
    monthly_revenue = quantize_money(
        money(dataset["costs"]["monthly_revenue"]), currency
    )
    cost_of_sales = quantize_money(
        money(dataset["costs"]["cost_of_sales"]), currency
    )
    operating_expenses = quantize_money(
        money(dataset["costs"]["operating_expenses"]), currency
    )
    cogs_ratio = (cost_of_sales / monthly_revenue).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )

    return {
        "opening_cash": opening_cash,
        "receivables_total": receivables_total,
        "monthly_revenue": monthly_revenue,
        "cogs_ratio": cogs_ratio,
        "operating_expenses": operating_expenses,
        "currency": currency,
        "vat_rate": rate,
    }


def scenario_forecast(
    dataset: dict,
    scenario: str,
    as_of: date | None = None,
    months: int | None = None,
    monthly_commitment: Decimal = Decimal("0"),
    vat_rate: Decimal = DEFAULT_VAT_RATE,
) -> ScenarioForecast:
    """
    Build a ScenarioForecast for a given scenario name.

    Raises ValueError for an unknown scenario name or a mixed-currency
    dataset. VAT is shown per month on revenue; net cash flow is unchanged
    because VAT is a pass-through.
    """
    if scenario not in ("conservative", "expected", "optimistic"):
        raise ValueError(f"Unknown scenario name: {scenario!r}")

    basis = forecast_basis(dataset, vat_rate=vat_rate)
    opening_cash = basis["opening_cash"]
    receivables_total = basis["receivables_total"]
    monthly_revenue = basis["monthly_revenue"]
    cogs_ratio = basis["cogs_ratio"]
    operating_expenses_base = basis["operating_expenses"]
    currency = basis["currency"]
    rate = basis["vat_rate"]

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
        inflow = quantize_money(
            receivables_total * collection_rate / Decimal(str(months)), currency
        )

        # revenue = monthly_revenue * (1 + revenue_growth_monthly * (i-1))
        revenue_growth = Decimal(
            dataset["forecast_assumptions"]["scenarios"][scenario]["revenue_growth_monthly"]
        )
        revenue = quantize_money(
            monthly_revenue * (1 + revenue_growth * (i - 1)), currency
        )

        # gross_margin = revenue * (1 - cogs_ratio)
        gross_margin = quantize_money(
            revenue * (1 - cogs_ratio), currency
        )

        # operating_expenses = operating_expenses_base * (1 + cost_growth_monthly * (i-1))
        cost_growth = Decimal(
            dataset["forecast_assumptions"]["scenarios"][scenario]["cost_growth_monthly"]
        )
        operating_expenses = quantize_money(
            operating_expenses_base * (1 + cost_growth * (i - 1)), currency
        )

        # net_cash_flow = inflow + gross_margin - operating_expenses - monthly_commitment
        net_cash_flow = quantize_money(
            inflow + gross_margin - operating_expenses - monthly_commitment,
            currency,
        )

        # closing_cash = previous closing_cash + net_cash_flow
        closing_cash = quantize_money(prev_closing + net_cash_flow, currency)

        # VAT is shown on the net revenue figure; the cash forecast stays net.
        vat = vat_breakdown(revenue, rate, currency)

        month = ForecastMonth(
            month_index=i,
            period_end=period_end,
            inflow=inflow,
            revenue=revenue,
            gross_margin=gross_margin,
            operating_expenses=operating_expenses,
            net_cash_flow=net_cash_flow,
            closing_cash=closing_cash,
            vat_on_revenue=vat.vat,
            vat_inclusive_revenue=vat.gross,
        )
        monthly_months.append(month)
        prev_closing = closing_cash

    all_closing = [opening_cash] + [m.closing_cash for m in monthly_months]
    minimum_cash = min(all_closing)

    # Reconciliation: opening plus every monthly movement must equal the
    # final closing. A mismatch is a one-line warning, never a silent total.
    total_movement = sum((m.net_cash_flow for m in monthly_months), Decimal("0"))
    reconciliation = reconcile(opening_cash, total_movement, prev_closing)

    return ScenarioForecast(
        scenario=scenario,
        months=months,
        opening_cash=opening_cash,
        closing_cash=prev_closing,
        minimum_cash=minimum_cash,
        monthly=tuple(monthly_months),
        warnings=() if reconciliation.balanced else (reconciliation.warning,),
    )


def forecast_scenarios(
    dataset: dict,
    as_of: date | None = None,
    monthly_commitment: Decimal = Decimal("0"),
    vat_rate: Decimal = DEFAULT_VAT_RATE,
) -> dict[str, ScenarioForecast]:
    """Return a dict mapping each scenario name to its ScenarioForecast."""
    result: dict[str, ScenarioForecast] = {}
    for name in ("conservative", "expected", "optimistic"):
        result[name] = scenario_forecast(
            dataset,
            name,
            as_of=as_of,
            monthly_commitment=monthly_commitment,
            vat_rate=vat_rate,
        )
    return result
