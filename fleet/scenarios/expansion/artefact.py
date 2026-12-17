"""Assemble one expansion decision artefact from a recorded fleet run.

Inputs: a run directory written by ``fleet/collect_delegation.py`` (run.json,
delegation.json, evidence/index.json and the copied node outputs), the
scenario question, the labelled sample data and the deterministic analysis.

Output: one JSON object with findings, trade offs, assumptions, the three
forecast scenarios, every figure with its sample source ids, the verification
verdicts, the reporting line and one decision point that awaits the Director.

Nothing in this file reads model prose as fact: a finding's statement is the
specialist's own words, and every number under it is recomputed here.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from cashflow.audit import AuditIntegrityError, AuditTrail  # noqa: E402

import figures as figure_catalogue  # noqa: E402
import sources  # noqa: E402

SCHEMA = "cashflow_expansion_decision/v1"
GRAPH = "fleet/expansion-dag.json"
RUNS_DIR = ".omh/runtime/runs"
AUDIT_FILE = "data/audit.jsonl"
AREA_KEYS = {
    "cash_position": [
        "available_cash",
        "expected_inflows",
        "due_outflows",
        "net_position",
        "coverage_ratio",
        "monthly_operating_outflow",
        "months_covered",
    ],
    "margin": [
        "monthly_revenue",
        "cost_of_sales",
        "operating_expenses",
        "gross_margin",
        "gross_margin_pct",
        "operating_profit",
        "operating_margin_pct",
        "break_even_revenue",
        "operating_expenses_share_pct",
    ],
    "receivables": [
        "receivables_total",
        "receivables_overdue_total",
        "receivables_overdue_share",
    ],
    "payables": ["payables_total"],
    "risk": [
        "overdue_receivables_measure",
        "overdue_payables_measure",
        "customer_concentration_measure",
    ],
}
OPTION_KEYS = {
    "monthly_revenue": "monthly_revenue",
    "break_even_revenue": "break_even_revenue",
    "gross_margin_pct": "gross_margin_pct",
    "operating_margin_pct": "operating_margin_pct",
    "operating_expenses": "operating_expenses",
    "operating_expenses_share_pct": "operating_expenses_share_pct",
    "monthly_operating_outflow": "monthly_operating_outflow",
    "coverage_ratio": "coverage_ratio",
    "available_cash": "available_cash",
    "months_covered": "months_covered",
    "net_position": "net_position",
    "minimum_cash": "forecast.conservative.minimum_cash",
    "conservative_closing_cash": "forecast.conservative.closing_cash",
}
SCENARIOS = ("conservative", "expected", "optimistic")


def read_json(path):
    """Read a json object, or None when the file is absent or malformed."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def load_graph() -> dict:
    """The fleet graph this scenario runs under."""
    graph = read_json(ROOT / GRAPH)
    if graph is None or not isinstance(graph.get("nodes"), list):
        raise SystemExit(f"cannot read the fleet graph at {GRAPH}")
    return graph


def node_map(graph: dict) -> dict:
    """Index graph nodes by id."""
    return {str(node["id"]): node for node in graph["nodes"]}


def load_run(run_dir: Path) -> dict:
    """Read one run directory: run facts, delegation rows and node artefacts."""
    run = read_json(run_dir / "run.json") or {}
    delegation = read_json(run_dir / "delegation.json") or {}
    index = read_json(run_dir / "evidence" / "index.json") or {}
    entries = [row for row in index.get("files") or [] if isinstance(row, dict)]
    payloads = {}
    for entry in entries:
        node = str(entry.get("node", ""))
        stored = entry.get("stored")
        if not node or not entry.get("present") or not stored:
            continue
        payload = read_json(run_dir / stored)
        if isinstance(payload, dict):
            payloads[node] = payload
    return {
        "run_dir": run_dir,
        "run": run,
        "nodes": [row for row in delegation.get("nodes") or [] if isinstance(row, dict)],
        "checks": delegation.get("checks") or {},
        "evidence": {str(row["node"]): row for row in entries},
        "artefacts": payloads,
    }


def evidence_index_rows(run_dir: Path) -> list:
    """Every evidence row in the run directory's index, in file order."""
    index = read_json(run_dir / "evidence" / "index.json") or {}
    return [row for row in index.get("files") or [] if isinstance(row, dict)]


def evidence_id(run_dir: Path, node: str):
    """The ``node:sha256`` handle for one node output, or None when absent."""
    for row in evidence_index_rows(run_dir):
        if str(row.get("node")) == node and row.get("present") and row.get("sha256"):
            return f"{node}:{row['sha256']}"
    return None


def run_facts(run_dir: Path, graph: dict) -> dict:
    """What the run directory proves about the run, read from disk only."""
    run = read_json(run_dir / "run.json") or {}
    delegation = read_json(run_dir / "delegation.json") or {}
    rows = [row for row in delegation.get("nodes") or [] if isinstance(row, dict)]
    exits = {str(row.get("node")): str(row.get("exit_reason", "")) for row in rows}
    blocked = sorted(node for node, reason in exits.items() if reason != "completed")
    missing = sorted(set(node_map(graph)) - set(exits))
    return {
        "run_id": str(run.get("run_id", run_dir.name)),
        "dag_run": str(run.get("dag_run", "")),
        "node_count": int(run.get("node_count", 0) or 0),
        "dispatch_count": int(run.get("dispatch_count", len(rows)) or 0),
        "graph_nodes": len(node_map(graph)),
        "blocked_nodes": blocked,
        "missing_nodes": missing,
        "no_blocked_nodes": not blocked and not missing,
        "collected_at": str(run.get("created_at", "")),
        "checks": delegation.get("checks") or {},
    }


def audit_snapshot(path: Path, workflow_ids) -> dict:
    """Read the audit trail: chain state, size and scenario executions."""
    if not Path(path).exists():
        return {"file": str(path), "exists": False, "records": 0, "head": "", "chain_verified": True, "scenario_executions": 0}
    trail = AuditTrail(str(path))
    try:
        records = trail.verify()
        chain_ok = True
    except (AuditIntegrityError, OSError, ValueError):
        entries = []
        records = 0
        chain_ok = False
    else:
        entries = trail.read()
    named = 0
    for entry in entries:
        detail = str(entry.get("detail", ""))
        if any(workflow in detail for workflow in workflow_ids):
            named += 1
    head = str(entries[-1].get("hash", "")) if entries else ""
    return {
        "file": str(path),
        "exists": True,
        "records": int(records),
        "head": head,
        "chain_verified": chain_ok,
        "scenario_executions": named,
    }


def area_figure_keys(area: str, catalogue_keys) -> list:
    """The figure keys one specialist's area is allowed to cite."""
    if area == "forecast":
        return [key for key in catalogue_keys if key.startswith("forecast.")]
    return list(AREA_KEYS.get(area, []))


def citation_keys(text: str, by_key: dict) -> list:
    """Every figure whose value appears verbatim in a sentence, in key order."""
    found = []
    for key, entry in by_key.items():
        value = str(entry["value"])
        if value and value in str(text):
            found.append(key)
    return found


def option_keys(option: dict, by_key: dict) -> list:
    """The figures one strategy option depends on, as catalogue keys."""
    found = []
    for name in (option.get("figures_it_depends_on") or {}):
        key = OPTION_KEYS.get(str(name))
        if key and key in by_key and key not in found:
            found.append(key)
    if found:
        return found
    return citation_keys(str(option.get("risk", "")) + str(option.get("label", "")), by_key)


def findings(question: dict, run: dict, graph: dict, by_key: dict) -> list:
    """One finding per specialist the lead planned, with its evidence handle."""
    specs = node_map(graph)
    rows = []
    for index, entry in enumerate(question["plan"], start=1):
        node = str(entry["node"])
        payload = run["artefacts"].get(node) or {}
        bullets = [str(bullet).strip() for bullet in payload.get("interpretation") or []]
        statement = " ".join(bullet for bullet in bullets if bullet)
        handle = evidence_id(run["run_dir"], node)
        keys = [key for key in area_figure_keys(str(entry["area"]), by_key) if key in by_key]
        rows.append(
            {
                "id": f"F{index}",
                "node": node,
                "area": str(entry["area"]),
                "role": str(specs.get(node, {}).get("role", "build")),
                "statement": statement,
                "evidence_ids": [handle] if handle else [],
                "figure_keys": keys,
            }
        )
    return rows


def trade_offs(strategy: dict, by_key: dict) -> list:
    """The options the strategy specialist weighed, with their risk."""
    rows = []
    for index, option in enumerate(strategy.get("options") or [], start=1):
        rows.append(
            {
                "id": f"T{index}",
                "option_id": str(option.get("id", "")),
                "label": str(option.get("label", "")),
                "risk": str(option.get("risk", "")),
                "figure_keys": option_keys(option, by_key),
            }
        )
    return rows


def assumptions(strategy: dict, by_key: dict) -> list:
    """Every assumption the recommendation rests on, with the figures it names."""
    rows = []
    for index, text in enumerate(strategy.get("assumptions") or [], start=1):
        rows.append(
            {
                "id": f"A{index}",
                "statement": str(text),
                "figure_keys": citation_keys(str(text), by_key),
            }
        )
    return rows


def forecasts(catalogue: dict) -> dict:
    """The three forecast scenarios, with the plan applied and their headroom."""
    rows = {}
    for name in SCENARIOS:
        result = catalogue["results"][name]
        keys = [
            f"forecast.{name}.opening_cash",
            f"forecast.{name}.closing_cash",
            f"forecast.{name}.minimum_cash",
        ] + [f"expansion.{name}.{suffix}" for suffix in ("closing_cash", "minimum_cash", "headroom")]
        rows[name] = {
            "scenario": name,
            "months": result.months,
            "opening_cash": str(result.opening_cash),
            "base_closing_cash": str(catalogue["blocks"]["forecast"][name]["closing_cash"]),
            "closing_cash": str(result.closing_cash),
            "minimum_cash": str(result.minimum_cash),
            "policy_buffer": str(catalogue["plan"].policy_buffer),
            "headroom": str(result.headroom),
            "verdict": result.verdict,
            "monthly": [
                {
                    "month_index": month.month_index,
                    "incremental_revenue": str(month.incremental_revenue),
                    "incremental_cost": str(month.incremental_cost),
                    "net_cash_flow": str(month.net_cash_flow),
                    "closing_cash": str(month.closing_cash),
                }
                for month in result.monthly
            ],
            "figure_keys": keys,
        }
    return rows


def verdicts(run: dict, graph: dict) -> list:
    """Every verification node's verdict, read from its recorded output."""
    rows = []
    for node_id, spec in node_map(graph).items():
        if spec.get("role") != "verify":
            continue
        payload = run["artefacts"].get(node_id)
        if not payload:
            continue
        if payload.get("match") is not None:
            verdict = "accepted" if payload["match"] else "failed"
        else:
            verdict = str(
                payload.get("verdict") or payload.get("verification_verdict") or "not_recorded"
            )
        checks = payload.get("checks") or payload.get("checked") or []
        rows.append(
            {
                "node": node_id,
                "area": str(payload.get("area", "")),
                "verdict": verdict,
                "checks": len(checks) if isinstance(checks, list) else 0,
            }
        )
    return rows


def recommendation(run: dict, by_key: dict) -> dict:
    """The strategy specialist's recommendation, and whether the gate verified it."""
    strategy = run["artefacts"].get("financial-strategy") or {}
    gate = run["artefacts"].get("verification-gate") or {}
    option_id = str(strategy.get("recommendation", ""))
    option = next(
        (item for item in strategy.get("options") or [] if str(item.get("id")) == option_id),
        {},
    )
    basis = str(strategy.get("judging_basis", ""))
    return {
        "option_id": option_id,
        "label": str(option.get("label", "")),
        "verified": gate.get("verified") is True,
        "gate_node": "verification-gate",
        "judging_number": str(strategy.get("judging_number", "")),
        "basis": basis,
        "figure_keys": citation_keys(basis, by_key) or option_keys(option, by_key),
    }


def reporting(run: dict) -> dict:
    """What operations prepared, and the proof that nothing ran."""
    plan = run["artefacts"].get("operations-plan") or {}
    workflows = [item for item in plan.get("workflows") or [] if isinstance(item, dict)]
    executed = [item for item in workflows if item.get("executed") is True]
    return {
        "node": "operations-plan",
        "workflows_prepared": len(workflows),
        "workflows_executed": len(executed),
        "executed": bool(executed),
        "status_sentence": str(plan.get("status_sentence", "")),
    }


def decision_point(question: dict, before: dict, after: dict) -> dict:
    """The halt: the director's decision is outstanding and nothing ran."""
    unchanged = (
        visited(before, "records") == visited(after, "records")
        and visited(before, "head") == visited(after, "head")
    )
    return {
        "status": "awaiting_director",
        "approval_required": True,
        "choices": ["approve", "reject"],
        "decision_required": str(question.get("decision_required", "")),
        "executed": [],
        "audit": {
            "file": str(before.get("file", "")),
            "records_before": int(before.get("records", 0)),
            "records_after": int(after.get("records", 0)),
            "unchanged": bool(unchanged),
            "chain_verified": bool(before.get("chain_verified") and after.get("chain_verified")),
            "scenario_executions": int(after.get("scenario_executions", 0)),
            "exists": bool(after.get("exists")),
        },
    }


def visited(snapshot: dict, field: str):
    """One field of an audit snapshot, or an empty default."""
    return snapshot.get(field, "")


def run_dir_label(run_dir: Path) -> str:
    """The run directory as a repo relative path, or absolute when outside."""
    resolved = Path(run_dir).resolve()
    try:
        return resolved.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(resolved)


def plan_rows(question: dict, run: dict) -> list:
    """The lead's plan: each area, the node that answers it, and whether it ran."""
    exits = {str(row.get("node")): str(row.get("exit_reason", "")) for row in run["nodes"]}
    rows = []
    for entry in question["plan"]:
        node = str(entry["node"])
        rows.append(
            {
                "area": str(entry["area"]),
                "node": node,
                "answers": str(entry.get("answers", "")),
                "delegated": exits.get(node) == "completed",
            }
        )
    return rows


def one_line(catalogue: dict, summary: dict) -> str:
    """The answer in one deterministic sentence, built from code output."""
    tight = catalogue["results"][summary["tightest_scenario"]]
    if summary["verdict"] == "affordable":
        opening = "the plan is affordable in all three scenarios"
    elif summary["verdict"] == "affordable_with_conditions":
        opening = "the plan is affordable in the expected and optimistic scenarios only"
    else:
        opening = "the plan is not affordable in the expected scenario"
    return (
        f"{opening}; the tightest case is {summary['tightest_scenario']}, where the lowest cash "
        f"balance is {tight.minimum_cash} against the {catalogue['plan'].policy_buffer} policy "
        f"buffer, a headroom of {summary['tightest_headroom']}"
    )


def build(run_dir, audit_before=None, graph=None, question=None) -> dict:
    """Assemble the artefact for one recorded run, then snapshot the audit trail."""
    run_dir = Path(run_dir)
    graph = graph or load_graph()
    question = question or sources.read_json(sources.QUESTION_PATH)
    dataset = sources.read_json(sources.DATASET_PATH)
    request = sources.read_json(sources.REQUEST_PATH)
    catalogue = figure_catalogue.catalogue(dataset, request)
    by_key = figure_catalogue.by_key(catalogue["figures"])
    run = load_run(run_dir)
    facts = run_facts(run_dir, graph)
    strategy = run["artefacts"].get("financial-strategy") or {}
    operations = run["artefacts"].get("operations-plan") or {}
    workflow_ids = [str(item.get("id", "")) for item in operations.get("workflows") or []]
    audit_path = Path(os.environ.get("CASHFLOW_AUDIT_FILE") or (ROOT / AUDIT_FILE))
    before = audit_before or audit_snapshot(audit_path, workflow_ids)
    checks = verdicts(run, graph)
    gate = run["artefacts"].get("verification-gate") or {}
    recompute = run["artefacts"].get("verification-recompute") or {}
    artefact = {
        "schema": SCHEMA,
        "scenario_id": str(question["scenario_id"]),
        "sample": True,
        "sample_label": str(question["sample_label"]),
        "question": {
            "id": str(question["question_id"]),
            "text": str(question["question"]),
            "asked_by": str(question["asked_by"]),
            "asked_at": str(question["asked_at"]),
            "context": str(question.get("context", "")),
        },
        "source_run": {
            **{key: value for key, value in facts.items() if key != "checks"},
            "run_dir": run_dir_label(run_dir),
            "graph": GRAPH,
        },
        "plan": plan_rows(question, run),
        "findings": findings(question, run, graph, by_key),
        "trade_offs": trade_offs(strategy, by_key),
        "assumptions": assumptions(strategy, by_key),
        "figures": catalogue["figures"],
        "forecasts": forecasts(catalogue),
        "expansion_result": {
            **catalogue["expansion"],
            "one_line": one_line(catalogue, catalogue["expansion"]),
            "figure_keys": [
                "expansion.capex",
                "expansion.monthly_cost",
                "expansion.full_ramp_revenue",
                "expansion.ramp_months",
                "expansion.policy_buffer",
            ]
            + [f"expansion.{name}.headroom" for name in SCENARIOS],
        },
        "verification": {
            "verdicts": checks,
            "accepted": bool(checks) and all(row["verdict"] == "accepted" for row in checks),
            "mismatches": [str(item) for item in recompute.get("mismatches") or []],
            "aggregate": str(recompute.get("verdict", "not_recorded")),
            "gate": str(gate.get("verification_verdict", "not_recorded")),
        },
        "recommendation": recommendation(run, by_key),
        "reporting": reporting(run),
        "decision_point": decision_point(question, before, audit_snapshot(audit_path, workflow_ids)),
        "provenance": {
            "built_by": "fleet/scenarios/expansion/run.py",
            "figures_engine": "src/cashflow/verification.py recompute()",
            "expansion_engine": "fleet/scenarios/expansion/expansion.py",
            "independent_recompute": "fleet/scenarios/expansion/recompute.py",
            "no_model_arithmetic": True,
            "reads": "the run directory on disk, the sample dataset, the expansion request",
        },
    }
    return artefact


def header_lines(artefact: dict) -> list:
    """The question, the sample label and the run facts."""
    run = artefact["source_run"]
    return [
        "CASHFLOW EXPANSION DECISION",
        "=" * 78,
        f"scenario   {artefact['scenario_id']}",
        f"sample     {artefact['sample_label']}",
        f"question   {artefact['question']['text']}",
        f"asked by   {artefact['question']['asked_by']} at {artefact['question']['asked_at']}",
        "",
        "RUN",
        f"run id     {run['run_id']}  ({run['run_dir']})",
        f"graph      {run['graph']}, {run['node_count']} nodes of {run['graph_nodes']}, "
        f"{run['dispatch_count']} dispatches",
        f"settled    {len(run['blocked_nodes'])} blocked, {len(run['missing_nodes'])} missing",
        "collected  " + str(run.get("collected_at", "")),
        "",
        "LEAD",
        "the lead received the question and planned six analysis areas, one node each:",
    ]


def plan_lines(artefact: dict) -> list:
    """One line per planned area and its node."""
    lines = []
    for row in artefact["plan"]:
        state = "delegated" if row["delegated"] else "NOT DELEGATED"
        lines.append(f"  {row['area']:<14} {row['node']:<20} {state}   {row['answers']}")
    return lines


def finding_lines(artefact: dict) -> list:
    """One line per specialist, then its own reading of its area."""
    lines = ["", "SPECIALISTS"]
    for finding in artefact["findings"]:
        handle = finding["evidence_ids"][0] if finding["evidence_ids"] else "none"
        digest = handle.split(":")[-1][:12] if ":" in handle else "none"
        lines.append(
            f"{finding['node']:<20} {finding['area']:<14} evidence {digest}  "
            f"figures {len(finding['figure_keys'])}"
        )
        if finding["statement"]:
            lines.append(f"  {finding['statement']}")
    return lines


def verification_lines(artefact: dict) -> list:
    """Every verification verdict, then the aggregate and the gate."""
    lines = ["", "VERIFICATION"]
    for row in artefact["verification"]["verdicts"]:
        area = row["area"] or "-"
        lines.append(f"{row['node']:<24} {area:<14} {row['verdict']:<10} checks {row['checks']}")
    verification = artefact["verification"]
    lines.append(
        f"aggregate                {verification['aggregate']:<10} "
        f"mismatches {len(verification['mismatches'])}"
    )
    lines.append(
        f"gate                     {verification['gate']:<10} "
        f"recommendation {'verified' if artefact['recommendation']['verified'] else 'NOT VERIFIED'}"
    )
    return lines


def answer_lines(artefact: dict) -> list:
    """The answer, the three scenarios and the headroom over the buffer."""
    result = artefact["expansion_result"]
    forecasts = artefact["forecasts"]
    lines = [
        "",
        "THE ANSWER",
        f"verdict    {artefact['expansion_result']['verdict']}",
        f"           {artefact['expansion_result']['one_line']}",
        f"recommendation  {artefact['recommendation']['option_id']} "
        f"({artefact['recommendation']['label']})",
    ]
    for name in SCENARIOS:
        block = forecasts[name]
        lines.append(
            f"  {name:<13} base close {block['base_closing_cash']:>11}  "
            f"with the plan {block['closing_cash']:>11}  lowest {block['minimum_cash']:>11}  "
            f"headroom {block['headroom']:>11}  {block['verdict']}"
        )
    lines.append(
        "policy buffer the Director set: " + str(artefact["forecasts"]["conservative"]["policy_buffer"])
    )
    return lines


def close_lines(artefact: dict) -> list:
    """The reporting line, the decision point and the audit proof."""
    reporting = artefact["reporting"]
    point = artefact["decision_point"]
    audit = point["audit"]
    return [
        "",
        "REPORTING LINE",
        f"{reporting['node']} prepared {reporting['workflows_prepared']} workflows and executed "
        f"{reporting['workflows_executed']}",
        f"  {reporting['status_sentence']}",
        "",
        "AWAITING THE DIRECTOR",
        f"status     {point['status']}",
        f"decision   {point['decision_required']}",
        f"executed   {len(point['executed'])} side effects",
        f"audit      {audit['file']}: {audit['records_before']} records before, "
        f"{audit['records_after']} after, unchanged {audit['unchanged']}, "
        f"chain verified {audit['chain_verified']}, "
        f"scenario executions {audit['scenario_executions']}",
        "",
        f"figures    {len(artefact['figures'])} numbers, each with its sample record ids, "
        "recomputed by code and by an independent pure Python recomputation",
    ]


def render(artefact: dict) -> str:
    """The transcript a person reads, built from the artefact only."""
    lines = (
        header_lines(artefact)
        + plan_lines(artefact)
        + finding_lines(artefact)
        + verification_lines(artefact)
        + answer_lines(artefact)
        + close_lines(artefact)
    )
    return "\n".join(lines) + "\n"



