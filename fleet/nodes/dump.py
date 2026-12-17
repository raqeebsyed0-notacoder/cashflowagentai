"""Deterministic recomputation for one financial area of the sample dataset.

The CFO fleet's specialist nodes and its verification nodes both call this
script, so a figure a specialist reports and the figure verification checks come
from the same pure Python code path. No model is in the arithmetic.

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
src/demo/samples/financials/sample_company.json, through
``cashflow.verification.recompute``, which is also the function the verification
layer compares against. Output is JSON on stdout with Decimal values as strings
and dates as ISO 8601, so it is byte stable across runs. Exit 1 on an unknown
area or a missing dataset field.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from cashflow import verification  # noqa: E402

AREAS = verification.AREAS


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in AREAS:
        print(f"usage: python3 fleet/nodes/dump.py <{'|'.join(AREAS)}>", file=sys.stderr)
        return 1
    try:
        report = verification.recompute(argv[1])
    except (KeyError, ValueError) as exc:
        print(f"cannot recompute {argv[1]}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
