#!/usr/bin/env python3
"""Verify a collected fleet run directory against its dag graph.

Reads only files on disk: delegation.json, events.jsonl, run.json and the
graph.  It never calls the dag runner and never uses the network.

Each check prints either "PASS <name>" or "FAIL <name>: <detail>" and the
last line is "RESULT PASS" or "RESULT FAIL".  Exit 0 only when every check
passes, else 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

CHECK_NAMES = (
    "one_dispatch_per_specialist",
    "real_child_session",
    "tool_calls_present",
    "spawn_depth_flat",
    "events_cover_nodes",
)


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_events(path):
    """Read events.jsonl, skipping blank lines, as a list of objects."""
    events = []
    text = Path(path).read_text(encoding="utf-8")
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: {exc}") from exc
        if isinstance(event, dict):
            events.append(event)
    return events


def is_count(value):
    """True when value is a real integer count of at least one."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def check_one_dispatch_per_specialist(nodes, graph_nodes):
    """Every graph node has exactly one record and no record leaves the graph."""
    counts = {}
    for record in nodes:
        node = record.get("node")
        counts[node] = counts.get(node, 0) + 1

    problems = []
    unknown = sorted(str(node) for node in counts if node not in graph_nodes)
    missing = [node for node in graph_nodes if counts.get(node, 0) == 0]
    duplicates = sorted(str(node) for node, count in counts.items() if count > 1 and node in graph_nodes)

    if unknown:
        problems.append("records name node(s) outside the graph: " + ", ".join(unknown))
    if missing:
        problems.append("no record for node(s): " + ", ".join(missing))
    if duplicates:
        problems.append("more than one record for node(s): " + ", ".join(duplicates))
    if problems:
        return False, "; ".join(problems)
    return True, ""


def check_real_child_session(nodes):
    """Every record points at a child session distinct from its parent."""
    if not nodes:
        return False, "delegation.json has no node records"

    problems = []
    for record in nodes:
        node = record.get("node")
        child = record.get("child_session_id")
        parent = record.get("parent_session_id")
        if not child:
            problems.append(f"node {node}: child_session_id is empty")
        elif child == parent:
            problems.append(f"node {node}: child_session_id equals parent_session_id")
    if problems:
        return False, "; ".join(problems)
    return True, ""


def check_tool_calls_present(nodes, events, graph_nodes):
    """Every node has a tool call in events.jsonl and a non zero tool_call_total."""
    records_by_node = {}
    for record in nodes:
        node = record.get("node")
        records_by_node.setdefault(node, []).append(record)

    totals_by_node = {}
    for event in events:
        if event.get("event") == "child_tool_calls":
            node = event.get("node")
            totals_by_node.setdefault(node, []).append(event.get("total"))

    problems = []
    for node in graph_nodes:
        records = records_by_node.get(node) or []
        totals = totals_by_node.get(node) or []
        if not records:
            problems.append(f"node {node}: no delegation record")
            continue
        if not any(is_count(record.get("tool_call_total")) for record in records):
            problems.append(f"node {node}: tool_call_total < 1")
        if not any(is_count(total) for total in totals):
            problems.append(f"node {node}: no child_tool_calls event with total >= 1")
    if problems:
        return False, "; ".join(problems)
    return True, ""


def check_spawn_depth_flat(nodes):
    """No record claims a spawn depth deeper than one."""
    if not nodes:
        return False, "delegation.json has no node records"

    problems = []
    for record in nodes:
        node = record.get("node")
        depth = record.get("spawn_depth")
        if isinstance(depth, bool) or not isinstance(depth, int):
            problems.append(f"node {node}: spawn_depth missing or not an integer")
        elif depth > 1:
            problems.append(f"node {node}: spawn_depth {depth} > 1")
    if problems:
        return False, "; ".join(problems)
    return True, ""


def check_events_cover_nodes(events, graph_nodes):
    """Every graph node appears in events.jsonl dispatched and finished."""
    seen = {}
    for event in events:
        name = event.get("event")
        if name in ("child_dispatched", "child_finished"):
            seen.setdefault(event.get("node"), set()).add(name)

    problems = []
    for node in graph_nodes:
        names = seen.get(node) or set()
        missing = [name for name in ("child_dispatched", "child_finished") if name not in names]
        if missing:
            problems.append(f"node {node}: missing {', '.join(missing)} in events.jsonl")
    if problems:
        return False, "; ".join(problems)
    return True, ""


def resolve_graph(graph_arg):
    candidate = Path(graph_arg)
    if candidate.is_absolute():
        return candidate
    here = Path.cwd() / candidate
    return here if here.exists() else candidate


DEFAULT_GRAPH = "fleet/expansion-dag.json"


def resolve_run_graph(run_dir, graph_arg):
    """The graph a run was judged against.

    An explicit --graph wins. Otherwise the graph named by run.json's dag_file
    wins: a run is always judged against the graph it ran under, and the
    default graph can gain nodes (L15 added six verify nodes) that an older
    run never dispatched. Only when the run names no readable graph does the
    repository default apply.
    """
    if graph_arg:
        return resolve_graph(graph_arg), "argument"
    try:
        run = load_json(run_dir / "run.json")
    except (OSError, json.JSONDecodeError):
        run = {}
    dag_file = run.get("dag_file") if isinstance(run, dict) else None
    if isinstance(dag_file, str) and dag_file:
        candidate = Path(dag_file)
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        if candidate.exists():
            return candidate, "run.json dag_file"
        print(f"warning: run.json dag_file does not exist ({candidate}); using {DEFAULT_GRAPH}", file=sys.stderr)
    return resolve_graph(DEFAULT_GRAPH), "default"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Verify a collected fleet run directory against its dag graph.")
    parser.add_argument("run_dir", help="directory holding run.json, delegation.json and events.jsonl")
    parser.add_argument("--graph", default=None, help="dag graph json (default: the graph run.json records, else fleet/expansion-dag.json)")
    args = parser.parse_args(argv)

    run_dir = Path(args.run_dir)
    graph_path, graph_source = resolve_run_graph(run_dir, args.graph)
    print(f"graph: {graph_path} ({graph_source})")

    try:
        graph = load_json(graph_path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"FAIL one_dispatch_per_specialist: cannot read graph {graph_path}: {exc}")
        print("RESULT FAIL")
        return 1

    if not isinstance(graph, dict):
        print(f"FAIL one_dispatch_per_specialist: graph {graph_path} is not a json object")
        print("RESULT FAIL")
        return 1

    raw_graph_nodes = graph.get("nodes") or []
    if isinstance(raw_graph_nodes, dict):
        graph_nodes = [str(key) for key in raw_graph_nodes]
    elif isinstance(raw_graph_nodes, list):
        graph_nodes = [str(node.get("id") or node.get("node")) for node in raw_graph_nodes if isinstance(node, dict)]
    else:
        graph_nodes = []

    try:
        delegation = load_json(run_dir / "delegation.json")
    except (OSError, json.JSONDecodeError) as exc:
        for name in CHECK_NAMES:
            print(f"FAIL {name}: cannot read {run_dir / 'delegation.json'}: {exc}")
        print("RESULT FAIL")
        return 1

    if not isinstance(delegation, dict):
        delegation = {}

    raw_nodes = delegation.get("nodes")
    nodes = [item for item in raw_nodes if isinstance(item, dict)] if isinstance(raw_nodes, list) else []

    try:
        events = load_events(run_dir / "events.jsonl")
    except (OSError, ValueError) as exc:
        print(f"warning: cannot read {run_dir / 'events.jsonl'}: {exc}", file=sys.stderr)
        events = []

    # run.json is metadata; read it so a missing or unreadable run file is visible.
    try:
        load_json(run_dir / "run.json")
    except (OSError, json.JSONDecodeError) as exc:
        print(f"warning: cannot read {run_dir / 'run.json'}: {exc}", file=sys.stderr)

    results = (
        check_one_dispatch_per_specialist(nodes, graph_nodes),
        check_real_child_session(nodes),
        check_tool_calls_present(nodes, events, graph_nodes),
        check_spawn_depth_flat(nodes),
        check_events_cover_nodes(events, graph_nodes),
    )

    for name, (passed, detail) in zip(CHECK_NAMES, results):
        if passed:
            print(f"PASS {name}")
        else:
            print(f"FAIL {name}: {detail}")

    passed = all(result[0] for result in results)
    print("RESULT PASS" if passed else "RESULT FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())