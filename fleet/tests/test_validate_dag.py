"""Tests for the cashflow fleet DAG validator.

The real graph must validate cleanly; every mutation listed in the task must
make the CLI exit 1 with a specific problem.
"""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

FLEET_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = FLEET_DIR.parent
DAG_PATH = REPO_ROOT / "fleet" / "expansion-dag.json"
VALIDATOR = FLEET_DIR / "validate_dag.py"

sys.path.insert(0, str(FLEET_DIR))

from dag_lib import load_graph, spawn_depth_is_flat, validate_graph  # noqa: E402


def real_graph():
    return json.loads(DAG_PATH.read_text(encoding="utf-8"))


def by_id(graph):
    return {node["id"]: node for node in graph["nodes"]}


def write_graph(tmp_path, graph, name="mutated.json"):
    path = tmp_path / name
    path.write_text(json.dumps(graph, indent=2), encoding="utf-8")
    return path


def run_validator(*args, cwd=None):
    return subprocess.run(
        [sys.executable, str(VALIDATOR), *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
    )


def assert_cli_fails(tmp_path, graph, expected):
    path = write_graph(tmp_path, graph)
    result = run_validator(str(path))
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "PROBLEM:" in output, output
    assert expected in output, output
    assert "FAILED" in output, output
    return result


# ---------------------------------------------------------------------------
# the real graph


def test_real_graph_validates_with_no_problems():
    graph = real_graph()
    assert validate_graph(graph) == []


def test_real_graph_has_ten_nodes():
    assert len(real_graph()["nodes"]) >= 10, "the ten specialist roles must stay"


def test_cli_ok_on_real_graph_with_default_path():
    result = run_validator()
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip().endswith(f"OK {len(real_graph()['nodes'])} nodes"), result.stdout


def test_cli_default_path_does_not_depend_on_cwd(tmp_path):
    result = run_validator(cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"OK {len(real_graph()['nodes'])} nodes" in result.stdout, result.stdout


def test_cli_explicit_path_on_real_graph():
    result = run_validator(str(DAG_PATH))
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"OK {len(real_graph()['nodes'])} nodes" in result.stdout, result.stdout


# ---------------------------------------------------------------------------
# mutations


def test_node_missing_role_fails(tmp_path):
    graph = copy.deepcopy(real_graph())
    del by_id(graph)["payables"]["role"]
    assert_cli_fails(tmp_path, graph, "missing required field(s): role")


def test_two_node_cycle_fails(tmp_path):
    graph = copy.deepcopy(real_graph())
    nodes = by_id(graph)
    nodes["financial-strategy"]["depends_on"].append("verification-gate")
    nodes["verification-gate"]["depends_on"].append("financial-strategy")
    result = assert_cli_fails(tmp_path, graph, "cycle detected among nodes")
    assert "financial-strategy" in result.stdout
    assert "verification-gate" in result.stdout


def test_self_edge_fails(tmp_path):
    graph = copy.deepcopy(real_graph())
    by_id(graph)["receivables"]["depends_on"] = ["receivables"]
    assert_cli_fails(tmp_path, graph, "depends on itself")


def test_unknown_dependency_fails(tmp_path):
    graph = copy.deepcopy(real_graph())
    by_id(graph)["payables"]["depends_on"] = ["does-not-exist"]
    assert_cli_fails(tmp_path, graph, "depends on unknown node 'does-not-exist'")


def test_max_spawn_depth_two_fails(tmp_path):
    graph = copy.deepcopy(real_graph())
    graph["limits"]["max_spawn_depth"] = 2
    assert_cli_fails(tmp_path, graph, "limits.max_spawn_depth must be 1")


def test_prompt_with_delegate_task_fails(tmp_path):
    graph = copy.deepcopy(real_graph())
    by_id(graph)["financial-analyst"]["prompt"] += (
        " Use delegate_task to split the work further."
    )
    assert_cli_fails(tmp_path, graph, "must not name delegate_task")


def test_duplicate_node_id_fails(tmp_path):
    graph = copy.deepcopy(real_graph())
    duplicate = copy.deepcopy(by_id(graph)["financial-analyst"])
    duplicate["label"] = "Duplicate financial analyst node"
    graph["nodes"].append(duplicate)
    assert_cli_fails(tmp_path, graph, "duplicate node id 'financial-analyst'")


def test_unknown_category_fails(tmp_path):
    graph = copy.deepcopy(real_graph())
    by_id(graph)["receivables"]["category"] = "not-a-category"
    assert_cli_fails(tmp_path, graph, "has category 'not-a-category'")


def test_reversed_node_order_still_valid():
    graph = copy.deepcopy(real_graph())
    graph["nodes"].reverse()
    assert validate_graph(graph) == []


# ---------------------------------------------------------------------------
# helpers


def test_load_graph_rejects_non_object_json(tmp_path):
    path = tmp_path / "list.json"
    path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_graph(path)


def test_load_graph_rejects_missing_file(tmp_path):
    with pytest.raises(ValueError):
        load_graph(tmp_path / "absent.json")


def test_spawn_depth_is_flat_for_real_graph():
    assert spawn_depth_is_flat(real_graph()) is True


def test_spawn_depth_not_flat_when_depth_is_two():
    graph = copy.deepcopy(real_graph())
    graph["limits"]["max_spawn_depth"] = 2
    assert spawn_depth_is_flat(graph) is False


def test_spawn_depth_not_flat_when_prompt_names_delegate_task():
    graph = copy.deepcopy(real_graph())
    by_id(graph)["risk-analyst"]["prompt"] += " delegate_task is forbidden here"
    assert spawn_depth_is_flat(graph) is False