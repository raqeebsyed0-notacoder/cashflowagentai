"""Qa Nous Portal model lane.

The model may reason about deterministic Qafloor tool output, choose one
listed action, and draft wording. It never computes or changes figures,
never approves, and never sends. A missing key or any failed/invalid model
call leaves Qa on the deterministic chooser and status must say so.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

ENV_KEY = None  # no host key is read anywhere; the caller supplies the tenant key
BASE_URL = "https://inference-api.nousresearch.com/v1"
MODEL = "upstage/solar-mini-4-5:free"

_DIGIT = re.compile(r"\d")

#: Spelled-out numbers the model must not write either. A digit check alone
#: would let "thirty days late" through as if it were wording.
_NUMBER_WORD = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|hundreds|"
    r"thousand|thousands|million|millions|billion|billions|percent)\b",
    re.IGNORECASE,
)

#: Values reach the reply only as {{fact_key}} placeholders filled from tools.
_PLACEHOLDER = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def _clean_text(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())[:limit].strip()
    # Model wording must not introduce figures. Deterministic tools own all
    # numbers, dates, amounts and hashes shown to the director.
    if not text or _DIGIT.search(text):
        return ""
    return text


def choose_action(base: dict, late: dict, actions: dict, *, opener=None,
                  api_key: str | None = None, base_url: str | None = None,
                  model: str | None = None) -> dict:
    """Return model choice/reasoning/draft, or deterministic fallback state.

    ``connected`` is true only after a successful HTTP model response whose
    JSON names a listed action and contains number-free reasoning/draft.
    The key is supplied by the caller (the tenant's brain) and is never
    returned or logged. With no key there is no host fallback: the answer is
    deterministic and the reason says so.
    """
    action_rows = actions.get("actions", []) if isinstance(actions, dict) else []
    ids = [str(row.get("action_id", "")) for row in action_rows if row.get("action_id")]
    resolved_model = model or MODEL
    resolved_base = base_url or BASE_URL
    fallback = {
        "connected": False,
        "mock": False,
        "model": resolved_model,
        "lane": (f"Model lane not connected ({resolved_model})" if resolved_base == BASE_URL
                 else f"Model lane not connected ({resolved_model}) at {resolved_base}"),
        "action_id": "confirm_payment_date" if "confirm_payment_date" in ids else (ids[0] if ids else ""),
        "reasoning": "",
        "draft": "",
        "reason": "No tenant model brain key supplied",
    }
    key = api_key
    if not key:
        return fallback
    if not ids:
        fallback["reason"] = "No deterministic actions available"
        return fallback

    prompt = {
        "task": "Choose one listed action for director review. Reason only from supplied deterministic tool output. Draft a short polite message. Do not state or invent any number, date, amount, percentage, hash, approval, or sending claim.",
        "deterministic_forecasts": {"base": base, "late_30": late},
        "listed_actions": action_rows,
        "output_json_only": {
            "action_id": "one listed action_id",
            "reasoning": "short number-free reasoning",
            "draft": "short number-free draft wording for director review",
        },
    }
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "You are Qa, a finance operations agent. Qafloor tools own every figure. You cannot approve or send. Return JSON only."},
            {"role": "user", "content": json.dumps(prompt, sort_keys=True)},
        ],
        "temperature": 0,
        "max_tokens": 350,
    }
    request = urllib.request.Request(
        resolved_base + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=45) as response:
            body = json.loads(response.read().decode())
        content = body["choices"][0]["message"]["content"]
        if isinstance(content, str):
            content = content.strip()
            if content.startswith("```"):
                content = content.strip("`")
                if content.lower().startswith("json"):
                    content = content[4:].strip()
            parsed = json.loads(content)
        else:
            parsed = content
    except Exception as exc:
        fallback["reason"] = f"Nous model call failed: {type(exc).__name__}"
        return fallback

    chosen = str(parsed.get("action_id", "")) if isinstance(parsed, dict) else ""
    reasoning = _clean_text(parsed.get("reasoning") if isinstance(parsed, dict) else "", 600)
    draft = _clean_text(parsed.get("draft") if isinstance(parsed, dict) else "", 900)
    if chosen not in ids or not reasoning or not draft:
        fallback["reason"] = "Nous model output rejected by deterministic guardrails"
        return fallback
    mock = key == "mock-key-not-real" or os.environ.get("QAFLOOR_MODEL_MOCK") == "1"
    if resolved_base == BASE_URL:
        lane = (f"Mock Solar response, model lane not connected ({resolved_model})" if mock
                else f"Nous Portal model lane connected ({resolved_model})")
        reason = ("Mock Solar response, not a live model call" if mock
                  else "Successful Nous model call")
    else:
        lane = (f"Mock response, model lane not connected ({resolved_model})" if mock
                else f"Model lane connected ({resolved_model}) at {resolved_base}")
        reason = ("Mock response, not a live model call" if mock
                  else "Successful model call to the configured provider")
    return {
        "connected": not mock,
        "mock": mock,
        "model": resolved_model,
        "base_url": resolved_base,
        "lane": lane,
        "action_id": chosen,
        "reasoning": reasoning,
        "draft": draft,
        "reason": reason,
    }


def _hide_numbers(text: str) -> str:
    """Show the tenant question with its numbers hidden.

    The question is context, not a fact. Hiding its digits keeps the model
    from copying a figure that belongs to the question instead of a tool.
    """
    return re.sub(r"\d+", "#", text)


def compose(facts: dict[str, str], *, question: str = "",
            required_placeholders=None,
            opener: Opener | None = None, api_key: str | None = None,
            base_url: str | None = None, model: str | None = None,
            timeout: float = 20.0, max_tokens: int = 400) -> dict:
    """Draft number-free wording around deterministic tool facts.

    The model writes the reply prose and may only place a value as a
    ``{{fact_key}}`` placeholder that exists in ``facts``. It never types a
    number, date, amount, percentage or count, and a spelled-out number is
    refused just as a digit is. Every placeholder is filled from the facts
    after the call, so the only numbers in the reply are the ones the tools
    produced.

    Returns a state dict like :func:`choose_action`: ``connected`` is true
    only for a live non-mock call whose output passed every guard. On any
    refusal the caller keeps the deterministic reply and reads ``reason``.
    The key is the tenant's, supplied by the caller, and is never returned.
    """
    resolved_model = model or MODEL
    resolved_base = base_url or BASE_URL
    fallback = {
        "connected": False,
        "mock": False,
        "model": resolved_model,
        "base_url": resolved_base,
        "prose": "",
        "reason": "No tenant model brain key supplied",
    }
    key = api_key
    if not key:
        return fallback
    if not facts:
        fallback["reason"] = "No tool facts supplied"
        return fallback

    prompt = {
        "task": "Draft a short, polite reply to the tenant. Use only the facts "
                "below. Write every value, date, amount and count as a "
                "{{placeholder}} naming a key in facts. Never type a number, "
                "date, amount, percentage or count yourself.",
        "facts": facts,
        "rules": [
            "Return JSON only: {\"prose\": \"...\"}.",
            "Every placeholder must be one of the fact keys.",
            "Do not mention approving, rejecting, sending or paying.",
        ],
        "output_json_only": {"prose": "short reply using placeholders"},
    }
    if question:
        prompt["tenant_question_numbers_hidden"] = _hide_numbers(question)
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "You are Qa. Qafloor tools own every "
             "figure. You write wording only and never state a number yourself. "
             "Return JSON only."},
            {"role": "user", "content": json.dumps(prompt, sort_keys=True)},
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    request = urllib.request.Request(
        resolved_base + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=timeout) as response:
            body = json.loads(response.read().decode())
        content = body["choices"][0]["message"]["content"]
        if isinstance(content, str):
            content = content.strip()
            if content.startswith("```"):
                content = content.strip("`")
                if content.lower().startswith("json"):
                    content = content[4:].strip()
            parsed = json.loads(content)
        else:
            parsed = content
    except Exception as exc:
        fallback["reason"] = f"Nous model call failed: {type(exc).__name__}"
        return fallback

    prose = parsed.get("prose") if isinstance(parsed, dict) else ""
    if not isinstance(prose, str) or not prose.strip():
        fallback["reason"] = "The model returned no wording"
        return fallback
    prose = prose.strip()
    # Placeholder names contain digits (actions_1_title), so check the prose
    # with placeholders masked out: only the model's own words may be numeric.
    without_placeholders = _PLACEHOLDER.sub(" ", prose)
    if _DIGIT.search(without_placeholders) or _NUMBER_WORD.search(without_placeholders):
        fallback["reason"] = ("The model wrote a number, so the deterministic "
                             "reply was used")
        return fallback
    found = set(_PLACEHOLDER.findall(prose))
    unknown = found - set(facts)
    if unknown:
        fallback["reason"] = "The model used a value that was not supplied"
        return fallback
    missing = set(required_placeholders or ()) - found
    if missing:
        fallback["reason"] = "The model left a required value out"
        return fallback
    prose = _PLACEHOLDER.sub(lambda match: facts[match.group(1)], prose)

    mock = key == "mock-key-not-real" or os.environ.get("QAFLOOR_MODEL_MOCK") == "1"
    if resolved_base == BASE_URL:
        lane = (f"Mock Solar response, model lane not connected ({resolved_model})"
                if mock else f"Nous Portal model lane connected ({resolved_model})")
        reason = ("Mock Solar response, not a live model call" if mock
                  else "Successful Nous model call")
    else:
        lane = (f"Mock response, model lane not connected ({resolved_model})"
                if mock else f"Model lane connected ({resolved_model}) at {resolved_base}")
        reason = ("Mock response, not a live model call" if mock
                  else "Successful model call to the configured provider")
    return {
        "connected": not mock,
        "mock": mock,
        "model": resolved_model,
        "base_url": resolved_base,
        "prose": prose,
        "lane": lane,
        "reason": reason,
    }
