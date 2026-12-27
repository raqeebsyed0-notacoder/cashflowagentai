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
