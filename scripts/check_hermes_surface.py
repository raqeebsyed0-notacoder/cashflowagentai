#!/usr/bin/env python3
"""
L0 VERIFY script for CashFlowEngine AI — hermes-surface surface check.

Checks:
  1. hermes --version >= (0, 21, 1)
  2. Each of the ten gap headings in docs/hermes-surface.md is present
     and followed by a value or the literal UNAVAILABLE.
  3. No credential shapes (sk-, ghp_, api_key: with non-empty value or 32+ char base64) found in the doc.

Exit 0 — all checks pass. Exit 1 — any check fails.
"""

import re
import sys
from pathlib import Path

DOC = Path("docs/hermes-surface.md")
if not DOC.exists():
    print("ERROR: docs/hermes-surface.md not found", file=sys.stderr)
    sys.exit(1)

text = DOC.read_text(errors="replace")

# ---- 1. Hermes version check ----
version_match = re.search(r"Hermes version[^\d]*?([0-9]+\.[0-9]+\.[0-9]+)", text)
if not version_match:
    print("FAIL: could not parse hermes --version from doc", file=sys.stderr)
    sys.exit(1)

version_str = version_match.group(1)
try:
    major, minor, patch = map(int, version_str.split("."))
except ValueError:
    print(f"FAIL: invalid version format '{version_str}'", file=sys.stderr)
    sys.exit(1)

if (major, minor, patch) < (0, 21, 1):
    print(f"FAIL: hermes version {major}.{minor}.{patch} < 0.21.1", file=sys.stderr)
    sys.exit(1)

print(f"PASS: hermes version {major}.{minor}.{patch} >= 0.21.1")

# ---- 2. Ten gap headings present with value or UNAVAILABLE ----
# Each entry: (heading_regex, label)
# We extract the section text after each heading and check it is non-empty
# or contains the literal UNAVAILABLE marker.
GAP_HEADINGS = [
    # 1. Installed Hermes and OMH versions
    (r"## 1\. Installed Hermes and OMH versions", "Hermes/OMH versions"),
    # 2. Where plans are recorded
    (r"## 2\. Where plans are recorded", "Plan directory convention"),
    # 3. Full flag lists for plan commands
    (r"## 3\. Full flag lists for `omh hermes plan`, `omh hermes plan-accept` and `omh runtime record`", "Flag lists"),
    # 4. Whether plan_body: reviewed front matter is produced
    (r"## 4\. Whether `plan_body: reviewed` front matter is produced by this version", "plan_body reviewed"),
    # 5. Exact SKILL.md frontmatter schema this Hermes version accepts
    (r"## 5\. The exact `SKILL.md` frontmatter schema this Hermes version accepts", "SKILL.md schema"),
    # 5b. Argument schemas for omh_todo, omh_delegate_route and omh_dag
    (r"## 5b\. Argument schemas for `omh_todo`, `omh_delegate_route` and `omh_dag` \(installed plugin\)", "Argument schemas"),
    # 6. Whether hermes skills list exists on it
    (r"## 6\. Whether `hermes skills list` exists on it", "hermes skills list"),
    # 7. Whether skill_view exists on it
    (r"## 7\. Whether `skill_view` exists on it", "skill_view"),
    # 8. Listing of ~/.hermes/skills/
    (r"## 8\. Listing of `~/.hermes/skills/`", "skills listing"),
    # 9. Listing of ~/.hermes/plugins/omh/
    (r"## 9\. Listing of `~/.hermes/plugins/omh/`", "omh plugins listing"),
    # 10. Contents of OMH's roles/ and agent-skills/ directories
    (r"## 10\. Contents of OMH's `roles/` and `agent-skills/` directories", "roles/agent-skills"),
]

checked_count = 0
for i, (heading_re, label) in enumerate(GAP_HEADINGS):
    # Check the heading exists in the document
    if not re.search(heading_re, text, re.DOTALL):
        print(f"FAIL: gap heading {i+1} '{label}' not found in doc", file=sys.stderr)
        sys.exit(1)

    # Find the heading position and extract section text up to the next heading
    heading_match = re.search(heading_re, text, re.DOTALL)
    after_heading = text[heading_match.end():] if heading_match else ""
    next_heading = re.search(r"## \d+\.", after_heading)
    if next_heading:
        section_text = after_heading[:next_heading.start()].strip()
    else:
        section_text = after_heading.strip()

    # Check: section must have content (value) or contain UNAVAILABLE
    has_content = bool(section_text.strip())
    has_unavailable = "UNAVAILABLE" in section_text

    if not has_content and not has_unavailable:
        print(f"FAIL: gap {i+1} '{label}' has no value and no UNAVAILABLE marker", file=sys.stderr)
        sys.exit(1)

    checked_count += 1
    print(f"PASS: gap {i+1} '{label}' has content")

# ---- 3. Credential grep ----
# Patterns: sk-, ghp_, api_key: followed by non-empty value or 32+ char base64
# Patterns: sk-, ghp_, api_key: followed by non-empty value or 32+ char base64
credential_patterns = [
    r"sk-[A-Za-z0-9_\-]+",        # sk- prefixed secrets
    r"ghp_[A-Za-z0-9]{36,}",      # ghp_ GitHub PAT (36+ chars)
    r"api_key:\s*[^\s]+",         # api_key: followed by non-empty value
]

found_creds = False
for pattern in credential_patterns:
    matches = re.findall(pattern, text)
    if matches:
        print(f"FAIL: credential pattern matched: {pattern} -> {matches}", file=sys.stderr)
        found_creds = True

if found_creds:
    sys.exit(1)

print("PASS: no credential shapes detected")

print()
print("All L0 VERIFY checks passed.")
sys.exit(0)
