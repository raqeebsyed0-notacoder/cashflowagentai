"""CSV reading: decode, sniff the delimiter, keep the grid as text."""

from __future__ import annotations

import csv
import io
import re

from .reader import (MAX_CELLS, MAX_NUMBERS, MAX_ROWS, REFUSAL_PREFIX,
                    SUPPORTED_LABEL, Document, Number, looks_like_text)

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


def _too_large(name: str, size_bytes: int, rows: int, cells: int) -> Document:
    """A plain refusal for a file past the row or cell limit, with the counts."""
    document = Document(kind="csv", name=name, size_bytes=size_bytes)
    document.refusal = (
        f"This file has {rows} data rows and {cells} cells. "
        f"Qa reads up to {MAX_ROWS} rows and {MAX_CELLS} cells in one file, "
        f"so it will not read a file this big. Keep it smaller and try again."
    )
    return document


def read_csv(data: bytes, name: str) -> Document:
    """Read a CSV file into one grid, streaming so a big file cannot exhaust memory.

    Rows and cells past the limits are counted but not kept, and the file is
    then refused plainly. The grid is held only up to the limits, so one large
    upload costs a bounded amount of memory whatever the file size.
    """
    text = _decode(data)
    if not looks_like_text(text):
        # A .csv name does not make binary data a table. Refuse it plainly
        # instead of reading replacement characters as cells.
        document = Document(kind="csv", name=name, size_bytes=len(data))
        document.refusal = (REFUSAL_PREFIX + SUPPORTED_LABEL +
                           ". This file is not a text or CSV file.")
        return document

    first_line = text.split("\n", 1)[0]
    delimiter = _sniff_delimiter(first_line)

    body: list[list[str]] = []
    header: list[str] | None = None
    width = 0
    total_rows = 0
    total_cells = 0
    number_count = 0
    numbers: list[Number] = []
    blank_lines = 0
    ragged = False
    too_large = False

    for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
        if not any(cell.strip() for cell in row):
            blank_lines += 1
            continue
        if header is None:
            width = len(row)
            header = [cell.strip() for cell in row]
            continue
        total_rows += 1
        total_cells += len(row)
        if len(row) != width:
            ragged = True
        if too_large:
            continue
        if len(body) >= MAX_ROWS or total_cells > MAX_CELLS:
            too_large = True
            continue
        padded = row + [""] * (width - len(row)) if len(row) < width else row[:width]
        body.append(padded)
        for index, cell in enumerate(padded, start=1):
            parsed = _parse_number(cell)
            if parsed is not None:
                number_count += 1
                if len(numbers) < MAX_NUMBERS:
                    numbers.append(Number(parsed, f"row {total_rows}, column {index}"))

    document = Document(kind="csv", name=name, size_bytes=len(data))
    if header is None:
        document.refusal = NO_ROWS
        return document
    if too_large:
        return _too_large(name, len(data), total_rows, total_cells)

    document.columns = _clean_header(header)
    document.rows = body
    document.numbers = numbers
    document.number_count = number_count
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