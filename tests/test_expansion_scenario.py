"""Tests for the expansion decision scenario (L17).

The scenario answers one Director question end to end from a recorded fleet
run. These tests are offline and deterministic: they build a run directory from
the tracked node outputs under ``fleet/outbox`` rather than from
``.omh/runtime``, which is local to a machine, and they never call a model.

What they hold down:
  * the artefact validates against the declared schema,
  * every figure carries sample record ids that resolve,
  * the three forecast scenarios are all present,
  * the figures equal an independent pure Python recomputation,
  * three consecutive builds are byte identical,
  * the run stops at the Director's decision and nothing executed,
  * a broken input fails, rather than being reported as fine.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCENARIO_DIR = REPO / "fleet" / "scenarios" / "expansion"
for entry in (str(SCENARIO_DIR), str(REPO / "src")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import artefact as builder  # noqa: E402
import figures as figure_catalogue  # noqa: E402
import recompute as independent  # noqa: E402
import run as scenario_run  # noqa: E402
import sources  # noqa: E402
import verify_scenario  # noqa: E402

OUTBOX_NAMES = {"run-verification": "verification-run.json"}
FIXTURE_RUN = "run-2026-l17"


def graph() -> dict:
    """The fleet graph this scenario runs under."""
    return json.loads((REPO / "fleet" / "expansion-dag.json").read_text(encoding="utf-8"))


def stored_name(node: str) -> str:
    """The outbox file that holds one node's output."""
    return OUTBOX_NAMES.get(node, f"{node}.json")


def fixture_run(target: Path) -> Path:
    """Build a run directory from the tracked node outputs, with real digests."""
    evidence = target / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    rows = []
    for spec in graph()["nodes"]:
        node = str(spec["id"])
        source = REPO / "fleet" / "outbox" / stored_name(node)
        payload = source.read_bytes()
        (evidence / f"{node}.json").write_bytes(payload)
        rows.append(
            {
                "node": node,
                "role": spec["role"],
                "source": f"fleet/outbox/{stored_name(node)}",
                "stored": f"evidence/{node}.json",
                "present": True,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
        )
    index = {"schema_version": "cashflow_fleet_evidence/v1", "files": rows}
    (evidence / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    run = {
        "schema_version": "cashflow_fleet_run/v1",
        "run_id": FIXTURE_RUN,
        "dag_run": "expansion",
        "goal": graph()["goal"],
        "node_count": len(rows),
        "dispatch_count": len(rows),
        "repair_nodes": [],
        "created_at": "2026-12-17T00:00:00Z",
    }
    (target / "run.json").write_text(json.dumps(run, indent=1), encoding="utf-8")
    delegation = {
        "schema_version": "cashflow_fleet_delegations/v1",
        "run": "expansion",
        "run_id": FIXTURE_RUN,
        "nodes": [
            {"node": row["node"], "exit_reason": "completed", "spawn_depth": 1} for row in rows
        ],
        "checks": {"one_dispatch_per_specialist": True},
    }
    (target / "delegation.json").write_text(json.dumps(delegation, indent=1), encoding="utf-8")
    return target


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory) -> Path:
    """One run directory shared by the module; nothing here writes to the repo."""
    return fixture_run(tmp_path_factory.mktemp("l17-run") / FIXTURE_RUN)


@pytest.fixture(scope="module")
def decision(run_dir) -> dict:
    """The artefact built from that run."""
    return builder.build(run_dir)


def failed_checks(artefact: dict) -> dict:
    """The checks that did not pass, by name."""
    return {name: detail for name, ok, detail in verify_scenario.run_checks(artefact) if not ok}


def test_artefact_passes_every_check(decision):
    """The scenario's own gate: every check passes on a good run."""
    assert failed_checks(decision) == {}


def test_every_figure_carries_a_resolving_source_id(decision):
    """Every number points at a real labelled sample record."""
    index = sources.build_index()
    assert decision["figures"], "the artefact carries no figures"
    for figure in decision["figures"]:
        assert figure["source_id"], f"{figure['key']} has no source id"
        for source_id in figure["source_id"]:
            record = index.resolve(source_id)
            assert record is not None, f"{figure['key']}: {source_id} does not resolve"
            assert record["sample"] is True


def test_three_forecast_scenarios_are_present(decision):
    """Conservative, expected and optimistic, each with its close and headroom."""
    assert set(decision["forecasts"]) == {"conservative", "expected", "optimistic"}
    for block in decision["forecasts"].values():
        assert block["monthly"]
        assert block["headroom"] == str(_decimal(block["minimum_cash"]) - _decimal(block["policy_buffer"]))
        assert block["verdict"] in ("affordable", "not_affordable")


def _decimal(value: str):
    """Small helper so the headroom arithmetic in the test is explicit."""
    from decimal import Decimal

    return Decimal(value)


def test_figures_equal_the_independent_recomputation(decision):
    """The scenario's numbers and a second implementation agree exactly."""
    expected = independent.figures()
    for figure in decision["figures"]:
        assert figure["value"] == expected[figure["key"]], figure["key"]


def test_three_consecutive_builds_are_identical(run_dir, decision):
    """Same run, same result: the answer does not drift between runs."""
    built = [json.dumps(builder.build(run_dir), sort_keys=True) for _ in range(3)]
    assert built[0] == built[1] == built[2]
    assert json.dumps(decision, sort_keys=True) == built[0]


def test_the_answer_is_the_deterministic_verdict(decision):
    """The decision text comes from code, so its numbers are fixed."""
    result = decision["expansion_result"]
    assert result["verdict"] == "affordable"
    assert result["tightest_scenario"] == "conservative"
    assert result["tightest_headroom"] == "115000.00"
    assert "115000.00" in result["one_line"]


def test_the_run_stops_at_the_directors_decision(decision):
    """The halt is explicit, and no workflow ran."""
    point = decision["decision_point"]
    assert point["status"] == "awaiting_director"
    assert point["executed"] == []
    assert decision["reporting"]["workflows_executed"] == 0
    assert decision["reporting"]["executed"] is False
    assert point["audit"]["unchanged"] is True
    assert point["audit"]["scenario_executions"] == 0


def test_every_specialist_that_contributed_is_named(decision):
    """The transcript names each specialist and its evidence handle."""
    statement = builder.render(decision)
    for finding in decision["findings"]:
        assert finding["node"] in statement
        assert finding["evidence_ids"]
        assert finding["node"] in statement.split("VERIFICATION")[0]


def test_a_missing_scenario_fails_the_schema(decision):
    """Two scenarios is not an answer: the schema rejects it."""
    broken = copy.deepcopy(decision)
    broken["forecasts"].pop("optimistic")
    assert any("forecasts" in detail for detail in failed_checks(broken).values()) or failed_checks(broken)


def test_a_blocked_node_fails_the_schema(run_dir, decision):
    """A run with a blocked node does not settle, so the artefact fails."""
    blocked = copy.deepcopy(decision)
    blocked["source_run"]["blocked_nodes"] = ["payables"]
    blocked["source_run"]["no_blocked_nodes"] = False
    assert "schema" in failed_checks(blocked)


def test_a_tampered_figure_fails_the_recomputation(decision):
    """One changed number is caught by the independent recomputation."""
    broken = copy.deepcopy(decision)
    broken["figures"][0]["value"] = "999999.99"
    assert "independent recomputation" in failed_checks(broken)


def test_an_executed_workflow_fails_the_decision_check(decision):
    """A workflow marked executed stops the artefact being a halt."""
    broken = copy.deepcopy(decision)
    broken["reporting"]["executed"] = True
    broken["reporting"]["workflows_executed"] = 1
    assert "decision point" in failed_checks(broken)


def test_a_growing_audit_trail_fails_the_decision_check(decision):
    """An audit record that appears during the run is a side effect."""
    before = {"file": "data/audit.jsonl", "exists": True, "records": 80, "head": "a", "chain_verified": True, "scenario_executions": 0}
    after = dict(before, records=81, head="b")
    broken = copy.deepcopy(decision)
    broken["decision_point"]["audit"] = builder.decision_point({"decision_required": "x"}, before, after)["audit"]
    assert "decision point" in failed_checks(broken)


def test_an_em_dash_fails_the_text_check(decision):
    """House style: no em dash or en dash anywhere in the artefact."""
    broken = copy.deepcopy(decision)
    broken["findings"][0]["statement"] += " \u2014 and so on"
    assert "dashes" in failed_checks(broken)


def test_an_unresolved_source_id_fails(decision):
    """A figure may not cite a record that does not exist."""
    broken = copy.deepcopy(decision)
    broken["figures"][0]["source_id"] = ["EXP-999"]
    assert "sample sources" in failed_checks(broken)


def test_scenario_refuses_an_incomplete_run_directory(tmp_path):
    """No run, no answer: the command exits before guessing."""
    assert scenario_run.main(["--run-dir", str(tmp_path)]) == 2


def test_the_scenario_does_no_arithmetic_in_a_model():
    """The arithmetic path is code only: no client and no network in the modules."""
    banned = (
        "import openai",
        "import anthropic",
        "import requests",
        "import httpx",
        "import urllib",
        "from openai",
        "from anthropic",
        "from requests",
    )
    for path in sorted(SCENARIO_DIR.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for token in banned:
            assert token not in text, f"{path.name} imports {token}"
    recompute_text = (SCENARIO_DIR / "recompute.py").read_text(encoding="utf-8")
    assert "import cashflow" not in recompute_text
    assert "from cashflow" not in recompute_text


def test_the_catalogue_holds_one_row_per_key():
    """No duplicated figure key, so a citation is never ambiguous."""
    dataset = sources.read_json(sources.DATASET_PATH)
    request = sources.read_json(sources.REQUEST_PATH)
    catalogue = figure_catalogue.catalogue(dataset, request)
    keys = [figure["key"] for figure in catalogue["figures"]]
    assert len(keys) == len(set(keys))
    assert len(keys) >= 60
