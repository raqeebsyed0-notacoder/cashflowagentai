"""The figure catalogue the expansion decision shows, with its sample sources.

Every value is taken from the deterministic analysis in ``src/cashflow`` (the
same code the fleet's verify nodes recompute with) or from the expansion
arithmetic in ``expansion.py``. Every figure carries the ids of the labelled
sample records it was computed from, so a reader, or ``validate.py``, can walk
a number back to a row in the sample data.

No model, clock or network is involved: the same sample data always produces
the same catalogue.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from cashflow import verification  # noqa: E402
from cashflow.analysis import payable_total  # noqa: E402

import expansion as expansion_math  # noqa: E402
import recompute as independent  # noqa: E402

SCENARIOS = ("conservative", "expected", "optimistic")


def record_ids(dataset: dict) -> dict:
    """The record ids behind each part of the dataset, in dataset order."""
    ref = date.fromisoformat(dataset["as_of"])
    cutoff = ref + timedelta(days=30)

    def due(record) -> date:
        return date.fromisoformat(record["due_date"])

    return {
        "cash": [str(row["id"]) for row in dataset["cash_accounts"]],
        "inflows": [str(row["id"]) for row in dataset["receivables"] if due(row) <= cutoff],
        "outflows": [str(row["id"]) for row in dataset["payables"] if due(row) <= cutoff],
        "receivables": [str(row["id"]) for row in dataset["receivables"]],
        "receivables_overdue": [str(row["id"]) for row in dataset["receivables"] if due(row) < ref],
        "payables": [str(row["id"]) for row in dataset["payables"]],
        "payables_overdue": [str(row["id"]) for row in dataset["payables"] if due(row) < ref],
        "costs": ["costs"],
    }


def row(key: str, value, unit: str, source_ids) -> dict:
    """One figure: what it is, what it is worth, and where it came from."""
    return {
        "key": key,
        "value": str(value),
        "unit": unit,
        "source_id": list(source_ids),
    }


def cash_rows(cash: dict, ids: dict) -> list:
    """Cash position figures and their records."""
    return [
        row("available_cash", cash["available_cash"], "SAR", ids["cash"]),
        row("expected_inflows", cash["expected_inflows"], "SAR", ids["inflows"]),
        row("due_outflows", cash["due_outflows"], "SAR", ids["outflows"]),
        row(
            "net_position",
            cash["net_position"],
            "SAR",
            ids["cash"] + ids["inflows"] + ids["outflows"],
        ),
        row(
            "coverage_ratio",
            cash["coverage_ratio"],
            "ratio",
            ids["cash"] + ids["inflows"] + ids["outflows"],
        ),
        row("monthly_operating_outflow", cash["monthly_operating_outflow"], "SAR", ids["costs"]),
        row("months_covered", cash["months_covered"], "months", ids["cash"] + ids["costs"]),
    ]


def margin_rows(margin: dict, ids: dict) -> list:
    """Margin, break even and cost share figures."""
    return [
        row("monthly_revenue", margin["monthly_revenue"], "SAR", ids["costs"]),
        row("cost_of_sales", margin["cost_of_sales"], "SAR", ids["costs"]),
        row("operating_expenses", margin["operating_expenses"], "SAR", ids["costs"]),
        row("gross_margin", margin["gross_margin"], "SAR", ids["costs"]),
        row("gross_margin_pct", margin["gross_margin_pct"], "percent", ids["costs"]),
        row("operating_profit", margin["operating_profit"], "SAR", ids["costs"]),
        row("operating_margin_pct", margin["operating_margin_pct"], "percent", ids["costs"]),
        row("break_even_revenue", margin["break_even_revenue"], "SAR", ids["costs"]),
        row(
            "operating_expenses_share_pct",
            margin["operating_expenses_share_pct"],
            "percent",
            ids["costs"],
        ),
    ]


def book_rows(recv: dict, pay: dict, risk: dict, ids: dict, dataset: dict) -> list:
    """Receivable, payable and risk figures."""
    signals = {str(signal["code"]): signal for signal in risk["signals"]}
    return [
        row("receivables_total", recv["total"], "SAR", ids["receivables"]),
        row("receivables_overdue_total", recv["overdue_total"], "SAR", ids["receivables_overdue"]),
        row("receivables_overdue_share", recv["overdue_share"], "ratio", ids["receivables"]),
        row("payables_total", payable_total(dataset), "SAR", ids["payables"]),
        row(
            "overdue_receivables_measure",
            signals["overdue_receivables"]["measure"],
            "ratio",
            ids["receivables_overdue"],
        ),
        row(
            "overdue_payables_measure",
            signals["overdue_payables"]["measure"],
            "ratio",
            ids["payables_overdue"] + ids["cash"],
        ),
        row(
            "customer_concentration_measure",
            signals["customer_concentration"]["measure"],
            "ratio",
            ids["receivables"],
        ),
    ]


def forecast_rows(forecast: dict, ids: dict) -> list:
    """The three base closes, month by month, each tied to its scenario block."""
    rows = []
    for name in SCENARIOS:
        block = forecast[name]
        block_id = f"forecast_assumptions.scenarios.{name}"
        sources = ids["cash"] + ids["receivables"] + ids["costs"] + [block_id]
        rows.append(row(f"forecast.{name}.opening_cash", block["opening_cash"], "SAR", sources))
        rows.append(row(f"forecast.{name}.closing_cash", block["closing_cash"], "SAR", sources))
        rows.append(row(f"forecast.{name}.minimum_cash", block["minimum_cash"], "SAR", sources))
        for month in block["monthly"]:
            index = int(month["month_index"])
            rows.append(
                row(f"forecast.{name}.month{index}.net_cash_flow", month["net_cash_flow"], "SAR", sources)
            )
            rows.append(
                row(f"forecast.{name}.month{index}.closing_cash", month["closing_cash"], "SAR", sources)
            )
    return rows


def expansion_rows(plan, results: dict, base_forecast: dict, ids: dict) -> list:
    """The plan amounts and the expansion close in each scenario."""
    rows = [
        row("expansion.capex", plan.capex, "SAR", plan.sources("capex")),
        row("expansion.monthly_cost", plan.monthly_cost, "SAR", plan.sources("monthly_cost")),
        row(
            "expansion.full_ramp_revenue",
            plan.full_ramp_revenue,
            "SAR",
            plan.sources("full_ramp_revenue"),
        ),
        row("expansion.ramp_months", plan.ramp_months, "count", plan.sources("ramp_months")),
        row("expansion.policy_buffer", plan.policy_buffer, "SAR", plan.sources("policy_buffer")),
    ]
    plan_ids = [plan.source_ids[field] for _, field in expansion_math.REQUIRED_KINDS]
    for name in SCENARIOS:
        result = results[name]
        sources = (
            ids["cash"]
            + ids["receivables"]
            + ids["costs"]
            + [f"forecast_assumptions.scenarios.{name}"]
            + plan_ids
        )
        for month in result.monthly:
            rows.append(
                row(
                    f"expansion.{name}.month{month.month_index}.closing_cash",
                    month.closing_cash,
                    "SAR",
                    sources,
                )
            )
        rows.append(row(f"expansion.{name}.closing_cash", result.closing_cash, "SAR", sources))
        rows.append(row(f"expansion.{name}.minimum_cash", result.minimum_cash, "SAR", sources))
        rows.append(row(f"expansion.{name}.headroom", result.headroom, "SAR", sources))
    return rows


def catalogue(dataset: dict, request: dict) -> dict:
    """Build every figure row plus the expansion reading, in a fixed order."""
    ids = record_ids(dataset)
    cash = verification.recompute("cash_position", dataset)
    margin = verification.recompute("margin", dataset)
    recv = verification.recompute("receivables", dataset)
    pay = verification.recompute("payables", dataset)
    risk = verification.recompute("risk", dataset)
    forecast = verification.recompute("forecast", dataset)
    plan = expansion_math.load_plan(request)
    results = expansion_math.apply_all(plan, forecast)
    rows = (
        cash_rows(cash, ids)
        + margin_rows(margin, ids)
        + book_rows(recv, pay, risk, ids, dataset)
        + forecast_rows(forecast, ids)
        + expansion_rows(plan, results, forecast, ids)
    )
    keys = [entry["key"] for entry in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("the figure catalogue repeats a key")
    return {
        "figures": rows,
        "expansion": expansion_math.summarise(results),
        "results": results,
        "plan": plan,
        "blocks": {
            "cash": cash,
            "margin": margin,
            "receivables": recv,
            "payables": pay,
            "risk": risk,
            "forecast": forecast,
        },
        "ids": ids,
    }


def by_key(rows) -> dict:
    """Index figure rows by key."""
    return {str(entry["key"]): entry for entry in rows}


def independent_values() -> dict:
    """The independent recomputation of every key, from the raw json."""
    return independent.figures()
