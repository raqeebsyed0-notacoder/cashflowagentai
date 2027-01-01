#!/usr/bin/env python3
"""Second pass: finish the sandbox correction where line breaks hid it.

Like patch_skills.py this tool patches a COPY. Pass --root with the folder of
cfo-* skills to patch; without it the tool refuses to run, so it cannot touch
the repository's skills/cfo tree by accident. build_team.py calls these passes
on the copy it just made.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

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


def patch_tree(root: Path) -> list[str]:
    """Apply the second-pass corrections under root. Returns the names patched."""
    root = root.resolve()
    patched = []
    for path in sorted(root.glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        original = text
        for pattern, replacement in RULES:
            text = re.sub(pattern, replacement, text)
        if text != original:
            path.write_text(text, encoding="utf-8")
            patched.append(path.parent.name)
    return patched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True,
                        help="folder of cfo-* skills to patch in place (a copy, never the repo source)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    patched = patch_tree(root)
    print(f"patched {len(patched)} skill(s) under {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())