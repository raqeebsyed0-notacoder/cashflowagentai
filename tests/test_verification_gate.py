"""Tests for verification at every layer crossing (L15).

Two rules are under test, and both are structural rather than advisory:

1. a corrupted specialist figure is caught by a deterministic recomputation and
   the lane stops before the next layer runs,
2. a graph missing a verification node is refused, so no analysis figure can
   reach the Director with nothing between it and the recommendation.

The recomputation is pure Python over the labelled sample dataset, so these
tests are offline, deterministic and repeatable. No model is called anywhere in
this file.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
for entry in (str(REPO_ROOT / "src"), str(REPO_ROOT / "fleet")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from cashflow import verification  # noqa: E402
import verify_crossings  # noqa: E402

OUTBOX = REPO_ROOT / "fleet" / "outbox"
DAG = REPO_ROOT / "fleet" / "expansion-dag.json"
CHECKER = REPO_ROOT / "fleet" / "verify_crossings.py"
SKIP_KEYS = ("area", "dataset_label")


def claim_path(area: str) -> Path:
    return OUTBOX / f"{verification.AREA_SPECIALIST[area]}.json"


def real_claim(area: str) -> dict:
    return json.loads(claim_path(area).read_text(encoding="utf-8"))


def real_claims() -> dict:
    return {area: claim_path(area) for area in verification.AREAS}


def strategy_claim() -> dict:
    return json.loads((OUTBOX / "financial-strategy.json").read_text(encoding="utf-8"))


def is_number(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float, str)):
        try:
            Decimal(str(value))
        except (InvalidOperation, ValueError):
            return False
        return True
    return False


def number_slot(container, prefix=""):
    """(parent, key, dotted path) of the first numeric leaf of a figure block."""
    if isinstance(container, dict):
        for key in sorted(container):
            if key in SKIP_KEYS:
                continue
            here = f"{prefix}.{key}" if prefix else str(key)
            if is_number(container[key]):
                return container, key, here
            found = number_slot(container[key], here)
            if found:
                return found
    if isinstance(container, list):
        for index, value in enumerate(container):
            here = f"{prefix}[{index}]"
            if is_number(value):
                return container, index, here
            found = number_slot(value, here)
            if found:
                return found
    return None


def corrupt(claim: dict) -> str:
    """Change one recomputed figure in a claim and return its path."""
    parent, key, path = number_slot(claim["figures"])
    parent[key] = "999999.99" if isinstance(parent[key], str) else -999999
    return path


class Recorder:
    """A reporting dispatcher that records whether the lane reached it."""

    def __init__(self):
        self.calls = []

    def __call__(self, decision, report):
        self.calls.append((decision.recommendation, report.verdict))


def test_areas_match_the_specialists_that_report_them():
    assert len(verification.AREAS) == 6
    assert set(verification.AREA_SPECIALIST) == set(verification.AREAS)
    assert set(verification.AREA_VERIFY_NODE) == set(verification.AREAS)
    for area in verification.AREAS:
        assert claim_path(area).is_file(), f"no claim on disk for {area}"


@pytest.mark.parametrize("area", verification.AREAS)
def test_recomputation_matches_the_real_claim(area):
    check = verification.check_area(area, real_claim(area))
    assert check.accepted is True
    assert check.mismatches == ()


@pytest.mark.parametrize("area", verification.AREAS)
def test_corrupted_figure_is_caught_and_the_lane_stops(area, tmp_path):
    claim = copy.deepcopy(real_claim(area))
    path = corrupt(claim)

    check = verification.check_area(area, claim)
    assert check.accepted is False
    assert any(path in mismatch for mismatch in check.mismatches)

    claims = {other: real_claim(other) for other in verification.AREAS}
    claims[area] = claim
    recorder = Recorder()
    run = verification.run_lane(
        claims, tmp_path, recommendation=strategy_claim(), dispatcher=recorder
    )

    assert run.stopped_at == "specialists-to-verification"
    assert run.stages == ("lead", "specialists")
    assert run.dispatched == ()
    assert recorder.calls == []
    assert run.report is not None and run.report.verdict == "failed"


def test_every_area_is_corruption_tested_not_one_sample():
    assert len(verification.AREAS) == 6, "the fault injection must cover all six areas"


def test_clean_claims_reach_reporting_once(tmp_path):
    recorder = Recorder()
    run = verification.run_lane(
        real_claims(), REPO_ROOT, recommendation=strategy_claim(), dispatcher=recorder
    )
    assert run.completed is True
    assert run.stages == verification.STAGES
    assert run.dispatched == ("reporting",)
    assert recorder.calls == [("revenue-expansion", "accepted")]
    assert run.decision is not None and run.decision.verified is True


def test_gate_refuses_a_failed_recomputation():
    report = verification.VerificationReport(
        tuple(
            verification.AreaCheck(verification.AREA_SPECIALIST[area], area, False, ("x: 1 != 2",))
            for area in verification.AREAS
        )
    )
    decision = verification.gate(report, "revenue-expansion")
    assert decision.verified is False
    assert "recomputation failed" in decision.blocked_reason


def test_gate_refuses_a_missing_verification_node():
    checks = tuple(
        verification.AreaCheck(verification.AREA_SPECIALIST[area], area, True, ())
        for area in verification.AREAS
        if area != "payables"
    )
    decision = verification.gate(verification.VerificationReport(checks), "revenue-expansion")
    assert decision.verified is False
    assert "payables" in decision.blocked_reason


def test_gate_refuses_a_recommendation_it_never_saw():
    report = verification.verify_claims(real_claims(), REPO_ROOT)
    decision = verification.gate(report, "")
    assert decision.verified is False
    assert decision.blocked_reason == "no recommendation to verify"


def test_an_unplanned_area_stops_the_lane_before_any_specialist(tmp_path):
    claims = {area: real_claim(area) for area in verification.AREAS}
    claims["payroll"] = real_claim("payables")
    run = verification.run_lane(claims, tmp_path)
    assert run.stopped_at == "lead-to-specialists"
    assert run.stages == ("lead",)
    assert "payroll" in run.reason


def test_a_missing_area_stops_the_lane_before_any_specialist(tmp_path):
    claims = {area: real_claim(area) for area in verification.AREAS if area != "risk"}
    run = verification.run_lane(claims, tmp_path)
    assert run.stopped_at == "lead-to-specialists"
    assert "risk" in run.reason


def test_a_claim_outside_the_fleet_folder_stops_the_lane(tmp_path):
    claims = {area: real_claim(area) for area in verification.AREAS}
    claims["payables"] = "/etc/passwd"
    run = verification.run_lane(claims, tmp_path)
    assert run.stopped_at == "specialists-to-verification"
    assert run.dispatched == ()


def test_an_invented_decimal_stops_the_lane(tmp_path):
    claims = {area: real_claim(area) for area in verification.AREAS}
    claims["margin"]["interpretation"] = [
        "Gross margin 40.00% on a revenue base of 1234567.89 that no recomputation produced"
    ]
    run = verification.run_lane(claims, tmp_path, recommendation=strategy_claim())
    assert run.stopped_at == "specialists-to-verification"
    assert "1234567.89" in run.reason


def test_read_scope_refuses_anything_outside_the_fleet_folder(tmp_path):
    with pytest.raises(verification.ReadScopeError):
        verification.read_json_object("/etc/passwd", tmp_path)
    with pytest.raises(verification.ReadScopeError):
        verification.confined_path("../../etc/passwd", tmp_path)
    inside = tmp_path / "fleet" / "outbox"
    inside.mkdir(parents=True)
    payload = inside / "claim.json"
    payload.write_text("{}", encoding="utf-8")
    assert verification.read_json_object(payload, tmp_path) == {}


def test_a_symlink_out_of_the_fleet_folder_is_refused(tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    root = tmp_path / "fleet"
    root.mkdir()
    link = root / "escape.json"
    link.symlink_to(outside)
    with pytest.raises(verification.ReadScopeError):
        verification.read_json_object(link, root)


def test_a_submitted_workback_is_never_edited(tmp_path):
    target = tmp_path / "outbox" / "claim.json"
    payload = {"node": "receivables", "figures": {"total": "450000.00"}}
    digest = verification.submit_workback(target, payload)
    assert verification.check_workback(target, digest) == digest

    with pytest.raises(verification.WorkbackExistsError):
        verification.submit_workback(target, payload)

    target.write_text(json.dumps({"node": "receivables", "figures": {"total": "1.00"}}))
    with pytest.raises(verification.WorkbackEditedError):
        verification.check_workback(target, digest)


def test_loop_exits_and_stage_order_are_declared():
    assert verification.STAGES == ("lead", "specialists", "verification", "reporting")
    exits = {item.id for item in verification.LOOP_EXITS}
    assert {
        "engine-computes",
        "read-confined",
        "workback-immutable",
        "no-unexplained-figures",
    } <= exits
    assert {item.id for item in verification.CROSSINGS} == {
        "lead-to-specialists",
        "specialists-to-verification",
        "verification-to-strategy",
        "strategy-to-gate",
        "gate-to-reporting",
    }


def test_the_graph_verifies_every_analysis_node():
    graph = json.loads(DAG.read_text(encoding="utf-8"))
    assert verify_crossings.coverage_problems(graph) == []
    assert verify_crossings.validate_graph(graph) == []

    by_id = verify_crossings.nodes_by_id(graph)
    for area in verification.AREAS:
        verify_id = verification.AREA_VERIFY_NODE[area]
        assert by_id[verify_id]["role"] == "verify"
        assert verification.AREA_SPECIALIST[area] in by_id[verify_id]["depends_on"]


def run_checker(graph_path: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))
    return subprocess.run(
        [sys.executable, str(CHECKER), "--graph", str(graph_path)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_a_missing_verification_node_blocks_the_run(tmp_path):
    graph = json.loads(DAG.read_text(encoding="utf-8"))
    graph["nodes"] = [
        node for node in graph["nodes"] if node["id"] != "verify-payables"
    ]
    for node in graph["nodes"]:
        node["depends_on"] = [
            dep for dep in node.get("depends_on", []) if dep != "verify-payables"
        ]
    path = tmp_path / "graph.json"
    path.write_text(json.dumps(graph), encoding="utf-8")

    result = run_checker(path)
    assert result.returncode == 1, result.stdout
    assert "payables" in result.stdout
    assert "RESULT FAIL" in result.stdout


def test_a_verifier_that_stops_covering_an_analysis_node_blocks_the_run(tmp_path):
    graph = json.loads(DAG.read_text(encoding="utf-8"))
    for node in graph["nodes"]:
        if node["id"] == "verify-payables":
            node["depends_on"] = []
    path = tmp_path / "graph.json"
    path.write_text(json.dumps(graph), encoding="utf-8")

    result = run_checker(path)
    assert result.returncode == 1, result.stdout
    assert "payables" in result.stdout


def test_the_dry_run_fires_every_crossing_check(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))
    result = subprocess.run(
        [sys.executable, str(CHECKER), "--dry-run", "--out", str(tmp_path / "dry")],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for crossing in verification.CROSSINGS:
        assert f"PASS {crossing.id}:" in result.stdout
    assert "RESULT PASS" in result.stdout

    gate = json.loads((tmp_path / "dry" / "verification-gate.json").read_text())
    assert gate["verified"] is True
    assert gate["recommendation"] == "revenue-expansion"
    written = sorted(path.name for path in (tmp_path / "dry").glob("*.json"))
    assert len(written) == 8
    assert "verification-report.json" in written
