"""Word (.docx) reading, with the standard library alone.

A .docx file is a zip of XML. This module reads the document body: every
paragraph in order, and every table as a grid of cells.
"""

from __future__ import annotations

import io
import zipfile
import xml.etree.ElementTree as ET

from . import safexml
from .reader import Document, number_tokens

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _text_of(node: ET.Element) -> str:
    """The text of a paragraph or cell, with line breaks kept."""
    parts: list[str] = []
    for child in node.iter():
        if child.tag == f"{_W}t":
            parts.append(child.text or "")
        elif child.tag == f"{_W}br":
            parts.append("\n")
        elif child.tag == f"{_W}tab":
            parts.append("\t")
    return "".join(parts)


def _cell_text(cell: ET.Element) -> str:
    """One table cell, its paragraphs joined with a space."""
    paragraphs = cell.findall(f"{_W}p")
    if not paragraphs:
        return _text_of(cell).strip()
    return " ".join(_text_of(paragraph).strip() for paragraph in paragraphs).strip()


def _table(grid: ET.Element) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in grid.findall(f"{_W}tr"):
        cells = [_cell_text(cell) for cell in row.findall(f"{_W}tc")]
        if cells:
            rows.append(cells)
    return rows


def read_docx(data: bytes, name: str) -> Document:
    """Read a Word document into its paragraphs and tables."""
    document = Document(kind="docx", name=name, size_bytes=len(data))
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        document.refusal = (
            "This file is not a valid Word document. "
            "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
        )
        return document

    with archive:
        try:
            root = safexml.parse(archive.read("word/document.xml"))
        except KeyError:
            document.refusal = (
                "This .docx file has no document part, so there is no text to read. "
                "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
            )
            return document
        except ValueError as error:
            document.refusal = str(error)
            return document

        body = root.find(f"{_W}body")
        if body is None:
            body = root

        lines: list[str] = []
        tables: list[list[list[str]]] = []
        for child in body:
            if child.tag == f"{_W}p":
                text = _text_of(child).strip()
                if text:
                    lines.append(text)
            elif child.tag == f"{_W}tbl":
                grid = _table(child)
                if grid:
                    tables.append(grid)
                    for row in grid:
                        for cell in row:
                            if cell:
                                lines.append(cell)

    document.lines = lines
    document.tables = tables
    document.numbers = number_tokens(lines)
    if not lines and not tables:
        document.refusal = (
            "This Word document has no text to read. "
            "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
        )
    elif tables:
        document.notes.append(f"The document has {len(tables)} table(s).")
    return document