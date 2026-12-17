#!/usr/bin/env python3
"""Print one recorded fleet run as a transcript a person can read.

The view is read only and local.  Every value comes from a file inside the run
directory (run.json, delegation.json, events.jsonl, routing.json, cost.json and
evidence/), so the transcript cannot say more than the run recorded.  A node
that is missing from delegation.json is missing from every section: the view
never fills a gap from the graph or from what a node said about itself.

    PYTHONPATH=src python3 -m cashflow.inspect .omh/runtime/runs/<run-id>
    PYTHONPATH=src python3 -m cashflow.inspect --list
    PYTHONPATH=src python3 -m cashflow.inspect <run-dir> --json

Exit status
-----------
0   the transcript was printed
1   the run directory cannot be read, or it holds no delegation record
2   a usage error

The transcript names every node that ran, the route each one was observed on,
the tools it called, the evidence it left, every verification verdict and every
check that fired, what was blocked or left for the Director, and the tokens and
cost spent.  It uses plain hyphens throughout, no em dash and no en dash.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

RUNS_RELATIVE = Path(".omh") / "runtime" / "runs"
RUN_FILES = ("run.json", "delegation.json", "events.jsonl", "routing.json", "cost.json")
COMPLETED = "completed"
MONEY = ("estimated_cost_usd", "actual_cost_usd")


@dataclass
class RunView:
    """Everything the view knows about one run, all of it read from disk."""

    run_dir: Path
    run: dict = field(default_factory=dict)
    nodes: list[dict] = field(default_factory=list)
    routing: dict = field(default_factory=dict)
    cost: dict = field(default_factory=dict)
    cost_lead: list[dict] = field(default_factory=list)
    cost_totals: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    artefacts: dict = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    ignored: int = 0

    @property
    def node_ids(self) -> list[str]:
        """The ids of the nodes that actually ran, in delegation order."""
        return [str(node["node"]) for node in self.nodes]


def read_json(path: Path):
    """Read a json object, or None when the file is absent or malformed."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def read_jsonl(path: Path) -> list[dict]:
    """Read a jsonl file, skipping blank and malformed lines."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            rows.append(payload)
    return rows


def by_node(payload):
    """Index a payload's node rows by node id, ignoring anything malformed."""
    rows = (payload or {}).get("nodes") if isinstance(payload, dict) else None
    found = {}
    for row in rows or []:
        if isinstance(row, dict) and row.get("node"):
            found[str(row["node"])] = row
    return found


def load_evidence_index(run_dir: Path):
    """Index the evidence records by node, or None when the index is absent."""
    payload = read_json(run_dir / "evidence" / "index.json")
    if payload is None:
        return None
    return by_node({"nodes": payload.get("files") or []})


def load_artefacts(run_dir: Path, evidence: dict) -> dict:
    """Parse each copied artefact, so its verdicts and checks can be read."""
    payloads = {}
    for node, record in evidence.items():
        stored = record.get("stored")
        if not record.get("present") or not stored:
            continue
        payload = read_json(run_dir / stored)
        if isinstance(payload, dict):
            payloads[node] = payload
    return payloads


def load_run(run_dir) -> RunView:
    """Read one run directory into a view, recording what was absent."""
    run_dir = Path(run_dir)
    view = RunView(run_dir=run_dir, run=read_json(run_dir / "run.json") or {})

    delegation = read_json(run_dir / "delegation.json")
    if delegation is None:
        view.missing.append("delegation.json")
    else:
        raw = delegation.get("nodes")
        view.nodes = [row for row in raw or [] if isinstance(row, dict) and row.get("node")]

    routing = read_json(run_dir / "routing.json")
    if routing is None:
        view.missing.append("routing.json")
    view.routing = by_node(routing)

    cost = read_json(run_dir / "cost.json")
    if cost is None:
        view.missing.append("cost.json")
    view.cost = by_node(cost)
    if isinstance(cost, dict):
        view.cost_lead = [row for row in cost.get("lead") or [] if isinstance(row, dict)]
        totals = cost.get("totals")
        view.cost_totals = totals if isinstance(totals, dict) else {}

    evidence = load_evidence_index(run_dir)
    if evidence is None:
        view.missing.append("evidence/index.json")
    view.evidence = evidence or {}
    view.artefacts = load_artefacts(run_dir, view.evidence)

    known = set(view.node_ids)
    strays = [node for node in set(view.routing) | set(view.cost) | set(view.evidence) if node not in known]
    view.ignored = len(strays)
    return view


def number(value) -> str:
    """Render a count with thousands separators, or a hyphen when unknown."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "-"
    return f"{int(value):,}"


def money(value) -> str:
    """Render a cost in US dollars with six decimals, or a hyphen when unknown."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "-"
    return f"{float(value):.6f}"


def table(header, rows) -> list[str]:
    """Render a fixed width table with a header row, indented for the transcript."""
    widths = []
    for index in range(len(header)):
        cells = [str(row[index]) for row in [header] + rows]
        widths.append(max(len(cell) for cell in cells))
    lines = []
    for row in [header] + rows:
        cells = [str(cell).ljust(widths[index]) for index, cell in enumerate(row)]
        lines.append("  " + "  ".join(cells).rstrip())
    return lines


def route_text(route) -> str:
    """One line naming the route a node was observed on, never an invented one."""
    if not isinstance(route, dict) or not route.get("model"):
        return "route not recorded"
    parts = [str(route.get("label") or "unlabelled"), str(route["model"])]
    if route.get("provider"):
        parts.append(f"via {route['provider']}")
    if route.get("reasoning_effort"):
        parts.append(f"effort {route['reasoning_effort']}")
    return " ".join(parts)


def tools_text(node) -> str:
    """The tool calls of one delegation record, by name, with the total."""
    counts = node.get("tool_calls") if isinstance(node.get("tool_calls"), dict) else {}
    total = node.get("tool_call_total")
    total_text = number(total) if isinstance(total, int) else "0"
    if not counts:
        return f"{total_text} (none recorded)"
    parts = ", ".join(f"{name} {count}" for name, count in sorted(counts.items()))
    return f"{total_text} ({parts})"


def header_lines(view) -> list[str]:
    """Run level facts, including what the run directory was missing."""
    run = view.run
    rows = [
        ("run directory", str(view.run_dir)),
        ("run id", str(run.get("run_id") or view.run_dir.name)),
        ("dag run", str(run.get("dag_run") or "not recorded")),
        ("goal", str(run.get("goal") or "not recorded")),
        ("graph file", str(run.get("dag_file") or "not recorded")),
        ("collector", str((run.get("provenance") or {}).get("collected_by") or "not recorded")),
        ("nodes", f"{number(run.get('node_count'))} declared, {number(run.get('dispatch_count'))} dispatched"),
        ("collected at", str(run.get("created_at") or "not recorded")),
        ("missing files", ", ".join(view.missing) if view.missing else "none"),
        ("records ignored", f"{view.ignored} record(s) named a node absent from delegation.json"),
    ]
    return ["RUN"] + table(("field", "value"), rows)


def routing_lines(view) -> list[str]:
    """The route each dispatched node was observed on, read from routing.json."""
    lines = [f"ROUTING DECISIONS ({len(view.nodes)})"]
    rows = []
    for node in view.nodes:
        node_id = str(node["node"])
        record = view.routing.get(node_id) or {}
        role = str(record.get("role") or "-")
        category = str(record.get("category") or "-")
        rows.append((node_id, role, category, route_text(record.get("route"))))
    lines.extend(table(("node", "role", "category", "route"), rows))
    if not rows:
        lines.append("  no node was dispatched in this run")
    return lines


def delegation_lines(view) -> list[str]:
    """The child session, exit reason, attempts and tool calls of every dispatched node."""
    lines = [f"DELEGATION AND TOOL USE ({len(view.nodes)})"]
    rows = []
    for node in view.nodes:
        depth = node.get("spawn_depth")
        rows.append(
            (
                str(node["node"]),
                str(node.get("child_session_id") or "-"),
                number(depth) if depth is not None else "-",
                str(node.get("exit_reason") or "not recorded"),
                number(node.get("attempts") or 1),
                tools_text(node),
            )
        )
    lines.extend(table(("node", "child session", "depth", "exit", "attempts", "tool calls"), rows))
    for node in view.nodes:
        repairs = node.get("repairs") or []
        if not repairs:
            continue
        superseded = ", ".join(str(item.get("child_session_id") or "unknown") for item in repairs)
        lines.append(f"  repair: {node['node']} ran {number(node.get('attempts'))} times, superseded sessions {superseded}")
    return lines


def evidence_lines(view) -> list[str]:
    """The artefact each node left, with its digest so drift is visible."""
    present = sum(1 for record in view.evidence.values() if record.get("present"))
    lines = [f"EVIDENCE ({present} of {len(view.nodes)} node outputs present in the run directory)"]
    rows = []
    for node_id in view.node_ids:
        record = view.evidence.get(node_id) or {}
        rows.append(
            (
                node_id,
                str(record.get("source") or "-"),
                "present" if record.get("present") else "MISSING",
                number(record.get("bytes")),
                str(record.get("sha256") or "-")[:12],
            )
        )
    lines.extend(table(("node", "file", "state", "bytes", "sha256"), rows))
    return lines


def verdict_of(payload):
    """Return the status and detail of the verdict an artefact carries, or None."""
    if "verification_verdict" in payload:
        status = "approved" if payload.get("verified") is True else "blocked"
        recommendation = payload.get("recommendation") or "recommendation not recorded"
        detail = f"verified {str(payload.get('verified')).lower()} for {recommendation}"
        if payload.get("blocked_reason"):
            detail = f"{detail}, blocked reason: {payload['blocked_reason']}"
        return status, detail
    if isinstance(payload.get("checks"), list) and "verdict" in payload:
        checks = [check for check in payload["checks"] if isinstance(check, dict)]
        passed = sum(1 for check in checks if check.get("pass") is True)
        return str(payload.get("verdict")), f"{len(checks)} checks, {passed} passed"
    if isinstance(payload.get("checked"), list):
        checked = [check for check in payload["checked"] if isinstance(check, dict)]
        matched = sum(1 for check in checked if check.get("match") is True)
        mismatched = len(payload.get("mismatches") or [])
        status = str(payload.get("verdict") or ("accepted" if not mismatched else "rejected"))
        return status, f"{len(checked)} checked, {matched} matched, {mismatched} mismatched"
    if "match" in payload:
        keys = payload.get("mismatched_keys") or []
        status = "accepted" if payload.get("match") is True else "rejected"
        area = payload.get("area") or "area not recorded"
        return status, f"{area} match {str(payload.get('match')).lower()}, {len(keys)} mismatched keys"
    return None


def verification_rows(view) -> list[dict]:
    """Every verdict and every check that fired, taken from the node artefacts."""
    rows = []
    for node_id in view.node_ids:
        payload = view.artefacts.get(node_id)
        if not isinstance(payload, dict):
            continue
        verdict = verdict_of(payload)
        if verdict is None:
            continue
        rows.append({"kind": "verdict", "node": node_id, "status": verdict[0], "detail": verdict[1]})
        for check in payload.get("checks") or []:
            if not isinstance(check, dict):
                continue
            shown = str(check.get("shown") or "").splitlines()
            rows.append(
                {
                    "kind": "check",
                    "node": node_id,
                    "check": str(check.get("id") or "?"),
                    "status": "pass" if check.get("pass") is True else "fail",
                    "detail": shown[0][:120] if shown else "no output recorded",
                }
            )
    return rows


def verification_lines(view) -> list[str]:
    """Print one line per verdict and one line per check that fired."""
    rows = verification_rows(view)
    verdicts = sum(1 for row in rows if row["kind"] == "verdict")
    lines = [f"VERIFICATION ({verdicts} verdicts, {len(rows) - verdicts} checks)"]
    for row in rows:
        if row["kind"] == "verdict":
            lines.append(f"  VERDICT {row['node']} {row['status']}: {row['detail']}")
        else:
            lines.append(f"  CHECK {row['check']} {row['status']} at {row['node']}: {row['detail']}")
    if not rows:
        lines.append("  no verification verdict is recorded in this run")
    return lines


def action_rows(view) -> list[tuple[str, str]]:
    """Actions an artefact prepared, with whether any of them was carried out."""
    rows = []
    for node_id in view.node_ids:
        payload = view.artefacts.get(node_id)
        if not isinstance(payload, dict) or not isinstance(payload.get("workflows"), list):
            continue
        workflows = [wf for wf in payload["workflows"] if isinstance(wf, dict)]
        executed = payload.get("executed") is True
        for workflow in workflows:
            if executed:
                state = "executed"
            elif workflow.get("approval_required"):
                state = "prepared, awaiting Director approval"
            else:
                state = "prepared, not executed"
            rows.append((f"action {workflow.get('id') or 'unnamed'}", state))
        executed_text = "executed" if executed else "nothing executed"
        rows.append(("execution", f"{len(workflows)} prepared, {executed_text}"))
    return rows


def decision_rows(view) -> list[tuple[str, str]]:
    """What was blocked, what the gate allowed, and what waits for the Director."""
    blocked = [node for node in view.nodes if node.get("exit_reason") != COMPLETED]
    if blocked:
        rows = [("blocked node", f"{node['node']}: {node.get('exit_reason') or 'reason not recorded'}") for node in blocked]
    else:
        rows = [("blocked nodes", f"none, {len(view.nodes)} of {len(view.nodes)} completed")]

    gate = [row for row in verification_rows(view) if row["kind"] == "verdict" and "verified" in row["detail"]]
    if gate:
        rows.append(("gate", f"{gate[0]['node']} {gate[0]['status']}, {gate[0]['detail']}"))
    else:
        rows.append(("gate", "no gate verdict is recorded in this run"))
    rows.extend(action_rows(view))
    return rows


def action_or_decision_lines(view) -> list[str]:
    """Print the decision and approval rows as a two column table."""
    return ["DECISIONS AND APPROVALS"] + table(("item", "state"), decision_rows(view))


def cost_lines(view) -> list[str]:
    """Tokens and dollars per node, for the lead session, and in total."""
    lines = ["COST"]
    if not view.cost:
        lines.append("  cost is not recorded in this run, cost.json is absent")
        return lines
    rows = []
    for node_id in view.node_ids:
        totals = (view.cost.get(node_id) or {}).get("totals") or {}
        rows.append(
            (
                node_id,
                ", ".join(totals.get("models") or ["model not recorded"]),
                number(totals.get("api_call_count")),
                number(totals.get("input_tokens")),
                number(totals.get("output_tokens")),
                number(totals.get("cache_read_tokens")),
                money(totals.get("estimated_cost_usd")),
                money(totals.get("actual_cost_usd")),
            )
        )
    for lead in view.cost_lead:
        totals = lead.get("totals") or {}
        session = str(lead.get("session_id") or "")
        rows.append(
            (
                f"lead session {session[:20]}",
                ", ".join(totals.get("models") or ["model not recorded"]),
                number(totals.get("api_call_count")),
                number(totals.get("input_tokens")),
                number(totals.get("output_tokens")),
                number(totals.get("cache_read_tokens")),
                money(totals.get("estimated_cost_usd")),
                money(totals.get("actual_cost_usd")),
            )
        )
    totals = view.cost_totals
    rows.append(
        (
            "TOTAL",
            ", ".join(totals.get("models") or []),
            number(totals.get("api_call_count")),
            number(totals.get("input_tokens")),
            number(totals.get("output_tokens")),
            number(totals.get("cache_read_tokens")),
            money(totals.get("estimated_cost_usd")),
            money(totals.get("actual_cost_usd")),
        )
    )
    header = ("node or session", "model", "calls", "input", "output", "cache read", "estimated usd", "actual usd")
    lines.extend(table(header, rows))
    lines.append("  the lead row is the whole dispatching session, not this run alone")
    return lines


def render(view) -> str:
    """The whole transcript, one section after another."""
    blocks = [
        header_lines(view),
        routing_lines(view),
        delegation_lines(view),
        evidence_lines(view),
        verification_lines(view),
        action_or_decision_lines(view),
        cost_lines(view),
    ]
    lines = ["CASHFLOW FLEET RUN INSPECTION", ""]
    for block in blocks:
        lines.extend(block)
        lines.append("")
    lines.append("END OF TRANSCRIPT")
    return "\n".join(lines)


def node_record(view, node) -> dict:
    """One node's delegation record plus the route, evidence and cost read for it."""
    node_id = str(node["node"])
    return {
        "node": node_id,
        "delegation": node,
        "routing": view.routing.get(node_id),
        "evidence": view.evidence.get(node_id),
        "cost": view.cost.get(node_id),
    }


def to_dict(view) -> dict:
    """The same content as the transcript, as data."""
    return {
        "run_directory": str(view.run_dir),
        "run": view.run,
        "missing": view.missing,
        "records_ignored": view.ignored,
        "nodes": [node_record(view, node) for node in view.nodes],
        "verification": verification_rows(view),
        "decisions": [{"item": item, "state": state} for item, state in decision_rows(view)],
        "cost": {"totals": view.cost_totals, "lead": view.cost_lead},
    }


def find_runs_dir(start=None):
    """Find the repository's recorded runs directory, walking up from here."""
    current = Path(start or Path.cwd()).resolve()
    for candidate in [current, *current.parents]:
        runs = candidate / RUNS_RELATIVE
        if runs.is_dir():
            return runs
    return None


def list_runs(runs_dir) -> list[Path]:
    """Every recorded run directory, newest first, judged by delegation.json."""
    if not runs_dir or not Path(runs_dir).is_dir():
        return []
    found = [path for path in Path(runs_dir).iterdir() if (path / "delegation.json").is_file()]
    return sorted(found, key=lambda path: (path / "delegation.json").stat().st_mtime, reverse=True)


def resolve_run_dir(value, runs_dir):
    """Resolve a run directory, a run id under the runs directory, or the newest run."""
    if value:
        candidate = Path(value)
        if candidate.is_dir():
            return candidate
        if runs_dir and (Path(runs_dir) / value).is_dir():
            return Path(runs_dir) / value
        return None
    recorded = list_runs(runs_dir)
    return recorded[0] if recorded else None


def main(argv=None) -> int:
    """Print the transcript of one recorded run, or list what is on disk."""
    parser = argparse.ArgumentParser(description="Print one recorded fleet run as a readable transcript.")
    parser.add_argument("run_dir", nargs="?", default=None, help="run directory, or a run id under .omh/runtime/runs")
    parser.add_argument("--json", action="store_true", help="print the view as json instead of a transcript")
    parser.add_argument("--list", action="store_true", help="list recorded runs, newest first")
    args = parser.parse_args(argv)

    runs_dir = find_runs_dir()
    if args.list:
        for path in list_runs(runs_dir):
            print(path.name)
        return 0

    run_dir = resolve_run_dir(args.run_dir, runs_dir)
    if run_dir is None:
        print("no recorded run directory found", file=sys.stderr)
        return 1
    view = load_run(run_dir)
    if "delegation.json" in view.missing:
        print(f"cannot read {Path(run_dir) / 'delegation.json'}", file=sys.stderr)
        return 1
    print(json.dumps(to_dict(view), indent=2, ensure_ascii=False) if args.json else render(view))
    return 0


if __name__ == "__main__":
    sys.exit(main())

