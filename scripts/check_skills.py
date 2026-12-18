#!/usr/bin/env python3
"""check_skills.py: one command that guards the ten CFO fleet skills.

This is the repository level entry point named by the lane L12 verify step. It
runs the three checks that live beside the skills, in order, and lets each one
print its own output, so a reviewer reads the checks that actually ran instead
of a summary that claims they did.

Checks
------
1. schema    skills/cfo/scripts/validate_skills.py, judged against the
             frontmatter schema recorded in docs/hermes-surface.md section 5.
2. roles     skills/cfo/scripts/check_readme_role_mapping.py, one skill per
             README role, each stating that role's README responsibility.
3. approval  skills/cfo/scripts/check_operations_approval.py, the Operations
             skill carrying the after approval constraint in its own text.

Exit status
-----------
0   ten role directories were found and all three checks passed
1   the role count is not ten, a check script is missing, or a check failed
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills" / "cfo"
EXPECTED_ROLES = 10

CHECKS = (
    ("schema", SKILLS / "scripts" / "validate_skills.py"),
    ("roles", SKILLS / "scripts" / "check_readme_role_mapping.py"),
    ("approval", SKILLS / "scripts" / "check_operations_approval.py"),
)


def role_dirs():
    """Return the role directories under skills/cfo that hold a SKILL.md."""
    return sorted(
        path
        for path in SKILLS.iterdir()
        if path.is_dir() and (path / "SKILL.md").is_file()
    )


def run_check(label, script):
    """Run one check script from the repository root and report its verdict."""
    if not script.is_file():
        print("FAIL: missing check script {} ({})".format(script.relative_to(ROOT), label))
        return False
    print("== {}: {}".format(label, script.relative_to(ROOT)))
    result = subprocess.run([sys.executable, str(script)], cwd=str(ROOT))
    if result.returncode != 0:
        print("FAIL: {} check exited {}".format(label, result.returncode))
        return False
    print("PASS: {} check exited 0".format(label))
    return True


def main():
    dirs = role_dirs()
    print("== count: {} role directories with a SKILL.md under skills/cfo".format(len(dirs)))
    ok = len(dirs) == EXPECTED_ROLES
    if ok:
        print("PASS: expected {} roles found".format(EXPECTED_ROLES))
    else:
        print("FAIL: expected {} roles, found {}".format(EXPECTED_ROLES, len(dirs)))
    for label, script in CHECKS:
        passed = run_check(label, script)
        ok = passed and ok
    verdict = "all {} checks passed".format(len(CHECKS)) if ok else "one or more checks failed"
    print("== verdict: {}".format(verdict))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
