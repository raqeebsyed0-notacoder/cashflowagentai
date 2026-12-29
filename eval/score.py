"""Score a Qafloor eval run against eval/scenarios.json.

The runner manifest carries one result per scenario: the answer the agent
returned, the wall-clock seconds the harness measured, the model cost in USD
from the provider usage ledger, and optional token counts. This script compares
the answer with the engine-computed expected block, then reports accuracy,
time per task and cost per task.

Usage
  python3 eval/score.py --submissions path/to/submissions.json
  python3 eval/score.py --self-test

The self-test builds a submission from the expected values and scores it. It
checks the scorer, not a model. It is labeled self_test in the report.

Exit codes
  0  report written (use --fail-under to fail on low accuracy)
  1  bad input or --fail-under not met
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "eval"))

import runner  # noqa: E402

MONEY_TOLERANCE = Decimal("0.01")
RATIO_TOLERANCE = Decimal("0.01")
RUNWAY_TOLERANCE = Decimal("0.01")


def as_decimal(value) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def close(left, right, tolerance: Decimal) -> bool:
    a = as_decimal(left)
    b = as_decimal(right)
    if a is None or b is None:
        return left == right
    return abs(a - b) <= tolerance


def require_keys(answer: dict, keys: list[str]) -> list[str]:
    if not isinstance(answer, dict):
        return ["answer is not an object"]
    return [f"missing {key}" for key in keys if key not in answer]


def score_cash_position(answer: dict, expected: dict) -> tuple[bool, list[str]]:
    keys = [
        "available_cash",
        "expected_inflows",
        "due_outflows",
        "net_position",
        "coverage_ratio",
        "monthly_operating_outflow",
        "months_covered",
    ]
    problems = require_keys(answer, keys)
    if problems:
        return False, problems
    for key in keys:
        if not close(answer[key], expected[key], MONEY_TOLERANCE):
            problems.append(
                f"{key}: answer {answer[key]!r} != expected {expected[key]!r}"
            )
    return not problems, problems


def score_runway(answer: dict, expected: dict) -> tuple[bool, list[str]]:
    problems = require_keys(answer, ["months_covered"])
    if problems:
        return False, problems
    if not close(answer["months_covered"], expected["months_covered"], RUNWAY_TOLERANCE):
        problems.append(
            "months_covered: "
            f"answer {answer['months_covered']!r} != expected {expected['months_covered']!r}"
        )
    return not problems, problems


def score_risk_flag(answer: dict, expected: dict) -> tuple[bool, list[str]]:
    problems = require_keys(answer, ["max_severity", "highest_code"])
    if problems:
        return False, problems
    if answer["max_severity"] != expected["max_severity"]:
        problems.append(
            f"max_severity: answer {answer['max_severity']!r} != "
            f"expected {expected['max_severity']!r}"
        )
    if str(answer["highest_code"]) != str(expected["highest_code"]):
        problems.append(
            f"highest_code: answer {answer['highest_code']!r} != "
            f"expected {expected['highest_code']!r}"
        )
    return not problems, problems


def score_decision(answer: dict, expected: dict) -> tuple[bool, list[str]]:
    problems = require_keys(answer, ["required"])
    if problems:
        return False, problems
    if bool(answer["required"]) != bool(expected["required"]):
        problems.append(
            f"required: answer {answer['required']!r} != expected {expected['required']!r}"
        )
        return False, problems

    if not expected["required"]:
        if answer.get("decision_deadline") not in (None, ""):
            problems.append(
                "decision_deadline: expected null, got "
                f"{answer.get('decision_deadline')!r}"
            )
        return not problems, problems

    for key in ("action_id", "decision_deadline", "effective_date"):
        if str(answer.get(key)) != str(expected.get(key)):
            problems.append(
                f"{key}: answer {answer.get(key)!r} != expected {expected.get(key)!r}"
            )
    if expected.get("cost") not in (None, "0.00"):
        if not close(answer.get("cost"), expected["cost"], MONEY_TOLERANCE):
            problems.append(
                f"cost: answer {answer.get('cost')!r} != expected {expected['cost']!r}"
            )
    if expected.get("receipt") is not None and answer.get("receipt") is not None:
        if not close(answer["receipt"], expected["receipt"], MONEY_TOLERANCE):
            problems.append(
                f"receipt: answer {answer['receipt']!r} != expected {expected['receipt']!r}"
            )
    return not problems, problems


FIELD_SCORERS = {
    "cash_position": score_cash_position,
    "runway_months": score_runway,
    "risk_flag": score_risk_flag,
    "decision_approval_point": score_decision,
}


def score_result(scenario: dict, result: dict) -> dict:
    answer = result.get("answer", {})
    field_results = {}
    for field, scorer in FIELD_SCORERS.items():
        expected = scenario["expected"][field]
        if not isinstance(answer, dict) or field not in answer:
            field_results[field] = {
                "pass": False,
                "problems": [f"missing {field}"],
            }
            continue
        passed, problems = scorer(answer[field], expected)
        field_results[field] = {"pass": passed, "problems": problems}
    scenario_pass = all(item["pass"] for item in field_results.values())
    return {
        "scenario_id": scenario["id"],
        "scenario_pass": scenario_pass,
        "fields": field_results,
        "elapsed_seconds": result.get("elapsed_seconds"),
        "cost_usd": result.get("cost_usd"),
        "tokens": result.get("tokens"),
    }


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * pct
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def summarize(
    results: list[dict], budget: float, total_scenarios: int
) -> dict:
    field_passes = sum(
        1
        for result in results
        for field in FIELD_SCORERS
        if result["fields"][field]["pass"]
    )
    # The denominator is the full set, so a missing scenario counts as a loss.
    field_total = total_scenarios * len(FIELD_SCORERS)
    scenario_passes = sum(1 for result in results if result["scenario_pass"])

    times = [
        float(result["elapsed_seconds"])
        for result in results
        if result.get("elapsed_seconds") is not None
    ]
    costs = [
        float(result["cost_usd"])
        for result in results
        if result.get("cost_usd") is not None
    ]
    correct = [result for result in results if result["scenario_pass"]]

    return {
        "scenarios": total_scenarios,
        "scored_scenarios": len(results),
        "field_passes": field_passes,
        "field_total": field_total,
        "field_accuracy": round(field_passes / field_total, 6) if field_total else 0.0,
        "scenario_passes": scenario_passes,
        "scenario_accuracy": round(
            scenario_passes / total_scenarios, 6
        )
        if total_scenarios
        else 0.0,
        "time": {
            "measured": len(times),
            "missing": len(results) - len(times),
            "mean_seconds": round(statistics.mean(times), 3) if times else None,
            "median_seconds": round(statistics.median(times), 3) if times else None,
            "p90_seconds": round(percentile(times, 0.90), 3) if times else None,
            "max_seconds": round(max(times), 3) if times else None,
            "over_budget": sum(1 for value in times if value > budget),
            "budget_seconds": budget,
        },
        "cost": {
            "measured": len(costs),
            "missing": len(results) - len(costs),
            "total_usd": round(sum(costs), 6) if costs else None,
            "mean_usd": round(statistics.mean(costs), 6) if costs else None,
            "median_usd": round(statistics.median(costs), 6) if costs else None,
            "cost_per_correct_task_usd": round(
                sum(costs) / len(correct), 6
            )
            if costs and correct
            else None,
        },
    }


def load_submissions(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or "results" not in payload:
        raise ValueError("submissions must be an object with a results object")
    return payload


def build_self_test(scenarios: list[dict]) -> dict:
    return {
        "model": "self-test (not a model result)",
        "self_test": True,
        "results": {
            scenario["id"]: {
                "answer": scenario["expected"],
                "elapsed_seconds": 0.0,
                "cost_usd": 0.0,
                "tokens": {"input": 0, "output": 0},
            }
            for scenario in scenarios
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submissions")
    parser.add_argument("--scenarios", default=str(REPO_ROOT / "eval" / "scenarios.json"))
    parser.add_argument("--report", default=str(REPO_ROOT / "eval" / "report.json"))
    parser.add_argument("--budget-seconds", type=float, default=120.0)
    parser.add_argument("--fail-under", type=float, default=0.0)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    scenarios = json.loads(Path(args.scenarios).read_text(encoding="utf-8"))
    if args.self_test:
        payload = build_self_test(scenarios)
        self_test = True
    else:
        if not args.submissions:
            parser.error("--submissions is required unless --self-test is used")
        payload = load_submissions(Path(args.submissions))
        self_test = bool(payload.get("self_test", False))

    results = []
    missing = []
    for scenario in scenarios:
        result = payload.get("results", {}).get(scenario["id"])
        if result is None:
            missing.append(scenario["id"])
            continue
        results.append(score_result(scenario, result))

    summary = summarize(results, args.budget_seconds, len(scenarios))
    summary["self_test"] = self_test
    summary["missing_results"] = missing
    summary["model"] = payload.get("model")
    summary["run_at"] = payload.get("run_at")
    summary["per_scenario"] = results

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    print(f"scenarios scored: {len(results)} of {len(scenarios)}")
    if missing:
        print(f"missing results: {', '.join(missing)}")
    print(
        "field accuracy: "
        f"{summary['field_accuracy']:.2%} "
        f"({summary['field_passes']}/{summary['field_total']})"
    )
    print(
        "scenario accuracy: "
        f"{summary['scenario_accuracy']:.2%} "
        f"({summary['scenario_passes']}/{summary['scenarios']})"
    )
    time_block = summary["time"]
    print(
        "time per task: "
        f"mean {time_block['mean_seconds']}s, "
        f"median {time_block['median_seconds']}s, "
        f"p90 {time_block['p90_seconds']}s, "
        f"over {args.budget_seconds:g}s budget {time_block['over_budget']}"
    )
    cost_block = summary["cost"]
    print(
        "cost per task: "
        f"mean {cost_block['mean_usd']} USD, "
        f"total {cost_block['total_usd']} USD, "
        f"per correct task {cost_block['cost_per_correct_task_usd']} USD"
    )
    if self_test:
        print("SELF-TEST: this report is the scorer checking itself, not a model result.")

    if args.fail_under and summary["scenario_accuracy"] < args.fail_under:
        print(
            f"FAIL: scenario accuracy {summary['scenario_accuracy']:.2%} "
            f"is below --fail-under {args.fail_under:.2%}"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())