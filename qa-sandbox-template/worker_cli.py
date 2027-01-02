#!/usr/bin/env python3
"""Run one Qafloor question through the real team in a sandbox.

The Lead plans, Cash, Invoices and Forecast answer side by side, the
Controller checks every figure, and the Lead composes. Everything runs on
real Hermes profiles; every figure comes from the Qafloor tool. The chain's
release gate refuses an answer unless the Controller passed and the figures
it covered are exactly the tool output.

This is the CLI the sandbox start command runs. It logs one JSON line per
event so the proof is a raw transcript, not a summary.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import chain  # noqa: E402  (the fixed chain, imported from the template)

HERMES = os.environ.get("HERMES_BIN", "hermes")
APP_SRC = os.environ.get("QAFLOOR_APP_SRC", "/app/src")
if APP_SRC not in sys.path:
    sys.path.insert(0, APP_SRC)

# Team role -> the Qafloor areas it owns. The tool is called once per area;
# the agent's figures are the merge of its areas.
AGENT_AREAS = {
    "cash": ["cash_position"],
    "invoices": ["receivables", "payables"],
    "forecast": ["risk"],
}


def merge_figures(parts: list[dict[str, float]]) -> dict[str, float]:
    out: dict[str, float] = {}
    for part in parts:
        for key, value in part.items():
            out[key] = value
    return out


def detail_text(details: dict[str, dict], areas: list[str]) -> str:
    """The line items and records behind the figures, for the report and the Lead."""
    parts: list[str] = []
    for area in areas:
        figure = details.get(area) or {}
        lines = figure.get("lines") or []
        records = figure.get("records") or []
        if lines:
            parts.append(f"{area} lines: " + json.dumps(lines, ensure_ascii=False))
        if records:
            parts.append(f"{area} records: " + json.dumps(records, ensure_ascii=False))
    return "\n".join(parts)


def log(event: str, **fields) -> None:
    row = {"ts": time.strftime("%H:%M:%S"), "event": event}
    row.update(fields)
    print(json.dumps(row, ensure_ascii=False, default=str), flush=True)


def _flatten(figure: dict) -> dict[str, float]:
    """Turn the tool's figure into flat numbers the agent can echo exactly."""
    out: dict[str, float] = {}

    def walk(prefix: str, value) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                walk(f"{prefix}.{key}" if prefix else str(key), item)
        elif isinstance(value, list):
            if value and all(isinstance(item, dict) for item in value):
                total = 0.0
                count = 0
                for item in value:
                    count += 1
                    for key in ("amount", "total", "value"):
                        raw = item.get(key)
                        if isinstance(raw, bool):
                            continue
                        if isinstance(raw, (int, float)):
                            total += float(raw)
                            break
                        if isinstance(raw, str):
                            try:
                                total += float(raw.replace(",", ""))
                                break
                            except ValueError:
                                continue
                out[f"{prefix}_total"] = total
                out[f"{prefix}_count"] = float(count)
            else:
                out[f"{prefix}_count"] = float(len(value))
        elif isinstance(value, bool):
            return
        elif isinstance(value, (int, float)):
            out[prefix] = float(value)
        elif isinstance(value, str):
            try:
                out[prefix] = float(value.replace(",", ""))
            except ValueError:
                return

    walk("", figure)
    return out


def tool_detail(book: str, area: str) -> dict:
    """The tool's full figure for an area, including line items (never for the check)."""
    from cashflow.mcp_server import qfloor_recompute  # noqa: E402

    result = qfloor_recompute(book, area)
    if not result.get("ok"):
        return {}
    return result.get("figure") or {}


def tool_recompute(book: str, area: str) -> dict[str, float]:
    """The authoritative figures for one area, straight from the Qafloor tool."""
    from cashflow.mcp_server import qfloor_recompute  # noqa: E402

    result = qfloor_recompute(book, area)
    if not result.get("ok"):
        raise RuntimeError(f"tool refused area {area}: {result.get('reason', 'no ok')}")
    figure = result.get("figure") or {}
    flat = _flatten(figure)
    if not flat:
        raise RuntimeError(f"tool returned no numeric figure for {area}: {list(figure)[:8]}")
    return flat


def run_hermes(profile: str, prompt: str, *, session: str | None = None,
               timeout: int = 420) -> tuple[str, str, str]:
    """Run one Hermes profile. Returns (stdout, stderr, session_id)."""
    cmd = [HERMES, "-p", profile, "-z", prompt, "--pass-session-id"]
    if session:
        cmd += ["--resume", session]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "PYTHONPATH": APP_SRC},
    )
    out = proc.stdout
    match = re.search(r'"session_id"\s*:\s*"([^"]+)"', out)
    if not match:
        match = re.search(r"session[_\s]?id[^0-9a-f]{0,40}([0-9a-f]{32,})", out, re.I)
    sid = match.group(1) if match else ""
    if proc.returncode != 0:
        raise RuntimeError(
            f"hermes {profile} exited {proc.returncode}: {proc.stderr[-1200:]}"
        )
    return out, proc.stderr, sid


def parse_json(text: str) -> dict:
    """Pull the JSON object that carries the reply's fields, not a nested figure map."""
    decoder = json.JSONDecoder()
    wanted = ("figures", "pass", "areas", "answer")
    for match in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text[match.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and any(key in obj for key in wanted):
            return obj
    raise RuntimeError("no JSON object in the reply")


def agent_work(name: str, question: str, book: str, plan: dict,
               figures: dict[str, dict[str, float]], details: dict[str, dict],
               home: str, tag: str) -> chain.Work:
    tool_json = json.dumps(figures[name], ensure_ascii=False, sort_keys=True)
    extra = detail_text(details, AGENT_AREAS[name])
    extra_block = f"\n\nThe line items and records behind those figures:\n{extra}" if extra else ""
    prompt = (
        f"You are the {name} agent on a Qafloor team. The Lead has planned this question: "
        f"{json.dumps(plan, ensure_ascii=False)[:3000]}\n\n"
        f"The customer's book is at {book}. The Qafloor tool output for your area "
        f"({name}) is the authoritative data:\n{tool_json}{extra_block}\n\n"
        f"Customer question: {question}\n\n"
        f"Write a short report for the Lead in the customer's language. Use only the figures "
        f"in the tool output; never invent or round a number. Reply with exactly one JSON "
        f"object of the form "
        f'{{"figures": {json.dumps({k: 0 for k in figures[name]})}, '
        f'"summary": "<your report>", '
        f'"session_id": "<the exact session id from your system prompt>"}} '
        f"where each figure is the number from the tool output. Nothing outside the JSON."
    )
    log("agent_started", agent=name, tag=tag, home=home)
    out, err, sid = run_hermes(name, prompt)
    payload = parse_json(out)
    sid = str(payload.get("session_id") or sid)
    log("agent_came_back", agent=name, tag=tag, session=sid or None,
        chars=len(out), stderr_chars=len(err))
    claimed = {str(k): float(v) for k, v in (payload.get("figures") or {}).items()}
    summary = str(payload.get("summary") or out[-2000:])
    return chain.Work(name, summary, claimed)


def controller_verdict(question: str, book: str, works: list[chain.Work],
                       figures: dict[str, dict[str, float]], details: dict[str, dict],
                       home: str, tag: str) -> tuple[bool, str, str]:
    lines = []
    for item in works:
        lines.append(
            f"{item.agent} claimed: {json.dumps(item.figures, sort_keys=True)} "
            f"summary: {item.summary[:1200]}"
        )
    extra = detail_text(details, list(AGENT_AREAS))
    extra_block = f"\n\nThe line items and records behind those figures:\n{extra}" if extra else ""
    prompt = (
        f"You are the Controller on a Qafloor team. The customer question is: {question}\n"
        f"The book is at {book}. The authoritative tool output per team role is:\n"
        + "\n".join(f"{role}: {json.dumps(figures[role], sort_keys=True)}" for role in figures)
        + extra_block
        + "\n\nThe agents reported:\n" + "\n".join(lines)
        + "\n\nCheck every claimed figure against the tool output. A figure that is missing, "
        f"rounded, invented or different is a FAIL. Reply with exactly one JSON object: "
        f'{{"pass": true|false, "notes": "<short reason>", '
        f'"session_id": "<the exact session id from your system prompt>"}}. Nothing outside the JSON.'
    )
    log("controller_started", tag=tag, home=home)
    out, err, sid = run_hermes("controller", prompt)
    log("controller_came_back", tag=tag, session=sid or None, chars=len(out))
    payload = parse_json(out)
    sid = str(payload.get("session_id") or sid)
    return bool(payload.get("pass")), str(payload.get("notes") or ""), sid


def lead_compose(question: str, book: str, works: list[chain.Work],
                 figures: dict[str, dict[str, float]], details: dict[str, dict],
                 controller_ok: bool, controller_notes: str, session: str, home: str,
                 tag: str) -> tuple[str, str]:
    lines = []
    for item in works:
        lines.append(f"{item.agent} verified figures: {json.dumps(item.figures, sort_keys=True)}")
    extra = detail_text(details, list(AGENT_AREAS))
    extra_block = f"\n\nThe line items and records behind those figures:\n{extra}" if extra else ""
    prompt = (
        f"You are the Lead on a Qafloor team. The customer question is: {question}\n"
        f"The book is at {book}. The Controller verdict: {'PASS' if controller_ok else 'FAIL'} "
        f"({controller_notes}).\n"
        f"These figures are verified by the tool and the Controller:\n" + "\n".join(lines)
        + extra_block
        + "\n\nAnswer the customer in one short paragraph, in the customer's language. "
        f"Use only these verified figures; never invent a number. Say plainly whether the "
        f"company can afford to expand and name the numbers that decide it. "
        f"Reply with exactly one JSON object: {{\"answer\": \"<your answer>\"}}. Nothing outside the JSON."
    )
    log("lead_compose_started", tag=tag, home=home, session=session)
    out, err, sid = run_hermes("lead", prompt, session=session)
    log("lead_compose_came_back", tag=tag, session=sid or session, chars=len(out))
    payload = parse_json(out)
    return str(payload.get("answer") or ""), sid or session


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--question", required=True)
    ap.add_argument("--home", required=True)
    ap.add_argument("--tag", default="run")
    ap.add_argument("--areas", default="cash_position,receivables,payables")
    args = ap.parse_args()

    book = str(Path(args.book).resolve())
    areas = sorted({a for parts in AGENT_AREAS.values() for a in parts})
    log("run_start", tag=args.tag, book=book, question=args.question, home=args.home,
        areas=areas)

    figures: dict[str, dict[str, float]] = {}
    for area in areas:
        log("tool_call", tag=args.tag, tool="qfloor_recompute", area=area)
        figures[area] = tool_recompute(book, area)
        log("tool_returned", tag=args.tag, tool="qfloor_recompute", area=area,
            keys=list(figures[area])[:12])
    by_agent = {name: merge_figures([figures[a] for a in parts]) for name, parts in AGENT_AREAS.items()}
    details = {area: tool_detail(book, area) for area in areas}

    # Lead plan: a real Lead session, id recorded for the chain.
    plan_prompt = (
        f"You are the Lead on a Qafloor team. The customer question is: {args.question}\n"
        f"The book is at {book}. The areas the team can check are: {', '.join(areas)}. "
        f"Reply with exactly one JSON object: "
        f'{{"areas": ["..."], "plan": "<one short paragraph>", '
        f'"session_id": "<the exact session id from your system prompt>"}}. '
        f"Nothing outside the JSON."
    )
    log("lead_plan_started", tag=args.tag, home=args.home)
    out, err, lead_session = run_hermes("lead", plan_prompt)
    log("lead_plan_came_back", tag=args.tag, session=lead_session or None, chars=len(out))
    plan = parse_json(out)
    lead_session = str(plan.get("session_id") or lead_session)
    if not lead_session:
        raise RuntimeError("the Lead plan did not return a session id")

    works: list[chain.Work] = []
    for name in ("cash", "invoices", "forecast"):
        works.append(agent_work(name, args.question, book, plan, by_agent, details, args.home, args.tag))

    # One retry per agent if the figures do not clear the tool output.
    for attempt in range(2):
        verdicts = [chain.check_work(item, by_agent[item.agent]) for item in works]
        if all(v.status == "accepted" for v in verdicts):
            break
        log("controller_check", tag=args.tag, failed=[v.agent for v in verdicts if v.status != "accepted"])
        details = [
            {"agent": f.agent, "figure": f.figure, "claimed": f.claimed, "recomputed": f.recomputed}
            for v in verdicts if v.status != "accepted"
            for f in v.findings
        ]
        log("figure_findings", tag=args.tag, details=details[:20])
        if attempt == 1:
            log("run_blocked", tag=args.tag, reason="figure mismatch after one retry")
            print(json.dumps({"status": "blocked", "reason": "figure mismatch after one retry"}))
            return 2
        for item in works:
            if chain.check_work(item, by_agent[item.agent]).status != "accepted":
                replacement = agent_work(item.agent, args.question, book, plan, by_agent, details, args.home, args.tag)
                works = [replacement if w.agent == item.agent else w for w in works]

    ok, notes, ctl_sid = controller_verdict(args.question, book, works, by_agent, details, args.home, args.tag)
    log("controller_verdict", tag=args.tag, pass_=ok, notes=notes[:400], session=ctl_sid or None)
    if not ok:
        log("run_blocked", tag=args.tag, reason="Controller did not pass")
        print(json.dumps({"status": "blocked", "reason": "Controller did not pass"}))
        return 3

    answer, _ = lead_compose(args.question, book, works, by_agent, details, True, notes,
                             lead_session, args.home, args.tag)
    pass_obj = chain._pass(answer, [chain.check_work(w, by_agent[w.agent]) for w in works], works)
    released = chain.release(answer, pass_obj, works)
    log("release", tag=args.tag, status=released.status, reason=released.reason or "",
        figures_hash=pass_obj.get("figures_hash"))
    print(json.dumps({
        "status": released.status,
        "answer": answer,
        "sessions": {"lead": lead_session, "controller": ctl_sid},
        "figures": {area: figures[area] for area in areas},
    }, ensure_ascii=False, default=str))
    return 0 if released.status == "delivered" else 4


if __name__ == "__main__":
    raise SystemExit(main())