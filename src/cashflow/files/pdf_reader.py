"""PDF reading.

Two ways to get the text, in order:

1. This module reads the content streams itself with the standard library:
   it inflates FlateDecode streams and walks the text operators. That covers
   the large majority of PDFs, including those made by Word and by web print.
2. When that finds no text (a scanned PDF, or a font whose encoding this
   reader cannot map) and the poppler tools are installed, ``pdftotext`` is
   tried. When it is not installed, the answer says so rather than guessing.

Nothing is written to disk by the first path. The poppler path feeds the file
in over standard input and reads it back, so the upload stays in memory.
"""

from __future__ import annotations

import re
import shutil
import subprocess

from .reader import Document, number_tokens

_OBJECT = re.compile(rb"(?<![0-9])(\d+)\s+(\d+)\s+obj\s*<<")
_STREAM = re.compile(rb"(?<!end)stream\r?\n")
_ENDSTREAM = re.compile(rb"endstream")
_ENDOBJ = re.compile(rb"endobj")

_OPERATORS = {
    b"Tj",
    b"TJ",
    b"'",
    b'"',
    b"Td",
    b"TD",
    b"Tm",
    b"T*",
    b"BT",
    b"ET",
    b"Tf",
    b"Tr",
    b"Ts",
    b"Tz",
    b"TL",
    b"Tf",
}


def _literal_string(data: bytes, start: int) -> tuple[bytes, int]:
    """Read a PDF literal string starting at the opening parenthesis."""
    index = start + 1
    length = len(data)
    out = bytearray()
    depth = 1
    while index < length:
        character = data[index : index + 1]
        if character == b"\\":
            index += 1
            if index >= length:
                break
            escaped = data[index : index + 1]
            mapping = {
                b"n": b"\n",
                b"r": b"\r",
                b"t": b"\t",
                b"b": b"\b",
                b"f": b"\f",
                b"(": b"(",
                b")": b")",
                b"\\": b"\\",
            }
            if escaped in mapping:
                out.extend(mapping[escaped])
                index += 1
            elif escaped.isdigit() and escaped in b"01234567":
                # An octal escape takes up to three digits, and only 0-7 are
                # octal. A backslash followed by 8 or 9 is a literal backslash.
                digits = bytearray()
                for _ in range(3):
                    if index < length and data[index : index + 1] in b"01234567":
                        digits.extend(data[index : index + 1])
                        index += 1
                    else:
                        break
                out.append(int(digits or b"0", 8) & 0xFF)
            elif escaped in (b"\n", b"\r"):
                if escaped == b"\r" and data[index + 1 : index + 2] == b"\n":
                    index += 1
                index += 1
            else:
                out.extend(escaped)
                index += 1
            continue
        if character == b"(":
            depth += 1
            out.extend(character)
        elif character == b")":
            depth -= 1
            if depth == 0:
                index += 1
                break
            out.extend(character)
        else:
            out.extend(character)
        index += 1
    return bytes(out), index


def _parse(data: bytes, start: int) -> tuple[object, int]:
    """Parse one PDF object value (string, array, name, number, operator)."""
    length = len(data)
    character = data[start : start + 1]
    if character == b"[":
        index = start + 1
        items: list[object] = []
        while index < length and data[index : index + 1] != b"]":
            if data[index : index + 1] in b" \t\r\n\x00":
                index += 1
                continue
            value, index = _parse(data, index)
            items.append(value)
        return items, index + 1
    if character == b"(":
        return _literal_string(data, start)
    if character == b"<":
        if data[start + 1 : start + 2] == b"<":
            return ("op", "<<"), start + 2
        end = data.find(b">", start)
        if end < 0:
            end = length
        digits = re.sub(rb"[^0-9A-Fa-f]", b"", data[start + 1 : end])
        raw = bytes.fromhex(digits.decode("ascii", "ignore")) if digits else b""
        return raw, end + 1
    if character == b">":
        if data[start + 1 : start + 2] == b">":
            return ("op", ">>"), start + 2
        return ("op", ">"), start + 1
    if character == b"/":
        index = start + 1
        while index < length and data[index : index + 1] not in b" \t\r\n[]/<>(){}%":
            index += 1
        return ("name", data[start + 1 : index].decode("latin-1")), index
    if character in b"%[]{}<>()":
        return ("op", character.decode("latin-1")), start + 1

    index = start
    while index < length and data[index : index + 1] not in b" \t\r\n[]/<>(){}%":
        index += 1
    word = data[start:index]
    if word in _OPERATORS:
        return ("op", word.decode("latin-1")), index
    try:
        return int(word), index
    except ValueError:
        try:
            return float(word), index
        except ValueError:
            return ("op", word.decode("latin-1", "replace")), index


def _tokens(data: bytes):
    index = 0
    length = len(data)
    while index < length:
        if data[index : index + 1] in b" \t\r\n\x00":
            index += 1
            continue
        if data[index : index + 1] == b"%":
            end = data.find(b"\n", index)
            index = length if end < 0 else end + 1
            continue
        value, index = _parse(data, index)
        yield value


def _decode_text(parts: list[bytes]) -> str:
    raw = b"".join(parts)
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _content_text(stream: bytes) -> str:
    parts: list[bytes] = []
    pending: object = None
    pending_is_array = False
    for token in _tokens(stream):
        if isinstance(token, bytes):
            pending, pending_is_array = token, False
        elif isinstance(token, list):
            pending, pending_is_array = token, True
        elif isinstance(token, tuple) and token and token[0] == "op":
            operator = token[1]
            if operator == "Tj":
                if not pending_is_array and isinstance(pending, bytes):
                    parts.append(pending)
            elif operator == "TJ" and pending_is_array and isinstance(pending, list):
                for item in pending:
                    if isinstance(item, bytes):
                        parts.append(item)
            elif operator in ("'", '"'):
                if not pending_is_array and isinstance(pending, bytes):
                    parts.append(pending)
                parts.append(b"\n")
            elif operator in ("Td", "TD", "Tm", "T*"):
                parts.append(b"\n")
            pending, pending_is_array = None, False
    return _decode_text(parts)


def _objects(data: bytes):
    """Yield (number, dictionary, stream or None) for each object in the file."""
    for match in _OBJECT.finditer(data):
        start = match.end()
        # The search must stop at this object's own end, or every object would
        # pick up the stream of the next one.
        endobj = _ENDOBJ.search(data, start)
        limit = endobj.start() if endobj else len(data)
        stream = _STREAM.search(data, start, limit)
        if stream:
            dictionary = data[start : stream.start()]
            stream_start = stream.end()
            end = _ENDSTREAM.search(data, stream_start, limit)
            if not end:
                continue
            yield int(match.group(1)), dictionary, data[stream_start : end.start()]
        else:
            yield int(match.group(1)), data[start:limit], None


def _content_stream(dictionary: bytes, stream: bytes) -> bytes | None:
    """Return the page content, inflating it when the PDF says it is compressed."""
    if b"/FlateDecode" in dictionary:
        import zlib

        try:
            return zlib.decompress(stream)
        except zlib.error:
            try:
                return zlib.decompressobj().decompress(stream)
            except zlib.error:
                return None
    # Uncompressed, or a filter this reader does not know. Only trust it when
    # it carries text operators, so a font or image stream is not read as text.
    if any(marker in stream for marker in (b"BT", b"Tj", b"TJ")):
        return stream
    return None


def _extract_text(data: bytes) -> tuple[str, list[str]]:
    """Read the text out of every content stream in the file."""
    notes: list[str] = []
    chunks: list[bytes] = []
    pages = 0
    failed_streams = 0
    for _number, dictionary, stream in _objects(data):
        if b"/Type /Page" in dictionary or b"/Type/Page" in dictionary:
            pages += 1
        if stream is None:
            continue
        try:
            content = _content_stream(dictionary, stream)
            if content is None:
                continue
            # A font or image stream is not page text; skip it quietly so a
            # document full of fonts does not look broken.
            if b"BT" not in content and b"Tj" not in content and b"TJ" not in content:
                continue
            chunks.append(_content_text(content))
        except Exception:
            # One broken content stream must not cost the whole document its text.
            failed_streams += 1

    text = "".join(chunks)
    if failed_streams:
        notes.append("Some content streams could not be read.")
    if pages == 0:
        notes.append("The PDF's page objects were not counted; the text below is all that was found.")
    if not text.strip():
        notes.append("No text operators were found in the content streams.")
    return text, notes


def _poppler_text(data: bytes) -> str | None:
    if shutil.which("pdftotext") is None:
        return None
    try:
        result = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", "-", "-"],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", errors="replace")


def _text_quality(text: str) -> float:
    """The share of characters that are readable text, not control bytes."""
    if not text:
        return 0.0
    good = sum(1 for character in text if character in "\n\r\t" or ord(character) >= 32)
    return good / len(text)


def read_pdf(data: bytes, name: str) -> Document:
    """Read a PDF's text into lines."""
    document = Document(kind="pdf", name=name, size_bytes=len(data))
    if b"/Encrypt" in data[:4096]:
        document.refusal = (
            "This PDF is password protected, so its text cannot be read. "
            "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
        )
        return document

    text, notes = _extract_text(data)
    # A PDF with custom font encodings can yield control bytes instead of
    # letters. When the built-in text is unusable, poppler gets the file; it
    # is only used when it actually says more.
    quality = _text_quality(text)
    if quality < 0.90:
        fallback = _poppler_text(data)
        if fallback and _text_quality(fallback) > quality:
            text = fallback
            notes = [note for note in notes if not note.startswith("Some content streams")]
            notes.append(
                "Read with the poppler pdftotext reader, which mapped text the built-in reader could not."
            )
        elif not fallback:
            notes.append(
                "The built-in reader produced unusable text and poppler is not installed here."
            )
    if not text.strip():
        fallback = _poppler_text(data)
        if fallback:
            text = fallback
            notes.append("Read with the poppler pdftotext reader, which mapped text the built-in reader could not.")
        else:
            notes.append(
                "The built-in reader found no text and poppler is not installed here, so a scanned "
                "or image-only PDF cannot be read as text."
            )

    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    document.lines = lines
    document.numbers = number_tokens(lines)
    document.notes.extend(notes)
    if not lines:
        document.refusal = (
            "This PDF has no text this reader could extract, so it may be a scan. "
            "Try one of these: CSV (.csv), Excel (.xlsx), Word (.docx), PDF (.pdf) or a photo."
        )
    return document