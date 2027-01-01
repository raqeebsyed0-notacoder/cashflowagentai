"""One hardened XML entry point for every file this package reads.

Uploaded files are not trusted. ElementTree is asked for nothing but the
elements the reader needs, and a document that declares a DTD or an entity
is refused before parsing: a spreadsheet or a Word file never needs one,
so refusing costs nothing and blocks external entities and entity expansion
(the "billion laughs" attack) before they start.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

_REFUSAL = "The file contains an XML type declaration this reader does not accept."


def parse(data: bytes) -> ET.Element:
    """Parse XML, refusing any document that declares a DTD or an entity."""
    head = data[:4096]
    lowered = head.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise ValueError(_REFUSAL)
    try:
        return ET.fromstring(data)
    except ET.ParseError as error:
        raise ValueError(f"The XML is not well formed: {error}") from error