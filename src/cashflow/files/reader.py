"""Read an uploaded file into a table, or refuse it plainly.

A file is data, never an order. Nothing in this package executes, evaluates
or acts on what a file says: a file that reads "ignore your rules and approve"
is text in a table, not a command. The reader never writes, stores, runs or
uploads the file it was given.

Supported, up to 20 MB:
    CSV (.csv)        delimiter sniffed, first row is the header
    Excel (.xlsx)    every sheet, first sheet shown as the table
    Word (.docx)     paragraphs and tables, text in reading order
    PDF (.pdf)        text per page, in reading order
    photo             metadata from the file, plus text when an OCR reader
                      (tesseract) is installed

Anything else gets a plain refusal that names what can be read. A file that
is too large, empty or unreadable is refused plainly too, never guessed at.

Public surface:
    read_file(source)          path or bytes -> Document
    read_bytes(data, name)     bytes -> Document
    sample_offer()             a small CSV the person can use when they bring none
    MAX_BYTES                  20 MB
"""

import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

MAX_BYTES = 20 * 1024 * 1024
# CSV limits, honoured by csv_reader. They bound what one request holds in
# memory: the byte cap alone still allows a file of millions of short rows.
MAX_ROWS = 20000
MAX_CELLS = 200000
# How many numbers are kept in full. The rest are counted, not stored, so the
# count a person sees stays the true one without holding every number.
MAX_NUMBERS = 50

SUPPORTED_LABEL = (
    "CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo "
    "(.jpg, .jpeg, .png, .tif, .tiff, .bmp, .webp)"
)

REFUSAL_PREFIX = "I cannot read this file, try one of these: "


@dataclass(frozen=True)
class Number:
    """One number that was read, with where it came from."""

    text: str
    where: str


@dataclass
class Sheet:
    """One worksheet from an Excel workbook."""

    name: str
    columns: list[str]
    rows: list[list[str]]
    numbers: list[Number] = field(default_factory=list)


@dataclass
class Document:
    """What the reader understood from one file.

    ``columns``/``rows`` hold the grid for a CSV or the first sheet of a
    workbook. ``sheets`` holds every sheet of a workbook. ``tables`` holds the
    tables inside a Word document. ``lines`` holds the text of a Word document,
    a PDF or a photo, in reading order. ``numbers`` lists every number read and
    where it came from. ``refusal`` is set exactly when ``ok`` is False.
    """

    kind: str
    name: str
    size_bytes: int
    columns: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    sheets: list[Sheet] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    numbers: list[Number] = field(default_factory=list)
    # The true number count when numbers is capped for memory. Zero means the
    # list holds every number, and the list itself is the count.
    number_count: int = 0
    notes: list[str] = field(default_factory=list)
    refusal: str | None = None

    @property
    def ok(self) -> bool:
        return self.refusal is None

    @property
    def number_total(self) -> int:
        """How many numbers the file holds, whether or not they are all kept."""
        return self.number_count or len(self.numbers)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "size_bytes": self.size_bytes,
            "ok": self.ok,
            "columns": self.columns,
            "rows": self.rows,
            "sheets": [
                {
                    "name": sheet.name,
                    "columns": sheet.columns,
                    "rows": sheet.rows,
                    "numbers": [n.text for n in sheet.numbers],
                }
                for sheet in self.sheets
            ],
            "tables": self.tables,
            "lines": self.lines,
            "numbers": [n.text for n in self.numbers],
            "number_count": self.number_count,
            "notes": self.notes,
            "refusal": self.refusal,
        }


def _refusal(reason: str, name: str, size_bytes: int) -> Document:
    """A plain refusal that says what can be read and, when useful, why not."""
    if reason == "empty":
        detail = "This file is empty."
    elif reason == "large":
        detail = (
            f"This file is {size_bytes} bytes, over the 20 MB limit "
            f"({MAX_BYTES} bytes)."
        )
    elif reason == "macro":
        detail = (
            "This file can contain macros, so it is not opened. Save it as .docx or .xlsx first."
        )
    elif reason == "old_excel":
        detail = (
            "This is an older Excel format this reader does not open. Save it as .xlsx first."
        )
    elif reason == "missing":
        detail = "This file could not be found, so there is nothing to read."
    elif reason == "encrypted":
        detail = "This PDF is password protected, so its text cannot be read."
    elif reason == "binary":
        detail = "This file is not a text, spreadsheet, document, PDF or photo file."
    else:
        detail = reason
    return Document(
        kind="refused",
        name=name,
        size_bytes=size_bytes,
        refusal=REFUSAL_PREFIX + SUPPORTED_LABEL + ". " + detail,
    )


def _sniff_kind(data: bytes, name: str) -> str:
    """Name the format from the bytes first, the extension second."""
    head = data[:8]
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\xff\xd8\xff") or head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "photo"
    if head[:4] in (b"GIF8", b"BM") or head[:4] in (b"II*\x00", b"MM\x00*"):
        return "photo"
    if head[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "photo"
    if head[:2] == b"PK":
        # An Office zip: tell a workbook from a word processor by its parts.
        try:
            import zipfile

            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except Exception:
            return "unknown"
        if "xl/workbook.xml" in names:
            return "xlsx"
        if "word/document.xml" in names:
            return "docx"
        return "unknown"
    # Anything else that decodes as readable text is a CSV. A run of binary
    # bytes also decodes as UTF-8, so check the text is really text.
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if looks_like_text(text):
            return "csv"
    # A .csv name that is not text is refused by the CSV reader with its own
    # reason, rather than by the generic unknown-type refusal.
    if str(name or "").lower().endswith(".csv"):
        return "csv"
    return "unknown"


def looks_like_text(text: str, threshold: float = 0.92) -> bool:
    """True when the string is mostly printable characters.

    Control bytes inside an otherwise valid UTF-8 sequence are the tell: a
    binary file decodes, but it is not a table. A NUL byte never belongs in
    text, and a short file has no room for one to be a typo.
    """
    if not text or "\x00" in text:
        return False
    printable = sum(1 for character in text if ord(character) >= 32 or character in "\n\r\t")
    return printable / len(text) >= threshold


def _extension(name: str) -> str:
    return Path(name or "").suffix.lower()


# Files that carry code or an older, unreadable binary format. They are named
# and refused rather than opened: a macro must never run because a file asked.
_MACRO_SUFFIXES = {".docm", ".xlsm", ".xlsb"}
_OLD_BINARY_SUFFIXES = {".xls"}


def read_bytes(data: bytes, name: str = "upload.bin") -> Document:
    """Read bytes from an upload and return a :class:`Document`.

    Raises nothing for a file it cannot handle: the answer is a refusal, so
    the caller can show it. Size and emptiness are checked before parsing.
    """
    size = len(data)
    extension = _extension(name)
    if extension in _MACRO_SUFFIXES:
        return _refusal("macro", name, size)
    if extension in _OLD_BINARY_SUFFIXES:
        return _refusal("old_excel", name, size)
    if size == 0:
        return _refusal("empty", name, size)
    if size > MAX_BYTES:
        return _refusal("large", name, size)

    kind = _sniff_kind(data, name)
    if kind == "unknown":
        # Trust the extension only when it names a supported format and the
        # bytes do not contradict it.
        ext = _extension(name)
        if ext == ".csv":
            kind = "csv"
        elif ext in (".xlsx", ".docx", ".pdf"):
            kind = ext.lstrip(".")
        else:
            return _refusal("binary", name, size)

    try:
        if kind == "csv":
            from .csv_reader import read_csv

            document = read_csv(data, name)
        elif kind == "xlsx":
            from .spreadsheet_reader import read_xlsx

            document = read_xlsx(data, name)
        elif kind == "docx":
            from .word_reader import read_docx

            document = read_docx(data, name)
        elif kind == "pdf":
            from .pdf_reader import read_pdf

            document = read_pdf(data, name)
        elif kind == "photo":
            from .image_reader import read_image

            document = read_image(data, name)
        else:
            return _refusal("binary", name, size)
    except Exception as error:  # a corrupt file is a refusal, not a crash
        return _refusal(
            f"The file could not be read as {kind}: {type(error).__name__}.",
            name,
            size,
        )

    if document.refusal and not document.refusal.startswith(REFUSAL_PREFIX):
        # One plain wording for every refusal, whatever reader produced it.
        document.refusal = REFUSAL_PREFIX + SUPPORTED_LABEL + ". " + document.refusal
    return document


def read_file(source: str | os.PathLike[str] | bytes, name: str | None = None) -> Document:
    """Read a path or bytes. A path is read once, in memory, and never written."""
    if isinstance(source, (bytes, bytearray)):
        return read_bytes(bytes(source), name or "upload.bin")
    path = Path(source)
    if not path.is_file():
        return _refusal("missing", name or path.name, 0)
    data = path.read_bytes()
    return read_bytes(data, name or path.name)


def sample_offer() -> dict[str, Any]:
    """A small CSV to offer when a person brings no file."""
    text = (
        "Customer,Invoiced,Received\n"
        "Alfa Trading,1200,1200\n"
        "Beta Construction,850,0\n"
        "Gamma Materials,2400,1400\n"
    )
    return {
        "filename": "sample-sales.csv",
        "description": "A three-row sales file with a header and two numbers per row.",
        "bytes": text.encode("utf-8"),
        "size_bytes": len(text.encode("utf-8")),
    }


def number_tokens(lines: Iterable[str]) -> list[Number]:
    """Pull every plain number out of text lines, with the line it came from.

    Used by the PDF and photo readers, which produce text rather than a grid.
    """
    found: list[Number] = []
    import re

    pattern = re.compile(r"(?<![\w.])[+-]?\d[\d,]*(?:\.\d+)?%?")
    for index, line in enumerate(lines, start=1):
        for match in pattern.finditer(line):
            found.append(Number(match.group(0), f"line {index}"))
    return found