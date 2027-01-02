"""Read uploaded files into a table, or refuse them plainly.

The package is stdlib only. It reads CSV, Excel, Word, PDF and photos up to
20 MB, returns what it understood, and refuses anything else with a plain
message. A file is data: nothing in here executes or acts on what it says.
"""

from .reader import (
    MAX_BYTES,
    MAX_CELLS,
    MAX_ROWS,
    SUPPORTED_LABEL,
    Document,
    Number,
    Sheet,
    read_file,
    read_bytes,
    sample_offer,
)

__all__ = [
    "MAX_BYTES",
    "MAX_CELLS",
    "MAX_ROWS",
    "SUPPORTED_LABEL",
    "Document",
    "Number",
    "Sheet",
    "read_file",
    "read_bytes",
    "sample_offer",
]