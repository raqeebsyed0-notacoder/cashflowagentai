"""The tenant's company memory, held with the tenant, not with one thread.

The Lead learns a fact from a message. The memory lives with the tenant, so a
new session in the same sandbox starts from it and another tenant cannot see
it. The shape matches the sandbox team's memory file (facts, notes,
updated_at), so the same record can be read by either side.

Only the two facts the chat extractor knows are stored, plus every message as
a note. Nothing is inferred and nothing is invented: a fact is kept only when
the extractor found it in the customer's own words.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

#: The same extractor the Lead uses, imported so there is one pattern set and
#: one definition of a fact. qa_chat must not import this module, so the import
#: points the other way and does not cycle.
from .qa_chat import _extract_fact  # noqa: PLC0415

MAX_NOTES = 200


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def empty() -> dict[str, Any]:
    """A fresh memory block. No facts, no notes, an updated time."""
    return {
        "facts": {},
        "fact_meta": {},
        "notes": [],
        "updated_at": _now(),
    }


def normalize(memory: Any) -> dict[str, Any]:
    """Return a well-formed memory block, or a fresh one when the stored data
    is not an object. Never raises on bad data; the card stays honest."""
    if not isinstance(memory, dict):
        return empty()
    facts = memory.get("facts")
    if not isinstance(facts, dict):
        facts = {}
    fact_meta = memory.get("fact_meta")
    if not isinstance(fact_meta, dict):
        fact_meta = {}
    notes = memory.get("notes")
    clean_notes: list[Any] = []
    if isinstance(notes, list):
        for note in notes[-MAX_NOTES:]:
            if isinstance(note, str):
                clean_notes.append({"text": note, "at": None})
            elif isinstance(note, dict) and isinstance(note.get("text"), str):
                clean_notes.append({"text": note["text"], "at": note.get("at")})
    updated = memory.get("updated_at")
    if not isinstance(updated, str):
        updated = _now()
    return {
        "facts": {str(k): str(v) for k, v in facts.items()},
        "fact_meta": fact_meta,
        "notes": clean_notes,
        "updated_at": updated,
    }


def remember(memory: dict[str, Any], text: str) -> dict[str, Any]:
    """Store what one message says and return the updated block.

    A stated fact replaces the old value for that key and keeps its first
    sighting. Every message is appended as a note with its time. The block is
    returned; the caller saves it.
    """
    memory = normalize(memory)
    text = " ".join(str(text or "").split())
    now = _now()
    fact = _extract_fact(text)
    if fact is not None:
        key, value = fact
        meta = memory["fact_meta"].get(key)
        if not isinstance(meta, dict):
            meta = {}
        meta["value"] = value
        meta["last_seen"] = now
        meta.setdefault("first_seen", now)
        memory["fact_meta"][key] = meta
        memory["facts"][key] = value
    duplicate = any(
        isinstance(note, dict) and note.get("text") == text
        for note in memory["notes"]
    )
    if not duplicate and text:
        memory["notes"].append({"text": text, "at": now})
    memory["notes"] = memory["notes"][-MAX_NOTES:]
    memory["updated_at"] = now
    return memory


def fact_rows(memory: dict[str, Any]) -> list[dict[str, str]]:
    """The facts as label/value/first-seen rows for the card."""
    memory = normalize(memory)
    labels = {"payroll_day": "Payroll day", "plan_days": "Plan length"}
    rows = []
    for key, value in sorted(memory["facts"].items()):
        meta = memory["fact_meta"].get(key)
        if not isinstance(meta, dict):
            meta = {}
        since = meta.get("first_seen") or memory.get("updated_at") or ""
        rows.append({
            "key": key,
            "label": labels.get(key, key.replace("_", " ").title()),
            "value": value,
            "since": str(since),
        })
    return rows


def note_rows(memory: dict[str, Any]) -> list[dict[str, str]]:
    """The notes as text/time rows, newest last, for the card."""
    memory = normalize(memory)
    rows = []
    for note in memory["notes"]:
        if isinstance(note, dict):
            rows.append({"text": note.get("text", ""), "at": note.get("at") or ""})
        else:
            rows.append({"text": str(note), "at": ""})
    return rows


def to_json(memory: dict[str, Any]) -> str:
    return json.dumps(normalize(memory), sort_keys=True, ensure_ascii=False)