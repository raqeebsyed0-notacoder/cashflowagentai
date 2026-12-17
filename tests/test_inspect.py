"""Tests for the fleet run inspection view.

Every test reads a run directory on disk.  The fixture is written here so the
suite stays offline and deterministic, and one test reads the archived live run
when it is present on this machine.  Nothing reaches the network or a model.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cashflow import inspect as view

REPO_ROOT = Path(__file__).resolve().parents[1]
ARCHIVED_RUN = REPO_ROOT / ".omh" / "runtime" / "runs" / "expansion-20261217T0544Z"

DISPATCHED = ("financial-analyst", "run-verification", "verification-gate")
GHOST = "ghost-node"


def write_json(path: Path, payload) -> Path:
    """Write a json file, creating its directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def delegation_node(node: str, child: str, tools: dict, total: int, exit_reason: str = "completed") -> dict:
    """One delegation record shaped like the collector writes it."""
    return {
        "node": node,
        "goal": f"work for {node}",
        "call_id": f"call-{child}",
        "task_index": 0,
        "child_session_id": child,
        "parent_session_id": "lead-session",
        "role": "leaf",
        "spawn_depth": 1,
        "exit_reason": exit_reason,
        "tool_calls": tools,
        "tool_call_total": total,
        "started_at": 1797484781.2,
    }


def totals(models, calls, input_tokens, output_tokens, estimated, actual=0.0) -> dict:
    """One cost totals object shaped like the collector writes it."""
    return {
        "api_call_count": calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "reasoning_tokens": 0,
        "estimated_cost_usd": estimated,
        "actual_cost_usd": actual,
        "models": models,
    }


def build_run(root: Path, with_routing: bool = True) -> Path:
    """Write a small run directory: two dispatched nodes, one verify node, one ghost."""
    run_dir = root / "runs" / "fixture-20260101T000000Z"
    (run_dir / "evidence").mkdir(parents=True, exist_ok=True)

    write_json(
        run_dir / "run.json",
        {
            "schema_version": "cashflow_fleet_run/v1",
            "run_id": "fixture-20260101T000000Z",
            "dag_run": "fixture",
            "goal": "a fixture run for the inspection view",
            "dag_file": "fleet/expansion-dag.json",
            "node_count": 3,
            "dispatch_count": 3,
            "provenance": {
                "state_db": "/tmp/state.db",
                "ledger": "/tmp/ledger.json",
                "collected_by": "fleet/collect_delegation.py",
            },
            "created_at": "2026-01-01T00:00:00Z",
        },
    )

    nodes = [
        delegation_node("financial-analyst", "child-a", {"terminal": 3, "write_file": 1}, 4),
        delegation_node("run-verification", "child-b", {"read_file": 2, "terminal": 4}, 6),
        delegation_node("verification-gate", "child-c", {"read_file": 1}, 1),
    ]
    write_json(
        run_dir / "delegation.json",
        {
            "schema_version": "cashflow_fleet_delegation/v1",
            "run": "fixture",
            "run_id": "fixture-20260101T000000Z",
            "nodes": nodes,
            "checks": {"one_dispatch_per_specialist": True, "max_spawn_depth": 1},
        },
    )

    route = {"label": "sub3", "model": "test/model-a", "provider": "test", "reasoning_effort": "high"}
    if with_routing:
        write_json(
            run_dir / "routing.json",
            {
                "schema_version": "cashflow_fleet_routing/v1",
                "run_id": "fixture-20260101T000000Z",
                "lead_sessions": ["lead-session"],
                "nodes": [
                    {"node": "financial-analyst", "role": "build", "category": "deep", "route": route},
                    {"node": "run-verification", "role": "verify", "category": "review-deep", "route": route},
                    {"node": "verification-gate", "role": "verify", "category": "review-deep", "route": None},
                    {"node": GHOST, "role": "build", "category": "quick", "route": route},
                ],
            },
        )

    write_json(
        run_dir / "cost.json",
        {
            "schema_version": "cashflow_fleet_cost/v1",
            "run_id": "fixture-20260101T000000Z",
            "available": True,
            "nodes": [
                {"node": "financial-analyst", "child_session_id": "child-a", "models": [], "totals": totals(["test/model-a"], 3, 1200, 300, 0.5, 0.25)},
                {"node": "run-verification", "child_session_id": "child-b", "models": [], "totals": totals(["test/model-a"], 2, 800, 120, 0.125)},
                {"node": "verification-gate", "child_session_id": "child-c", "models": [], "totals": totals(["test/model-a"], 1, 200, 40, 0.0)},
                {"node": GHOST, "child_session_id": "child-x", "models": [], "totals": totals(["test/model-a"], 9, 9999, 999, 9.0)},
            ],
            "lead": [{"session_id": "lead-session", "models": [], "totals": totals(["test/model-lead"], 4, 5000, 700, 0.25)}],
            "totals": totals(["test/model-a", "test/model-lead"], 10, 7200, 1160, 0.875),
        },
    )

    events = []
    for node in DISPATCHED:
        events.append({"event": "child_dispatched", "node": node, "child_session_id": f"child-{node}"})
        events.append({"event": "child_tool_calls", "node": node, "tools": {}, "total": 1})
        events.append({"event": "child_finished", "node": node, "exit_reason": "completed"})
    (run_dir / "events.jsonl").write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")

    write_json(
        run_dir / "evidence" / "financial-analyst.json",
        {"node": "financial-analyst", "area": "margin", "match": True, "mismatched_keys": [], "engine": "recompute"},
    )
    write_json(
        run_dir / "evidence" / "run-verification.json",
        {
            "node": "run-verification",
            "verdict": "accepted",
            "checks": [
                {"id": "C1", "pass": True, "shown": "six areas equal the dump output", "command": "dump"},
                {"id": "C2", "pass": False, "shown": "one area differed", "command": "recompute"},
            ],
            "mismatches": [],
        },
    )
    write_json(
        run_dir / "evidence" / "verification-gate.json",
        {
            "node": "verification-gate",
            "verification_verdict": "accepted",
            "verified": True,
            "recommendation": "revenue-expansion",
            "blocked_reason": "",
        },
    )
    write_json(run_dir / "evidence" / "ghost.json", {"node": GHOST, "match": True, "area": "ghost"})
    write_json(
        run_dir / "evidence" / "index.json",
        {
            "schema_version": "cashflow_fleet_evidence/v1",
            "files": [
                {"node": "financial-analyst", "source": "fleet/outbox/financial-analyst.json", "stored": "evidence/financial-analyst.json", "present": True, "sha256": "a" * 64, "bytes": 120},
                {"node": "run-verification", "source": "fleet/outbox/verification-run.json", "stored": "evidence/run-verification.json", "present": True, "sha256": "b" * 64, "bytes": 240},
                {"node": "verification-gate", "source": "fleet/outbox/verification-gate.json", "stored": "evidence/verification-gate.json", "present": True, "sha256": "c" * 64, "bytes": 90},
                {"node": GHOST, "source": "fleet/outbox/ghost.json", "stored": "evidence/ghost.json", "present": True, "sha256": "d" * 64, "bytes": 60},
            ],
        },
    )
    return run_dir


@pytest.fixture()
def run_dir(tmp_path) -> Path:
    """The fixture run directory."""
    return build_run(tmp_path)


def transcript(run_dir: Path) -> str:
    """Render the transcript of a run directory."""
    return view.render(view.load_run(run_dir))


def test_transcript_names_every_node_that_ran(run_dir):
    """Each dispatched node is named, and the routing section carries every node."""
    text = transcript(run_dir)
    loaded = view.load_run(run_dir)
    assert loaded.node_ids == list(DISPATCHED)
    for node in DISPATCHED:
        assert text.count(node) >= 3, f"{node} is not named across the sections"
    assert "ROUTING DECISIONS (3)" in text
    assert "DELEGATION AND TOOL USE (3)" in text


def test_node_absent_from_delegation_is_absent_from_the_view(run_dir):
    """A node that is only in routing, cost or evidence never reaches the view."""
    loaded = view.load_run(run_dir)
    text = transcript(run_dir)
    assert GHOST not in text
    assert GHOST not in json.dumps(view.to_dict(loaded))
    assert [row["node"] for row in view.to_dict(loaded)["nodes"]] == list(DISPATCHED)
    assert loaded.ignored == 1


def test_every_verdict_and_every_check_that_fired_is_printed(run_dir):
    """Verdicts and the individual checks inside an artefact both appear."""
    text = transcript(run_dir)
    assert "VERDICT financial-analyst accepted: margin match true, 0 mismatched keys" in text
    assert "VERDICT verification-gate approved: verified true for revenue-expansion" in text
    assert "VERDICT run-verification accepted: 2 checks, 1 passed" in text
    assert "CHECK C1 pass at run-verification" in text
    assert "CHECK C2 fail at run-verification" in text


def add_evidence_node(run_dir: Path, node: str, payload: dict) -> None:
    """Register one more dispatched node with an artefact in the run directory."""
    delegation = json.loads((run_dir / "delegation.json").read_text(encoding="utf-8"))
    delegation["nodes"].append(delegation_node(node, f"child-{node}", {"write_file": 1}, 1))
    write_json(run_dir / "delegation.json", delegation)

    index = json.loads((run_dir / "evidence" / "index.json").read_text(encoding="utf-8"))
    stored = f"evidence/{node}.json"
    index["files"].append(
        {"node": node, "source": f"fleet/outbox/{node}.json", "stored": stored, "present": True, "sha256": "e" * 64, "bytes": 80}
    )
    write_json(run_dir / "evidence" / "index.json", index)
    write_json(run_dir / stored, payload)


def test_blocked_nodes_and_actions_are_printed(tmp_path):
    """A blocked exit is named, and an approved action differs from a prepared one."""
    run_dir = build_run(tmp_path)
    delegation = json.loads((run_dir / "delegation.json").read_text(encoding="utf-8"))
    delegation["nodes"][0]["exit_reason"] = "blocked"
    write_json(run_dir / "delegation.json", delegation)
    add_evidence_node(
        run_dir,
        "operations-plan",
        {
            "node": "operations-plan",
            "executed": False,
            "workflows": [{"id": "wf-01", "approval_required": True}, {"id": "wf-02", "approval_required": True}],
        },
    )
    text = transcript(run_dir)
    assert "blocked node" in text
    assert "action wf-01" in text
    assert "2 prepared, nothing executed" in text


def test_cost_lines_carry_tokens_and_dollars(run_dir):
    """The cost block prints measured tokens, dollars and a total line."""
    text = transcript(run_dir)
    assert "COST" in text
    assert "1,200" in text
    assert "0.500000" in text
    assert "0.250000" in text
    assert "TOTAL" in text
    assert "the lead row is the whole dispatching session, not this run alone" in text


def test_missing_routing_is_reported_and_not_invented(tmp_path):
    """With no routing file the view says so instead of inventing a route."""
    run_dir = build_run(tmp_path, with_routing=False)
    loaded = view.load_run(run_dir)
    text = view.render(loaded)
    assert "routing.json" in loaded.missing
    assert "routing.json" in text
    assert text.count("route not recorded") == len(DISPATCHED)


def test_missing_cost_is_reported(tmp_path):
    """With no cost file the view says so instead of printing zero."""
    run_dir = build_run(tmp_path)
    (run_dir / "cost.json").unlink()
    text = transcript(run_dir)
    assert "cost is not recorded in this run" in text
    assert "cost.json" in text


def test_transcript_uses_no_em_dash_and_no_en_dash(run_dir):
    """The house rule holds in the printed output."""
    text = transcript(run_dir)
    assert "\u2014" not in text
    assert "\u2013" not in text


def test_cli_prints_the_transcript_and_json(run_dir, capsys):
    """The command line prints the transcript, and --json prints the same data."""
    assert view.main([str(run_dir)]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("CASHFLOW FLEET RUN INSPECTION")
    assert printed.rstrip().endswith("END OF TRANSCRIPT")

    assert view.main([str(run_dir), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [node["node"] for node in payload["nodes"]] == list(DISPATCHED)
    assert payload["cost"]["totals"]["input_tokens"] == 7200


def test_cli_fails_on_a_directory_without_a_delegation_record(tmp_path, capsys):
    """A directory that holds no delegation record is refused, not guessed."""
    empty = tmp_path / "empty"
    empty.mkdir()
    assert view.main([str(empty)]) == 1
    assert "delegation.json" in capsys.readouterr().err


@pytest.mark.skipif(not ARCHIVED_RUN.is_dir(), reason="archived live run is not on this machine")
def test_archived_live_run_transcript_is_complete():
    """The recorded live run prints every node, every verdict, every check and the cost."""
    loaded = view.load_run(ARCHIVED_RUN)
    assert loaded.missing == []
    assert len(loaded.node_ids) >= 10
    text = view.render(loaded)
    for node in loaded.node_ids:
        assert node in text, f"{node} is missing from the archived transcript"
    verdicts = view.verification_rows(loaded)
    assert verdicts, "the archived run records no verification verdict"
    for row in verdicts:
        assert row["status"] in ("accepted", "approved", "pass"), row
        assert row["node"] in text
    assert "CHECK C1 pass" in text
    assert "COST" in text and "TOTAL" in text
    assert "ROUTING DECISIONS" in text
    assert GHOST not in text


def test_repair_attempts_are_visible(tmp_path):
    """A node dispatched twice in a declared repair cycle shows both attempts."""
    run_dir = build_run(tmp_path)
    delegation = json.loads((run_dir / "delegation.json").read_text(encoding="utf-8"))
    settled = delegation["nodes"][0]
    settled["attempts"] = 2
    settled["repairs"] = [{"child_session_id": "child-superseded", "tool_call_total": 3, "exit_reason": "completed"}]
    write_json(run_dir / "delegation.json", delegation)
    text = transcript(run_dir)
    assert "repair: financial-analyst ran 2 times, superseded sessions child-superseded" in text


def test_approval_prose_marks_an_action_as_awaiting(tmp_path):
    """An approval field that is a sentence still reads as awaiting approval."""
    run_dir = build_run(tmp_path)
    add_evidence_node(
        run_dir,
        "approval-owner",
        {
            "node": "approval-owner",
            "executed": False,
            "workflows": [{"id": "wf-01", "approval_required": "Director approval before any workflow runs"}],
        },
    )
    text = transcript(run_dir)
    assert "action wf-01" in text
    assert "prepared, awaiting Director approval" in text
