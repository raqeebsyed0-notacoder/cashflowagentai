"""The Director's review and approval screen for the expansion decision (L18).

One screen over the L17 decision artefact: the recommendation, the three
scenario comparison, the reasons, every exact figure with its source record,
every check that ran, and the cost.  The Director approves or rejects there.

It is not a second surface.  The page is served by ``cashflow.web.app`` so it
inherits the L8 gates unchanged: the Director session cookie, the per-session
CSRF token, input validation and the one response header set.  This module
only loads the artefact and builds the page body.

What a decision does
--------------------
* approve: the Operations role runs the three workflows the recorded run
  planned (``wf-01``, ``wf-02``, ``wf-03``) in their permitted simulated mode,
  writes each output record to the outbox the run declared, and appends one
  ``workflow_execution`` record per workflow to the L11 audit trail.  Every
  figure the workflows quote must already exist in the recomputed figure
  table; a workflow that would quote a number the recomputation did not
  produce is refused before anything runs.
* reject: one ``director_decision`` audit record is appended and nothing else
  happens.  No workflow runs and no output record is written.

Both decisions are persisted, so a restart shows the recorded outcome and a
second submission is refused.  The audit trail, not the page, is the record:
a test asserts rejection leaves zero workflow execution records and approval
leaves one per prepared workflow.
"""

from __future__ import annotations

import hashlib
import html
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cashflow.audit import AuditTrail, default_audit_path
from cashflow.paths import review_outbox_directory, review_store_file

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent.parent.parent  # repo/

ARTEFACT_DIR = REPO_ROOT / "fleet" / "scenarios" / "expansion" / "out"
SCHEMA_CHECKER = REPO_ROOT / "fleet" / "scenarios" / "expansion" / "verify_scenario.py"

KIND_DIRECTOR_DECISION = "director_decision"
KIND_WORKFLOW_EXECUTION = "workflow_execution"
DECISIONS = ("approve", "reject")
DIRECTOR_NAME = "Director"

SCENARIOS = ("conservative", "expected", "optimistic")
DECIMAL_TOKEN = re.compile(r"\d+\.\d+")
SHA_PREFIX = 16


class ReviewError(RuntimeError):
    """A review action was refused; the caller reports it and changes nothing."""


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def esc(value: Any) -> str:
    """HTML-escape one value for insertion into the page."""
    return html.escape(str(value), quote=True)


def now() -> str:
    """Current local time, ISO, seconds."""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def canonical(payload: Any) -> str:
    """Canonical JSON text for digesting."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest_of(payload: Any) -> str:
    """SHA-256 of the canonical form."""
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


def read_json(path: Path) -> Any:
    """Read one JSON file, or None when it is absent or unreadable."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def write_json_atomic(path: Path, payload: Any) -> None:
    """Write one JSON file through a temporary file and an atomic replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
    except BaseException:  # noqa: BLE001
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- #
# paths (environment overridable so a test never touches the live record)
# --------------------------------------------------------------------------- #
def decision_artefact_path() -> Path:
    """The decision artefact the screen shows: newest run output, or the default."""
    override = os.environ.get("CASHFLOW_REVIEW_ARTEFACT")
    if override:
        return Path(override)
    if ARTEFACT_DIR.exists():
        found = [path for path in ARTEFACT_DIR.glob("*/artefact.json") if path.is_file()]
        if found:
            return max(found, key=lambda path: path.stat().st_mtime)
    return ARTEFACT_DIR / "expansion-director" / "artefact.json"


def review_store_path() -> Path:
    """The decision record: <data root>/review-decisions.json.

    The data root is /data on the live host and the repository data/ directory
    for local runs; CASHFLOW_REVIEW_STORE overrides the file.
    """
    return review_store_file()


def review_outbox_path() -> Path:
    """Workflow execution records: <data root>/outbox.

    CASHFLOW_REVIEW_OUTBOX overrides the directory.
    """
    return review_outbox_directory()


def run_dir_for(artefact: dict) -> Path | None:
    """The recorded run directory the artefact names, resolved on disk."""
    raw = str((artefact.get("source_run") or {}).get("run_dir") or "")
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def load_cost(artefact: dict) -> dict | None:
    run_dir = run_dir_for(artefact)
    if run_dir is None:
        return None
    return read_json(run_dir / "cost.json")


def load_workflows(artefact: dict) -> list[dict]:
    """The three workflows the recorded run prepared and did not execute."""
    run_dir = run_dir_for(artefact)
    if run_dir is None:
        return []
    payload = read_json(run_dir / "evidence" / "operations-plan.json") or {}
    return [row for row in payload.get("workflows") or [] if isinstance(row, dict)]


def load_run_facts(artefact: dict) -> dict:
    """Delegation and run facts, read from the run directory on disk."""
    run_dir = run_dir_for(artefact)
    if run_dir is None:
        return {}
    run = read_json(run_dir / "run.json") or {}
    delegation = read_json(run_dir / "delegation.json") or {}
    return {
        "run": run,
        "nodes": delegation.get("nodes") or [],
        "checks": delegation.get("checks") or {},
        "run_dir": str(run_dir),
    }


# --------------------------------------------------------------------------- #
# scenario validation, re-run at load
# --------------------------------------------------------------------------- #
def scenario_checks(artefact: dict, artefact_path: Path) -> tuple[str, list[tuple]]:
    """Run the scenario validator now; fall back to the recorded rows.

    Returns ``(source, rows)`` where source is ``live`` when the validator ran
    in this process and ``recorded`` when the run's validation file is shown
    instead.  A live run proves the numbers on the page still validate; the
    recorded fallback is labelled as recorded, never presented as a re-run.
    """
    if SCHEMA_CHECKER.is_file():
        spec = importlib.util.spec_from_file_location("cashflow_review_validator", SCHEMA_CHECKER)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
                rows = [(str(name), bool(ok), str(detail)) for name, ok, detail in module.run_checks(artefact)]
                return "live", rows
            except Exception:  # noqa: BLE001 - a validator error must not hide the page
                pass
    recorded = Path(artefact_path).parent / "validation.txt"
    try:
        text = recorded.read_text(encoding="utf-8")
    except OSError:
        return "missing", []
    rows: list[tuple] = []
    for line in text.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3 or parts[0] != "check":
            continue
        rest = parts[2].split(None, 1)
        name, verdict = parts[1], rest[0]
        detail = rest[1].strip() if len(rest) > 1 else ""
        ok = verdict.startswith("PASS")
        rows.append((name, ok, detail))
    return "recorded", rows


def validation_ok(rows: list[tuple]) -> bool:
    return bool(rows) and all(row[1] for row in rows)


# --------------------------------------------------------------------------- #
# persistence
# --------------------------------------------------------------------------- #
class ReviewStore:
    """One decision record per scenario, written atomically."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        payload = read_json(self.path)
        self._records: dict[str, dict] = payload if isinstance(payload, dict) else {}

    def get(self, scenario_id: str) -> dict | None:
        record = self._records.get(scenario_id)
        return record if isinstance(record, dict) else None

    def save(self, scenario_id: str, record: dict) -> None:
        self._records[scenario_id] = record
        write_json_atomic(self.path, self._records)


# --------------------------------------------------------------------------- #
# the session: artefact, store, audit trail, simulated operations
# --------------------------------------------------------------------------- #
class ReviewSession:
    """State for the Director review screen.  Construction writes nothing."""

    def __init__(
        self,
        artefact_path: Path | None = None,
        store_path: Path | None = None,
        audit_path: Path | None = None,
        outbox: Path | None = None,
    ) -> None:
        self.artefact_path = Path(artefact_path) if artefact_path else decision_artefact_path()
        payload = read_json(self.artefact_path)
        self.artefact: dict = payload if isinstance(payload, dict) else {}
        self.cost = load_cost(self.artefact) if self.artefact else None
        self.workflows = load_workflows(self.artefact) if self.artefact else []
        self.run_facts = load_run_facts(self.artefact) if self.artefact else {}
        self.store = ReviewStore(store_path or review_store_path())
        self.audit = AuditTrail(str(audit_path) if audit_path is not None else default_audit_path())
        self.outbox = Path(outbox) if outbox else review_outbox_path()
        self.scenario_id = str(self.artefact.get("scenario_id") or "expansion-director")
        self._lock = threading.Lock()
        self._record = self.store.get(self.scenario_id)
        self._decided = self._record is not None
        self.validation_source, self.validation_rows = self._validate()

    # -- reads ----------------------------------------------------------- #
    def _validate(self) -> tuple[str, list[tuple]]:
        if not self.artefact:
            return "missing", []
        return scenario_checks(self.artefact, self.artefact_path)

    def decision(self) -> dict | None:
        return self._record

    def decided(self) -> bool:
        return self._decided

    def artefact_sha256(self) -> str:
        if not self.artefact:
            return ""
        return digest_of(self.artefact)

    def gate_accepted(self) -> bool:
        """True when the artefacts own verification gate still says accepted."""
        verification = self.artefact.get("verification") or {}
        recommendation = self.artefact.get("recommendation") or {}
        reporting = self.artefact.get("reporting") or {}
        return (
            str(verification.get("aggregate")) == "accepted"
            and bool(recommendation.get("verified"))
            and reporting.get("executed") is False
        )

    # -- writes ---------------------------------------------------------- #
    def decide(self, decision: str, by: str = DIRECTOR_NAME) -> dict:
        """Record the Director's decision and act on it.  One decision only."""
        decision = str(decision).lower()
        if decision not in DECISIONS:
            raise ValueError(f"unknown decision {decision!r}")
        if not self.artefact:
            raise ReviewError("no decision artefact on disk yet")
        with self._lock:
            if self._decided:
                raise ReviewError("a decision is already recorded for this scenario")
            if decision == "approve" and not self.gate_accepted():
                raise ReviewError("the verification gate is not accepted, so approval is refused")
            record = self._record_decision(decision, by)
            self._record = record
            self._decided = True
            return record

    def _record_decision(self, decision: str, by: str) -> dict:
        at = now()
        record: dict = {
            "scenario_id": self.scenario_id,
            "decision": decision,
            "status": "rejected" if decision == "reject" else "approved",
            "approved_by": by,
            "at": at,
            "run_id": str((self.artefact.get("source_run") or {}).get("run_id") or ""),
            "recommendation": str((self.artefact.get("recommendation") or {}).get("option_id") or ""),
            "artefact": str(self.artefact_path),
            "artefact_sha256": self.artefact_sha256(),
            "executions": [],
        }
        if decision == "reject":
            entry = self.audit.append(
                kind=KIND_DIRECTOR_DECISION,
                invoice=self.scenario_id,
                to_status="rejected",
                by=by,
                detail="Director rejected the recommendation; no workflow was executed",
                decision="reject",
                executed=0,
                approved_at=at,
                scenario_id=self.scenario_id,
            )
            record["audit_seq"] = entry["seq"]
            self.store.save(self.scenario_id, record)
            return record

        prepared = self._prepare(by, at, record)
        entry = self.audit.append(
            kind=KIND_DIRECTOR_DECISION,
            invoice=self.scenario_id,
            to_status="approved",
            by=by,
            detail="Director approved the recommendation; the prepared workflows are released",
            decision="approve",
            executed=0,
            approved_at=at,
            scenario_id=self.scenario_id,
        )
        record["audit_seq"] = entry["seq"]
        record["executions"] = self._execute(prepared, by, at, record)
        self.store.save(self.scenario_id, record)
        return record

    def _prepare(self, by: str, at: str, record: dict) -> list[tuple[dict, dict]]:
        """Build and check every workflow payload before anything is recorded.

        A workflow that would quote a number the recomputation did not produce is
        refused here, so no approval record and no output record exists yet.
        """
        values = {str(row.get("value")) for row in self.artefact.get("figures") or []}
        return [(workflow, self._workflow_payload(workflow, by, at, record, values)) for workflow in self.workflows]

    def _execute(self, prepared: list[tuple[dict, dict]], by: str, at: str, record: dict) -> list[dict]:
        """Run the prepared workflows in their permitted simulated mode."""
        self.outbox.mkdir(parents=True, exist_ok=True)
        executions = []
        for workflow, payload in prepared:
            name = Path(str((workflow.get("audit_fields") or {}).get("record") or workflow["id"])).name
            # Scenario scoped folder inside the declared outbox: the run's own
            # node records (fleet/outbox/risk-analyst.json, forecast.json) must
            # never be overwritten by an execution record.
            path = self.outbox / self.scenario_id / name
            write_json_atomic(path, payload)
            entry = self.audit.append(
                kind=KIND_WORKFLOW_EXECUTION,
                invoice=self.scenario_id,
                to_status="executed",
                by=by,
                detail=f"simulated workflow {workflow['id']} executed after Director approval",
                workflow_id=str(workflow["id"]),
                recommendation=str(record.get("recommendation") or ""),
                verified=True,
                executed=True,
                approved_by=by,
                approved_at=at,
                generated_at=payload["generated_at"],
                inputs_digest=payload["inputs_digest"],
                output=str(self._display_path(path)),
                scenario_id=self.scenario_id,
            )
            executions.append(
                {
                    "workflow_id": str(workflow["id"]),
                    "label": str(workflow.get("label") or ""),
                    "audit_seq": entry["seq"],
                    "record": str(self._display_path(path)),
                    "inputs_digest": payload["inputs_digest"],
                }
            )
        return executions

    def _workflow_payload(self, workflow: dict, by: str, at: str, record: dict, values: set[str]) -> dict:
        figures: dict[str, str] = {}
        for label, text in (workflow.get("figures_it_uses") or {}).items():
            for token in DECIMAL_TOKEN.findall(str(text)):
                if token not in values:
                    raise ReviewError(
                        f"workflow {workflow.get('id')} quotes {token}, which the recomputation did not produce"
                    )
            figures[str(label)] = str(text)
        payload = {
            "schema": "cashflow_simulated_workflow/v1",
            "mode": "simulated",
            "node": "operations-plan",
            "workflow_id": str(workflow["id"]),
            "label": str(workflow.get("label") or ""),
            "recommendation": str(record.get("recommendation") or ""),
            "verified": True,
            "executed": True,
            "approved_by": by,
            "approved_at": at,
            "generated_at": now(),
            "run_id": str(record.get("run_id") or ""),
            "artefact_sha256": str(record.get("artefact_sha256") or ""),
            "figures": figures,
        }
        payload["inputs_digest"] = digest_of(payload)
        return payload

    @staticmethod
    def _display_path(path: Path) -> str:
        try:
            return str(Path(path).resolve().relative_to(REPO_ROOT))
        except ValueError:
            return str(path)


# --------------------------------------------------------------------------- #
# page fragments
# --------------------------------------------------------------------------- #
def chip(text: str, kind: str) -> str:
    return f'<span class="chip chip--{esc(kind)}">{esc(text)}</span>'


def verdict_chip(verdict: str) -> str:
    kind = "ok" if verdict in ("affordable", "accepted", "PASS", "true") else "bad"
    return chip(verdict, kind)


def hero_chips(session: ReviewSession) -> str:
    if not session.artefact:
        return chip("no decision on disk", "muted")
    result = session.artefact.get("expansion_result") or {}
    verification = session.artefact.get("verification") or {}
    chips = [
        chip(f"answer: {result.get('verdict', 'unknown')}", "ok" if result.get("verdict") == "affordable" else "bad"),
        chip(f"verification: {verification.get('aggregate', 'unknown')}", "ok" if verification.get("aggregate") == "accepted" else "bad"),
    ]
    if session.decided():
        record = session.decision() or {}
        chips.append(chip(f"decision: {str(record.get('status', 'recorded')).upper()}", "accent"))
    else:
        chips.append(chip("awaiting the Director", "warn"))
    return "".join(chips)


def hero_meta(session: ReviewSession) -> str:
    if not session.artefact:
        return ""
    run = session.artefact.get("source_run") or {}
    sha = session.artefact_sha256()
    items = [
        ("Scenario", session.scenario_id),
        ("Recorded run", str(run.get("run_id") or "")),
        ("Collected", str(run.get("collected_at") or "")),
        ("Artefact", f"sha256 {sha[:SHA_PREFIX]}"),
        ("Arithmetic", "recomputed in code, none by a model"),
    ]
    return "".join(f'<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>' for k, v in items)


def decision_card(session: ReviewSession) -> str:
    """The recommendation the Director is deciding on."""
    artefact = session.artefact
    rec = artefact.get("recommendation") or {}
    result = artefact.get("expansion_result") or {}
    figures = {str(row.get("key")): row for row in artefact.get("figures") or []}

    def figure_value(key: str) -> str:
        row = figures.get(key) or {}
        return str(row.get("value", ""))

    rows = [
        ("Recommended option", f"{rec.get('label', '')} (option {rec.get('option_id', '')})"),
        ("Judging number", str(rec.get("judging_number") or "")),
        ("Verified by", f"gate node {rec.get('gate_node', '')}, verdict {str((artefact.get('verification') or {}).get('aggregate', ''))}"),
        ("One off spend", figure_value("expansion.capex")),
        ("Monthly incremental cost", figure_value("expansion.monthly_cost")),
        ("Monthly revenue at full ramp", figure_value("expansion.full_ramp_revenue")),
        ("Ramp before full run rate", f"{figure_value('expansion.ramp_months')} months"),
        ("Policy buffer the plan may not cross", figure_value("expansion.policy_buffer")),
        ("Tightest headroom", f"{result.get('tightest_headroom', '')} in the {result.get('tightest_scenario', '')} case"),
    ]
    meta = "".join(f'<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>' for k, v in rows)
    return (
        '<section class="card" aria-labelledby="decision-title">'
        '<p class="label">The decision</p>'
        '<h2 id="decision-title">' + esc(rec.get("label", "")) + "</h2>"
        f'<p class="lede">{esc(result.get("one_line", ""))}</p>'
        f'<dl class="meta">{meta}</dl>'
        '<div class="basis"><p class="label">Why this option</p>'
        f'<p>{esc(rec.get("basis", ""))}</p></div>'
        "</section>"
    )


def decision_form(session: ReviewSession, csrf_token: str) -> str:
    """The approve or reject form, or the recorded outcome."""
    if session.decided():
        return decision_outcome(session)
    workflows = session.workflows
    rows = "".join(
        f'<li><code>{esc(w.get("id"))}</code><span>{esc(w.get("label"))}</span></li>' for w in workflows
    )
    prepared = (
        f'<p class="label">What approval releases</p><ul class="workflows">{rows}</ul>'
        if rows
        else '<p class="muted">No prepared workflow was recorded for this run.</p>'
    )
    return (
        '<section class="card card--action" aria-labelledby="action-title">'
        '<p class="label">Your decision</p>'
        '<h2 id="action-title">Approve or reject</h2>'
        '<p class="form-text">Approve releases the prepared workflows and records each execution. '
        'Reject records the decision and runs nothing.</p>'
        f"{prepared}"
        f'<form class="decision-form" method="post" action="/review/{esc(session.scenario_id)}">'
        '<div class="decision-group">'
        '<label class="pill"><input type="radio" name="decision" value="approve" checked>'
        "<span>Approve<small>run the prepared workflows</small></span></label>"
        '<label class="pill"><input type="radio" name="decision" value="reject">'
        "<span>Reject<small>nothing runs</small></span></label>"
        "</div>"
        '<div class="form-actions">'
        f'<input type="hidden" name="csrf_token" value="{esc(csrf_token)}">'
        '<button class="btn btn--primary" type="submit">Save decision</button>'
        f'<span class="muted">Recorded by {esc(DIRECTOR_NAME)} in the append-only audit trail.</span>'
        "</div></form></section>"
    )


def decision_outcome(session: ReviewSession) -> str:
    record = session.decision() or {}
    status = str(record.get("status", "recorded"))
    badge = "ok" if status in ("approved", "executed") else "bad"
    head = (
        '<section class="card card--action" aria-labelledby="action-title">'
        '<p class="label">Your decision</p>'
        f'<h2 id="action-title">{esc(status.title())}</h2>'
        f'<p class="saved-note">{chip(status, badge)} by <strong>{esc(record.get("approved_by", ""))}</strong>'
        f' at {esc(record.get("at", ""))}. Audit record {esc(record.get("audit_seq", ""))}.</p>'
    )
    executions = record.get("executions") or []
    if executions:
        rows = "".join(
            f'<tr><td data-label="Workflow"><code>{esc(item.get("workflow_id"))}</code></td>'
            f'<td data-label="Audit record">{esc(item.get("audit_seq"))}</td>'
            f'<td data-label="Output record"><code>{esc(item.get("record"))}</code></td>'
            f'<td data-label="Inputs digest"><code>{esc(str(item.get("inputs_digest", ""))[:SHA_PREFIX])}</code></td></tr>'
            for item in executions
        )
        body = (
            f'<p class="label">Executed after approval ({len(executions)} workflows)</p>'
            '<table class="figures"><thead><tr><th>Workflow</th><th>Audit record</th>'
            "<th>Output record</th><th>Inputs digest</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
        )
    else:
        body = (
            '<p class="label">Nothing executed</p>'
            '<p>The rejection is recorded. No workflow ran, no output record was written, '
            "and the audit trail holds no workflow execution record for this scenario.</p>"
        )
    return head + body + "</section>"


def comparison_section(session: ReviewSession) -> str:
    forecasts = session.artefact.get("forecasts") or {}
    result = session.artefact.get("expansion_result") or {}
    values = []
    for name in SCENARIOS:
        row = forecasts.get(name) or {}
        for key in ("opening_cash", "minimum_cash", "closing_cash", "base_closing_cash", "policy_buffer"):
            try:
                values.append(float(row.get(key)))
            except (TypeError, ValueError):
                continue
    scale = (max(values) * 1.02) if values else 1.0
    cards = "".join(
        scenario_card(name, forecasts.get(name) or {}, result, scale) for name in SCENARIOS
    )
    legend = (
        '<p class="legend"><span class="key key--min">lowest cash</span>'
        '<span class="key key--buffer">policy buffer</span>'
        '<span class="key key--base">close without the plan</span>'
        '<span class="key key--close">close with the plan</span></p>'
    )
    return (
        '<section aria-labelledby="comparison-title">'
        '<p class="label">The comparison</p>'
        '<h2 class="sec" id="comparison-title">Three scenarios, one rule</h2>'
        f'<p class="lede">{esc(result.get("rule", ""))}</p>'
        f'<div class="scenarios">{cards}</div>{legend}</section>'
    )


def bar_svg(row: dict, scale: float, tightest: bool) -> str:
    def x(value: Any) -> float:
        try:
            return max(0.0, min(1000.0, float(value) / scale * 1000.0))
        except (TypeError, ValueError):
            return 0.0

    low, close, base, buffer = (
        x(row.get("minimum_cash")),
        x(row.get("closing_cash")),
        x(row.get("base_closing_cash")),
        x(row.get("policy_buffer")),
    )
    label = f"{row.get('scenario', 'scenario')} cash path: lowest {row.get('minimum_cash')}, close {row.get('closing_cash')}"
    cls = "bar bar--tight" if tightest else "bar"
    return (
        f'<svg class="{cls}" viewBox="0 0 1000 26" preserveAspectRatio="none" role="img" aria-label="{esc(label)}">'
        '<rect class="bar__track" x="0" y="9" width="1000" height="8" rx="4"/>'
        f'<rect class="bar__close" x="0" y="9" width="{close:.1f}" height="8" rx="4"/>'
        f'<line class="bar__base" x1="{base:.1f}" y1="3" x2="{base:.1f}" y2="23"/>'
        f'<line class="bar__buffer" x1="{buffer:.1f}" y1="0" x2="{buffer:.1f}" y2="26"/>'
        f'<line class="bar__min" x1="{low:.1f}" y1="1" x2="{low:.1f}" y2="25"/>'
        "</svg>"
    )


def scenario_card(name: str, row: dict, result: dict, scale: float) -> str:
    tightest = str(result.get("tightest_scenario")) == name
    months = "".join(
        f'<li><span>Month {esc(month.get("month_index"))}</span>'
        f'<span>net {esc(month.get("net_cash_flow"))}</span>'
        f'<span>close {esc(month.get("closing_cash"))}</span></li>'
        for month in row.get("monthly") or []
    )
    rows = [
        ("Opening cash", row.get("opening_cash")),
        ("Lowest cash in the window", row.get("minimum_cash")),
        ("Close without the plan", row.get("base_closing_cash")),
        ("Close with the plan", row.get("closing_cash")),
        ("Policy buffer", row.get("policy_buffer")),
        ("Headroom over the buffer", row.get("headroom")),
    ]
    meta = "".join(f"<div><dt>{esc(k)}</dt><dd class=\"num\">{esc(v)}</dd></div>" for k, v in rows)
    flag = '<span class="chip chip--warn">tightest case</span>' if tightest else ""
    return (
        f'<article class="scenario{" scenario--tight" if tightest else ""}">'
        f'<header><h3>{esc(name.title())}</h3>{verdict_chip(str(row.get("verdict", "")))}</header>'
        f"{bar_svg(row, scale, tightest)}{flag}"
        f'<dl class="meta meta--figures">{meta}</dl>'
        f'<ul class="months">{months}</ul></article>'
    )


def reasons_section(session: ReviewSession) -> str:
    artefact = session.artefact
    findings = "".join(finding_card(row) for row in artefact.get("findings") or [])
    trades = "".join(
        f'<li><strong>{esc(row.get("label"))}</strong><span class="muted">option {esc(row.get("option_id"))}</span>'
        f'<p>{esc(row.get("risk"))}</p></li>'
        for row in artefact.get("trade_offs") or []
    )
    assumptions = "".join(
        f'<li><p>{esc(row.get("statement"))}</p>'
        f'<p class="sources">{esc(" ".join(row.get("figure_keys") or []))}</p></li>'
        for row in artefact.get("assumptions") or []
    )
    return (
        '<section aria-labelledby="reasons-title">'
        '<p class="label">The reasons</p>'
        '<h2 class="sec" id="reasons-title">What the specialists found, and what the plan assumes</h2>'
        f'<div class="reasons"><div class="findings">{findings}</div>'
        '<aside class="side">'
        f'<h3>Trade offs</h3><ul class="trades">{trades}</ul>'
        f'<details class="assumptions"><summary>Assumptions the answer rests on ({len(artefact.get("assumptions") or [])})</summary>'
        f"<ul>{assumptions}</ul></details></aside></div></section>"
    )


def finding_card(row: dict) -> str:
    evidence = "".join(
        f'<code class="evidence">{esc(item)}</code>' for item in row.get("evidence_ids") or []
    )
    figures = len(row.get("figure_keys") or [])
    return (
        '<article class="finding">'
        f'<header><span class="label">{esc(row.get("area"))}</span>'
        f'<span class="muted">{esc(row.get("node"))} · {esc(row.get("id"))} · {figures} figures</span></header>'
        f'<p>{esc(row.get("statement"))}</p>'
        f'<p class="label">Evidence</p>{evidence}</article>'
    )


def figure_table(rows: list[dict]) -> str:
    body = "".join(
        f'<tr><td data-label="Figure"><code>{esc(row.get("key"))}</code></td>'
        f'<td data-label="Value" class="num">{esc(row.get("value"))}</td>'
        f'<td data-label="Unit">{esc(row.get("unit"))}</td>'
        f'<td data-label="Source records"><code>{esc(" ".join(row.get("source_id") or []))}</code></td></tr>'
        for row in rows
    )
    return (
        '<table class="figures"><thead><tr><th>Figure</th><th>Value</th><th>Unit</th>'
        f"<th>Source records</th></tr></thead><tbody>{body}</tbody></table>"
    )


def group_figures(figures: list[dict]) -> list[tuple[str, list[dict]]]:
    core, plan = [], []
    forecast: dict[str, list[dict]] = {name: [] for name in SCENARIOS}
    for row in figures:
        key = str(row.get("key"))
        if key.startswith("forecast."):
            forecast.setdefault(key.split(".")[1], []).append(row)
        elif key.startswith("expansion."):
            plan.append(row)
        else:
            core.append(row)
    groups = [("Position and trading figures", core)]
    for scenario, rows in forecast.items():
        if rows:
            groups.append((f"Forecast, {scenario} with the plan applied", rows))
    groups.append(("The expansion plan and its headroom", plan))
    return groups


def figures_section(session: ReviewSession) -> str:
    figures = session.artefact.get("figures") or []
    groups = group_figures(figures)
    blocks = "".join(
        f'<div class="figure-group"><h3>{esc(name)} <span class="muted">({len(rows)})</span></h3>'
        f"{figure_table(rows)}</div>"
        for name, rows in groups if rows
    )
    return (
        '<section aria-labelledby="figures-title">'
        '<p class="label">The exact numbers</p>'
        f'<h2 class="sec" id="figures-title">Every figure, with the record it came from ({len(figures)})</h2>'
        '<p class="lede">Each value is produced by the deterministic recomputation in code and carries the '
        "labelled sample record it resolves to. None of these numbers was written by a model.</p>"
        f'<div class="figures-grid">{blocks}</div></section>'
    )


def _clean_validation_detail(detail: str) -> str:
    """Keep absolute paths out of the Director's screen.

    The validator reports the file it could not find.  The screen says what
    that means for the decision and what to do next, without exposing a
    staging path or a filesystem layout.
    """
    text = str(detail)
    if "is missing" in text and re.search(r"/(?:tmp|home|Users)/", text):
        return "the per-account audit file is missing; rerun the scenario to regenerate it"
    return text


def checks_section(session: ReviewSession) -> str:
    verification = session.artefact.get("verification") or {}
    rows = "".join(
        f'<tr><td data-label="Check"><code>{esc(row.get("node"))}</code></td>'
        f'<td data-label="Area">{esc(row.get("area") or "whole run")}</td>'
        f'<td data-label="Recomputed checks" class="num">{esc(row.get("checks"))}</td>'
        f'<td data-label="Verdict">{verdict_chip(str(row.get("verdict")))}</td></tr>'
        for row in verification.get("verdicts") or []
    )
    validation = "".join(
        f'<tr><td data-label="Check">{esc(name)}</td>'
        f'<td data-label="Result">{verdict_chip("PASS" if ok else "FAIL")}</td>'
        f'<td data-label="Detail">{esc(_clean_validation_detail(detail))}</td></tr>'
        for name, ok, detail in session.validation_rows
    )
    run_checks = run_check_rows(session)
    source = "run again when this page loaded" if session.validation_source == "live" else "recorded by the run"
    return (
        '<section aria-labelledby="checks-title">'
        '<p class="label">The checks that ran</p>'
        '<h2 class="sec" id="checks-title">Verification, scenario validation and the audit record</h2>'
        f'<div class="checks"><div class="check-block"><h3>Verification at every layer circling back to the gate '
        f'({len(verification.get("verdicts") or [])} verdicts)</h3>'
        f'<p class="muted">Aggregate {esc(verification.get("aggregate"))}, gate {esc(verification.get("gate"))}, '
        f'mismatches {len(verification.get("mismatches") or [])}.</p>'
        '<table class="figures"><thead><tr><th>Check</th><th>Area</th><th>Recomputed checks</th>'
        f"<th>Verdict</th></tr></thead><tbody>{rows}</tbody></table></div>"
        f'<div class="check-block"><h3>Scenario validation ({len(session.validation_rows)} checks, {esc(source)})</h3>'
        '<table class="figures"><thead><tr><th>Check</th><th>Result</th><th>Detail</th></tr></thead>'
        f"<tbody>{validation}</tbody></table></div>"
        f'<div class="check-block"><h3>Run and audit facts</h3>{figure_table(run_checks)}</div>'
        "</div></section>"
    )


def run_check_rows(session: ReviewSession) -> list[dict]:
    """Run wiring, delegation and audit facts as figure rows."""
    artefact = session.artefact
    run = artefact.get("source_run") or {}
    audit = (artefact.get("decision_point") or {}).get("audit") or {}
    facts = session.run_facts.get("checks") or {}
    rows = [
        ("graph_nodes", run.get("graph"), "graph the run executed"),
        ("node_count", run.get("node_count"), "nodes in the graph"),
        ("dispatch_count", run.get("dispatch_count"), "nodes dispatched"),
        ("blocked_nodes", len(run.get("blocked_nodes") or []), "nodes blocked"),
        ("missing_nodes", len(run.get("missing_nodes") or []), "graph nodes that did not run"),
        ("repair_cycles", facts.get("repair_cycles"), "repair cycles used"),
        ("one_dispatch_per_specialist", facts.get("one_dispatch_per_specialist"), "no specialist dispatched twice"),
        ("max_spawn_depth", facts.get("max_spawn_depth"), "delegation depth"),
        ("audit_chain_verified", audit.get("chain_verified"), "append-only chain verifies"),
        ("audit_records_before", audit.get("records_before"), "records before the scenario"),
        ("audit_records_after", audit.get("records_after"), "records after the scenario"),
        ("audit_unchanged", audit.get("unchanged"), "the run appended nothing"),
        ("scenario_executions", audit.get("scenario_executions"), "workflows executed before approval"),
    ]
    return [
        {"key": key, "value": str(value), "unit": "fact", "source_id": [note]}
        for key, value, note in rows
    ]


def cost_section(session: ReviewSession) -> str:
    figures = {str(row.get("key")): str(row.get("value")) for row in session.artefact.get("figures") or []}
    plan_rows = [
        ("One off fit out and launch spend", figures.get("expansion.capex")),
        ("Monthly incremental cost", figures.get("expansion.monthly_cost")),
        ("Monthly revenue at full ramp", figures.get("expansion.full_ramp_revenue")),
        ("Months of ramp", figures.get("expansion.ramp_months")),
        ("Policy buffer", figures.get("expansion.policy_buffer")),
        ("Headroom, conservative", figures.get("expansion.conservative.headroom")),
        ("Headroom, expected", figures.get("expansion.expected.headroom")),
        ("Headroom, optimistic", figures.get("expansion.optimistic.headroom")),
    ]
    plan_meta = "".join(f"<div><dt>{esc(k)}</dt><dd class=\"num\">{esc(v)}</dd></div>" for k, v in plan_rows)
    run_html = run_cost_block(session.cost)
    return (
        '<section aria-labelledby="cost-title">'
        '<p class="label">The cost</p>'
        '<h2 class="sec" id="cost-title">What the plan spends, and what the run cost</h2>'
        f'<div class="cost"><div class="card"><p class="label">The plan</p><dl class="meta meta--figures">{plan_meta}</dl>'
        '<p class="muted">Sample amounts in SAR for the invented sample business.</p></div>'
        f'<div class="card"><p class="label">The run</p>{run_html}</div></div></section>'
    )


def run_cost_block(cost: dict | None) -> str:
    if not cost:
        return '<p class="muted">No cost record for this run.</p>'
    totals = cost.get("totals") or {}
    rows = [
        ("Nodes dispatched", len(cost.get("nodes") or [])),
        ("Model calls", totals.get("api_call_count")),
        ("Input tokens", totals.get("input_tokens")),
        ("Output tokens", totals.get("output_tokens")),
        ("Cache read tokens", totals.get("cache_read_tokens")),
        ("Reasoning tokens", totals.get("reasoning_tokens")),
        ("Estimated cost", f"USD {totals.get('estimated_cost_usd')}"),
        ("Actual cost", f"USD {totals.get('actual_cost_usd')}"),
        ("Models", ", ".join(totals.get("models") or [])),
    ]
    meta = "".join(f"<div><dt>{esc(k)}</dt><dd class=\"num\">{esc(v)}</dd></div>" for k, v in rows)
    return (
        f'<dl class="meta meta--figures">{meta}</dl>'
        '<p class="muted">Read from the run cost record; free tier models bill at zero, the estimate is what a '
        "paid model would have cost for the same calls.</p>"
    )


def no_artefact_card(session: ReviewSession) -> str:
    return (
        '<section class="card"><p class="label">No decision on disk</p>'
        "<h2>Run the scenario first</h2>"
        "<p>The review screen reads the decision artefact the expansion scenario writes. None was found at "
        f'<code>{esc(session.artefact_path)}</code>.</p>'
        "<p>Run <code>python3 fleet/scenarios/expansion/run.py</code> and reload this page.</p></section>"
    )


# --------------------------------------------------------------------------- #
# page context
# --------------------------------------------------------------------------- #
def page_context(session: ReviewSession, csrf_token: str) -> dict[str, str]:
    """Every token the review template needs, already escaped."""
    if not session.artefact:
        main = no_artefact_card(session)
        question = "The expansion decision"
        context_text = "No recorded decision yet."
        sample = ""
        meta = ""
    else:
        question = str((session.artefact.get("question") or {}).get("text") or "")
        context_text = str((session.artefact.get("question") or {}).get("context") or "")
        sample = str(session.artefact.get("sample_label") or "")
        main = (
            '<div class="grid-2">'
            + decision_card(session)
            + decision_form(session, csrf_token)
            + "</div>"
            + comparison_section(session)
            + reasons_section(session)
            + figures_section(session)
            + checks_section(session)
            + cost_section(session)
        )
        meta = hero_meta(session)
    return {
        "SAMPLE_LABEL": esc(sample),
        "QUESTION": esc(question),
        "CONTEXT": esc(context_text),
        "CHIPS": hero_chips(session),
        "HERO_META": meta,
        "MAIN": main,
        "GENERATED_AT": esc(now()),
        "SCENARIO_ID": esc(session.scenario_id),
    }
