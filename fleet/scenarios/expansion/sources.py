"""Resolve every source id in the expansion decision artefact.

A source id is either the ``id`` of a labelled sample record (``EXP-001``,
``AR-003``, ...) or the JSON path of a labelled sample block such as
``forecast_assumptions.scenarios.conservative``. A block counts as a source
only when it carries ``sample: true`` and a label that starts with ``SAMPLE``.

Nothing here computes a figure. It answers one question: does this reference
point at real sample data?
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATASET_PATH = ROOT / "src" / "demo" / "samples" / "financials" / "sample_company.json"
REQUEST_PATH = Path(__file__).resolve().parent / "sample" / "expansion_request.json"
QUESTION_PATH = Path(__file__).resolve().parent / "question.json"
SCENARIO_DIR = Path(__file__).resolve().parent


def read_json(path) -> dict:
    """Read one json object from disk."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: expected a json object")
    return payload


def is_labelled(record) -> bool:
    """True when a record is marked sample and labelled as sample data."""
    return (
        isinstance(record, dict)
        and record.get("sample") is True
        and str(record.get("label", "")).startswith("SAMPLE")
    )


def _walk(record, path: str, found: dict) -> None:
    """Index one labelled sample record by its id and by its dotted path."""
    if is_labelled(record):
        key = record.get("id") or path
        if key:
            entry = {
                "key": key,
                "id": record.get("id", ""),
                "path": path,
                "label": str(record.get("label", "")),
                "sample": True,
                "values": record,
            }
            found[key] = entry
            if record.get("id"):
                found[str(record["id"])] = entry
    for name, value in record.items():
        child = f"{path}.{name}" if path else str(name)
        if isinstance(value, dict):
            _walk(value, child, found)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict):
                    _walk(item, f"{child}[{index}]", found)


class SampleIndex:
    """Every labelled sample record the scenario may cite, by id or by path."""

    def __init__(self, entries: dict):
        self.entries = entries

    def resolve(self, source_id: str):
        """Return the labelled sample record for one source id, or None."""
        if not isinstance(source_id, str) or not source_id:
            return None
        return self.entries.get(source_id)

    def ids(self) -> list[str]:
        """Every key that resolves, sorted, ids before paths."""
        return sorted(self.entries)


def build_index(dataset: dict | None = None, request: dict | None = None) -> SampleIndex:
    """Index the base sample dataset and the expansion request together."""
    dataset = read_json(DATASET_PATH) if dataset is None else dataset
    request = read_json(REQUEST_PATH) if request is None else request
    found: dict = {}
    _walk(dataset, "", found)
    _walk(request, "expansion_request", found)
    if not found:
        raise ValueError("no labelled sample records were indexed")
    return SampleIndex(found)
