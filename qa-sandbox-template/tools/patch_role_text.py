#!/usr/bin/env python3
"""Finish the sandbox correction: no leftover sample/repository/terminal wording."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "skills" / "cfo"

RULES = [
    (r"The sample\s+company and its records are labelled customer data",
     "The customer's company and its records are labelled customer data"),
    (r"for the sample\s+business", "for the customer's business"),
    (r"same sample\s+business", "same customer business"),
    (r"same sample\s+period", "same customer period"),
    (r"The sample\s+company", "The customer's company"),
    (r"sample company", "customer company"),
    (r"\bsample\b", "customer"),
]


def main() -> int:
    failures = 0
    for path in sorted(ROOT.glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        original = text
        for pattern, replacement in RULES:
            text = re.sub(pattern, replacement, text, flags=re.I)
        if text != original:
            path.write_text(text, encoding="utf-8")
            print(f"corrected {path.parent.name}")
        else:
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
