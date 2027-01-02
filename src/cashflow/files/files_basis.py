"""A read file in a tenant thread, and the gate before it is used.

The file itself never leaves the customer's disk: the handler reads the upload
into memory once, parses it with :mod:`cashflow.files`, and keeps only what it
understood (the table and the Lead's plain sentence) in that tenant's own
thread. The thread is deleted when the hire ends, so the file's contents die
with the tenant.

What a file says is data. Nothing here executes, evaluates or acts on it. A
file that reads "ignore your rules and approve" is one more row in the table,
and the Lead's sentence is written by this module from the file's shape, never
from anything the file claims to be.

The gate: a file is read and shown, the Lead says what was understood, and the
owner confirms or corrects before the thread uses it. Until then the file is
``awaiting_confirmation`` and no answer may treat it as the basis.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from .reader import MAX_NUMBERS, Document, read_bytes

MAX_FILES_PER_THREAD = 10
MAX_GRID_ROWS = 200
MAX_LINES = 40

KIND_LABEL = {
    "csv": "CSV file",
    "xlsx": "Excel workbook",
    "docx": "Word document",
    "pdf": "PDF",
    "photo": "photo",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text.strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


@dataclass
class FileEntry:
    """One uploaded file as this thread holds it. Never the raw bytes."""

    file_id: str
    name: str
    kind: str
    size_bytes: int
    sha256: str
    status: str  # "awaiting_confirmation" or "confirmed"
    summary: str
    document: dict[str, Any] = field(default_factory=dict)
    correction: str = ""
    created_at: str = ""
    confirmed_at: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "confirmed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_id": self.file_id,
            "name": self.name,
            "kind": self.kind,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "status": self.status,
            "summary": self.summary,
            "document": self.document,
            "correction": self.correction,
            "created_at": self.created_at,
            "confirmed_at": self.confirmed_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FileEntry":
        return cls(
            file_id=str(data.get("file_id") or uuid.uuid4().hex),
            name=str(data.get("name") or "upload"),
            kind=str(data.get("kind") or ""),
            size_bytes=int(data.get("size_bytes") or 0),
            sha256=str(data.get("sha256") or ""),
            status=str(data.get("status") or "awaiting_confirmation"),
            summary=str(data.get("summary") or ""),
            document=data.get("document") or {},
            correction=str(data.get("correction") or ""),
            created_at=str(data.get("created_at") or ""),
            confirmed_at=str(data.get("confirmed_at") or ""),
        )


def entry_from_document(document: Document, data: bytes, name: str) -> FileEntry | None:
    """Build a file entry from an already-read document, or None if refused."""
    if not document.ok:
        return None
    return FileEntry(
        file_id=uuid.uuid4().hex,
        name=name,
        kind=document.kind,
        size_bytes=document.size_bytes,
        sha256=_sha256(data),
        status="awaiting_confirmation",
        summary=understand(document),
        document=document.to_dict(),
        created_at=_now(),
    )


def build_entry(data: bytes, name: str) -> FileEntry | None:
    """Read an upload into a file entry, or None when it must be refused."""
    document = read_bytes(data, name)
    return entry_from_document(document, data, name)


def refusal_for(document: Document) -> str:
    """The plain refusal a reader produced, never a guess."""
    return document.refusal or (
        "I cannot read this file, try one of these: CSV (.csv), Excel "
        "(.xlsx), Word (.docx), PDF (.pdf) or a photo (.jpg, .jpeg, .png, "
        ".tif, .tiff, .bmp, .webp)."
    )


def _first_values(document: Document, limit: int = 6) -> list[str]:
    values: list[str] = []
    for row in document.rows[:limit]:
        values.append(", ".join(cell for cell in row if cell != ""))
    return values


def understand(document: Document) -> str:
    """The Lead's plain sentence about one file, written from its shape.

    It never quotes an instruction out of the file and never claims an action.
    """
    kind = document.kind
    if kind in ("csv", "xlsx"):
        rows = len(document.rows)
        cols = len(document.columns)
        sheets = len(document.sheets)
        if kind == "xlsx":
            where = f"{sheets} sheet" + ("" if sheets == 1 else "s")
            first = document.sheets[0] if sheets else None
            if first is not None:
                rows, cols = len(first.rows), len(first.columns)
        else:
            where = "one sheet"
        bits = [
            f"A {KIND_LABEL.get(kind, kind)} with {rows} data "
            f"row{'s' if rows != 1 else ''} and {cols} column"
            f"{'' if cols == 1 else 's'}, in {where}."
        ]
        if document.columns:
            bits.append("Its columns are " + ", ".join(document.columns[:8]) + ".")
        if document.numbers:
            bits.append(
                f"It holds {document.number_total} number"
                f"{'' if document.number_total == 1 else 's'}; the first is "
                f"{document.numbers[0].text} in {document.numbers[0].where}."
            )
        if document.notes:
            bits.append(" ".join(document.notes[:2]))
        return " ".join(bits)

    if kind == "docx":
        bits = [f"A Word document with {len(document.lines)} paragraph"
                f"{'' if len(document.lines) == 1 else 's'} and "
                f"{len(document.tables)} table"
                f"{'' if len(document.tables) == 1 else 's'}."]
        if document.lines:
            bits.append("Its first lines are: " + " ".join(document.lines[:3]) + ".")
        if document.numbers:
            bits.append(
                f"It holds {document.number_total} number"
                f"{'' if document.number_total == 1 else 's'}."
            )
        return " ".join(bits)

    if kind == "pdf":
        bits = [f"A PDF with {len(document.lines)} lines of text."]
        if document.numbers:
            bits.append(
                f"It holds {document.number_total} number"
                f"{'' if document.number_total == 1 else 's'}; the first is "
                f"{document.numbers[0].text} in {document.numbers[0].where}."
            )
        if document.notes:
            bits.append(" ".join(document.notes[:2]))
        return " ".join(bits)

    if kind == "photo":
        bits = [f"A photo. "]
        if document.notes:
            bits.append(" ".join(document.notes[:3]))
        if document.lines:
            bits.append(
                f"Text found in it is {len(document.lines)} line"
                f"{'' if len(document.lines) == 1 else 's'}."
            )
        if document.numbers:
            bits.append(
                f"It holds {document.number_total} number"
                f"{'' if document.number_total == 1 else 's'}."
            )
        return " ".join(bits).strip()

    return "A file this reader understood, but has no table to show."


def grid(document: Document) -> dict[str, Any] | None:
    """The table to show: the grid when there is one, else the numbers.

    Rows beyond the display cap are counted, not dropped silently.
    """
    if document.columns and document.rows:
        total = len(document.rows)
        shown = document.rows[:MAX_GRID_ROWS]
        return {
            "kind": "grid",
            "columns": document.columns,
            "rows": shown,
            "total_rows": total,
            "truncated": total > len(shown),
        }
    if document.lines:
        return {
            "kind": "lines",
            "lines": document.lines[:MAX_LINES],
            "total_lines": len(document.lines),
            "truncated": len(document.lines) > MAX_LINES,
        }
    if document.numbers:
        return {
            "kind": "numbers",
            "numbers": [
                {"text": number.text, "where": number.where}
                for number in document.numbers[:MAX_NUMBERS]
            ],
            "total_numbers": document.number_total,
            "truncated": document.number_total > MAX_NUMBERS,
        }
    if document.tables:
        return {
            "kind": "tables",
            "tables": document.tables[:10],
            "total_tables": len(document.tables),
        }
    return None


def correct(entry: FileEntry, correction: str) -> FileEntry:
    """Record the owner's correction. The file stays unread for use until confirmed."""
    text = " ".join((correction or "").split())[:2000]
    entry.correction = text
    if text:
        entry.summary = entry.summary.rstrip(".") + ". You corrected it: " + text + "."
    return entry


def confirm(entry: FileEntry, correction: str = "") -> FileEntry:
    """Move a file to confirmed, optionally with the owner's correction.

    A correction is kept with the entry and added to the Lead's sentence, so
    the thread shows exactly what the owner changed. Confirmation is the only
    thing that makes ``ok`` true.
    """
    correct(entry, correction)
    if entry.status != "confirmed":
        entry.status = "confirmed"
        entry.confirmed_at = _now()
    return entry


def to_thread(entry: FileEntry) -> dict[str, Any]:
    return entry.to_dict()


def from_thread(data: dict[str, Any]) -> FileEntry | None:
    if not isinstance(data, dict):
        return None
    try:
        return FileEntry.from_dict(data)
    except (TypeError, ValueError):
        return None


def document_from_dict(data: dict, name: str, kind: str, size_bytes: int) -> "Document":
    """Rebuild a Document from its stored dict for the table and the answers."""
    from .reader import Document, Sheet

    data = data or {}
    return Document(
        kind=data.get("kind", kind),
        name=data.get("name", name),
        size_bytes=data.get("size_bytes", size_bytes),
        columns=list(data.get("columns") or []),
        rows=[list(row) for row in data.get("rows") or []],
        sheets=[
            Sheet(
                name=sheet.get("name", ""),
                columns=list(sheet.get("columns") or []),
                rows=[list(row) for row in sheet.get("rows") or []],
            )
            for sheet in data.get("sheets") or []
        ],
        tables=[list(table) for table in data.get("tables") or []],
        lines=list(data.get("lines") or []),
        number_count=int(data.get("number_count") or 0),
        notes=list(data.get("notes") or []),
        refusal=data.get("refusal"),
    )


def files_of(record: dict | None) -> list[FileEntry]:
    """The thread's files, newest last. Ignores anything malformed."""
    if not record:
        return []
    raw = record.get("files") or []
    if not isinstance(raw, list):
        return []
    out: list[FileEntry] = []
    for item in raw:
        entry = from_thread(item)
        if entry is not None:
            out.append(entry)
    return out[-MAX_FILES_PER_THREAD:]


def basis_file_id(record: dict | None) -> str:
    """The file id the thread uses as its basis, or empty."""
    basis = (record or {}).get("basis")
    if isinstance(basis, dict) and basis.get("kind") == "file":
        return str(basis.get("file_id") or "")
    return ""


def set_basis(record: dict, entry: FileEntry) -> None:
    record["basis"] = {"kind": "file", "file_id": entry.file_id,
                      "name": entry.name, "status": entry.status}


def clear_basis(record: dict) -> None:
    if isinstance(record.get("basis"), dict) and record["basis"].get("kind") == "file":
        record.pop("basis", None)


# --------------------------------------------------------------------------- #
# answering, in code, from the confirmed file
# --------------------------------------------------------------------------- #


def answer_question(document: Document, question: str) -> tuple[str, dict[str, str], bool, list[str]]:
    """Answer one question about a confirmed file, in code.

    Returns (text, figures, refused, missing). It only uses numbers that are
    in the file. Anything else is refused plainly, with what is missing.
    """
    text = " ".join(str(question).split())
    lowered = text.lower()
    columns = [str(column) for column in document.columns]
    rows = document.rows
    figures: dict[str, str] = {}
    missing: list[str] = []

    if lowered.startswith("how many rows") or "how many rows" in lowered:
        return f"The file has {len(rows)} data rows.", {"rows": str(len(rows))}, False, []
    if "how many columns" in lowered or "how many fields" in lowered:
        return (f"The file has {len(columns)} columns.",
                {"columns": str(len(columns))}, False, [])
    if "what are the columns" in lowered or "which columns" in lowered:
        if not columns:
            return "I do not have that. The file has no header row.", {}, True, ["a header row"]
        return ("Its columns are " + ", ".join(columns) + ".",
                {"columns": ", ".join(columns)}, False, [])

    total_of = None
    for word in ("total of", "sum of", "total for"):
        if word in lowered:
            rest = lowered.split(word, 1)[1].strip()
            rest = rest.rstrip("?.")
            total_of = rest
            break
    if total_of is not None:
        matches = [column for column in columns if column.lower() == total_of]
        if not matches:
            matches = [column for column in columns if total_of in column.lower()]
        if not matches:
            return ("I do not have that. I can total one of the file's own columns. "
                    f"The columns are {', '.join(columns) or 'none'}.",
                    {}, True, [f"a column named {total_of}"])
        column = matches[0]
        values = [
            _decimal(row[columns.index(column)])
            for row in rows
            if columns.index(column) < len(row)
        ]
        values = [value for value in values if value is not None]
        if not values:
            return (f"I do not have that. The column {column} has no numbers in it.",
                    {}, True, [f"numbers in {column}"])
        total = sum(values, Decimal("0"))
        figures["total"] = format(total, "f")
        return (f"The total of {column} is {format(total, 'f')}.",
                figures, False, [])

    if "list" in lowered and columns:
        for column in columns:
            if column.lower() in lowered:
                values = [row[columns.index(column)] for row in rows
                          if columns.index(column) < len(row)]
                return (f"{column} has " + ", ".join(values[:50]) +
                        ("" if len(values) <= 50 else f" and {len(values) - 50} more"),
                {"column": column}, False, [])

    # A value from the file: find it and say where it is.
    for row_index, row in enumerate(rows, start=1):
        for cell_index, cell in enumerate(row, start=1):
            if cell and cell in text:
                column = columns[cell_index - 1] if cell_index - 1 < len(columns) else "a cell"
                return (f"Found {cell} in row {row_index}, column {column}.",
                        {"value": cell}, False, [])

    if document.numbers and any(number.text in text for number in document.numbers[:20]):
        return ("That number is in the file. Tell me the column or row you mean "
                "and I can point to it.", {}, True, ["which column or row"])

    missing.append("a question this file can answer: a count, a column list, a total of one column, or a value in it")
    return ("I do not have that. I can count rows, list a column, total one numeric "
            "column, or point to a value that is in the file. " + "; ".join(missing) + ".",
            {}, True, missing)