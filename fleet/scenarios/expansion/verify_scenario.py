"""Validate one expansion decision artefact against its schema and its sources.

Checks, in order:

1. the artefact matches ``schema.json``,
2. every figure source_id resolves to a labelled sample record,
3. every finding has an evidence id that exists in the recorded run,
4. every cited figure key exists in the figure table,
5. every figure equals the independent pure Python recomputation,
6. the artefact stops at the decision point and the audit trail shows no run,
7. no string in the artefact contains an em dash or an en dash.

    python3 fleet/scenarios/expansion/verify_scenario.py --artifact <path>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

DIR = Path(__file__).resolve().parent
if str(DIR) not in sys.path:
    sys.path.insert(0, str(DIR))

import sources  # noqa: E402
from jsonschema import Draft202012Validator  # noqa: E402

SCHEMA_PATH = DIR / "schema.json"
EM_DASH = "\u2014"
EN_DASH = "\u2013"


def load_schema() -> dict:
    """The declared schema for the artefact."""
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def strings_in(value, path: str = ""):
    """Every string inside a payload, with the path it sits at."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from strings_in(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from strings_in(item, f"{path}[{index}]")


def schema_errors(artefact: dict) -> list:
    """Every way the artefact departs from the schema."""
    schema = load_schema()
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    errors = []
    for error in sorted(validator.iter_errors(artefact), key=lambda item: list(item.path)):
        location = ".".join(str(part) for part in error.path) or "root"
        errors.append(f"{location}: {error.message}")
    return errors


def source_errors(artefact: dict) -> list:
    """Every figure whose source ids do not resolve to labelled sample data."""
    index = sources.build_index()
    errors = []
    for figure in artefact.get("figures") or []:
        for source_id in figure.get("source_id") or []:
            if index.resolve(str(source_id)) is None:
                errors.append(f"{figure.get('key')}: unresolved source_id {source_id}")
    return errors


def evidence_errors(artefact: dict) -> list:
    """Every finding whose evidence handle is not in the recorded run."""
    run_dir = Path(str((artefact.get("source_run") or {}).get("run_dir", "")))
    if not run_dir.is_absolute():
        run_dir = sources.ROOT / run_dir
    index_path = run_dir / "evidence" / "index.json"
    if not index_path.exists():
        return [f"{index_path} is missing"]
    index = json.loads(index_path.read_text(encoding="utf-8"))
    known = {
        f"{row['node']}:{row['sha256']}"
        for row in index.get("files") or []
        if row.get("present") and row.get("sha256")
    }
    errors = []
    for finding in artefact.get("findings") or []:
        handles = finding.get("evidence_ids") or []
        if not handles:
            errors.append(f"{finding.get('id')}: no evidence ids")
        for handle in handles:
            if handle not in known:
                errors.append(f"{finding.get('id')}: evidence {handle} is not in the run")
    return errors


def citation_errors(artefact: dict) -> list:
    """Every citation that names a figure the table does not hold."""
    known = {str(figure.get("key")) for figure in artefact.get("figures") or []}
    errors = []
    for path, value in strings_in(artefact):
        if "figure_keys" not in path:
            continue
        if value not in known:
            errors.append(f"{path}: unknown figure key {value}")
    return errors


def recompute_errors(artefact: dict) -> list:
    """Every figure the independent pure Python recomputation rejects."""
    import recompute as independent

    expected = independent.figures()
    errors = []
    for figure in artefact.get("figures") or []:
        key = str(figure.get("key"))
        if key not in expected:
            errors.append(f"{key}: not covered by the independent recomputation")
        elif str(figure.get("value")) != expected[key]:
            errors.append(f"{key}: artefact {figure.get('value')} vs recomputed {expected[key]}")
    return errors


def decision_errors(artefact: dict) -> list:
    """The halt: awaiting the Director, nothing executed, audit unchanged."""
    point = artefact.get("decision_point") or {}
    audit = point.get("audit") or {}
    reporting = artefact.get("reporting") or {}
    errors = []
    if point.get("status") != "awaiting_director":
        errors.append(f"status is {point.get('status')}, not awaiting_director")
    if point.get("executed"):
        errors.append("the decision point lists executed side effects")
    if reporting.get("executed") is not False or reporting.get("workflows_executed") != 0:
        errors.append("a workflow is recorded as executed")
    if audit.get("unchanged") is not True:
        errors.append("the audit trail grew while the scenario ran")
    if audit.get("chain_verified") is not True:
        errors.append("the audit chain does not verify")
    if audit.get("scenario_executions"):
        errors.append("the audit trail names a scenario workflow")
    return errors


def audit_now_errors(artefact: dict) -> list:
    """Re-read the audit trail now: the chain verifies and nothing executed."""
    import artefact as builder

    audit = (artefact.get("decision_point") or {}).get("audit") or {}
    path = Path(str(audit.get("file", "")))
    if not path.is_absolute():
        path = sources.ROOT / path
    if not path.exists():
        return [] if audit.get("exists") is False else [f"{path} is missing"]
    snapshot = builder.audit_snapshot(path, [])
    errors = []
    if snapshot["chain_verified"] is not True:
        errors.append(f"{path}: the chain does not verify")
    if snapshot["records"] < int(audit.get("records_after", 0)):
        errors.append(f"{path}: the trail shrank since the run")
    return errors


def dash_errors(artefact: dict) -> list:
    """Every string carrying an em dash or an en dash."""
    return [
        f"{path}: contains an em or en dash"
        for path, value in strings_in(artefact)
        if EM_DASH in value or EN_DASH in value
    ]


def wiring_errors(artefact: dict) -> list:
    """The declared wiring: six areas once, every verifier, the reporting line."""
    question = sources.read_json(sources.QUESTION_PATH)
    plan = artefact.get("plan") or []
    areas = [row.get("area") for row in plan]
    errors = []
    if sorted(areas) != sorted(str(row["area"]) for row in question["plan"]):
        errors.append("the plan does not match the declared scenario plan")
    if len(areas) != len(set(areas)):
        errors.append("the plan covers an area twice")
    verdicts = {row.get("node"): row.get("verdict") for row in artefact.get("verification", {}).get("verdicts") or []}
    for node in question["verification_line"]:
        if verdicts.get(node) != "accepted":
            errors.append(f"verification line: {node} is missing or not accepted")
    run_dir = Path(str((artefact.get("source_run") or {}).get("run_dir", "")))
    if not run_dir.is_absolute():
        run_dir = sources.ROOT / run_dir
    delegation = json.loads((run_dir / "delegation.json").read_text(encoding="utf-8"))
    ran = {str(row.get("node")) for row in delegation.get("nodes") or []}
    for node in question["reporting_line"]:
        if node not in ran:
            errors.append(f"reporting line: {node} did not run")
    if (artefact.get("reporting") or {}).get("node") not in ran:
        errors.append("the reporting line is not anchored to a node that ran")
    return errors


def first(errors: list, fallback: str) -> str:
    """The first error, or the all clear line."""
    return str(errors[0]) if errors else fallback


def run_checks(artefact: dict) -> list:
    """Run every check and return (name, ok, detail) rows."""
    figures = len(artefact.get("figures") or [])
    findings = len(artefact.get("findings") or [])
    checks = [
        ("schema", schema_errors(artefact), "matches schema.json"),
        ("sample sources", source_errors(artefact), f"{figures} figures, every source id resolves"),
        ("evidence ids", evidence_errors(artefact), f"{findings} findings, every evidence id is in the run"),
        ("citations", citation_errors(artefact), "every cited figure key exists"),
        (
            "wiring",
            wiring_errors(artefact),
            "six areas once, every verifier accepted, the reporting line ran",
        ),
        ("independent recomputation", recompute_errors(artefact), f"{figures} figures reproduced exactly"),
        (
            "decision point",
            decision_errors(artefact),
            "awaiting_director, nothing executed, audit unchanged",
        ),
        ("audit record", audit_now_errors(artefact), "chain verifies, no scenario execution"),
        ("dashes", dash_errors(artefact), "no em or en dash"),
    ]
    return [(name, not errors, first(errors, clear)) for name, errors, clear in checks]


def report(rows) -> tuple:
    """Render the check rows and return (text, ok)."""
    lines = []
    for name, ok, detail in rows:
        lines.append(f"check {name:<26} {'PASS' if ok else 'FAIL'}  {detail}")
    ok = all(row[1] for row in rows)
    lines.append("RESULT " + ("PASS" if ok else "FAIL"))
    return "\n".join(lines), ok


def load_artifact(path) -> dict:
    """Read one artefact from disk."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SystemExit(f"{path}: expected a json object")
    return payload


def main(argv=None) -> int:
    """Validate the artefact and exit 0 only when every check passes."""
    parser = argparse.ArgumentParser(description="validate an expansion decision artefact")
    parser.add_argument("--artifact", required=True, help="path to the artefact json")
    parser.add_argument("--quiet", action="store_true", help="print only the result line")
    args = parser.parse_args(argv)
    artefact = load_artifact(args.artifact)
    text, ok = report(run_checks(artefact))
    print(("RESULT " + ("PASS" if ok else "FAIL")) if args.quiet else text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
