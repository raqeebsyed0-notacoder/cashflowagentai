#!/usr/bin/env python3
"""Validate every CFO fleet SKILL.md against the schema recorded by lane L0.

The schema is not hardcoded here. It is read from `docs/hermes-surface.md`
section 5, the record L0 made by inspecting the installed Hermes version, so
this script judges against the surface that actually exists on this machine.

Checks per skill:
  1. Frontmatter is YAML delimited by `---`.
  2. Top-level keys are exactly the recorded set, with no missing and no unknown
     key.
  3. Nested keys under `metadata.hermes` are exactly the recorded set.
  4. `name` matches the directory name; `version` is a three part number;
     `description` is present, single line and at most 80 characters; `tags` is
     a non empty list of strings.
  5. The body carries the sections every role card must have: Role card,
     Responsibility, Allowed tools, Permission boundary.
  6. The file is plain ASCII with no em dash or en dash.

Exit status
-----------
0   every skill validates against the recorded schema
1   the schema could not be read, a skill failed a check, or no skill was found
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

FORBIDDEN_CHARS = {
    "\u2014": "em dash",
    "\u2013": "en dash",
}

REQUIRED_SECTIONS = (
    "Role card",
    "Responsibility",
    "Allowed tools",
    "Permission boundary",
)

REQUIRED_TOP = {"name", "description", "version", "author", "license", "metadata"}
REQUIRED_HERMES = {"tags"}

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def repo_root(start: Path) -> Path:
    here = start.resolve()
    for _ in range(64):
        if (here / ".git").exists():
            return here
        if here.parent == here:
            break
        here = here.parent
    raise SystemExit("FAIL: could not locate the repository root above " + str(start))


def recorded_schema(surface_md: Path) -> tuple[set[str], set[str]]:
    """Read the allowed key names out of the recorded SKILL.md schema block."""
    text = surface_md.read_text(encoding="utf-8")
    blocks = re.findall(r"```yaml\n(.*?)```", text, re.DOTALL)
    for block in blocks:
        if "<skill-name>" not in block:
            continue
        top: set[str] = set()
        hermes: set[str] = set()
        in_hermes = False
        for raw in block.splitlines():
            line = raw.split("#", 1)[0].rstrip()
            if not line.strip() or line.strip() == "---":
                continue
            indent = len(line) - len(line.lstrip())
            key = line.strip().split(":", 1)[0].strip()
            if indent == 0:
                top.add(key)
                in_hermes = key == "metadata"
            elif indent == 2:
                # one level under metadata
                in_hermes = key == "hermes"
            elif indent == 4 and in_hermes:
                hermes.add(key)
        if top:
            return top, hermes
    raise SystemExit(
        "FAIL: no SKILL.md schema block found in " + str(surface_md)
    )


def split_frontmatter(text: str) -> tuple[str, str]:
    match = FRONTMATTER_RE.match(text)
    if not match:
        raise ValueError("no YAML frontmatter delimited by --- at the top of the file")
    return match.group(1), text[match.end():]


def parse_yaml_block(block: str) -> dict:
    import yaml  # PyYAML ships with the Hermes install

    data = yaml.safe_load(block)
    if not isinstance(data, dict):
        raise ValueError("frontmatter is not a mapping")
    return data


def validate(path: Path, allowed_top: set[str], allowed_hermes: set[str]) -> list[str]:
    errors: list[str] = []
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return ["cannot read file: {}".format(exc)]

    for char, label in FORBIDDEN_CHARS.items():
        if char in raw:
            errors.append("contains an {} (U+{:04X})".format(label, ord(char)))

    non_ascii = sorted({ch for ch in raw if ord(ch) > 127})
    if non_ascii:
        errors.append(
            "contains non ASCII characters: "
            + ", ".join("U+{:04X}".format(ord(ch)) for ch in non_ascii)
        )

    try:
        front, body = split_frontmatter(raw)
        data = parse_yaml_block(front)
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        return errors + ["frontmatter parse failed: {}".format(exc)]

    keys = set(data)
    missing = sorted(allowed_top - keys)
    unknown = sorted(keys - allowed_top)
    if missing:
        errors.append("missing frontmatter keys: " + ", ".join(missing))
    if unknown:
        errors.append("unknown frontmatter keys: " + ", ".join(unknown))

    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        errors.append("metadata is not a mapping")
    else:
        if set(metadata) != {"hermes"}:
            errors.append(
                "metadata keys must be exactly ['hermes'], found "
                + ", ".join(sorted(metadata))
            )
        hermes = metadata.get("hermes")
        if not isinstance(hermes, dict):
            errors.append("metadata.hermes is not a mapping")
        else:
            missing_h = sorted(allowed_hermes - set(hermes))
            unknown_h = sorted(set(hermes) - allowed_hermes)
            if missing_h:
                errors.append(
                    "missing metadata.hermes keys: " + ", ".join(missing_h)
                )
            if unknown_h:
                errors.append(
                    "unknown metadata.hermes keys: " + ", ".join(unknown_h)
                )
            tags = hermes.get("tags")
            if not isinstance(tags, list) or not tags or not all(
                isinstance(tag, str) and tag for tag in tags
            ):
                errors.append("metadata.hermes.tags must be a non empty list of strings")

    name = data.get("name")
    if name != path.parent.name:
        errors.append(
            "name '{}' does not match directory '{}'".format(name, path.parent.name)
        )
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,63}", name or ""):
        errors.append("name must be lowercase letters, digits and hyphens")

    version = data.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        errors.append("version must be a three part number, found {!r}".format(version))

    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        errors.append("description is missing or empty")
    else:
        if "\n" in description:
            errors.append("description must be a single line")
        if len(description) > 80:
            errors.append(
                "description is {} characters, the limit is 80".format(len(description))
            )

    for key in ("author", "license"):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append("{} is missing or empty".format(key))

    headings = re.findall(r"^##\s+(.+?)\s*$", body, re.MULTILINE)
    for section in REQUIRED_SECTIONS:
        if section not in headings:
            errors.append("missing required section '## {}'".format(section))
    if len(body.strip()) < 400:
        errors.append("body is shorter than 400 characters")

    return errors


def main() -> int:
    script = Path(__file__).resolve()
    root = repo_root(script)
    surface = root / "docs" / "hermes-surface.md"
    if not surface.is_file():
        print("FAIL: missing " + str(surface), file=sys.stderr)
        return 1

    allowed_top, allowed_hermes = recorded_schema(surface)
    if allowed_top != REQUIRED_TOP:
        print(
            "FAIL: recorded schema top level keys are {} but this validator "
            "expects {}".format(sorted(allowed_top), sorted(REQUIRED_TOP)),
            file=sys.stderr,
        )
        return 1
    if allowed_hermes != REQUIRED_HERMES:
        print(
            "FAIL: recorded schema metadata.hermes keys are {} but this "
            "validator expects {}".format(
                sorted(allowed_hermes), sorted(REQUIRED_HERMES)
            ),
            file=sys.stderr,
        )
        return 1

    skills = sorted((root / "skills" / "cfo").glob("*/SKILL.md"))
    if not skills:
        print("FAIL: no skills/cfo/*/SKILL.md files found", file=sys.stderr)
        return 1

    failures = 0
    for path in skills:
        errors = validate(path, allowed_top, allowed_hermes)
        rel = path.relative_to(root)
        if errors:
            failures += 1
            print("FAIL: {}".format(rel))
            for error in errors:
                print("      " + error)
        else:
            print("PASS: {} (schema ok)".format(rel))

    print(
        "{} skills checked, {} failed".format(len(skills), failures)
    )
    print(
        "schema source: {} (section 5): {}".format(
            surface.relative_to(root),
            ", ".join(sorted(allowed_top)),
        )
    )
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
