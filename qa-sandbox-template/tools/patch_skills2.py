#!/usr/bin/env python3
"""Second pass: finish the sandbox correction where line breaks hid it."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "skills" / "cfo"

RULES = [
    (r"The sample\s+company and its records are labelled sample data; say so in the output.",
     "The customer's company and its records are the customer's data; say so in the output."),
    (r"Sample amounts are labelled sample wherever they appear.",
     "Customer amounts are labelled as the customer's data wherever they appear."),
    (r"for the sample\s+company", "for the customer's company"),
    (r"same sample\s+data", "same customer data"),
    (r"The repository already has an approval surface and a forward only workflow:\s*approved work moves through the engine's transitions and every transition is\s*written to the append only audit trail in `src/cashflow/audit.py`.",
     "Qafloor has an approval surface and a forward-only workflow: approved work\nmoves through Qafloor's transitions and every transition is written to the\nappend-only audit record."),
    (r"this repository and none is added by this role",
     "this sandbox and none is added by this role"),
    (r"`src/cashflow/discount\.py`; the cap is a rule of the prototype",
     "Qafloor's settlement calculator; the cap is a rule of the sandbox"),
    (r"Every evidence id must resolve to a real, labelled sample record\.",
     "Every evidence id must resolve to a real, labelled customer record."),
    (r"The repository rules in README: preserve the invoice workflow",
     "The Qafloor sandbox rules: preserve the invoice workflow"),
    (r"The prototype has no such integration", "The sandbox has no such integration"),
    (r"The prototype has no such integration and none may be\s*claimed.",
     "The sandbox has no such integration and none may be claimed."),
    (r"this repository and none is added", "this sandbox and none is added"),
]


def main() -> int:
    failures = 0
    for path in sorted(ROOT.glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        original = text
        for pattern, replacement in RULES:
            text = re.sub(pattern, replacement, text)
        if text != original:
            path.write_text(text, encoding="utf-8")
            print(f"corrected {path.parent.name}")
        else:
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())