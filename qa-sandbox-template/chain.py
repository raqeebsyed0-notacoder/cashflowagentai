"""The Qafloor sandbox chain, fixed in code.

    Lead -> Cash, Invoices, Forecast side by side -> Controller -> Lead

The Lead composes the answer. The Controller must pass before the answer can be
released. Work that fails the check goes back down to the agent that made it
once, then the Lead says what is uncertain. A small question may use fewer
agents, but the Controller always runs.

Nothing here trusts the model's word for the chain. The release gate checks the
Controller pass and the figures it covered itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping, Sequence

SPECIALISTS = ("cash", "invoices", "forecast")
CONTROLLER = "controller"
LEAD = "lead"
MAX_RETRIES = 1

MEMORY_DIR_NAME = "memory"
TENANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _safe_tenant(tenant_id: str) -> str:
    tenant = (tenant_id or "").strip()
    if not TENANT_RE.match(tenant):
        raise ValueError("tenant id must be 1-64 characters of letters, digits, '-' or '_'")
    return tenant


def sandbox_home() -> Path:
    """The home of the sandbox this process runs in.

    Memory lives inside that home and nowhere else. A missing value is an
    error, never a fall back to a shared data directory.
    """
    raw = os.environ.get("QAFLOOR_SANDBOX_HOME") or os.environ.get("HERMES_HOME")
    if not raw:
        raise RuntimeError(
            "QAFLOOR_SANDBOX_HOME is not set: refusing to use a shared memory directory"
        )
    return Path(raw).expanduser().resolve()


def fixed_tenant_id() -> str:
    """The tenant bound to this sandbox when it was built. No call changes it."""
    raw = os.environ.get("QAFLOOR_TENANT_ID")
    if not raw:
        raise RuntimeError("QAFLOOR_TENANT_ID is not set for this sandbox")
    return _safe_tenant(raw)


def memory_dir() -> Path:
    """This sandbox's own memory folder, inside its home."""
    return sandbox_home() / MEMORY_DIR_NAME


def _read_json(path: Path) -> dict[str, object]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def _memory_path(tenant_id: str) -> Path:
    if tenant_id != fixed_tenant_id():
        raise PermissionError("memory is scoped to the tenant this sandbox was built with")
    return memory_dir() / f"{_safe_tenant(tenant_id)}.json"


def memory_for(tenant_id: str | None = None) -> dict[str, object]:
    """The company memory for this sandbox.

    The tenant is fixed at build time. Passing another tenant raises
    PermissionError instead of returning that tenant's memory, so a specialist
    that reaches this function cannot read or write a different tenant.
    """
    tenant = fixed_tenant_id() if tenant_id is None else _safe_tenant(tenant_id)
    if tenant != fixed_tenant_id():
        raise PermissionError("memory is scoped to the tenant this sandbox was built with")
    path = _memory_path(tenant)
    record = _read_json(path)
    today = date.today()
    if not record.get("hire_end"):
        record = {
            "tenant_id": tenant,
            "hire_start": today.isoformat(),
            "hire_end": (today + timedelta(days=6)).isoformat(),
            "facts": {},
            "notes": [],
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _write_json(path, record)
    record.setdefault("notes", [])
    record.setdefault("facts", {})
    return record


def remember(tenant_id: str, note: str) -> dict[str, object]:
    if _safe_tenant(tenant_id) != fixed_tenant_id():
        raise PermissionError("memory is scoped to the tenant this sandbox was built with")
    record = memory_for(tenant_id)
    text = (note or "").strip()
    if text and text not in record["notes"]:
        record["notes"].append(text)
        record["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _write_json(_memory_path(tenant_id), record)
    return record


@dataclass(frozen=True)
class Work:
    agent: str
    summary: str
    figures: Mapping[str, float]


@dataclass(frozen=True)
class Finding:
    agent: str
    figure: str
    claimed: float
    recomputed: float


@dataclass(frozen=True)
class Verdict:
    agent: str
    status: str  # accepted, failed, blocked
    findings: tuple[Finding, ...] = ()


@dataclass
class Answer:
    text: str
    status: str  # delivered, blocked, uncertain
    reason: str = ""
    controller_pass: dict | None = None
    retries: int = 0
    steps: list[str] = field(default_factory=list)


def figures_hash(figures: Mapping[str, float]) -> str:
    payload = json.dumps({k: float(v) for k, v in sorted(figures.items())}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def answer_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def check_work(work: Work, recomputed: Mapping[str, float]) -> Verdict:
    """The Controller's check: exact match on every figure, no tolerance.

    Every figure the agent claims must exist in the tool output and match exactly.
    Every figure the tool output produces must be claimed by the agent — no extra
    figures that the work never mentioned.
    """
    findings = []
    # Every claimed figure must be in recomputed and match exactly.
    for name, claimed in work.figures.items():
        if name not in recomputed:
            findings.append(Finding(work.agent, name, float(claimed), float("nan")))
        elif float(claimed) != float(recomputed[name]):
            findings.append(Finding(work.agent, name, float(claimed), float(recomputed[name])))
    # Every recomputed figure must be claimed — catch figures the tool produced
    # but the agent never mentioned.
    for name in recomputed:
        if name not in work.figures:
            findings.append(Finding(work.agent, name, float("nan"), float(recomputed[name])))
    if findings:
        return Verdict(work.agent, "failed", tuple(findings))
    return Verdict(work.agent, "accepted")


def _pass(answer_text: str, verdicts: Sequence[Verdict], work: Sequence[Work]) -> dict | None:
    if any(v.status != "accepted" for v in verdicts):
        return None
    covered = flat_figures(work)
    return {
        "status": "pass",
        "answer_sha256": answer_hash(answer_text),
        "figures_hash": figures_hash(covered),
        "checked": [v.agent for v in verdicts],
    }


def flat_figures(work: Sequence[Work]) -> dict[str, float]:
    """Every figure the work contains, flat and numeric.

    figures_hash only accepts a flat numeric mapping. The pass must hash the
    figures themselves, not a mapping of hashes, or the gate raises ValueError
    instead of passing.
    """
    return {
        f"{item.agent}.{name}": float(value)
        for item in work
        for name, value in item.figures.items()
    }


def release(answer_text: str, pass_obj: dict | None, work: Sequence[Work],
            retries: int = 0, steps: list[str] | None = None) -> Answer:
    """The screen gate. No pass, no answer. A stale or mismatched pass is refused."""
    if steps is None:
        steps = []
    if not pass_obj or pass_obj.get("status") != "pass":
        return Answer(answer_text, "blocked", "no Controller pass", None, retries, steps)
    if pass_obj.get("answer_sha256") != answer_hash(answer_text):
        return Answer(answer_text, "blocked", "Controller pass does not match this answer", None, retries, steps)
    covered = flat_figures(work)
    if pass_obj.get("figures_hash") != figures_hash(covered):
        return Answer(answer_text, "blocked", "Controller pass covers different figures", None, retries, steps)
    return Answer(answer_text, "delivered", "", pass_obj, retries, steps)


def _finish(text: str, verdicts: Sequence[Verdict], work: Sequence[Work], retries: int,
            steps: list[str]) -> Answer:
    steps.append("controller: bind pass to answer")
    pass_obj = _pass(text, verdicts, work)
    return release(text, pass_obj, work, retries, steps)


def format_figure(key: str, value: float) -> str:
    value = float(value)
    if key.endswith("_fils"):
        return f"AED {value / 100:,.2f}"
    if key.endswith("_aed"):
        return f"AED {value:,.2f}"
    return f"{value:,.2f}"


def compose_answer(work: Sequence[Work]) -> str:
    """Build the answer from verified figures only.

    The specialists' summary prose is deliberately not read here. A summary may
    claim a number the Controller has not verified; the answer must not.
    """
    parts = []
    for item in work:
        for key in sorted(item.figures):
            parts.append(f"{item.agent}: {key} = {format_figure(key, item.figures[key])}")
    return "; ".join(parts)


def run(
    question: str,
    agents: Mapping[str, Callable[[str], Work]],
    recompute: Callable[[Work], Mapping[str, float]],
    *,
    max_retries: int = MAX_RETRIES,
) -> Answer:
    """Run the chain and return the answer the screen may show."""
    steps = ["lead: plan"]
    current = [agents[name](question) for name in SPECIALISTS]
    steps.append("cash, invoices, forecast: side by side")

    retries = 0
    while True:
        verdicts = [check_work(item, recompute(item)) for item in current]
        steps.append("controller: " + ", ".join(f"{v.agent}:{v.status}" for v in verdicts))
        if all(v.status == "accepted" for v in verdicts):
            text = compose_answer(current)
            steps.append("lead: compose answer from figures")
            return _finish(text, verdicts, current, retries, steps)
        failed = [v for v in verdicts if v.status != "accepted"]
        if retries >= max_retries:
            details = "; ".join(
                f"{f.agent} {f.figure}: claimed {f.claimed}, recomputed {f.recomputed}"
                for v in failed for f in v.findings
            )
            text = (f"I cannot verify this answer. The Controller found a wrong number that did not "
                    f"clear after one check. {details} The figure stays unverified.")
            steps.append("lead: state uncertain, no number passed")
            return Answer(text, "uncertain", "controller retry exhausted", None, retries, steps)
        retries += 1
        target = failed[0].agent
        steps.append(f"controller: send back once to {target}")
        replacement = agents[target](question)
        current = [replacement if item.agent == target else item for item in current]
        steps.append(f"{target}: redo once")


def small_question_answer(
    question: str,
    agents: Mapping[str, Callable[[str], Work]],
    recompute: Callable[[Work], Mapping[str, float]],
) -> Answer:
    """A small question may use one specialist. The Controller still runs."""
    steps = ["lead: plan small question"]
    used = [name for name in SPECIALISTS if name in agents]
    if not used:
        return Answer("I need at least one specialist for a small question.", "blocked", "no specialist", None, 0, steps)
    current = [agents[name](question) for name in used]
    steps.append(f"{', '.join(used)}: side by side (small question)")
    verdicts = [check_work(item, recompute(item)) for item in current]
    steps.append("controller: " + ", ".join(f"{v.agent}:{v.status}" for v in verdicts))
    if not all(v.status == "accepted" for v in verdicts):
        return Answer("I cannot verify this answer. The Controller found a wrong number that did not clear.",
                      "uncertain", "controller failed", None, 0, steps)
    text = compose_answer(current)
    steps.append("lead: compose answer from figures")
    return _finish(text, verdicts, current, 0, steps)
