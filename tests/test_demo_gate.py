"""Tests for fleet/demo_gate.py, the demo's last gate.

`scripts/demo.sh` may only print a decision when the recorded run supports it.
These tests build a run on disk, then break one thing at a time, so every
refusal is proven offline: no model call and no network.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "fleet" / "demo_gate.py"
RUN_ID = "demo-test"
NODES = ("financial-analyst", "cash-flow-analyst")


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _json(path, data):
    _write(path, json.dumps(data, indent=2) + "\n")


def _counts_line(settled=2, accepted=2, failed=0, blocked=0, escalated=0):
    return (
        f"settled={settled} accepted={accepted} failed={failed} "
        f"blocked={blocked} escalated={escalated}\n"
    )


def build_run(repo: Path) -> dict:
    """One complete, acceptable run on disk."""
    run_dir = repo / ".omh" / "runtime" / "runs" / RUN_ID
    demo_dir = repo / ".omh" / "runtime" / "demo" / RUN_ID
    out_dir = repo / "fleet" / "scenarios" / "expansion" / "out" / RUN_ID

    _json(
        run_dir / "delegation.json",
        {
            "nodes": [
                {"node": node, "exit_reason": "completed", "child_session_id": f"child-{node}"}
                for node in NODES
            ]
        },
    )

    files = []
    for node in NODES:
        payload = json.dumps({"node": node, "figures": [{"key": f"{node}.figure", "value": "1"}]}).encode("utf-8")
        stored = f"evidence/{node}.json"
        (run_dir / stored).parent.mkdir(parents=True, exist_ok=True)
        (run_dir / stored).write_bytes(payload)
        files.append(
            {
                "node": node,
                "stored": stored,
                "present": True,
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    _json(run_dir / "evidence" / "index.json", {"files": files})

    _write(run_dir / "transcript.txt", "AWAITING THE DIRECTOR\nstatus awaiting_director\n")
    _json(run_dir / "artefact.json", {"figures": [{"key": "cash.close", "value": "911050.00"}]})
    _json(out_dir / "artefact.json", {"figures": [{"key": "cash.close", "value": "911050.00"}]})
    _write(out_dir / "transcript.txt", "AWAITING THE DIRECTOR\nstatus awaiting_director\n")
    _write(demo_dir / "nodes.txt", _counts_line() + "".join(f"{node} accepted\n" for node in NODES))
    _write(demo_dir / "verify-scenario.txt", "check schema PASS\ncheck decision point PASS\nRESULT PASS\n")

    return {"repo": repo, "run_dir": run_dir, "demo_dir": demo_dir, "out_dir": out_dir}


def gate(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GATE), "--run-id", RUN_ID, "--repo", str(repo)],
        capture_output=True,
        text=True,
    )


def test_complete_run_passes(tmp_path):
    build_run(tmp_path)
    result = gate(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "GATE PASS" in result.stdout
    assert "2 nodes settled accepted" in result.stdout


def test_blocked_node_fails(tmp_path):
    paths = build_run(tmp_path)
    _write(
        paths["demo_dir"] / "nodes.txt",
        _counts_line(settled=2, accepted=1, blocked=1) + "financial-analyst blocked\ncash-flow-analyst accepted\n",
    )
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "GATE FAIL" in result.stdout
    assert "financial-analyst blocked" in result.stdout


def test_child_that_did_not_complete_fails(tmp_path):
    paths = build_run(tmp_path)
    delegation = {"nodes": [{"node": NODES[0], "exit_reason": "error"}, {"node": NODES[1], "exit_reason": "completed"}]}
    _json(paths["run_dir"] / "delegation.json", delegation)
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "did not complete" in result.stdout


def test_missing_transcript_fails(tmp_path):
    paths = build_run(tmp_path)
    (paths["run_dir"] / "transcript.txt").unlink()
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "missing transcript" in result.stdout


def test_empty_transcript_fails(tmp_path):
    paths = build_run(tmp_path)
    _write(paths["out_dir"] / "transcript.txt", "   \n")
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "is empty" in result.stdout


def test_missing_evidence_file_fails(tmp_path):
    paths = build_run(tmp_path)
    (paths["run_dir"] / "evidence" / f"{NODES[0]}.json").unlink()
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "is missing" in result.stdout


def test_evidence_sha_mismatch_fails(tmp_path):
    paths = build_run(tmp_path)
    _write(paths["run_dir"] / "evidence" / f"{NODES[1]}.json", '{"node": "cash-flow-analyst", "tampered": true}\n')
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "sha256" in result.stdout


def test_artefact_without_figures_fails(tmp_path):
    paths = build_run(tmp_path)
    _json(paths["run_dir"] / "artefact.json", {"figures": []})
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "no figures" in result.stdout


def test_scenario_validation_must_pass(tmp_path):
    paths = build_run(tmp_path)
    _write(paths["demo_dir"] / "verify-scenario.txt", "check schema FAIL\nRESULT FAIL\n")
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "RESULT PASS" in result.stdout


def test_settled_but_not_accepted_fails(tmp_path):
    paths = build_run(tmp_path)
    _write(paths["demo_dir"] / "nodes.txt", _counts_line() + "financial-analyst failed\ncash-flow-analyst accepted\n")
    result = gate(tmp_path)
    assert result.returncode == 1
    assert "financial-analyst failed" in result.stdout
