"""CSV reading: decode, sniff the delimiter, keep the grid as text."""

from __future__ import annotations

import csv
import io
import re

from .reader import REFUSAL_PREFIX, SUPPORTED_LABEL, Document, Number, looks_like_text

_NUMBER = re.compile(r"^[+-]?\d[\d,]*(?:\.\d+)?$")
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")

NO_ROWS = (
    "This file has no rows to read, so there is nothing in a table. "
    "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
)


def _decode(data: bytes) -> str:
    """Decode a CSV without failing: UTF-8 with or without BOM, then cp1252."""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _sniff_delimiter(line: str) -> str:
    """Pick the delimiter a header line most likely uses."""
    counts = {char: line.count(char) for char in [",", ";", "\t", "|"]}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _parse_number(text: str) -> str | None:
    """Return the plain number a cell holds, or None when it is not one."""
    value = text.strip()
    if not value:
        return None
    if _THOUSANDS.match(value):
        # A quoted "1,234" is one number, not two cells.
        value = value.replace(",", "")
    try:
        float(value.replace(" ", ""))
    except ValueError:
        return None
    return value.replace(" ", "")


def _table(text: str, delimiter: str) -> tuple[list[list[str]], int]:
    """Split into rows, counting blank lines instead of dropping them quietly."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows: list[list[str]] = []
    blank_lines = 0
    for row in reader:
        if not any(cell.strip() for cell in row):
            blank_lines += 1
            continue
        rows.append([cell for cell in row])
    return rows, blank_lines


def _numbers(rows: list[list[str]], first_row_header: bool) -> list[Number]:
    found: list[Number] = []
    start = 1 if first_row_header else 0
    for row_index, row in enumerate(rows[start:], start=start + 1):
        for column_index, cell in enumerate(row, start=1):
            parsed = _parse_number(cell)
            if parsed is not None:
                found.append(Number(parsed, f"row {row_index}, column {column_index}"))
    return found


def _clean_header(header: list[str]) -> list[str]:
    """Name every column, so a duplicate or empty name still addresses a cell."""
    seen: dict[str, int] = {}
    clean: list[str] = []
    for index, cell in enumerate(header, start=1):
        base = cell or f"Column {index}"
        if base in seen:
            seen[base] += 1
            clean.append(f"{base} ({seen[base]})")
        else:
            seen[base] = 0
            clean.append(base)
    return clean


def read_csv(data: bytes, name: str) -> Document:
    """Read a CSV file into one grid."""
    text = _decode(data)
    if not looks_like_text(text):
        # A .csv name does not make binary data a table. Refuse it plainly
        # instead of reading replacement characters as cells.
        document = Document(kind="csv", name=name, size_bytes=len(data))
        document.refusal = (REFUSAL_PREFIX + SUPPORTED_LABEL +
                           ". This file is not a text or CSV file.")
        return document
    lines = text.splitlines()
    delimiter = _sniff_delimiter(lines[0]) if lines else ","
    raw, blank_lines = _table(text, delimiter)
    document = Document(kind="csv", name=name, size_bytes=len(data))
    if not raw:
        document.refusal = NO_ROWS
        return document

    width = len(raw[0])
    ragged = any(len(row) != width for row in raw)
    rows = [
        row + [""] * (width - len(row)) if len(row) < width else row[:width]
        for row in raw
    ]
    header = _clean_header([cell.strip() for cell in rows[0]])
    body = rows[1:]

    document.columns = header
    document.rows = body
    document.numbers = _numbers(rows, first_row_header=True)
    if not body:
        document.notes.append("This file has a header but no data rows.")
    if blank_lines:
        document.notes.append("Blank lines were skipped.")
    if ragged:
        document.notes.append(
            "Some rows did not match the header width, so the short ones were padded with empty "
            "cells and the long ones were cut to the header width."
        )
    if delimiter != ",":
        document.notes.append(f"The delimiter was read as {delimiter!r}.")
    return document