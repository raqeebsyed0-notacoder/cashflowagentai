"""Deterministic recomputation for one financial area of the sample dataset.

The CFO fleet's specialist nodes and its verification node both call this
script, so a figure a specialist reports and the figure verification checks
come from the same pure Python code path. No model is in the arithmetic.

Usage
    PYTHONPATH=src python3 fleet/nodes/dump.py <area>

Areas
    cash_position  cash, inflows, outflows, coverage ratio, months covered
    receivables    receivables total, aging buckets, overdue share
    payables       payables schedule with priority score and level
    margin         revenue, gross margin, operating profit, break even
    risk           five risk signals with severity and evidence ids
    forecast       conservative, expected and optimistic scenarios

Every figure comes from the labelled sample dataset at
src/demo/samples/financials/sample_company.json. Output is JSON on stdout with
Decimal values as strings and dates as ISO 8601, so it is byte stable across
runs. Exit 1 on an unknown area or a missing dataset field.
"""
from __future__ import annotations

import dataclasses
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from cashflow.analysis import dataset as dataset_module  # noqa: E402  (re-exported function, see importlib below)

# The package __init__ re-exports a function per area, which shadows the same
# named submodule on attribute access, so the area modules are imported by path.
import importlib  # noqa: E402

cash_position_module = importlib.import_module("cashflow.analysis.cash_position")
cost_margin_module = importlib.import_module("cashflow.analysis.cost_margin")
forecast_module = importlib.import_module("cashflow.analysis.forecast")
payables_module = importlib.import_module("cashflow.analysis.payables")
risk_module = importlib.import_module("cashflow.analysis.risk")
dataset_module = importlib.import_module("cashflow.analysis.dataset")

AREAS = ("cash_position", "receivables", "payables", "margin", "risk", "forecast")


def encode(value: object) -> object:
    """JSON safe form: dataclasses as dicts, Decimal as str, date as ISO."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field: encode(getattr(value, field)) for field in value.__dataclass_fields__}
    if isinstance(value, (list, tuple)):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        return {key: encode(item) for key, item in value.items()}
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def receivables_report(dataset: dict) -> dict:
    """Receivable aging computed here in plain Python from the sample records."""
    as_of = dataset_module.as_of_date(dataset)
    buckets = {"current": Decimal("0"), "overdue_1_30": Decimal("0"),
               "overdue_31_60": Decimal("0"), "overdue_61_plus": Decimal("0")}
    lines = []
    total = Decimal("0")
    overdue_total = Decimal("0")
    for record in dataset["receivables"]:
        amount = dataset_module.money(record["amount"])
        due = date.fromisoformat(record["due_date"])
        days_overdue = (as_of - due).days
        if days_overdue <= 0:
            bucket = "current"
        elif days_overdue <= 30:
            bucket = "overdue_1_30"
        elif days_overdue <= 60:
            bucket = "overdue_31_60"
        else:
            bucket = "overdue_61_plus"
        buckets[bucket] += amount
        total += amount
        if days_overdue > 0:
            overdue_total += amount
        lines.append({
            "id": record["id"],
            "client": record.get("client", ""),
            "amount": amount,
            "due_date": due,
            "days_overdue": days_overdue,
            "bucket": bucket,
            "sample_label": record.get("label", ""),
        })
    share = (overdue_total / total) if total else Decimal("0")
    return {
        "as_of": as_of,
        "currency": dataset.get("currency", ""),
        "total": total,
        "overdue_total": overdue_total,
        "overdue_share": share.quantize(Decimal("0.0001")),
        "buckets": buckets,
        "records": lines,
    }


def area_report(area: str, dataset: dict) -> dict:
    if area == "cash_position":
        return encode(cash_position_module.cash_position(dataset))
    if area == "receivables":
        return encode(receivables_report(dataset))
    if area == "payables":
        return {"lines": encode(payables_module.payables_schedule(dataset))}
    if area == "margin":
        return encode(cost_margin_module.margin_report(dataset))
    if area == "risk":
        return encode(risk_module.risk_summary(dataset))
    if area == "forecast":
        return encode(forecast_module.forecast_scenarios(dataset))
    raise SystemExit(f"unknown area {area!r}; expected one of {', '.join(AREAS)}")


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in AREAS:
        print(f"usage: python3 fleet/nodes/dump.py <{'|'.join(AREAS)}>", file=sys.stderr)
        return 1
    dataset = dataset_module.load_sample_dataset()
    report = area_report(argv[1], dataset)
    if isinstance(report, dict):
        report = {"area": argv[1], "dataset_label": dataset.get("label", ""), **report}
    print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
