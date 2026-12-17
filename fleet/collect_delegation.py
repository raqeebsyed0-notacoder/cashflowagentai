#!/usr/bin/env python3
"""Collect the dispatches of one dag run from the Hermes store and the OMH ledger.

Reads two written sources and writes three files under
<repo>/.omh/runtime/runs/<run-id>/:

  run.json             run-level metadata and provenance
  delegation.json      one record per dispatched node plus collection checks
  events.jsonl         three metadata events per node, in graph order
  routing.json         the route each dispatched node was observed on
  cost.json            measured tokens and cost per node and for the lead
  evidence/index.json  one record per node output, with the copy beside it


The collector never executes a task and never writes outside the run
directory.  Exit 0 when every graph node has exactly one dispatch and every
dispatch maps to a ledger child session; exit 1 otherwise, printing what is
missing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_RUN = "cashflow_fleet_run/v1"
SCHEMA_DELEGATION = "cashflow_fleet_delegation/v1"
SCHEMA_ROUTING = "cashflow_fleet_routing/v1"
SCHEMA_COST = "cashflow_fleet_cost/v1"
SCHEMA_EVIDENCE = "cashflow_fleet_evidence/v1"
COLLECTED_BY = "fleet/collect_delegation.py"

USAGE_COLUMNS = (
    "model",
    "billing_provider",
    "api_call_count",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "estimated_cost_usd",
    "actual_cost_usd",
    "cost_status",
    "cost_source",
)

USAGE_SUMS = (
    "api_call_count",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "estimated_cost_usd",
    "actual_cost_usd",
)

MONEY_FIELDS = ("estimated_cost_usd", "actual_cost_usd")

MARKER_RE = re.compile(r"\[dag:([^/\]\s]+)/([^\]\s]+)\]")

DEFAULT_STATE_DB = "/home/euphoria/euphoria-v2/.hermes/profiles/techie-the-full-stack-developer/state.db"
DEFAULT_LEDGER = "/home/euphoria/euphoria-v2/.omh/runtime/delegation/local-66e1e11cb0fde7f30acdfdcdbc685cf75598f18e7c-6e539cbf9428f3bc.json"


def utc_now():
    """Return the current UTC time as an ISO-8601 string ending in Z."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def iso_from_epoch(value):
    """Render an epoch float as an ISO-8601 UTC string, or None."""
    if value is None:
        return None
    try:
        stamp = datetime.fromtimestamp(float(value), timezone.utc)
    except (TypeError, ValueError, OSError):
        return None
    return stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def tool_name(call):
    """Return the tool name from either the current or the legacy tool call shape."""
    if not isinstance(call, dict):
        return None
    function = call.get("function")
    if isinstance(function, dict) and function.get("name"):
        return function["name"]
    return call.get("name")


def tool_arguments(call):
    """Return the parsed arguments object of a tool call."""
    if not isinstance(call, dict):
        return {}
    function = call.get("function")
    arguments = function.get("arguments") if isinstance(function, dict) else None
    if arguments is None:
        arguments = call.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return {}
    return arguments if isinstance(arguments, dict) else {}


def node_for_run(goal, run):
    """Return the node id carried by a goal marker, or None.

    A goal counts only when it carries a marker for this run and no marker
    for a different run prefix, so an earlier run such as expansion-decision
    can never be mistaken for this one.
    """
    markers = MARKER_RE.findall(goal or "")
    if not markers:
        return None
    this_run = [node for marker_run, node in markers if marker_run == run]
    other_runs = {marker_run for marker_run, _ in markers if marker_run != run}
    if not this_run or other_runs:
        return None
    return this_run[0]


def read_dispatches(state_db, run):
    """Return every delegate_task task of this run, deduped by call and index."""
    connection = None
    last_error = None
    for attempt in range(5):
        try:
            connection = sqlite3.connect(f"file:{state_db}?mode=ro", uri=True, timeout=10)
            break
        except sqlite3.OperationalError as exc:
            last_error = exc
            time.sleep(0.2 * (attempt + 1))
    if connection is None:
        raise SystemExit(f"cannot open state db {state_db}: {last_error}")

    try:
        rows = connection.execute(
            "SELECT id, session_id, timestamp, tool_calls FROM messages "
            "WHERE tool_calls LIKE '%delegate_task%' ORDER BY timestamp, id"
        ).fetchall()
    finally:
        connection.close()

    records = []
    seen = {}
    for message_id, session_id, timestamp, raw in rows:
        try:
            calls = json.loads(raw or "[]")
        except json.JSONDecodeError:
            continue
        if not isinstance(calls, list):
            continue
        for call in calls:
            if tool_name(call) != "delegate_task":
                continue
            arguments = tool_arguments(call)
            call_id = call.get("call_id") or arguments.get("call_id")
            if not call_id:
                continue
            tasks = arguments.get("tasks") or []
            if not isinstance(tasks, list):
                continue
            for task_index, task in enumerate(tasks):
                if not isinstance(task, dict):
                    continue
                goal = task.get("goal") or ""
                node = node_for_run(goal, run)
                if node is None:
                    continue
                key = (call_id, task_index)
                if key in seen:
                    if seen[key]["node"] != node:
                        print(
                            f"warning: conflicting node for {call_id} task {task_index}: "
                            f"{seen[key]['node']} vs {node}",
                            file=sys.stderr,
                        )
                    continue
                seen[key] = {
                    "node": node,
                    "goal": goal,
                    "call_id": call_id,
                    "task_index": task_index,
                    "session_id": session_id,
                    "message_id": message_id,
                    "timestamp": timestamp,
                }
                records.append(seen[key])
    return records


def read_ledger(path):
    """Read the delegation ledger, retrying briefly while it is being rewritten."""
    last_error = None
    for attempt in range(6):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            last_error = exc
            time.sleep(0.2 * (attempt + 1))
    raise SystemExit(f"cannot read ledger {path}: {last_error}")


def ledger_children(ledger):
    """Index ledger children by (call_id, task_index)."""
    children = {}
    for entry in ledger.get("children") or []:
        call_id = entry.get("call_id")
        if not call_id or "task_index" not in entry:
            continue
        children[(call_id, entry.get("task_index"))] = entry
    return children


def compute_spawn_depths(children_by_session, lead_session):
    """Compute each child's spawn depth from the parent links in the ledger.

    A direct child of the lead session is depth 1; any other child is one
    deeper than its own parent, walked through the ledger until the lead is
    reached.  Cycles and unknown parents yield None.
    """
    depths = {}

    def depth(session_id, stack):
        if session_id in depths:
            return depths[session_id]
        if session_id in stack:
            return None
        entry = children_by_session.get(session_id)
        if entry is None:
            return None
        if entry.get("parent_session_id") == lead_session:
            depths[session_id] = 1
            return 1
        parent_depth = depth(entry.get("parent_session_id"), stack | {session_id})
        if parent_depth is None:
            depths[session_id] = None
            return None
        depths[session_id] = parent_depth + 1
        return depths[session_id]

    for session_id in children_by_session:
        depth(session_id, set())
    return depths


def tool_counts(tools):
    """Normalise a tool count map and return it with its total."""
    counts = {}
    total = 0
    for name, count in (tools or {}).items():
        try:
            value = int(count)
        except (TypeError, ValueError):
            value = 0
        counts[name] = value
        total += value
    return counts, total


def graph_node_ids(graph):
    """Return the node ids of a dag graph, in graph order."""
    nodes = graph.get("nodes") or []
    if isinstance(nodes, dict):
        return [str(key) for key in nodes]
    return [str(node.get("id") or node.get("node")) for node in nodes if isinstance(node, dict)]


def resolve_graph(repo, graph_arg):
    """Resolve the graph path, preferring one next to the repo when relative."""
    candidate = Path(graph_arg)
    if candidate.is_absolute():
        return candidate
    beside_repo = Path(repo) / candidate
    if beside_repo.exists():
        return beside_repo
    return candidate


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def graph_node_map(graph):
    """Index the graph's node objects by node id."""
    nodes = graph.get("nodes") or []
    if isinstance(nodes, dict):
        return {str(key): value for key, value in nodes.items() if isinstance(value, dict)}
    return {str(node.get("id") or node.get("node")): node for node in nodes if isinstance(node, dict)}


def observed_routes(children):
    """Index the ledger's observed route by child session id."""
    routes = {}
    for entry in (children or {}).values():
        session = entry.get("child_session_id")
        route = entry.get("observed_route")
        if not session or not isinstance(route, dict):
            continue
        routes[session] = {
            "label": route.get("label"),
            "model": route.get("model"),
            "provider": route.get("provider"),
            "reasoning_effort": route.get("reasoning_effort"),
            "service_tier": route.get("service_tier"),
            "backend": route.get("backend"),
        }
    return routes


def build_routing(graph, entries, children, run_id):
    """Record the route each dispatched node was observed on, from the ledger."""
    nodes = graph_node_map(graph)
    routes = observed_routes(children)
    rows = []
    for entry in entries:
        declared = nodes.get(entry["node"]) or {}
        route = routes.get(entry.get("child_session_id"))
        rows.append(
            {
                "node": entry["node"],
                "child_session_id": entry.get("child_session_id"),
                "role": declared.get("role"),
                "category": declared.get("category"),
                "layer": declared.get("layer"),
                "depends_on": declared.get("depends_on") or [],
                "output": declared.get("output"),
                "route": route,
                "route_source": "ledger.observed_route" if route else None,
            }
        )
    leads = sorted({entry.get("parent_session_id") for entry in entries if entry.get("parent_session_id")})
    return {
        "schema_version": SCHEMA_ROUTING,
        "run_id": run_id,
        "lead_sessions": leads,
        "nodes": rows,
        "source": "ledger children observed_route",
    }


def read_usage(state_db, session_ids):
    """Read the provider usage rows of the given sessions, or None when unavailable."""
    wanted = {session for session in session_ids if session}
    if not wanted or not Path(state_db).is_file():
        return None
    try:
        connection = sqlite3.connect(f"file:{state_db}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error:
        return None
    try:
        columns = ", ".join(USAGE_COLUMNS)
        rows = connection.execute(f"SELECT session_id, {columns} FROM session_model_usage").fetchall()
    except sqlite3.Error:
        return None
    finally:
        connection.close()

    usage = {}
    for row in rows:
        session = row[0]
        if session in wanted:
            usage.setdefault(session, []).append(dict(zip(USAGE_COLUMNS, row[1:])))
    return usage


def usage_totals(rows):
    """Sum usage rows, rounding money to six decimals and naming the models seen."""
    sums: dict[str, float] = {field: 0.0 for field in USAGE_SUMS}
    for row in rows:
        for field in USAGE_SUMS:
            value = row.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                sums[field] += float(value)

    totals: dict[str, object] = {}
    for field in USAGE_SUMS:
        totals[field] = round(sums[field], 6) if field in MONEY_FIELDS else int(sums[field])
    totals["models"] = sorted({row.get("model") for row in rows if row.get("model")})
    return totals


def build_cost(usage, entries, run_id):
    """Record measured tokens and cost per dispatched node, plus the lead session."""
    nodes = []
    for entry in entries:
        session = entry.get("child_session_id")
        session_rows = (usage or {}).get(session) or []
        nodes.append(
            {
                "node": entry["node"],
                "child_session_id": session,
                "models": session_rows,
                "totals": usage_totals(session_rows),
            }
        )

    leads = sorted({entry.get("parent_session_id") for entry in entries if entry.get("parent_session_id")})
    lead_rows = []
    for session in leads:
        session_rows = (usage or {}).get(session) or []
        lead_rows.append({"session_id": session, "models": session_rows, "totals": usage_totals(session_rows)})

    every_row = [row for item in nodes for row in item["models"]]
    every_row += [row for item in lead_rows for row in item["models"]]
    return {
        "schema_version": SCHEMA_COST,
        "run_id": run_id,
        "available": usage is not None,
        "source": "state.db session_model_usage",
        "nodes": nodes,
        "lead": lead_rows,
        "totals": usage_totals(every_row),
    }


def snapshot_evidence(repo, out_dir, graph, entries):
    """Copy each dispatched node's declared output into the run directory."""
    nodes = graph_node_map(graph)
    root = Path(repo).resolve()
    evidence_dir = out_dir / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)

    files = []
    for entry in entries:
        node = entry["node"]
        declared = nodes.get(node) or {}
        source = declared.get("output")
        record = {
            "node": node,
            "role": declared.get("role"),
            "source": source,
            "stored": None,
            "present": False,
            "sha256": None,
            "bytes": None,
        }
        if source:
            path = Path(repo) / source
            if path.is_file() and path.resolve().is_relative_to(root):
                data = path.read_bytes()
                name = f"{node}{path.suffix or '.json'}"
                (evidence_dir / name).write_bytes(data)
                record.update(
                    present=True,
                    stored=f"evidence/{name}",
                    sha256=hashlib.sha256(data).hexdigest(),
                    bytes=len(data),
                )
        files.append(record)

    index = {
        "schema_version": SCHEMA_EVIDENCE,
        "source": "declared node output copied from the repository",
        "files": files,
    }
    write_json(evidence_dir / "index.json", index)
    return index


def collect(args):
    graph_path = resolve_graph(args.repo, args.graph)
    try:
        graph = json.loads(graph_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot read graph {graph_path}: {exc}", file=sys.stderr)
        return 1

    node_ids = graph_node_ids(graph)
    if not node_ids:
        print(f"graph {graph_path} declares no nodes", file=sys.stderr)
        return 1

    dispatches = read_dispatches(args.state_db, args.run)
    ledger = read_ledger(args.ledger)
    children = ledger_children(ledger)

    sessions = {record["session_id"] for record in dispatches}
    lead_session = None
    if sessions:
        ledger_session = ledger.get("session_id")
        lead_session = ledger_session if ledger_session in sessions else sorted(sessions)[0]

    children_by_session = {}
    for entry in children.values():
        child_session = entry.get("child_session_id")
        if child_session:
            children_by_session[child_session] = entry
    depths = compute_spawn_depths(children_by_session, lead_session)

    attempts = {}
    unresolved = []
    for record in dispatches:
        entry = resolve_entry(record, children, depths)
        if entry is None:
            unresolved.append(record)
            continue
        attempts.setdefault(entry["node"], []).append(entry)

    declared_repairs = set(args.repair or [])
    repaired = []
    entries = []
    for node, records in attempts.items():
        settled = dict(records[-1])
        if len(records) > 1:
            settled["attempts"] = len(records)
            settled["repairs"] = [repair_summary(item) for item in records[:-1]]
            repaired.append({"node": node, "attempts": len(records), "declared": node in declared_repairs})
        entries.append(settled)

    order = {node: index for index, node in enumerate(node_ids)}
    entries.sort(key=lambda item: (order.get(item["node"], len(order)), item["call_id"], item["task_index"]))

    counts = {}
    for node, records in attempts.items():
        counts[node] = len(records)
    missing = [node for node in node_ids if counts.get(node, 0) == 0]
    repeated = sorted(str(node) for node, count in counts.items() if count > 1 and node in order)
    duplicates = [node for node in repeated if node not in declared_repairs]
    unknown = sorted(str(node) for node in counts if node not in order)
    max_depth = max((entry["spawn_depth"] for entry in entries if isinstance(entry["spawn_depth"], int)), default=0)
    repair_cycles = sum(item["attempts"] - 1 for item in repaired if item["declared"])
    one_dispatch = not missing and not duplicates and not unknown

    delegation = {
        "schema_version": SCHEMA_DELEGATION,
        "run": graph.get("run") or args.run,
        "run_id": args.run_id,
        "nodes": entries,
        "checks": {
            "one_dispatch_per_specialist": one_dispatch,
            "max_spawn_depth": max_depth,
            "unknown_nodes": unknown,
            "missing_nodes": missing,
            "repair_nodes": sorted(item["node"] for item in repaired if item["declared"]),
            "repair_cycles": repair_cycles,
            "undeclared_repeat_nodes": duplicates,
        },
    }

    run_meta = {
        "schema_version": SCHEMA_RUN,
        "run_id": args.run_id,
        "dag_run": graph.get("run") or args.run,
        "goal": graph.get("goal") or "",
        "dag_file": str(graph_path.resolve()),
        "node_count": len(node_ids),
        "dispatch_count": len(entries),
        "repair_nodes": sorted(item["node"] for item in repaired if item["declared"]),
        "repair_cycles": repair_cycles,
        "provenance": {
            "state_db": str(Path(args.state_db).resolve()),
            "ledger": str(Path(args.ledger).resolve()),
            "collected_by": COLLECTED_BY,
        },
        "created_at": utc_now(),
    }

    lines = []
    for entry in entries:
        for repair in entry.get("repairs") or []:
            lines.append(
                json.dumps(
                    {
                        "event": "child_repaired",
                        "node": entry["node"],
                        "child_session_id": repair.get("child_session_id"),
                        "tool_call_total": repair.get("tool_call_total"),
                    },
                    ensure_ascii=False,
                )
            )
        lines.append(
            json.dumps(
                {
                    "event": "child_dispatched",
                    "node": entry["node"],
                    "child_session_id": entry["child_session_id"],
                    "ts": iso_from_epoch(entry["started_at"]),
                },
                ensure_ascii=False,
            )
        )
        lines.append(
            json.dumps(
                {
                    "event": "child_tool_calls",
                    "node": entry["node"],
                    "tools": entry["tool_calls"],
                    "total": entry["tool_call_total"],
                },
                ensure_ascii=False,
            )
        )
        lines.append(
            json.dumps(
                {
                    "event": "child_finished",
                    "node": entry["node"],
                    "exit_reason": entry["exit_reason"],
                },
                ensure_ascii=False,
            )
        )

    out_dir = Path(args.repo) / ".omh" / "runtime" / "runs" / args.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / "run.json", run_meta)
    write_json(out_dir / "delegation.json", delegation)
    (out_dir / "events.jsonl").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    routing = build_routing(graph, entries, children, args.run_id)
    sessions = {entry.get("child_session_id") for entry in entries}
    sessions |= {entry.get("parent_session_id") for entry in entries}
    cost = build_cost(read_usage(args.state_db, sessions), entries, args.run_id)
    evidence = snapshot_evidence(args.repo, out_dir, graph, entries)
    write_json(out_dir / "routing.json", routing)
    write_json(out_dir / "cost.json", cost)

    problems = []
    if missing:
        problems.append("missing nodes: " + ", ".join(missing))
    if duplicates:
        problems.append("nodes dispatched more than once without --repair: " + ", ".join(duplicates))
    if unknown:
        problems.append("dispatches for nodes outside the graph: " + ", ".join(unknown))
    if unresolved:
        problems.append(
            "dispatches without a ledger child: "
            + ", ".join(f"{item['node']} ({item['call_id']} task {item['task_index']})" for item in unresolved)
        )

    print(f"run_id: {args.run_id}")
    print(f"dag_run: {run_meta['dag_run']}")
    print(f"nodes: {len(node_ids)}  dispatches: {len(entries)}  max_spawn_depth: {max_depth}  repair_cycles: {repair_cycles}")
    print(f"wrote: {out_dir / 'run.json'}")
    print(f"wrote: {out_dir / 'delegation.json'}")
    print(f"wrote: {out_dir / 'events.jsonl'}")
    present = sum(1 for record in evidence["files"] if record["present"])
    print(f"wrote: {out_dir / 'routing.json'} ({len(routing['nodes'])} routes)")
    print(f"wrote: {out_dir / 'cost.json'} (usage available: {cost['available']})")
    print(f"wrote: {out_dir / 'evidence'} ({present} of {len(evidence['files'])} artefacts present)")

    if problems:
        print("collection incomplete:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1

    print("complete: every graph node has exactly one dispatch mapped to a child session")
    return 0


def resolve_entry(record, children, depths):
    """One delegation record for a dispatch, filled from its ledger child, or None."""
    entry = children.get((record["call_id"], record["task_index"]))
    if entry is None:
        return None
    depth = depths.get(entry.get("child_session_id"))
    if depth is None:
        depth = 1
        print(f"warning: spawn depth unknown for {record['node']}; assuming 1", file=sys.stderr)
    tools, total = tool_counts((entry.get("stop") or {}).get("tools"))
    exit_reason = (entry.get("exit") or {}).get("exit_reason")
    if not exit_reason:
        exit_reason = (entry.get("stop") or {}).get("status")
    return {
        "node": record["node"],
        "goal": record["goal"],
        "call_id": record["call_id"],
        "task_index": record["task_index"],
        "child_session_id": entry.get("child_session_id"),
        "parent_session_id": entry.get("parent_session_id"),
        "role": entry.get("role"),
        "spawn_depth": depth,
        "exit_reason": exit_reason,
        "tool_calls": tools,
        "tool_call_total": total,
        "started_at": entry.get("started_at"),
    }


def repair_summary(entry):
    """The visible facts of one superseded attempt at a node."""
    return {
        "goal": entry.get("goal"),
        "child_session_id": entry.get("child_session_id"),
        "tool_calls": entry.get("tool_calls"),
        "tool_call_total": entry.get("tool_call_total"),
        "started_at": entry.get("started_at"),
    }


def main(argv=None) -> int:
    """Collect one run: parse the arguments, then do the work."""
    parser = argparse.ArgumentParser(description="Collect a fleet run from the Hermes store and the OMH ledger.")
    parser.add_argument("--run-id", required=True, help="run directory name under <repo>/.omh/runtime/runs/")
    parser.add_argument("--run", default="expansion", help="dag run name carried by the goal markers (default: expansion)")
    parser.add_argument("--repo", default=os.getcwd(), help="repository root that holds .omh/runtime/runs (default: cwd)")
    parser.add_argument("--state-db", default=DEFAULT_STATE_DB, help="Hermes state.db holding the delegate_task rows")
    parser.add_argument("--ledger", default=DEFAULT_LEDGER, help="OMH delegation ledger json")
    parser.add_argument("--graph", default="fleet/expansion-dag.json", help="dag graph json (default: fleet/expansion-dag.json)")
    parser.add_argument(
        "--repair",
        action="append",
        default=[],
        metavar="NODE",
        help="node dispatched again inside a declared repair cycle (repeatable)",
    )
    args = parser.parse_args(argv)
    return collect(args)


if __name__ == "__main__":
    sys.exit(main())