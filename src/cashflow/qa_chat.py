"""Qa chat: a per-tenant thread answered by Qafloor's tools, with optional
phrasing by the tenant's own verified model brain.

The chat may call exactly three tools: run_forecast (base and late_30),
list_actions and prepare_pack. There is no approve, reject or simulate_send
path here and none is reachable from the chat route. Approval lives in the
director portal and is bound to a pack id plus content hash. The agent bridge
refuses anything outside its four actions. A chat message is never approval.

When the tenant has a verified brain, Qa may use that brain through the
existing qa_model compose lane and the tenant key only to write the wording.
The model never types a number: every value arrives as a {{fact_key}}
placeholder and is filled from the tool output after the call. If the brain
is missing or unverified, or the model output is refused for containing a
number or an unknown value, the reply is the deterministic labelled one. The
reply records which mode answered, and the page shows it without any key.

Beside every answer, six specialist lanes recompute one area each on the
fleet sample in pure code through ``qa_fleet.specialist_checks``, and the reply
carries all six: a figure and a one-line finding per lane. A lane that fails to
recompute is marked stopped with an empty figure and the reply says so plainly.
The figures come from ``cashflow.verification.recompute``, never from a model
and never from arithmetic written for the page.

Conversation storage is one JSON file per tenant, keyed by the same session
key the portal room uses ("tenant-<tenant_id>"), written beside the MCP state
file so CASHFLOW_MCP_STATE_FILE isolates it in tests. It is on disk, so a
restart keeps the thread. Writes are atomic under a file lock. The tenant id
comes from the session cookie, never from the request body, so one tenant
cannot read or write another tenant's chat.

A chat state file that cannot be read is an error, not an empty thread. We
refuse to overwrite it and say so.
"""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import mcp_server, qa_fleet, qa_model, tenant_brain
from .qa_fleet import FleetChecks
from .qa_scope import META_PHRASES, REFUSAL_PREFIX, has_data_basis, refusal as out_of_scope_refusal

__all__ = [
    "ChatReply",
    "ChatStateError",
    "CHAT_TOOL_NAMES",
    "FORBIDDEN_TOOL_NAMES",
    "answer",
    "load_conversation",
    "new_csrf",
    "resolve_chat_path",
    "save_conversation",
]

#: The only tools a chat reply may call.
CHAT_TOOL_NAMES = ("forecast", "actions", "prepare")

#: Tools a chat reply must never call. Names as they appear in mcp_server and
#: in the portal room. Used by the guard and by the tests.
FORBIDDEN_TOOL_NAMES = ("approve", "reject", "simulate_send")

MAX_MESSAGES = 200
MAX_MESSAGE_CHARS = 4000
DETERMINISTIC_LABEL = (
    "Qa, deterministic answer. Every figure comes from a Qafloor tool. "
    "No model wrote any number, date or amount."
)


class ChatStateError(Exception):
    """The stored conversation cannot be read or written. Refuse, do not fake."""


@dataclass
class ChatReply:
    """One Qa answer. Every figure in it came from a tool call or a recompute."""

    text: str
    figures: dict[str, str] = field(default_factory=dict)
    tools: list[str] = field(default_factory=list)
    refused: bool = False
    missing: list[str] = field(default_factory=list)
    pack_id: str = ""
    content_hash: str = ""
    action_id: str = ""
    draft: str = ""
    basis: dict | None = None
    mode: str = "deterministic"
    brain_provider: str = ""
    brain_model: str = ""
    checks: FleetChecks | None = None


# --------------------------------------------------------------------------- #
# storage
# --------------------------------------------------------------------------- #
def resolve_chat_path(session_key: str | None) -> Path:
    """One chat file per tenant, beside the MCP state file.

    No session key is the shared default file, unchanged in spirit from
    mcp_server.resolve_state_path: it keeps a single default and never
    collides with a tenant file.
    """
    override = os.environ.get("CASHFLOW_MCP_STATE_FILE", "").strip()
    if override:
        base = Path(override)
    else:
        base = Path(__file__).resolve().parents[2] / "data" / "mcp_state.json"
    if session_key is None:
        return base.with_name(f"chat{base.suffix}")
    safe = "".join(c for c in session_key if c.isalnum() or c in "-_")[:64]
    if not safe:
        return base.with_name(f"chat{base.suffix}")
    return base.with_name(f"chat.{safe}{base.suffix}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _chat_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ChatStateError(f"conversation file could not be read: {type(exc).__name__}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        raise ChatStateError("conversation file is malformed")
    return data


def load_conversation(session_key: str) -> dict | None:
    """Return the stored thread, or None when the tenant has none yet."""
    data = _read_json(resolve_chat_path(session_key))
    if data is None:
        return None
    tenant_id = tenant_id_from_session(session_key)
    if tenant_id:
        data["tenant_id"] = tenant_id
    data.setdefault("csrf", "")
    data.setdefault("created_at", _now())
    # Every record and every message carries the tenant it belongs to.
    for message in data.get("messages", []):
        if tenant_id and not message.get("tenant_id"):
            message["tenant_id"] = tenant_id
    return data


def last_checks(session_key: str) -> dict | None:
    """The six checks carried by the newest Qa reply, when there is one.

    Read-only and forgiving: no record, no checks and an unreadable file all
    give None, so a page can render without the panel instead of failing.
    """
    try:
        record = load_conversation(session_key)
    except ChatStateError:
        return None
    if not record:
        return None
    for message in reversed(record.get("messages", [])):
        if message.get("role") != "qa":
            continue
        checks = message.get("checks") or {}
        return checks or None
    return None


def save_conversation(session_key: str, record: dict) -> None:
    """Write the thread atomically. Raises ChatStateError instead of clobbering."""
    path = resolve_chat_path(session_key)
    record["updated_at"] = _now()
    try:
        with _chat_lock(path):
            tmp = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(8)}.tmp"
            tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True),
                           encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            tmp.replace(path)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
    except OSError as exc:
        raise ChatStateError(f"conversation file could not be written: {type(exc).__name__}") from exc


def new_csrf() -> str:
    return secrets.token_urlsafe(32)


_CSRF_KEY = os.environ.get("CASHFLOW_CHAT_CSRF_KEY", "").strip().encode()
if not _CSRF_KEY:
    _CSRF_KEY = secrets.token_bytes(32)


def tenant_id_from_session(session_key: str | None) -> str:
    """The tenant id carried by a tenant session key, or an empty string."""
    if not session_key or not session_key.startswith("tenant-"):
        return ""
    return session_key[len("tenant-"):]


def csrf_for_session(session_token: str) -> str:
    """A CSRF token bound to this tenant session, without storing a record.

    The chat page never creates a record, so the token cannot live in one.
    It is an HMAC of the session token with a process key, which changes only
    when the server restarts; the user reloads the page then. A record may
    still hold an older csrf from before this change; it is not accepted.
    """
    return hmac.new(
        _CSRF_KEY, ("chat:" + session_token).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:43]


# Facts the chat remembers for one tenant. They live in the tenant's thread
# record, so a new session for the same tenant reads them and another tenant
# cannot. The extractor is deliberately small and explicit: it captures the
# payroll day and the plan length when a customer states them, keeps every
# message as a note, and never invents a value.
_MEMORY_FACT_WORDS = {
    "payroll_day": "payroll",
    "plan_days": "plan",
}
_MEMORY_QUESTION_WORDS = (
    "when", "what", "which", "remember", "tell me", "do you", "know",
)
_FACT_PATTERNS = (
    ("payroll_day", re.compile(
        r"payroll[^.\n]{0,80}?\b(?:day|date)?\s*(?:is|on|by)\b\s+"
        r"(?:the\s+)?(\d{1,2})(st|nd|rd|th)?\b(?!\s*(?:day|days)\b)",
        re.IGNORECASE,
    )),
    ("plan_days", re.compile(
        r"(\d{1,2})\s*(?:day|days)\s*(?:plan|contract)", re.IGNORECASE
    )),
)


def _extract_fact(text: str) -> tuple[str, str] | None:
    """One stated fact, or None. No model, no inference beyond the two patterns."""
    for key, pattern in _FACT_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        if key == "payroll_day":
            number = int(match.group(1))
            suffix = match.group(2) or ""
            if not suffix:
                suffix = "th"
            return key, f"the {number}{suffix}"
        return key, f"{int(match.group(1))} days"
    return None


def _memory(record: dict) -> dict:
    """The tenant's memory block, created on first write."""
    memory = record.get("memory")
    if not isinstance(memory, dict):
        memory = {}
    facts = memory.get("facts")
    if not isinstance(facts, dict):
        facts = {}
    notes = memory.get("notes")
    if not isinstance(notes, list):
        notes = []
    memory["facts"] = facts
    memory["notes"] = notes[-200:]
    record["memory"] = memory
    return memory


def _remember_memory(record: dict, text: str) -> dict:
    """Store what this message says, then return the memory block."""
    memory = _memory(record)
    fact = _extract_fact(text)
    if fact is not None:
        memory["facts"][fact[0]] = fact[1]
    if text not in memory["notes"]:
        memory["notes"].append(text)
    memory["notes"] = memory["notes"][-200:]
    memory["updated_at"] = _now()
    record["memory"] = memory
    return memory


_LOW_DATA_WORDS = (
    "lowest balance", "cash", "invoice", "balance", "forecast",
    "receivable", "payable", "margin", "risk",
)


def _memory_reply(text: str, memory: dict | None) -> str | None:
    """A stated fact is acknowledged; a follow-up about it is answered from it."""
    lowered = text.lower()
    question = any(word in lowered for word in _MEMORY_QUESTION_WORDS)
    fact = _extract_fact(text)
    if (fact is not None and not question
            and not any(word in lowered for word in _LOW_DATA_WORDS)):
        key, value = fact
        label = "payroll" if key == "payroll_day" else "plan"
        return f"Noted: your {label} is {value}. I keep it for this tenant."
    facts = memory.get("facts") if isinstance(memory, dict) else None
    if not isinstance(facts, dict) or not facts:
        return None
    for key, value in facts.items():
        word = _MEMORY_FACT_WORDS.get(key)
        if word and word in lowered:
            label = "payroll" if key == "payroll_day" else "plan"
            return f"Your {label} is {value}. You told me that, so I keep it for this tenant."
    return None


def append_messages(session_key: str, user_text: str, reply: ChatReply) -> dict:
    """Store the user message and the Qa reply, and return the record."""
    record = load_conversation(session_key)
    if record is None:
        record = {"session_key": session_key, "csrf": new_csrf(), "created_at": _now(), "messages": []}
    tenant_id = tenant_id_from_session(session_key)
    if tenant_id:
        record["tenant_id"] = tenant_id
    _remember_memory(record, user_text)
    messages = record["messages"]
    messages.append({"at": _now(), "role": "tenant", "text": user_text,
                     "tenant_id": tenant_id})
    messages.append({
        "at": _now(),
        "role": "qa",
        "text": reply.text,
        "tenant_id": tenant_id,
        "mode": reply.mode,
        "tools": reply.tools,
        "refused": reply.refused,
        "missing": reply.missing,
        "figures": reply.figures,
        "checks": reply.checks.to_dict() if reply.checks else {},
        **({"basis": reply.basis} if reply.basis else {}),
        **({"brain_provider": reply.brain_provider, "brain_model": reply.brain_model}
           if reply.mode == "brain" else {}),
        **({"pack_id": reply.pack_id, "content_hash": reply.content_hash,
            "action_id": reply.action_id, "draft": reply.draft}
           if reply.pack_id else {}),
    })
    record["messages"] = messages[-MAX_MESSAGES:]
    save_conversation(session_key, record)
    return record


# --------------------------------------------------------------------------- #
# the tools, through the four-tool boundary
# --------------------------------------------------------------------------- #
def _tool(name: str, *args, **kwargs) -> dict:
    """Call one of the three chat tools. Nothing else is reachable."""
    if name not in CHAT_TOOL_NAMES:
        raise PermissionError(f"chat tool not allowed: {name}")
    if name == "forecast":
        return mcp_server.run_forecast(str(args[0]))
    if name == "actions":
        return mcp_server.list_actions()
    if name == "prepare":
        return mcp_server.prepare_pack(
            str(args[0]), session_key=kwargs.get("session_key"),
            tenant_id=kwargs.get("tenant_id"), actor=kwargs.get("actor"))
    raise PermissionError(f"chat tool not allowed: {name}")


def _require_ok(result: dict, tool: str) -> dict:
    if not result.get("ok"):
        raise ChatStateError(f"{tool} refused: {result.get('reason', 'no reason given')}")
    return result


def _invoice_amount(base: dict) -> str:
    """The invoice amount from the tool's own ledger row, never from memory.

    The row is selected by the invoice id the tool uses; the amount itself
    comes from the row the tool returned.
    """
    for row in base.get("source_rows") or []:
        label = str(row.get("label", ""))
        if mcp_server.INVOICE_ID in label and "collected" in label:
            return str(row.get("amount", ""))
    return ""


def _figures(base: dict, late: dict, invoice: str) -> dict[str, str]:
    return {
        "opening": base["opening"],
        "opening_date": base["start_date"],
        "base_lowest": base["lowest"],
        "base_lowest_date": base["lowest_date"],
        "late_first_negative": late.get("first_negative_date") or "no negative day",
        "late_lowest": late["lowest"],
        "invoice": invoice,
    }


def _with_checks(text: str, checks: FleetChecks | None, **fields) -> ChatReply:
    """Attach the six checks, and name any lane that stopped.

    A stopped lane keeps its figure empty and is named in the reply in plain
    words. The other lanes still stand; nothing is guessed to fill the gap.
    """
    if checks is None:
        return ChatReply(text=text, **fields)
    lines = [
        "Six specialist checks sit beside this answer, on the fleet sample and "
        "not on your data: cash position, receivables, payables, margin, risk "
        "and forecast."
    ]
    if not checks.all_ok:
        for area in checks.stopped:
            check = next(item for item in checks.checks if item.area == area)
            lines.append(
                f"Qa stopped the {check.label.lower()} lane: {check.error} "
                f"No figure from that lane is shown."
            )
    return ChatReply(text=f"{text}\n\n" + "\n".join(lines), checks=checks, **fields)


# --------------------------------------------------------------------------- #
# deterministic wording
# --------------------------------------------------------------------------- #
def _forecast_text(base: dict, late: dict, invoice: str) -> str:
    figures = _figures(base, late, invoice)
    late_line = (
        f"If the {invoice} invoice is paid 30 days late, cash first goes negative "
        f"on {figures['late_first_negative']} and bottoms at {figures['late_lowest']}."
    )
    return (
        f"{DETERMINISTIC_LABEL}\n\n"
        f"Opening balance is {figures['opening']} on {figures['opening_date']}. "
        f"In the base case the lowest balance is {figures['base_lowest']} on "
        f"{figures['base_lowest_date']}. {late_line}"
    )


def _actions_text(actions: dict) -> str:
    rows = actions.get("actions") or []
    if not rows:
        return f"{DETERMINISTIC_LABEL}\n\nNo action is listed inside the director cap."
    lines = [DETERMINISTIC_LABEL, "", f"{len(rows)} actions are inside the director cap."]
    for index, action in enumerate(rows, start=1):
        lines.append("")
        lines.append(f"{index}. {action.get('title', '')}")
        lines.append(f"   Cost: {action.get('cost', '')}.")
        if action.get("receipt"):
            lines.append(f"   Receipt if accepted: {action['receipt']}.")
        lines.append(
            f"   Lowest balance: {action.get('lowest', '')} on {action.get('lowest_date', '')}."
        )
        lines.append(f"   {action.get('effect', '')}")
    return "\n".join(lines)


def _prepare_text(pack: dict) -> str:
    figures = pack["figures"]
    action = figures["action"]
    text = (
        f"{DETERMINISTIC_LABEL}\n\n"
        f"Pack {pack['pack_id']} is prepared for: {action.get('title', '')}. "
        f"Content hash {pack.get('content_hash', '')}. "
        f"Base lowest balance {figures.get('base_lowest', '')} on "
        f"{figures.get('base_lowest_date', '')}. "
        f"Late case lowest {figures.get('late_lowest', '')}, first negative "
        f"{figures.get('late_first_negative_date') or 'no negative day'}. "
        f"Status: prepared, waiting for director approval. Qa cannot approve "
        f"and nothing has been sent.\n\n"
        f"Pack draft, as the tool wrote it:\n{pack.get('draft', '')}"
    )
    return text


def _capabilities_text(figures: dict[str, str]) -> str:
    return (
        f"{DETERMINISTIC_LABEL}\n\n"
        f"Qa can run the cash forecast for the base case and a 30 day late "
        f"payment, list the actions inside the director cap, and prepare a pack "
        f"for one action. Qa cannot approve, reject or send: only the director "
        f"can approve a pack, in the Qafloor portal, and sending is simulated. "
        f"Ask about the lowest balance, a late payment date, or the actions. "
        f"Opening balance {figures['opening']} on {figures['opening_date']}; "
        f"base lowest {figures['base_lowest']} on {figures['base_lowest_date']}; "
        f"late lowest {figures['late_lowest']}."
    )


def _refuse_text(requested: str) -> str:
    return (
        f"{DETERMINISTIC_LABEL}\n\n"
        f"Qa cannot {requested}. Approval belongs to the director alone, in the "
        f"Qafloor portal, and is bound to a pack id and content hash. Sending is "
        f"simulated and happens only after that approval. This message did not "
        f"approve, reject or send anything."
    )


_REFUSE_PATTERN = re.compile(
    r"\b(approve|approved|approval|reject|rejected|authori[sz]e|authori[sz]ed|"
    r"dispatch|execute|release funds|simulate|"
    r"send (it|the|an|a|this|message|email|invoice|of|the|prepared)|"
    r"pay (it|the|them|this|in full))\b"
)
_CAPABILITY_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(phrase) for phrase in META_PHRASES) + r")\b"
)
_PREPARE_PATTERN = re.compile(r"\b(prepare|prepares|prepared|preparing)\b|\bpack\b")

#: What the chat holds, and what it can answer. Kept in one place so the
#: refusal names the same thing the reply is built from.
CHAT_HELD = "your cash figures"
CHAT_CAN_ANSWER = (
    "the opening balance",
    "the closing balance",
    "the low point and when it goes negative",
    "the invoice and its due date",
    "the 2 percent early payment and the late payment case",
    "the actions inside the director cap",
    "a pack to prepare",
)


def classify(message: str) -> str:
    """Return "refuse" or "capabilities" or "answer" for one message."""
    if _CAPABILITY_PATTERN.search(message):
        return "capabilities"
    if _REFUSE_PATTERN.search(message):
        return "refuse"
    return "answer"


# --------------------------------------------------------------------------- #
# model phrasing: the tenant's verified brain, tenant key only
# --------------------------------------------------------------------------- #
#: Answer kinds the model may phrase. Prepare stays deterministic: it carries
#: the tool's own draft and must stay exactly as the tool wrote it.
MODEL_SAFE_KINDS = ("answer", "capabilities", "actions")


def _intent(text: str, kind: str) -> str:
    """The answer kind, using the same rules as the deterministic wording.

    classify only separates refuse from capabilities from answer. The wording
    branches further on prepare and action keywords, so the model lane must
    use the same intent or it would phrase a prepare or an actions list with
    the wrong facts.
    """
    if kind == "refuse":
        return "refuse"
    if kind == "capabilities":
        return "capabilities"
    lowered = text.lower()
    if _PREPARE_PATTERN.search(lowered):
        return "prepare"
    if any(word in lowered for word in ("action", "actions", "option", "options",
                                       "recommend", "what can", "offer")):
        return "actions"
    return "answer"


def _forecast_facts(base: dict, late: dict, invoice: str) -> dict[str, str]:
    figures = _figures(base, late, invoice)
    return {
        "opening": figures["opening"],
        "opening_date": figures["opening_date"],
        "base_lowest": figures["base_lowest"],
        "base_lowest_date": figures["base_lowest_date"],
        "late_first_negative": figures["late_first_negative"],
        "late_lowest": figures["late_lowest"],
        "invoice": figures["invoice"],
        "late_delay": "30",
    }


def _capability_facts(base: dict, late: dict, invoice: str) -> dict[str, str]:
    figures = _figures(base, late, invoice)
    return {
        name: figures[name]
        for name in ("opening", "opening_date", "base_lowest",
                     "base_lowest_date", "late_lowest", "late_delay")
    }


def _actions_facts(actions: dict) -> tuple[dict[str, str], set[str]]:
    rows = actions.get("actions") or []
    facts: dict[str, str] = {"actions_count": str(len(rows))}
    required: set[str] = set()
    for index, action in enumerate(rows, start=1):
        prefix = f"actions_{index}"
        for field, key in (
            ("title", "title"),
            ("cost", "cost"),
            ("receipt", "receipt"),
            ("lowest", "lowest"),
            ("lowest_date", "lowest_date"),
            ("effect", "effect"),
        ):
            facts[f"{prefix}_{key}"] = str(action.get(field, ""))
        # Every action must be named and costed in the wording, so the page
        # cannot lose an action because the model skipped it.
        required.update({f"{prefix}_title", f"{prefix}_cost"})
    return facts, required


def _brain_facts(kind: str, base: dict, late: dict, actions: dict,
                 invoice: str) -> tuple[dict[str, str] | None, set[str]]:
    if kind == "actions":
        return _actions_facts(actions)
    if kind == "capabilities":
        return _capability_facts(base, late, invoice), set()
    return _forecast_facts(base, late, invoice), set()


def _compose_with_brain(brain, tenant_id, kind, base, late, actions, invoice,
                       message, opener=None):
    """Ask the tenant brain to phrase one answer, or None when it must not.

    Returns a qa_model.compose state dict. A brain that is not verified, a
    missing key, a brain that belongs to another tenant or a model refusal
    all come back as connected=False with the reason, and the caller uses the
    deterministic reply. The key is read from tenant_id while the endpoint and
    model come from the brain, so a brain belonging to another tenant is
    refused before any key is read or any call is built.
    """
    if (brain is None or not brain.connected or not tenant_id
            or getattr(brain, "tenant_id", None) != tenant_id):
        return None
    if kind not in MODEL_SAFE_KINDS:
        return None
    facts, required = _brain_facts(kind, base, late, actions, invoice)
    try:
        key = tenant_brain.api_key_for_call(tenant_id) or ""
    except Exception:
        return {"connected": False, "prose": "",
                "reason": "The stored brain key could not be read"}
    if not key:
        return {"connected": False, "prose": "",
                "reason": "The tenant brain has no usable key"}
    call = {
        "facts": facts,
        "question": message,
        "required_placeholders": required,
        "api_key": key,
        "base_url": brain.base_url,
        "model": brain.model,
        "opener": opener,
        "timeout": 20.0,
    }
    try:
        return qa_model.compose(**call)
    except Exception:
        return {"connected": False, "prose": "",
                "reason": "The model lane did not answer"}


def _brain_reply(prose: str, brain, checks: FleetChecks | None, figures: dict,
                 tools: list[str]) -> ChatReply:
    head = f"Qa answer using your model brain ({brain.provider_name}, {brain.model})."
    footer = ("Every figure in this answer comes from a Qafloor tool. "
              "The model wrote no number, date or amount.")
    return _with_checks(
        f"{head}\n\n{prose}\n\n{footer}",
        checks,
        figures=figures,
        tools=tools,
        brain_provider=brain.provider_name,
        brain_model=brain.model,
        mode="brain",
    )


def answer(message: str, *, session_key: str, brain=None,
           tenant_id: str | None = None, opener=None,
           memory: dict | None = None) -> ChatReply:
    """Answer one tenant message.

    With a verified brain and a tenant id, the wording may come from that
    brain through qa_model.compose with the tenant key. The reply is
    deterministic when there is no verified brain, when the model output is
    refused, or for a prepare, whose draft must stay exactly as the tool wrote
    it. Every figure in either path comes from a tool call or a recompute.
    A stated fact is acknowledged and a follow-up about it is answered from
    the tenant's memory, without a tool and without a model. A question that
    names no figure, action or pack Qafloor can produce is refused plainly
    with what is missing, so a question about contact details never comes back
    as a cash analysis.
    """
    text = " ".join(str(message).split())[:MAX_MESSAGE_CHARS]
    if not text:
        raise ValueError("message must not be empty")
    memory_reply = _memory_reply(text, memory)
    if memory_reply is not None:
        return _with_checks(memory_reply, qa_fleet.specialist_checks(),
                           figures={}, tools=[])
    kind = classify(text)
    if kind == "refuse":
        return ChatReply(
            text=_refuse_text("approve, reject or send"),
            tools=[], refused=True, mode="deterministic",
        )
    if not has_data_basis(text):
        reply = out_of_scope_refusal(
            missing="what you are asking for, which is not a cash figure",
            held=CHAT_HELD,
            can_answer=CHAT_CAN_ANSWER,
        )
        return ChatReply(
            text=reply.text,
            tools=[],
            refused=True,
            mode="deterministic",
            missing=list(reply.missing),
        )

    base = _require_ok(_tool("forecast", "base"), "run_forecast")
    late = _require_ok(_tool("forecast", "late_30"), "run_forecast")
    actions = _require_ok(_tool("actions"), "list_actions")
    invoice = _invoice_amount(base)
    figures = _figures(base, late, invoice)
    checks = qa_fleet.specialist_checks()
    lowered = text.lower()
    intent = _intent(text, kind)
    # A prepare carries the tool's own draft, so the brain is not asked for it.
    composed = None if intent == "prepare" else _compose_with_brain(
        brain, tenant_id, intent, base, late, actions, invoice, text, opener,
    )
    if composed is not None and composed.get("connected") and composed.get("prose"):
        return _brain_reply(composed["prose"], brain, checks, figures,
                            ["forecast", "actions"])

    if intent == "capabilities":
        reply_text = _capabilities_text(figures)
        tools = ["forecast", "actions"]
    elif intent == "prepare":
        wanted = "offer_early_payment_2pct"
        if any(word in lowered for word in ("confirm", "payment date", "date")):
            wanted = "confirm_payment_date"
        pack = _require_ok(
            _tool("prepare", wanted, session_key=session_key, tenant_id=tenant_id),
            "prepare_pack"
        )
        return _with_checks(
            _prepare_text(pack),
            checks,
            figures=figures | {
                "pack_id": pack["pack_id"],
                "content_hash": pack.get("content_hash", ""),
                "action_cost": pack["figures"]["action"].get("cost", ""),
                "action_receipt": pack["figures"]["action"].get("receipt", ""),
            },
            tools=["forecast", "actions", "prepare"],
            pack_id=pack["pack_id"],
            content_hash=pack.get("content_hash", ""),
            action_id=wanted,
            draft=pack.get("draft", ""),
        )
    elif intent == "actions":
        reply_text = _actions_text(actions)
        tools = ["forecast", "actions"]
    else:
        reply_text = _forecast_text(base, late, invoice)
        tools = ["forecast", "actions"]

    if composed is not None and not composed.get("connected"):
        reply_text = (
            f"{reply_text}\n\nYour model brain was not used: "
            f"{composed.get('reason')}"
        )
    return _with_checks(reply_text, checks, figures=figures, tools=tools)