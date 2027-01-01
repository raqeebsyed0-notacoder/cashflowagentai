"""Make the package importable when pytest runs from the repository root.

The engine ships as a source tree under ``src/``. This folder adds it to the
path so the verify command works the way the card names it, without installing
anything.
"""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))