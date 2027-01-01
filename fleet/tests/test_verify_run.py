"""End-to-end tests for the fleet run verifier.

The recorded run was executed against fleet/expansion-dag-l14.json, the graph
that run ran under. A run is always judged against its own graph: the current
graph adds the per area verify nodes from L15, and a later run is collected
against that one. The verifier therefore takes the graph from run.json when no
--graph is given, and an explicit --graph still wins.

The fixture loads the recorded run directory (run.json, delegation.json and
events.jsonl) into a temporary repository, with run.json pointing at the copy
of the L14 graph in that repository, then the verifier must accept it. That
recorded run ships in the repository under
fleet/tests/fixtures/expansion-20261217T0544Z, so a clean checkout carries it
and the test never depends on a path outside the clone. The archived delegation
ledger was rotated away, so the run cannot be re-collected here; the recorded
files are the evidence. Four tampered copies must each be rejected: a deleted
dispatch record, a duplicated dispatch record, a spawn depth of two, and an
emptied events.jsonl.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
VERIFIER = REPO / "fleet" / "verify_run.py"
GRAPH = REPO / "fleet" / "expansion-dag-l14.json"
CURRENT_GRAPH = REPO / "fleet" / "expansion-dag.json"
# The recorded run ships in the repository so a clean checkout has it.
FIXTURE_RUN = REPO / "fleet" / "tests" / "fixtures" / "expansion-20261217T0544Z"
RUN_ID = "test-expansion-20261217T0000Z"

CHECK_NAMES = (
    "one_dispatch_per_specialist",
    "real_child_session",
    "tool_calls_present",
    "spawn_depth_flat",
    "events_cover_nodes",
)


def run_command(command, cwd=None):
    return subprocess.run(command, capture_output=True, text=True, cwd=cwd)


def verifier_command(run_dir, graph=None):
    command = [sys.executable, str(VERIFIER), str(run_dir)]
    if graph:
        command += ["--graph", str(graph)]
    return command


def load_archived_run(repo, run_graph_name):
    """Copy the recorded run into repo and point its run.json at that repository's graph."""
    run_dir = repo / ".omh" / "runtime" / "runs" / RUN_ID
    shutil.copytree(FIXTURE_RUN, run_dir)
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    run["dag_file"] = str(repo / "fleet" / run_graph_name)
    (run_dir / "run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    return run_dir


@pytest.fixture(scope="session")
def good_run(tmp_path_factory):
    """The recorded expansion run in a repository whose default graph is the L14 graph it ran under."""
    workspace = tmp_path_factory.mktemp("fleet-run")
    repo = workspace / "repo"
    (repo / "fleet").mkdir(parents=True)
    shutil.copyfile(GRAPH, repo / "fleet" / "expansion-dag.json")
    return load_archived_run(repo, "expansion-dag.json")


@pytest.fixture(scope="session")
def good_run_repo(tmp_path_factory):
    """The recorded expansion run under the L14 graph, in a repository whose default graph is the current 17 node one."""
    workspace = tmp_path_factory.mktemp("fleet-run-default")
    repo = workspace / "repo"
    (repo / "fleet").mkdir(parents=True)
    shutil.copyfile(CURRENT_GRAPH, repo / "fleet" / "expansion-dag.json")
    shutil.copyfile(GRAPH, repo / "fleet" / "expansion-dag-l14.json")
    return repo, load_archived_run(repo, "expansion-dag-l14.json")


def copy_run(source, tmp_path):
    """Copy a recorded run into a per-test temporary directory."""
    destination = tmp_path / "run"
    shutil.copytree(source, destination)
    return destination


def rewrite_json(path, mutate):
    """Load a json file, mutate it in place and write it back."""
    data = json.loads(path.read_text(encoding="utf-8"))
    mutate(data)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def expect_failure(run_dir, expected_check):
    """Assert the verifier rejects a tampered run on the named check."""
    result = run_command(verifier_command(run_dir))
    assert result.returncode == 1, f"expected exit 1, got 0\n{result.stdout}"
    assert "RESULT FAIL" in result.stdout
    assert f"FAIL {expected_check}" in result.stdout
    return result


def test_collected_run_passes_verification(good_run):
    result = run_command(verifier_command(good_run))
    assert result.returncode == 0, result.stdout
    assert "RESULT PASS" in result.stdout
    for name in CHECK_NAMES:
        assert f"PASS {name}" in result.stdout


def test_one_record_per_specialist(good_run):
    delegation = json.loads((good_run / "delegation.json").read_text(encoding="utf-8"))
    graph = json.loads(GRAPH.read_text(encoding="utf-8"))
    expected = [node["id"] for node in graph["nodes"]]
    records = delegation["nodes"]

    assert len(expected) >= 10, "the graph must keep the ten specialist roles"
    assert len(records) == len(expected)
    assert sorted(record["node"] for record in records) == sorted(expected)
    assert delegation["checks"]["one_dispatch_per_specialist"] is True
    assert delegation["checks"]["unknown_nodes"] == []
    assert delegation["checks"]["missing_nodes"] == []


def test_deleted_dispatch_record(good_run, tmp_path):
    run_dir = copy_run(good_run, tmp_path)

    def drop_first(data):
        graph = json.loads(GRAPH.read_text(encoding="utf-8"))
        assert len(data["nodes"]) == len(graph["nodes"])
        data["nodes"].pop(0)

    rewrite_json(run_dir / "delegation.json", drop_first)
    expect_failure(run_dir, "one_dispatch_per_specialist")


def test_duplicated_dispatch_record(good_run, tmp_path):
    run_dir = copy_run(good_run, tmp_path)

    def duplicate_first(data):
        data["nodes"].append(dict(data["nodes"][0]))

    rewrite_json(run_dir / "delegation.json", duplicate_first)
    expect_failure(run_dir, "one_dispatch_per_specialist")


def test_spawn_depth_two(good_run, tmp_path):
    run_dir = copy_run(good_run, tmp_path)

    def deepen(data):
        data["nodes"][0]["spawn_depth"] = 2

    rewrite_json(run_dir / "delegation.json", deepen)
    expect_failure(run_dir, "spawn_depth_flat")


def test_empty_events(good_run, tmp_path):
    run_dir = copy_run(good_run, tmp_path)
    (run_dir / "events.jsonl").write_text("", encoding="utf-8")

    result = expect_failure(run_dir, "tool_calls_present")
    assert "FAIL events_cover_nodes" in result.stdout


def test_verifier_defaults_to_the_graph_the_run_used(good_run_repo):
    """No --graph: the verifier must judge the run with the graph run.json records, not the current default."""
    repo, run_dir = good_run_repo
    result = run_command(verifier_command(run_dir))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESULT PASS" in result.stdout
    assert "run.json dag_file" in result.stdout
    assert "expansion-dag-l14.json" in result.stdout


def test_current_graph_is_wrong_for_an_older_run(good_run_repo):
    """The same run fails when explicitly judged against the current 17 node graph, which is the old default."""
    repo, run_dir = good_run_repo
    result = run_command(verifier_command(run_dir, graph=repo / "fleet" / "expansion-dag.json"))
    assert result.returncode == 1, result.stdout
    assert "RESULT FAIL" in result.stdout
    assert "FAIL one_dispatch_per_specialist" in result.stdout


def test_verifier_falls_back_to_default_graph_without_dag_file(good_run, tmp_path):
    """A run that names no graph falls back to the repository default rather than failing on a missing path."""
    run_dir = copy_run(good_run, tmp_path)
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    run.pop("dag_file", None)
    (run_dir / "run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")

    default_repo = tmp_path / "default-repo"
    (default_repo / "fleet").mkdir(parents=True)
    shutil.copyfile(GRAPH, default_repo / "fleet" / "expansion-dag.json")

    result = run_command(verifier_command(run_dir), cwd=str(default_repo))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESULT PASS" in result.stdout
    assert "(default)" in result.stdout