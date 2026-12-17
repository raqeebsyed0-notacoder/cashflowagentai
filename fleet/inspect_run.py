#!/usr/bin/env python3
"""Print one recorded fleet run as a transcript.

The view itself lives in ``src/cashflow/inspect.py`` so the tests, this entry
point and any later surface read the same code.  This file only puts ``src`` on
the path and hands over to it.

    python3 fleet/inspect_run.py .omh/runtime/runs/<run-id>
    python3 fleet/inspect_run.py --list

The file is not called inspect.py on purpose.  A script run from this directory
puts ``fleet/`` first on sys.path, so a module named inspect.py here would shadow
the standard library module of that name and break every other fleet script that
imports dataclasses.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from cashflow.inspect import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
