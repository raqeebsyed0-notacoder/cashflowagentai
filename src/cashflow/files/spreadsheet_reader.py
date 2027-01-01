"""Excel (.xlsx) reading, with the standard library alone.

An .xlsx file is a zip of XML. This module opens it with zipfile and parses
the sheets, the shared string table and the cell styles, so a workbook opens
without Excel and without any third-party package.
"""

from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from . import safexml
from .reader import Document, Number, Sheet

_W = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

# Built-in number formats that show a date or a clock time.
_BUILTIN_DATE_FORMATS = set(range(14, 23)) | set(range(45, 48))

_DATE_TOKEN = re.compile(r"[yYdDhHsS]")


def _column_index(reference: str) -> int:
    match = re.match(r"([A-Z]+)", reference or "")
    if not match:
        return 0
    index = 0
    for character in match.group(1):
        index = index * 26 + (ord(character) - 64)
    return index - 1


def _column_label(index: int) -> str:
    label = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        label = chr(65 + remainder) + label
    return label


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = safexml.parse(archive.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    strings = []
    for item in root.findall(f"{_W}si"):
        # Rich text holds several runs; their text is one string.
        strings.append("".join(node.text or "" for node in item.iter(f"{_W}t")))
    return strings


def _date_formats(archive: zipfile.ZipFile) -> dict[int, bool]:
    """Map a cell style index to whether it displays a date or a time."""
    try:
        root = safexml.parse(archive.read("xl/styles.xml"))
    except KeyError:
        return {}

    custom: dict[int, str] = {}
    for fmt in root.find(f"{_W}numFmts") or []:
        try:
            custom[int(fmt.get("numFmtId", "0"))] = fmt.get("formatCode") or ""
        except ValueError:
            continue

    is_date: dict[int, bool] = {}
    cell_xfs = root.find(f"{_W}cellXfs")
    if cell_xfs is None:
        return is_date
    for index, xf in enumerate(cell_xfs.findall(f"{_W}xf")):
        try:
            style_id = int(xf.get("numFmtId", "0"))
        except ValueError:
            continue
        if style_id in _BUILTIN_DATE_FORMATS:
            is_date[index] = True
            continue
        code = custom.get(style_id)
        if code and _DATE_TOKEN.search(code):
            is_date[index] = True
    return is_date


def _serial_to_text(value: str) -> str:
    """Turn an Excel serial number into an ISO date, or a date and time."""
    try:
        serial = float(value)
    except ValueError:
        return value
    if serial != serial or serial in (float("inf"), float("-inf")):
        return value
    whole = int(serial)
    fraction = serial - whole
    # Excel counts 1 as 1900-01-01 and has a fictitious 1900-02-29, so the
    # base shifts by one day from serial 60 onward.
    base = date(1899, 12, 31) if whole < 60 else date(1899, 12, 30)
    moment = base + timedelta(days=whole)
    if fraction:
        seconds = round(fraction * 86400)
        moment = moment.replace(hour=0, minute=0, second=0) + timedelta(seconds=seconds)
        return moment.isoformat(sep=" ", timespec="seconds")
    return moment.isoformat()


def _workbook_sheets(archive: zipfile.ZipFile) -> list[tuple[str, str]]:
    """Return (sheet name, path inside the zip) in workbook order."""
    try:
        workbook = safexml.parse(archive.read("xl/workbook.xml"))
    except KeyError:
        return []

    targets: dict[str, str] = {}
    try:
        rels = safexml.parse(archive.read("xl/_rels/workbook.xml.rels"))
        for relationship in rels:
            if _local_name(relationship.tag) != "Relationship":
                continue
            rid = relationship.get("Id")
            target = relationship.get("Target") or ""
            if rid:
                targets[rid] = target.lstrip("/")
    except KeyError:
        pass

    sheets: list[tuple[str, str]] = []
    sheets_node = workbook.find(f"{_W}sheets")
    if sheets_node is None:
        return sheets
    for sheet in sheets_node.findall(f"{_W}sheet"):
        name = sheet.get("name") or "Sheet"
        rid = sheet.get(f"{_R}id")
        target = targets.get(rid or "")
        if not target:
            continue
        if not target.startswith("xl/"):
            target = "xl/" + target
        sheets.append((name, target))
    return sheets


def _sheet_rows(
    archive: zipfile.ZipFile,
    path: str,
    shared: list[str],
    date_styles: dict[int, bool],
) -> tuple[list[str], list[list[str]], list[Number]]:
    """Read one worksheet into a header row, a body and the numbers found."""
    root = safexml.parse(archive.read(path))
    sheet_data = root.find(f"{_W}sheetData")
    if sheet_data is None:
        return [], [], []

    rows: list[list[str]] = []
    numbers: list[Number] = []
    for row in sheet_data.findall(f"{_W}row"):
        values: dict[int, str] = {}
        for cell in row.findall(f"{_W}c"):
            reference = cell.get("r") or ""
            index = _column_index(reference)
            kind = cell.get("t")
            value_node = cell.find(f"{_W}v")
            if kind == "inlineStr":
                inline = cell.find(f"{_W}is")
                text = "".join(node.text or "" for node in inline.iter(f"{_W}t")) if inline is not None else ""
                values[index] = text
                continue
            if value_node is None or value_node.text is None:
                values[index] = ""
                continue
            raw = value_node.text
            if kind == "s":
                try:
                    values[index] = shared[int(raw)]
                except (ValueError, IndexError):
                    values[index] = raw
                continue
            if kind == "b":
                values[index] = "TRUE" if raw == "1" else "FALSE"
                continue
            if kind == "e":
                values[index] = raw
                continue
            style = cell.get("s")
            if style is not None and date_styles.get(int(style)):
                values[index] = _serial_to_text(raw)
            else:
                values[index] = raw

        if not values:
            continue
        width = max(values) + 1
        rows.append([values.get(index, "") for index in range(width)])

    if not rows:
        return [], [], []

    header = [cell.strip() for cell in rows[0]]
    body = rows[1:]
    seen: dict[str, int] = {}
    clean_header: list[str] = []
    for index, cell in enumerate(header, start=1):
        base = cell or f"Column {index}"
        if base in seen:
            seen[base] += 1
            clean_header.append(f"{base} ({seen[base]})")
        else:
            seen[base] = 0
            clean_header.append(base)

    # Numbers, with the cell address as their place.
    for row_index, row in enumerate(rows, start=1):
        for column_index, cell in enumerate(row, start=1):
            text = cell.strip()
            if not text:
                continue
            try:
                float(text.replace(",", ""))
            except ValueError:
                continue
            numbers.append(
                Number(
                    text,
                    f"{_column_label(column_index - 1)}{row_index}",
                )
            )
    return clean_header, body, numbers


def read_xlsx(data: bytes, name: str) -> Document:
    """Read every sheet of an Excel workbook into sheets."""
    document = Document(kind="xlsx", name=name, size_bytes=len(data))
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        document.refusal = (
            "This file is not a valid Excel workbook. "
            "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
        )
        return document

    with archive:
        shared = _shared_strings(archive)
        date_styles = _date_formats(archive)
        sheets = _workbook_sheets(archive)
        if not sheets:
            document.refusal = (
                "This workbook has no readable sheet. "
                "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
            )
            return document
        for sheet_name, path in sheets:
            try:
                columns, rows, numbers = _sheet_rows(archive, path, shared, date_styles)
            except (KeyError, ET.ParseError, zipfile.BadZipFile):
                document.notes.append(f"The sheet {sheet_name!r} could not be read and was skipped.")
                continue
            if not columns and not rows:
                document.notes.append(f"The sheet {sheet_name!r} is empty.")
                continue
            document.sheets.append(Sheet(sheet_name, columns, rows, numbers))

    if not document.sheets:
        document.refusal = (
            "No sheet in this workbook could be read. "
            "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
        )
        return document

    first = document.sheets[0]
    document.columns = first.columns
    document.rows = first.rows
    document.numbers = first.numbers
    if len(document.sheets) > 1:
        others = ", ".join(sheet.name for sheet in document.sheets[1:])
        document.notes.append(
            f"The workbook has {len(document.sheets)} sheets. The table shows {first.name!r}; "
            f"the others are {others}."
        )
    return document


# io is imported here so the module reads well on its own.
import io  # noqa: E402  (kept at the bottom to keep the imports above grouped)