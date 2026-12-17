#!/usr/bin/env python3
"""Assert each skill states the responsibility of its row in README.md.

The plan's L12 stop condition is that a reviewer can confirm each role's
responsibility matches its README row. That comparison is mechanical at the
sentence level, so it is checked here rather than left to a reading: if a role
is renamed, re-scoped or dropped on one side only, this exits 1.

Checks:
  1. The README table under `## Specialist agent roles` lists a role for every
     skill directory and every skill directory has a README row.
  2. The README responsibility sentence for that role appears, word for word
     after normalisation, in the skill's `## Responsibility` section.

Exit status
-----------
0   ten roles in README, ten skills, every responsibility sentence present
1   a role is missing on either side or a responsibility sentence does not
    appear in its skill
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# README role label -> skill directory name. The label is the bolded cell text.
ROLE_TO_SKILL = {
    "CFO Lead / Orchestrator": "cfo-lead",
    "Financial Analyst": "cfo-financial-analyst",
    "Cash Flow Analyst": "cfo-cash-flow-analyst",
    "Receivables Agent": "cfo-receivables",
    "Payables Agent": "cfo-payables",
    "Risk Analyst": "cfo-risk-analyst",
    "Forecasting Agent": "cfo-forecasting",
    "Financial Strategy Agent": "cfo-financial-strategy",
    "Verification Agent": "cfo-verification",
    "Operations Agent": "cfo-operations",
}

ROW_RE = re.compile(r"^\|\s*\*\*(?P<role>[^*]+)\*\*\s*\|\s*(?P<duty>[^|]+)\|\s*$")


def normalise(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def readme_rows(readme: Path) -> dict[str, str]:
    rows: dict[str, str] = {}
    in_table = False
    for line in readme.read_text(encoding="utf-8").splitlines():
        if line.startswith("## Specialist agent roles"):
            in_table = True
            continue
        if in_table and line.startswith("## "):
            break
        if not in_table:
            continue
        match = ROW_RE.match(line.strip())
        if match:
            rows[match.group("role").strip()] = match.group("duty").strip()
    return rows


def responsibility_section(skill_md: Path) -> str:
    text = skill_md.read_text(encoding="utf-8")
    match = re.search(
        r"^## Responsibility\s*$(.*?)^## ", text, re.MULTILINE | re.DOTALL
    )
    if not match:
        return ""
    return match.group(1)


def main() -> int:
    root = Path(__file__).resolve().parents[3]
    readme = root / "README.md"
    skills_root = root / "skills" / "cfo"
    if not readme.is_file():
        print("FAIL: missing " + str(readme), file=sys.stderr)
        return 1

    rows = readme_rows(readme)
    problems: list[str] = []

    if set(rows) != set(ROLE_TO_SKILL):
        missing = sorted(set(ROLE_TO_SKILL) - set(rows))
        extra = sorted(set(rows) - set(ROLE_TO_SKILL))
        if missing:
            problems.append("README does not list: " + ", ".join(missing))
        if extra:
            problems.append("README lists unmapped roles: " + ", ".join(extra))

    dirs = {
        path.name
        for path in skills_root.iterdir()
        if path.is_dir() and (path / "SKILL.md").is_file()
    }
    expected = set(ROLE_TO_SKILL.values())
    if dirs != expected:
        if expected - dirs:
            problems.append("missing skill directories: " + ", ".join(sorted(expected - dirs)))
        if dirs - expected:
            problems.append("extra skill directories: " + ", ".join(sorted(dirs - expected)))

    checked = 0
    for role, duty in sorted(rows.items()):
        skill_name = ROLE_TO_SKILL.get(role)
        if not skill_name:
            continue
        skill_md = skills_root / skill_name / "SKILL.md"
        if not skill_md.is_file():
            problems.append("missing {}".format(skill_md.relative_to(root)))
            continue
        section = responsibility_section(skill_md)
        if not section:
            problems.append("no Responsibility section in " + skill_name)
            continue
        if normalise(duty) not in normalise(section):
            problems.append(
                "{} does not state its README row: {!r}".format(skill_name, duty)
            )
            continue
        checked += 1
        print("PASS: {} states its README responsibility".format(skill_name))

    if problems:
        for problem in problems:
            print("FAIL: " + problem, file=sys.stderr)
        return 1

    print(
        "{} README roles, {} skills, {} responsibility sentences matched".format(
            len(rows), len(dirs), checked
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
