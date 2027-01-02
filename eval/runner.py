"""Compute the Qafloor eval expected values with the existing CashFlow engine.

The runner is the harness behind ``eval/scenarios.json``. It reads one scenario
input, builds the labelled dataset the engine expects, and calls the engine's
own functions. No number in this file is typed by hand: every expected value
is the return value of a CashFlow engine function.

Areas
  cash_position              cashflow.analysis.cash_position.cash_position
  runway_months              cashflow.analysis.cash_position.cash_position
                             plus cashflow.timeline.build_timeline (90 day)
  risk_flag                  cashflow.analysis.risk.risk_summary
  decision_approval_point    cashflow.timeline.build_timeline and
                             cashflow.timeline.early_collection

Usage
  python3 eval/runner.py QF-001
  python3 eval/runner.py QF-001 cash_position
  python3 eval/runner.py --all
  python3 eval/runner.py --self-check

From the repository root:
  PYTHONPATH=src python3 eval/runner.py QF-001
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from cashflow import verification
from cashflow.analysis.cash_position import cash_position  # noqa: E402
from cashflow.analysis.risk import risk_summary  # noqa: E402
from cashflow.timeline import (  # noqa: E402
    CashEvent,
    build_timeline,
)

TIMELINE_HORIZON_DAYS = 90
CASH_HORIZON_DAYS = 30


def jsonable(value):
    """JSON safe: Decimal as string, date as ISO, tuple as list, dataclass as dict."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, tuple):
        return [jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [jsonable(item) for item in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {item.name: jsonable(getattr(value, item.name)) for item in dataclasses.fields(value)}
    return value


def fils(amount) -> int:
    """Money string or Decimal to integer fils, half up."""
    return int(
        (Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )


def load_scenario(scenarios: list[dict], scenario_id: str) -> dict:
    for scenario in scenarios:
        if scenario["id"] == scenario_id:
            return scenario
    raise SystemExit(f"unknown scenario {scenario_id!r}")


def build_dataset(scenario: dict) -> dict:
    """Map the eval input onto the engine's labelled dataset shape."""
    inp = scenario["input"]
    cash_accounts = [
        {
            "id": "CASH-001",
            "label": f"SAMPLE eval cash {scenario['id']}",
            "sample": True,
            "balance": str(inp["cash_balance"]),
        }
    ]
    receivables = [
        {
            "id": row["id"],
            "label": f"SAMPLE eval receivable {row['id']}",
            "sample": True,
            "client": row["client"],
            "amount": str(row["amount"]),
            "due_date": row["due_date"],
        }
        for row in inp["receivables"]
    ]
    payables = [
        {
            "id": row["id"],
            "label": f"SAMPLE eval payable {row['id']}",
            "sample": True,
            "supplier": row["supplier"],
            "category": row["category"],
            "amount": str(row["amount"]),
            "due_date": row["due_date"],
        }
        for row in inp["payables"]
    ]
    costs = {
        "label": f"SAMPLE eval costs {scenario['id']}",
        "sample": True,
        "monthly_revenue": str(inp["costs"]["monthly_revenue"]),
        "cost_of_sales": str(inp["costs"]["cost_of_sales"]),
        "operating_expenses": str(inp["costs"]["operating_expenses"]),
    }
    invoices = [
        {
            "invoice_id": row["invoice_id"],
            "receivable_id": row["receivable_id"],
            "total": str(row["total"]),
            "due_date": row["due_date"],
            "line_items": [str(item) for item in row.get("line_items") or []],
            "proposed_early_payment_date": row.get("proposed_early_payment_date"),
        }
        for row in inp.get("invoices", [])
    ]
    return {
        "label": f"SAMPLE eval scenario {scenario['id']}",
        "sample": True,
        "currency": inp.get("currency", "SAR"),
        "as_of": inp["as_of"],
        "cash_accounts": cash_accounts,
        "receivables": receivables,
        "payables": payables,
        "costs": costs,
        "invoices": invoices,
    }


def dated_timeline(
    scenario: dict,
    start: date,
    *,
    invoice_id: str | None = None,
    shift_days: int = 0,
    pay_day: int | None = None,
    discount_fils: int = 0,
):
    """Dated timeline from receivables and payables.

    One receivable can be moved (``shift_days``), paid early (``pay_day``) or
    paid early at a discount (``discount_fils``). The invoice is metadata on
    that receivable, so the receipt is never counted twice.
    """
    inp = scenario["input"]
    opening = fils(inp["cash_balance"])
    events = []
    for row in inp["receivables"]:
        due = date.fromisoformat(row["due_date"])
        amount = Decimal(str(row["amount"]))
        if row.get("invoice_id") == invoice_id:
            due = due + timedelta(days=shift_days)
            if pay_day is not None:
                due = start + timedelta(days=pay_day)
                amount = Decimal(str(row["amount"])) - Decimal(discount_fils) / 100
        events.append(
            CashEvent(
                day=(due - start).days,
                amount_fils=fils(amount),
                label=f"Receivable {row['id']}",
                source_id=row["id"],
            )
        )
    for row in inp["payables"]:
        events.append(
            CashEvent(
                day=(date.fromisoformat(row["due_date"]) - start).days,
                amount_fils=-fils(row["amount"]),
                label=f"Payable {row['id']}",
                source_id=row["id"],
            )
        )
    return build_timeline(
        opening,
        events,
        invoices=[],
        horizon_days=TIMELINE_HORIZON_DAYS,
    )


def compute_decision(scenario: dict) -> dict:
    """Decision approval point from the dated timeline and the director cap.

    The figure is the engine's own decision block from
    ``cashflow.verification.decision_approval_point``, so the recorded expected
    value and the book tool's answer are produced by one code path.
    """
    return verification.decision_approval_point(build_dataset(scenario))


def timeline_low(timeline) -> Decimal:
    return (Decimal(timeline.lowest_fils) / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def compute_cash_position(scenario: dict) -> dict:
    dataset = build_dataset(scenario)
    position = cash_position(dataset, horizon_days=CASH_HORIZON_DAYS)
    return jsonable(position)


def compute_runway_months(scenario: dict) -> dict:
    dataset = build_dataset(scenario)
    position = cash_position(dataset, horizon_days=CASH_HORIZON_DAYS)
    start = date.fromisoformat(scenario["input"]["as_of"])
    timeline = dated_timeline(scenario, start)
    return {
        "months_covered": str(position.months_covered),
        "basis": (
            "available cash divided by monthly operating outflow "
            "(cost of sales plus operating expenses), "
            f"{CASH_HORIZON_DAYS} day cash horizon"
        ),
        "engine": "cashflow.analysis.cash_position.cash_position().months_covered",
        "projected_low_point": str(timeline_low(timeline)),
        "projected_low_point_date": (
            start + timedelta(days=timeline.lowest_day)
        ).isoformat(),
        "projected_shortfall_date": (
            start + timedelta(days=timeline.first_negative_day)
        ).isoformat()
        if timeline.first_negative_day is not None
        else None,
        "horizon_days": TIMELINE_HORIZON_DAYS,
        "engine_timeline": "cashflow.timeline.build_timeline",
    }


def compute_risk_flag(scenario: dict) -> dict:
    dataset = build_dataset(scenario)
    summary = risk_summary(dataset)
    return jsonable(
        {
            "max_severity": summary.max_severity,
            "total_severity": summary.total_severity,
            "highest_code": summary.highest_code,
            "signals": [
                {
                    "code": signal.code,
                    "severity": signal.severity,
                    "measure": str(signal.measure),
                    "evidence_ids": list(signal.evidence_ids),
                }
                for signal in summary.signals
            ],
        }
    )


def compute_expected(scenario: dict) -> dict:
    return {
        "cash_position": compute_cash_position(scenario),
        "runway_months": compute_runway_months(scenario),
        "risk_flag": compute_risk_flag(scenario),
        "decision_approval_point": compute_decision(scenario),
    }


def load_scenarios(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario_id", nargs="?")
    parser.add_argument(
        "field",
        nargs="?",
        choices=[
            "cash_position",
            "runway_months",
            "risk_flag",
            "decision_approval_point",
        ],
    )
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument(
        "--scenarios",
        default=str(REPO_ROOT / "eval" / "scenarios.json"),
    )
    args = parser.parse_args(argv)

    scenarios = load_scenarios(Path(args.scenarios))

    if args.self_check:
        failures = []
        for scenario in scenarios:
            expected = compute_expected(scenario)
            stored = scenario.get("expected", {})
            for field in (
                "cash_position",
                "runway_months",
                "risk_flag",
                "decision_approval_point",
            ):
                if field not in stored:
                    failures.append(f"{scenario['id']}: missing expected.{field}")
                    continue
                if jsonable(stored[field]) != jsonable(expected[field]):
                    failures.append(f"{scenario['id']}: {field} differs from engine")
        if failures:
            print("\n".join(failures))
            return 1
        print(f"PASS: {len(scenarios)} scenarios, every expected value equals the engine")
        return 0

    if args.all:
        for scenario in scenarios:
            print(f"=== {scenario['id']} ===")
            print(json.dumps(compute_expected(scenario), indent=2, sort_keys=True))
        return 0

    if not args.scenario_id:
        parser.error("scenario id or --all or --self-check is required")
    scenario = load_scenario(scenarios, args.scenario_id)
    if args.field:
        print(json.dumps(compute_expected(scenario)[args.field], indent=2, sort_keys=True))
    else:
        print(json.dumps(compute_expected(scenario), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())