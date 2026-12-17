"""An independent recomputation of every figure the decision artefact claims.

This module is deliberately a second implementation. It imports nothing from
``cashflow``: it reads the two json files with the standard library, repeats
the arithmetic in plain Decimal and returns the same figure keys the artefact
uses. If the artefact and this module ever disagree, one of them is wrong and
the scenario stops.

It is the crossing that makes "no model does arithmetic" checkable rather than
asserted.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATASET_PATH = ROOT / "src" / "demo" / "samples" / "financials" / "sample_company.json"
REQUEST_PATH = Path(__file__).resolve().parent / "sample" / "expansion_request.json"
SCENARIOS = ("conservative", "expected", "optimistic")
CENT = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(str(value))


def cent(value) -> str:
    return str(money(value).quantize(CENT, rounding=ROUND_HALF_UP))


def ratio(value) -> str:
    return str(money(value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def percent(value) -> str:
    return str(money(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def load_inputs() -> tuple:
    """Read the base sample dataset and the expansion request as json."""
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    request = json.loads(REQUEST_PATH.read_text(encoding="utf-8"))
    return dataset, request


def cash_figures(dataset: dict) -> dict:
    """Cash position over a 30 day horizon, recomputed from the raw records."""
    ref = date.fromisoformat(dataset["as_of"])
    cutoff = ref + timedelta(days=30)
    available = sum((money(row["balance"]) for row in dataset["cash_accounts"]), Decimal("0"))
    inflows = sum(
        (
            money(row["amount"])
            for row in dataset["receivables"]
            if date.fromisoformat(row["due_date"]) <= cutoff
        ),
        Decimal("0"),
    )
    outflows = sum(
        (
            money(row["amount"])
            for row in dataset["payables"]
            if date.fromisoformat(row["due_date"]) <= cutoff
        ),
        Decimal("0"),
    )
    monthly = money(dataset["costs"]["cost_of_sales"]) + money(
        dataset["costs"]["operating_expenses"]
    )
    coverage = Decimal("0") if outflows == 0 else (available + inflows) / outflows
    return {
        "available_cash": cent(available),
        "expected_inflows": cent(inflows),
        "due_outflows": cent(outflows),
        "net_position": cent(available + inflows - outflows),
        "coverage_ratio": ratio(coverage),
        "monthly_operating_outflow": cent(monthly),
        "months_covered": ratio(available / monthly),
    }


def margin_figures(dataset: dict) -> dict:
    """Margin, break even revenue and the operating cost share."""
    costs = dataset["costs"]
    revenue = money(costs["monthly_revenue"])
    cogs = money(costs["cost_of_sales"])
    expenses = money(costs["operating_expenses"])
    gross = revenue - cogs
    gross_pct = gross / revenue * 100
    return {
        "monthly_revenue": cent(revenue),
        "cost_of_sales": cent(cogs),
        "operating_expenses": cent(expenses),
        "gross_margin": cent(gross),
        "gross_margin_pct": percent(gross_pct),
        "operating_profit": cent(gross - expenses),
        "operating_margin_pct": percent((gross - expenses) / revenue * 100),
        "break_even_revenue": cent(expenses / (gross_pct / 100)),
        "operating_expenses_share_pct": percent(expenses / (cogs + expenses) * 100),
    }


def receivable_figures(dataset: dict) -> dict:
    """Receivable total, overdue total and the overdue share."""
    ref = date.fromisoformat(dataset["as_of"])
    total = sum((money(row["amount"]) for row in dataset["receivables"]), Decimal("0"))
    overdue = sum(
        (
            money(row["amount"])
            for row in dataset["receivables"]
            if date.fromisoformat(row["due_date"]) < ref
        ),
        Decimal("0"),
    )
    share = Decimal("0") if total == 0 else overdue / total
    return {
        "receivables_total": cent(total),
        "receivables_overdue_total": cent(overdue),
        "receivables_overdue_share": ratio(share),
    }


def payable_figures(dataset: dict) -> dict:
    """Payables total."""
    total = sum((money(row["amount"]) for row in dataset["payables"]), Decimal("0"))
    return {"payables_total": cent(total)}


def risk_figures(dataset: dict) -> dict:
    """The three risk measures the decision cites, in plain Decimal."""
    ref = date.fromisoformat(dataset["as_of"])
    available = sum((money(row["balance"]) for row in dataset["cash_accounts"]), Decimal("0"))
    rec_total = sum((money(row["amount"]) for row in dataset["receivables"]), Decimal("0"))
    overdue_rec = sum(
        (
            money(row["amount"])
            for row in dataset["receivables"]
            if date.fromisoformat(row["due_date"]) < ref
        ),
        Decimal("0"),
    )
    overdue_pay = sum(
        (
            money(row["amount"])
            for row in dataset["payables"]
            if date.fromisoformat(row["due_date"]) < ref
        ),
        Decimal("0"),
    )
    largest = max(money(row["amount"]) for row in dataset["receivables"])
    return {
        "overdue_receivables_measure": ratio(
            Decimal("0") if rec_total == 0 else overdue_rec / rec_total
        ),
        "overdue_payables_measure": ratio(
            Decimal("0") if available == 0 else overdue_pay / available
        ),
        "customer_concentration_measure": ratio(
            Decimal("0") if rec_total == 0 else largest / rec_total
        ),
    }


def forecast_figures(dataset: dict) -> dict:
    """The three base forecast closes, month by month, in plain Decimal."""
    opening = sum((money(row["balance"]) for row in dataset["cash_accounts"]), Decimal("0"))
    receivables = sum((money(row["amount"]) for row in dataset["receivables"]), Decimal("0"))
    revenue = money(dataset["costs"]["monthly_revenue"])
    cogs_ratio = money(dataset["costs"]["cost_of_sales"]) / revenue
    expenses = money(dataset["costs"]["operating_expenses"])
    months = int(dataset["forecast_assumptions"]["horizon_months"])
    found = {}
    for name in SCENARIOS:
        assumptions = dataset["forecast_assumptions"]["scenarios"][name]
        collection = money(assumptions["collection_rate"])
        revenue_growth = money(assumptions["revenue_growth_monthly"])
        cost_growth = money(assumptions["cost_growth_monthly"])
        inflow = receivables * collection / Decimal(str(months))
        previous = opening
        closings = []
        found[f"forecast.{name}.opening_cash"] = cent(opening)
        for index in range(1, months + 1):
            month_revenue = revenue * (1 + revenue_growth * (index - 1))
            gross = month_revenue * (1 - cogs_ratio)
            month_expenses = expenses * (1 + cost_growth * (index - 1))
            net = inflow + gross - month_expenses
            previous = previous + net
            closings.append(previous)
            found[f"forecast.{name}.month{index}.net_cash_flow"] = cent(net)
            found[f"forecast.{name}.month{index}.closing_cash"] = cent(previous)
        found[f"forecast.{name}.closing_cash"] = cent(previous)
        found[f"forecast.{name}.minimum_cash"] = cent(min([opening] + closings))
    return found


def plan_values(request: dict) -> dict:
    """The expansion plan amounts, keyed by field, as Decimal."""
    by_kind = {record.get("kind"): record for record in request["records"]}
    return {
        "capex": money(by_kind["one_off_capex"]["amount"]),
        "monthly_cost": money(by_kind["monthly_total_cost"]["amount"]),
        "full_ramp_revenue": money(by_kind["monthly_revenue_full_ramp"]["amount"]),
        "ramp_months": int(by_kind["ramp_months"]["months"]),
        "policy_buffer": money(by_kind["minimum_cash_policy"]["amount"]),
    }


def expansion_figures(dataset: dict, request: dict) -> dict:
    """The expansion applied to each scenario, recomputed month by month."""
    plan = plan_values(request)
    base = forecast_figures(dataset)
    months = int(dataset["forecast_assumptions"]["horizon_months"])
    found = {
        "expansion.capex": cent(plan["capex"]),
        "expansion.monthly_cost": cent(plan["monthly_cost"]),
        "expansion.full_ramp_revenue": cent(plan["full_ramp_revenue"]),
        "expansion.ramp_months": str(plan["ramp_months"]),
        "expansion.policy_buffer": cent(plan["policy_buffer"]),
    }
    for name in SCENARIOS:
        opening = money(base[f"forecast.{name}.opening_cash"])
        previous = opening
        closings = []
        for index in range(1, months + 1):
            reached = min(index, plan["ramp_months"])
            share = Decimal(reached) / Decimal(plan["ramp_months"])
            revenue = plan["full_ramp_revenue"] * share
            net = money(base[f"forecast.{name}.month{index}.net_cash_flow"]) + revenue
            net = net - plan["monthly_cost"]
            spend = plan["capex"] if index == 1 else Decimal("0")
            previous = previous + net - spend
            closings.append(previous)
            found[f"expansion.{name}.month{index}.closing_cash"] = cent(previous)
        minimum = min([opening] + closings)
        headroom = minimum - plan["policy_buffer"]
        found[f"expansion.{name}.closing_cash"] = cent(previous)
        found[f"expansion.{name}.minimum_cash"] = cent(minimum)
        found[f"expansion.{name}.headroom"] = cent(headroom)
    return found


def figures(dataset: dict | None = None, request: dict | None = None) -> dict:
    """Every figure key the artefact may claim, recomputed from the raw data."""
    if dataset is None or request is None:
        loaded_dataset, loaded_request = load_inputs()
        dataset = loaded_dataset if dataset is None else dataset
        request = loaded_request if request is None else request
    found = {}
    found.update(cash_figures(dataset))
    found.update(margin_figures(dataset))
    found.update(receivable_figures(dataset))
    found.update(payable_figures(dataset))
    found.update(risk_figures(dataset))
    found.update(forecast_figures(dataset))
    found.update(expansion_figures(dataset, request))
    return {str(key): str(value) for key, value in found.items()}


def main(argv=None) -> int:
    """Print the independent recomputation as json and exit 0."""
    print(json.dumps(figures(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
