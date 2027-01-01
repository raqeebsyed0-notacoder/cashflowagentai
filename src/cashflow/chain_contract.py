"""The chain contract, vendored so lane C can run the real five-agent chain.

Source: lane A worktree qf-lane-a-1a, file qa-sandbox-template/chain.py,
sha256 498e2861b7be03ad0f75512d5ed6a6304d0eb8b06c8ed22986b95a20e62b7761.
Lane A owns the template; this file is the single copy lane C runs and any
change must come from lane A's file, not a new copy here.

The chain is fixed in code, not in words:

    Lead -> Cash, Invoices, Forecast side by side -> Controller -> Lead

An answer without the Controller's pass never reaches the screen. Work that
fails the check goes back down to the agent that made it once, then the Lead
says what is uncertain. A small question may use fewer agents, but the
Controller always runs. No agent approves anything.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

SPECIALISTS = ("cash", "invoices", "forecast")
CONTROLLER = "controller"
LEAD = "lead"
MAX_RETRIES = 1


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


def flat_figures(work: Sequence[Work]) -> dict[str, float]:
    """Every figure the work contains, flat and numeric.

    figures_hash only accepts a flat numeric mapping. The pass must hash the
    figures themselves, not a mapping of hashes, or the gate raises
    ValueError instead of passing.
    """
    return {
        f"{item.agent}.{name}": float(value)
        for item in work
        for name, value in item.figures.items()
    }


def make_pass(answer_text: str, work: Sequence[Work]) -> dict | None:
    """The Controller pass, bound to the answer and to exactly these figures."""
    covered = flat_figures(work)
    return {
        "status": "pass",
        "answer_sha256": answer_hash(answer_text),
        "figures_hash": figures_hash(covered),
        "checked": [item.agent for item in work],
    }


def answer_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def check_work(work: Work, recomputed: Mapping[str, float]) -> Verdict:
    """The Controller's check: exact match on every figure, no tolerance."""
    findings = []
    for name, claimed in work.figures.items():
        if name not in recomputed:
            findings.append(Finding(work.agent, name, float(claimed), float("nan")))
        elif float(claimed) != float(recomputed[name]):
            findings.append(Finding(work.agent, name, float(claimed), float(recomputed[name])))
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


def release(answer_text: str, pass_obj: dict | None, work: Sequence[Work]) -> Answer:
    """The screen gate. No pass, no answer. A stale or mismatched pass is refused."""
    if not pass_obj or pass_obj.get("status") != "pass":
        return Answer(answer_text, "blocked", "no Controller pass")
    if pass_obj.get("answer_sha256") != answer_hash(answer_text):
        return Answer(answer_text, "blocked", "Controller pass does not match this answer")
    covered = flat_figures(work)
    if pass_obj.get("figures_hash") != figures_hash(covered):
        return Answer(answer_text, "blocked", "Controller pass covers different figures")
    return Answer(answer_text, "delivered", "", pass_obj)


def _finish(text: str, verdicts: Sequence[Verdict], work: Sequence[Work], retries: int,
            steps: list[str]) -> Answer:
    steps.append("controller: bind pass to answer")
    pass_obj = _pass(text, verdicts, work)
    return release(text, pass_obj, work)


def run(
    question: str,
    agents: Mapping[str, Callable[[str], Work]],
    recompute: Callable[[Work], Mapping[str, float]],
    *,
    lead_text: Callable[[str, list[Work]], str] | None = None,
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
            text = (lead_text or (lambda q, ws: " ".join(w.summary for w in ws)))(question, current)
            steps.append("lead: compose answer")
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
    *,
    lead_text: Callable[[str, list[Work]], str] | None = None,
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
    text = (lead_text or (lambda q, ws: " ".join(w.summary for w in ws)))(question, current)
    steps.append("lead: compose answer")
    return _finish(text, verdicts, current, 0, steps)
