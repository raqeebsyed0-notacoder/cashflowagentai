#!/usr/bin/env python3
"""Check that verification sits on every layer crossing of the fleet graph.

Two checks, both reading only files on disk:

    coverage   every analysis node has a role: verify node depending on it, and
               no node consumes an analysis figure without a verify node on the
               path between them
    dry run    the verification layer runs for real over the outbox claims with
               pure Python, and the lane reaches reporting only when every
               crossing guard passed

    python3 fleet/verify_crossings.py --graph          # coverage only
    python3 fleet/verify_crossings.py --dry-run        # coverage and the run
    python3 fleet/verify_crossings.py                  # both

Exit 0 only when every check passes. A missing verification node is a failure,
not a warning: that is the difference between checking a conclusion and trusting
it.

No em dash and no en dash are used in this file's output, and no network call is
made.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

FLEET_DIR = Path(__file__).resolve().parent
REPO_ROOT = FLEET_DIR.parent
for entry in (str(FLEET_DIR), str(REPO_ROOT / "src")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from dag_lib import load_graph, validate_graph  # noqa: E402
from cashflow import verification  # noqa: E402

ANALYSIS_NODES = tuple(verification.AREA_SPECIALIST[area] for area in verification.AREAS)
REPORTING_NODES = ("operations-plan", "run-verification")
GATE_NODE = "verification-gate"


def nodes_by_id(graph: dict) -> dict:
    found = {}
    for node in graph.get("nodes") or []:
        if isinstance(node, dict) and isinstance(node.get("id"), str):
            found[node["id"]] = node
    return found


def depends_on(node: dict) -> list[str]:
    deps = node.get("depends_on")
    return [dep for dep in deps if isinstance(dep, str)] if isinstance(deps, list) else []


def transitive(nodes: dict) -> dict:
    """Every node's transitive dependency ids, safe against a malformed graph."""
    found = {}

    def visit(node_id, seen):
        if node_id in found:
            return found[node_id]
        result = set()
        for dep in depends_on(nodes.get(node_id, {})):
            if dep in seen or dep not in nodes:
                continue
            result.add(dep)
            result.update(visit(dep, seen | {node_id}))
        found[node_id] = result
        return result

    for node_id in nodes:
        visit(node_id, frozenset())
    return found


def coverage_problems(graph: dict) -> list[str]:
    """One problem per analysis node whose figures can move unverified."""
    nodes = nodes_by_id(graph)
    deps = transitive(nodes)
    verifiers = [
        node_id for node_id, node in nodes.items() if node.get("role") == "verify"
    ]

    def covering(analysis_node):
        """Verifiers that every reader of an analysis node depends on.

        A whole-run verifier lists every analysis node it inspects, so being a
        verifier is not enough. Coverage requires the verifier to sit between
        the analysis node and every node that reads it, and a reader is any
        non-verifier that depends on the analysis node, directly or through the
        graph.
        """
        readers = [
            node_id
            for node_id, node in nodes.items()
            if node.get("role") != "verify" and analysis_node in deps.get(node_id, set())
        ]
        found = []
        for verify_id in verifiers:
            if analysis_node not in deps.get(verify_id, set()):
                continue
            if readers and all(verify_id in deps.get(node, set()) for node in readers):
                found.append(verify_id)
        return found

    problems = []
    for area in verification.AREAS:
        specialist = verification.AREA_SPECIALIST[area]
        if specialist not in nodes:
            problems.append(f"{area}: analysis node {specialist} is missing from the graph")
        elif not covering(specialist):
            problems.append(
                f"{area}: analysis node {specialist} has no role: verify node on the"
                " path to the nodes that read it, so its figures could reach the"
                " Director unchecked"
            )

    for node_id, node in nodes.items():
        if node.get("role") == "verify":
            continue
        for dep in depends_on(node):
            if dep not in ANALYSIS_NODES:
                continue
            guarded = [
                verify_id
                for verify_id in verifiers
                if verify_id in deps.get(node_id, set())
                and dep in deps.get(verify_id, set())
            ]
            if not guarded:
                problems.append(
                    f"{node_id}: reads {dep} with no verify node between the two"
                )

    if GATE_NODE not in nodes:
        problems.append(f"gate: {GATE_NODE} is missing from the graph")
    else:
        if nodes[GATE_NODE].get("role") != "verify":
            problems.append(f"gate: {GATE_NODE} must carry role verify")
        for reporting in REPORTING_NODES:
            if reporting not in nodes:
                problems.append(f"reporting: {reporting} is missing from the graph")
            elif GATE_NODE not in deps.get(reporting, set()):
                problems.append(f"reporting: {reporting} does not depend on {GATE_NODE}")
    return problems


def collect_claims(root: Path) -> dict:
    claims = {}
    for area in verification.AREAS:
        path = root / "fleet" / "outbox" / f"{verification.AREA_SPECIALIST[area]}.json"
        if path.exists():
            claims[area] = path
    return claims


def crossing_results(run) -> list[tuple[str, str, str]]:
    """(crossing id, PASS|FAIL|SKIP, detail) for every declared crossing."""
    results = []
    for crossing in verification.CROSSINGS:
        if run.completed:
            results.append((crossing.id, "PASS", crossing.guard))
        elif run.stopped_at == crossing.id:
            results.append((crossing.id, "FAIL", run.reason))
        elif run.stopped_at is None:
            results.append((crossing.id, "SKIP", "crossing not reached"))
        else:
            order = [item.id for item in verification.CROSSINGS]
            index = order.index(run.stopped_at)
            state = "PASS" if order.index(crossing.id) < index else "SKIP"
            results.append((crossing.id, state, crossing.guard))
    return results


def write_outputs(root: Path, out_dir: Path, run) -> list[Path]:
    written = []
    out_dir.mkdir(parents=True, exist_ok=True)
    if run.report is not None:
        target = out_dir / "verification-report.json"
        verification.submit_workback(target, run.report.to_dict())
        written.append(target)
        for check in run.report.checks:
            path = out_dir / f"verify-{check.area.replace('_', '-')}.json"
            verification.submit_workback(
                path,
                {
                    "node": verification.AREA_VERIFY_NODE[check.area],
                    "command": f"PYTHONPATH=src python3 fleet/nodes/dump.py {check.area}",
                    **check.to_dict(),
                },
            )
            written.append(path)
    if run.decision is not None:
        target = out_dir / "verification-gate.json"
        verification.submit_workback(target, run.decision.to_dict())
        written.append(target)
    for path in written:
        json.loads(path.read_text(encoding="utf-8"))
    return written


def dry_run(root: Path, out_dir: Path) -> tuple[bool, list[str]]:
    """Run the verification layer for real and report every crossing."""
    lines = []
    claims = collect_claims(root)
    if len(claims) != len(verification.AREAS):
        missing = [area for area in verification.AREAS if area not in claims]
        lines.append("FAIL claims: no outbox claim for " + ", ".join(missing))
        return False, lines

    strategy_path = root / "fleet" / "outbox" / "financial-strategy.json"
    try:
        strategy = verification.read_json_object(strategy_path, root)
    except (verification.ReadScopeError, ValueError) as exc:
        lines.append(f"FAIL strategy: {exc}")
        return False, lines

    dispatched = []

    def dispatcher(decision, report):
        dispatched.append(("reporting", decision.recommendation, len(report.checks)))

    run = verification.run_lane(claims, root, recommendation=strategy, dispatcher=dispatcher)
    results = crossing_results(run)
    for crossing_id, state, detail in results:
        lines.append(f"{state} {crossing_id}: {detail}")

    written = write_outputs(root, out_dir, run)
    lines.append(f"WROTE {len(written)} files under {out_dir}")

    passed = run.completed and all(state == "PASS" for _, state, _ in results)
    expected = (
        "reporting",
        run.decision.recommendation if run.decision else "",
        len(verification.AREAS),
    )
    if passed and list(dispatched) != [expected]:
        lines.append(f"FAIL reporting: dispatched {dispatched!r} instead of one gated pass")
        passed = False
    return passed, lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--graph", default=str(REPO_ROOT / "fleet" / "expansion-dag.json"))
    parser.add_argument("--dry-run", action="store_true", help="run the verification layer too")
    parser.add_argument("--root", default=str(REPO_ROOT))
    parser.add_argument("--out", default=None, help="directory for dry run outputs")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    try:
        graph = load_graph(Path(args.graph))
    except ValueError as exc:
        print(f"FAIL graph: {exc}")
        print("RESULT FAIL")
        return 1

    graph_problems = validate_graph(graph) + coverage_problems(graph)
    coverage_line = (
        f"{len(ANALYSIS_NODES)} analysis nodes, "
        f"{sum(1 for node in nodes_by_id(graph).values() if node.get('role') == 'verify')}"
        " verify nodes"
    )
    if graph_problems:
        for problem in graph_problems:
            print(f"FAIL coverage: {problem}")
    else:
        print(f"PASS coverage: every analysis node is verified ({coverage_line})")

    ok = not graph_problems
    if args.dry_run:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_dir = Path(args.out) if args.out else root / ".omh" / "runtime" / "dry-run" / f"L15-{stamp}"
        passed, lines = dry_run(root, out_dir)
        for line in lines:
            print(line)
        ok = ok and passed

    print("RESULT PASS" if ok else "RESULT FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
