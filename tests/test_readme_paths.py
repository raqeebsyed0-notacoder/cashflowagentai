"""thin pytest wrapper that collects check_readme_paths.py under pytest.

This file exists so that `PYTHONPATH=src python3 -m pytest tests/ -q`
collects it as a proper test (names beginning with `test_`), and it
asserts the path checker exits 0 so downstream lanes see a green bar.

The wrapper is path agnostic: the repository root comes from this file's
own location and the checker runs under the interpreter that runs the
suite (sys.executable), so a clean clone on another machine behaves the
same as the author's checkout.
"""

import subprocess
import sys
from pathlib import Path

_CHECKER = Path(__file__).resolve().parent / "check_readme_paths.py"


def _repo_root():
    """Return the nearest ancestor directory of this file that holds .git."""
    for candidate in _CHECKER.parents:
        if (candidate / ".git").exists():
            return candidate
    return _CHECKER.parent.parent


def test_readme_paths_ok():
    """Assert the README path checker exits 0 (paths exist and the tree is current)."""
    result = subprocess.run(
        [sys.executable, str(_CHECKER)],
        cwd=str(_repo_root()),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"checker exited {result.returncode}: "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert result.stdout.startswith("PASS: all"), (
        f"checker output was: {result.stdout!r}"
    )
