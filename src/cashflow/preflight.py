"""The Qafloor pre-flight gate: what to bring, the CSV, and the check.

A tenant cannot ask Qa a question until the minimum data set is in. This
module owns that set and the file that carries it. It is pure parsing and
reporting: no quota, no model, no network, no write to a thread. The web
layer decides whether a complete file becomes the thread's basis.

The minimum set is four items: revenue, cost of sales, running costs and
opening cash. The two dates are optional: they improve the timing of the
answer, but totals can still answer without them. Every item is listed with
one plain line on why it matters, because the owner should know what the
number is for before typing it.

The CSV columns are exact and fixed: metric, value, currency, date, note.
Money items use ``value`` and a supported ISO currency; date items use
``date`` in YYYY-MM-DD. A file that mixes currencies is refused as a whole,
never added together. A bad date is named with its row. Amounts are exact
``Decimal`` values end to end; floats are never used.

Nothing in this module spends credit. The web layer calls
``TenantStore.consume_quota`` only after an answer has been produced and
stored, and never for a refusal caused by missing data.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

from .import_csv import SUPPORTED_CURRENCIES

__all__ = [
    "METRICS",
    "REQUIRED_METRICS",
    "OPTIONAL_METRICS",
    "TEMPLATE_COLUMNS",
    "TEMPLATE_CSV",
    "PreflightBasis",
    "parse_preflight_csv",
    "missing_labels",
    "lock_sentence",
    "report",
    "write_template",
]


#: The six items the owner can bring, in the order the card shows them.
#: ``required`` is the minimum set; the two dates improve timing.
METRICS: dict[str, dict[str, object]] = {
    "revenue": {
        "label": "Revenue",
        "required": True,
        "why": ("Monthly revenue is the top line the forecast starts from; "
                "without it every cash line is a guess."),
    },
    "cost_of_sales": {
        "label": "Cost of sales",
        "required": True,
        "why": ("Cost of sales turns revenue into gross margin; without it "
                "you cannot see what is left after delivering."),
    },
    "running_costs": {
        "label": "Running costs",
        "required": True,
        "why": ("Running costs are the other outflow that keeps the business "
                "open; without them the forecast misses fixed commitments."),
    },
    "opening_cash": {
        "label": "Opening cash",
        "required": True,
        "why": ("Opening cash is the starting balance; without it there is "
                "no answer to compare against."),
    },
    "inflow_date": {
        "label": "First inflow date",
        "required": False,
        "why": ("The date the first money arrives shows when cash comes in; "
                "it is optional because totals still answer, but timing is "
                "what makes a cash forecast useful."),
    },
    "outflow_date": {
        "label": "First outflow date",
        "required": False,
        "why": ("The date of the next fixed commitment shows when cash goes "
                "out; it is optional for the same reason as the inflow date."),
    },
}

REQUIRED_METRICS: tuple[str, ...] = (
    "revenue", "cost_of_sales", "running_costs", "opening_cash",
)
OPTIONAL_METRICS: tuple[str, ...] = ("inflow_date", "outflow_date")
ALL_METRICS: tuple[str, ...] = REQUIRED_METRICS + OPTIONAL_METRICS

#: Exact columns, in order. The template and the parser share this tuple.
TEMPLATE_COLUMNS: tuple[str, ...] = ("metric", "value", "currency", "date", "note")

#: A small filled sample: four required items plus both dates, one currency.
TEMPLATE_CSV: str = (
    "metric,value,currency,date,note\n"
    "revenue,120000.00,AED,,Monthly revenue\n"
    "cost_of_sales,48000.00,AED,,Monthly cost of sales\n"
    "running_costs,25000.00,AED,,Monthly running costs\n"
    "opening_cash,50000.00,AED,,Cash at the start\n"
    "inflow_date,,AED,2026-02-05,Expected first inflow\n"
    "outflow_date,,AED,2026-02-10,Expected first outflow\n"
)

#: A money value: plain digits, at most three decimals, no signs or separators.
_AMOUNT_RE = re.compile(r"^\d+(\.\d{1,3})?$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True)
class PreflightBasis:
    """One uploaded file and what it did.

    ``facts`` holds metric id to a plain string: money as a decimal with up
    to three places, a date as ISO. ``errors`` and ``warnings`` are dicts
    with ``row`` (a line number, or 0 for a file-level problem), ``item``
    and ``message``. ``missing`` holds required metric ids that have no
    valid value. ``complete`` means no errors and no missing required item;
    optional items may be absent.
    """

    filename: str
    sha256: str
    bytes: int
    row_count: int
    currency: str | None
    facts: dict[str, str] = field(default_factory=dict)
    missing: tuple[str, ...] = ()
    errors: tuple[dict, ...] = ()
    warnings: tuple[dict, ...] = ()

    @property
    def complete(self) -> bool:
        return not self.errors and not self.missing

    @property
    def ready(self) -> bool:
        """True when the minimum set is in and the file has no defect."""
        return self.complete

    def to_dict(self) -> dict:
        return {
            "filename": self.filename,
            "sha256": self.sha256,
            "bytes": self.bytes,
            "row_count": self.row_count,
            "currency": self.currency,
            "facts": dict(self.facts),
            "missing": list(self.missing),
            "errors": [dict(error) for error in self.errors],
            "warnings": [dict(warning) for warning in self.warnings],
            "complete": self.complete,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PreflightBasis":
        return cls(
            filename=str(data.get("filename", "")),
            sha256=str(data.get("sha256", "")),
            bytes=int(data.get("bytes", 0)),
            row_count=int(data.get("row_count", 0)),
            currency=data.get("currency"),
            facts={str(k): str(v) for k, v in (data.get("facts") or {}).items()},
            missing=tuple(str(m) for m in (data.get("missing") or ())),
            errors=tuple(dict(e) for e in (data.get("errors") or ())),
            warnings=tuple(dict(w) for w in (data.get("warnings") or ())),
        )


def _error(row: int, item: str, message: str) -> dict:
    return {"row": row, "item": item, "message": message}


def _normalise_metric(raw: str) -> str:
    return raw.strip().lower().replace("-", "_").replace(" ", "_")


def _parse_money(raw: str, row: int, item: str, label: str,
                 errors: list[dict]) -> str | None:
    text = raw.strip()
    if not text:
        errors.append(_error(row, item, f"{label} needs an amount in the value column."))
        return None
    if not _AMOUNT_RE.match(text):
        errors.append(_error(
            row, item,
            f"value {text!r} is not a plain number. Use digits with "
            "at most three decimals, for example 120000.00.",
        ))
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        errors.append(_error(row, item, f"value {text!r} is not a number."))
        return None
    if amount < 0:
        errors.append(_error(row, item, "the value cannot be negative."))
        return None
    return format(amount, "f")


def _parse_date(raw: str, row: int, item: str, label: str,
                errors: list[dict]) -> str | None:
    text = raw.strip()
    if not text:
        errors.append(_error(row, item, f"{label} needs a date in the date column (YYYY-MM-DD)."))
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        errors.append(_error(
            row, item,
            f"{text!r} is not a real date. Use YYYY-MM-DD, "
            "for example 2026-02-05.",
        ))
        return None


def parse_preflight_csv(text: str, filename: str = "upload.csv") -> PreflightBasis:
    """Parse an uploaded CSV and report what arrived, what is missing and what looks wrong.

    The function never raises on bad content: every problem becomes an error
    or warning in the result, so the web layer can show it in plain English.
    """
    raw = text.lstrip("\ufeff")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    reader = csv.DictReader(io.StringIO(raw))
    header = [str(name).strip().lower() for name in (reader.fieldnames or [])]
    missing_columns = [column for column in TEMPLATE_COLUMNS if column not in header]
    errors: list[dict] = []
    warnings: list[dict] = []
    if missing_columns:
        errors.append(_error(
            0, "file",
            "The file needs these columns: " + ", ".join(TEMPLATE_COLUMNS) +
            ". Missing: " + ", ".join(missing_columns) + ".",
        ))

    facts: dict[str, str] = {}
    seen: dict[str, int] = {}
    currencies: dict[str, list[str]] = {}
    row_count = 0

    for row in reader:
        row_count += 1
        line = reader.line_num
        metric = _normalise_metric(str(row.get("metric") or ""))
        if metric not in METRICS:
            if metric:
                warnings.append(_error(
                    line, metric or "blank",
                    f"Row {line} is not a known item and was ignored.",
                ))
            continue
        item = metric
        label = str(METRICS[item]["label"])
        currency = str(row.get("currency") or "").strip().upper()
        value = str(row.get("value") or "").strip()
        raw_date = str(row.get("date") or "").strip()

        if currency and not _CURRENCY_RE.match(currency):
            errors.append(_error(
                line, item,
                f"{label} currency {currency!r} is not a three-letter code. "
                "Use a code such as AED.",
            ))
            currency = ""
        if not currency:
            errors.append(_error(line, item, f"{label} needs a currency, for example AED."))

        if item in REQUIRED_METRICS:
            parsed = _parse_money(value, line, item, label, errors)
            if parsed is not None:
                if item in seen:
                    errors.append(_error(
                        line, item,
                        f"{label} appears more than once (rows {seen[item]} and {line}). "
                        "Use one row per item.",
                    ))
                else:
                    seen[item] = line
                    facts[item] = parsed
        else:
            parsed_date = _parse_date(raw_date, line, item, label, errors)
            if parsed_date is not None:
                if item in seen:
                    errors.append(_error(
                        line, item,
                        f"{label} appears more than once (rows {seen[item]} and {line}). "
                        "Use one row per item.",
                    ))
                else:
                    seen[item] = line
                    facts[item] = parsed_date
            if value:
                warnings.append(_error(
                    line, item,
                    f"{label} has a value in the value column; only its date is used.",
                ))

        if currency:
            currencies.setdefault(currency, []).append(f"{label} (row {line})")

    missing = tuple(metric for metric in REQUIRED_METRICS if metric not in facts)

    # One currency for the whole file. A mix is refused, never summed.
    if len(currencies) > 1:
        parts = "; ".join(
            f"{currency}: " + ", ".join(items)
            for currency, items in sorted(currencies.items())
        )
        errors.append(_error(
            0, "currency",
            f"Mixed currency in one file: {parts}. Qa cannot add different "
            "currencies together. Use one currency for the whole file.",
        ))
    currency = next(iter(currencies)) if len(currencies) == 1 else None

    return PreflightBasis(
        filename=filename,
        sha256=digest,
        bytes=len(raw.encode("utf-8")),
        row_count=row_count,
        currency=currency,
        facts=facts,
        missing=missing,
        errors=tuple(errors),
        warnings=tuple(warnings),
    )


def missing_labels(missing: Iterable[str]) -> str:
    """Join metric ids into the labels the owner sees."""
    labels = [str(METRICS[metric]["label"]) for metric in missing if metric in METRICS]
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    if len(labels) == 2:
        return f"{labels[0]} and {labels[1]}"
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def _problem_label(item: str) -> str:
    """The owner-facing name for a metric id, or the id when it is not one."""
    return str(METRICS.get(item, {}).get("label", item))


def _one_sentence(message: str) -> str:
    """Fold a message with several full stops into one sentence.

    Sentence breaks become semicolons and the first letter after each one is
    lowercased, so the locked box stays one sentence as the spec requires.
    """
    parts = [part.strip().rstrip(".") for part in message.split(". ") if part.strip()]
    if not parts:
        return message.rstrip(". ")
    for index in range(1, len(parts)):
        # Keep the product name's capital; other sentence starts lowercase.
        if parts[index].startswith("Qa"):
            continue
        parts[index] = parts[index][0].lower() + parts[index][1:]
    return "; ".join(parts)


def lock_sentence(basis: PreflightBasis | None) -> str:
    """One sentence naming what is still missing, for the locked question box."""
    if basis is None:
        return (
            "Qa is waiting for revenue, cost of sales, running costs and "
            "opening cash; download the template, upload it and check it, then ask."
        )
    if basis.ready:
        return ""
    if basis.missing:
        labels = [str(METRICS[metric]["label"]) for metric in basis.missing
                  if metric in METRICS]
        lowered = [label[:1].lower() + label[1:] for label in labels]
        if len(lowered) == 1:
            names = lowered[0]
            verb = "it"
        else:
            names = ", ".join(lowered[:-1]) + " and " + lowered[-1]
            verb = "them"
        return (
            f"Qa is waiting for {names}; fix {verb} and check again, then ask."
        )
    if basis.errors:
        # Nothing is missing from the set, but the file is not usable. Name
        # the first problem so the owner knows what to fix, not just that
        # something is wrong.
        first = basis.errors[0]
        detail = _one_sentence(str(first.get("message", "")))
        row = first.get("row")
        where = f"Row {row}" if row else "The file"
        label = _problem_label(str(first.get("item", "file")))
        if row:
            return (
                f"Qa is waiting because {where} ({label}) has a problem: "
                f"{detail}; fix it and check again, then ask."
            )
        return (
            f"Qa is waiting because {detail}; fix it and check again, then ask."
        )
    return (
        "Qa is waiting because the last file had a problem; fix it and check "
        "again, then ask."
    )


def _money(value: str) -> str:
    try:
        return f"{Decimal(value):,.2f}"
    except InvalidOperation:
        return value


def report(basis: PreflightBasis | None, *, kept_previous: bool = False) -> dict:
    """The plain-English check result: what arrived, what is missing, what looks wrong.

    The result is display copy, not a verdict on the business. It never says
    the numbers are correct, only that the file is usable by Qa.
    """
    if basis is None:
        return {
            "status": "empty",
            "arrived": "No file arrived.",
            "missing": "Upload the template and check it.",
            "wrong": "Nothing was checked.",
            "note": "This check used no credit.",
        }

    arrived_bits = [f"{basis.row_count} data row" + ("" if basis.row_count == 1 else "s")]
    if basis.facts:
        for metric in ALL_METRICS:
            if metric not in basis.facts:
                continue
            label = str(METRICS[metric]["label"])
            value = basis.facts[metric]
            if metric in OPTIONAL_METRICS:
                arrived_bits.append(f"{label} {value}")
            else:
                arrived_bits.append(f"{label} {basis.currency or ''} {_money(value)}".strip())
    elif basis.row_count:
        arrived_bits.append("no item could be read")
    arrived = ". ".join(arrived_bits) + "."
    if basis.currency:
        arrived += f" One currency: {basis.currency}."

    if basis.missing:
        missing = "Required still missing: " + missing_labels(basis.missing) + "."
    else:
        missing = "Nothing required is missing."
    optional_absent = [
        m for m in OPTIONAL_METRICS
        if m not in basis.facts
        and m not in {str(error.get("item")) for error in basis.errors}
        and m not in {str(warning.get("item")) for warning in basis.warnings}
    ]
    if optional_absent:
        missing += " Optional not supplied: " + missing_labels(optional_absent) + "."

    problems: list[str] = []
    for error in basis.errors:
        row = error.get("row")
        where = f"Row {row}" if row else "The file"
        label = _problem_label(str(error.get("item", "file")))
        problems.append(f"{where} ({label}): {error['message']}")
    for warning in basis.warnings:
        row = warning.get("row")
        where = f"Row {row}" if row else "The file"
        label = _problem_label(str(warning.get("item", "file")))
        problems.append(f"{where} ({label}): {warning['message']}")
    wrong = " ".join(problems) if problems else "Nothing looks wrong."

    note = "This check used no credit."
    if basis.ready:
        note += " The file is ready to use as the basis for this thread."
    elif kept_previous:
        note += " Your previous basis is still active; this file was not saved."
    else:
        note += " Nothing was saved."

    return {
        "status": "ready" if basis.ready else "blocked",
        "arrived": arrived,
        "missing": missing,
        "wrong": wrong,
        "note": note,
    }


def write_template(path: str | Path) -> Path:
    """Write the exact template, including the small filled sample."""
    target = Path(path)
    target.write_text(TEMPLATE_CSV, encoding="utf-8", newline="")
    return target