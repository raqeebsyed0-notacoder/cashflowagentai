#!/usr/bin/env python3
"""The demo's last gate: refuse a recorded run that cannot support a decision.

`scripts/demo.sh` runs the fleet, collects the run and lets the deterministic
scenario answer the question. This gate runs after that and before the command
prints a decision. It exits 0 only when the recorded run can actually explain
the answer it produced:

  1. every graph node has one delegation record and its child completed,
  2. every node was settled accepted, with no failed, blocked or escalated node,
  3. every node output is in the evidence directory with the sha256 the index
     recorded,
  4. the scenario left a non empty transcript and an artefact with figures,
  5. the scenario's own validation says RESULT PASS.

Any other state exits 1 with one line naming the first fault, so the command
fails instead of presenting a run the graph cannot explain.

    python3 fleet/demo_gate.py --run-id demo-a
    python3 fleet/demo_gate.py --run-id demo-a --repo /path/to/repo

It reads files only: no network, no model call, no write.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ACCEPTED = "accepted"


class Fault(Exception):
    """One reason the gate refuses a run."""


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise Fault(f"missing {path}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise Fault(f"cannot read {path}: {exc}") from exc


def parse_nodes(path):
    """Read nodes.txt: the counts line, then one '<node> <outcome>' per line."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise Fault(f"missing {path}") from exc
    except OSError as exc:
        raise Fault(f"cannot read {path}: {exc}") from exc
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise Fault(f"{path} is empty")
    counts = {}
    for field in lines[0].split():
        name, separator, value = field.partition("=")
        if not separator or not value.lstrip("-").isdigit():
            raise Fault(f"{path}: first line is not the settle counts: {lines[0]!r}")
        counts[name] = int(value)
    outcomes = {}
    for line in lines[1:]:
        parts = line.split()
        if len(parts) != 2:
            raise Fault(f"{path}: not a '<node> <outcome>' line: {line!r}")
        outcomes[parts[0]] = parts[1]
    return counts, outcomes


def check_delegation(run_dir):
    delegation = load_json(run_dir / "delegation.json")
    if not isinstance(delegation, dict) or not isinstance(delegation.get("nodes"), list):
        raise Fault(f"{run_dir / 'delegation.json'} has no nodes list")
    nodes = delegation["nodes"]
    if not nodes:
        raise Fault(f"{run_dir / 'delegation.json'} has no node records")
    by_node = {}
    for record in nodes:
        if not isinstance(record, dict) or not record.get("node"):
            raise Fault(f"{run_dir / 'delegation.json'} has a record without a node")
        if record["node"] in by_node:
            raise Fault(f"node {record['node']} has more than one delegation record")
        by_node[record["node"]] = record
    unfinished = sorted(
        node for node, record in by_node.items()
        if record.get("completion") == "blocked" or record.get("exit_reason") != "completed"
    )
    if unfinished:
        raise Fault("node(s) whose child did not complete: " + ", ".join(unfinished))
    return by_node


def check_settlement(demo_dir, node_ids):
    counts, outcomes = parse_nodes(demo_dir / "nodes.txt")
    for name in ("settled", "accepted", "failed", "blocked", "escalated"):
        if name not in counts:
            raise Fault(f"{demo_dir / 'nodes.txt'} has no {name} count")
    stopped = sorted(node for node, state in outcomes.items() if state != ACCEPTED)
    if stopped:
        detail = ", ".join(f"{node} {outcomes[node]}" for node in stopped)
        raise Fault("node(s) not settled accepted: " + detail)
    for name in ("failed", "blocked", "escalated"):
        if counts[name]:
            raise Fault(f"the run reported {name}={counts[name]}")
    if counts["settled"] != counts["accepted"]:
        raise Fault(f"settled {counts['settled']} but accepted {counts['accepted']}")
    missing = sorted(set(node_ids) - set(outcomes))
    if missing:
        raise Fault("node(s) without a settle outcome: " + ", ".join(missing))
    unknown = sorted(set(outcomes) - set(node_ids))
    if unknown:
        raise Fault("settle outcome(s) outside the graph: " + ", ".join(unknown))
    if counts["accepted"] != len(node_ids):
        raise Fault(f"{counts['accepted']} nodes accepted but the graph names {len(node_ids)}")
    return counts, outcomes


def check_evidence(run_dir, node_ids):
    index = load_json(run_dir / "evidence" / "index.json")
    if not isinstance(index, dict) or not isinstance(index.get("files"), list):
        raise Fault(f"{run_dir / 'evidence' / 'index.json'} has no files list")
    files = index["files"]
    if not files:
        raise Fault(f"{run_dir / 'evidence' / 'index.json'} holds no evidence records")
    seen = set()
    for record in files:
        if not isinstance(record, dict) or not record.get("node"):
            raise Fault("an evidence record names no node")
        node = record["node"]
        seen.add(node)
        if not record.get("present"):
            raise Fault(f"node {node} left no output in the run's evidence")
        stored = run_dir / str(record.get("stored") or "")
        if not stored.is_file():
            raise Fault(f"node {node}: evidence file {stored.name} is missing")
        digest = hashlib.sha256(stored.read_bytes()).hexdigest()
        if record.get("sha256") and record["sha256"] != digest:
            raise Fault(f"node {node}: output sha256 {digest} does not match the collected {record['sha256']}")
    missing = sorted(set(node_ids) - seen)
    if missing:
        raise Fault("node(s) without an evidence record: " + ", ".join(missing))
    return files


def check_transcript(run_dir, out_dir):
    for path in (run_dir / "transcript.txt", out_dir / "transcript.txt"):
        try:
            text = Path(path).read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise Fault(f"missing transcript {path}") from exc
        except OSError as exc:
            raise Fault(f"cannot read {path}: {exc}") from exc
        if not text.strip():
            raise Fault(f"transcript {path} is empty")


def check_artefact(run_dir, out_dir):
    figures = 0
    for path in (run_dir / "artefact.json", out_dir / "artefact.json"):
        artefact = load_json(path)
        found = artefact.get("figures") if isinstance(artefact, dict) else None
        if not isinstance(found, list) or not found:
            raise Fault(f"{path} carries no figures")
        figures = max(figures, len(found))
    return figures


def check_validation(demo_dir):
    path = demo_dir / "verify-scenario.txt"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise Fault(f"missing scenario validation {path}") from exc
    except OSError as exc:
        raise Fault(f"cannot read {path}: {exc}") from exc
    if "RESULT PASS" not in text:
        raise Fault(f"{path} does not say RESULT PASS")


def run_gate(repo, run_id):
    run_dir = repo / ".omh" / "runtime" / "runs" / run_id
    demo_dir = repo / ".omh" / "runtime" / "demo" / run_id
    out_dir = repo / "fleet" / "scenarios" / "expansion" / "out" / run_id
    if not run_dir.is_dir():
        raise Fault(f"no collected run at {run_dir}")
    if not demo_dir.is_dir():
        raise Fault(f"no demo record at {demo_dir}")
    by_node = check_delegation(run_dir)
    node_ids = sorted(by_node)
    counts, _outcomes = check_settlement(demo_dir, node_ids)
    check_evidence(run_dir, node_ids)
    check_transcript(run_dir, out_dir)
    figures = check_artefact(run_dir, out_dir)
    check_validation(demo_dir)
    return len(node_ids), figures, counts


def main(argv=None):
    parser = argparse.ArgumentParser(description="Refuse a recorded demo run that cannot support its decision.")
    parser.add_argument("--run-id", required=True, help="run directory name")
    parser.add_argument("--repo", default=".", help="repository root (default: the current directory)")
    args = parser.parse_args(argv)

    try:
        nodes, figures, _counts = run_gate(Path(args.repo).resolve(), args.run_id)
    except Fault as exc:
        print(f"GATE FAIL: {exc}")
        return 1
    print(f"GATE PASS: {nodes} nodes settled accepted, {figures} figures, transcripts and validation present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
