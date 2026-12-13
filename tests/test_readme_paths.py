"""thin pytest wrapper that collects check_readme_paths.py under pytest.

This file exists so that `PYTHONPATH=src python3 -m pytest tests/ -q`
collects it as a proper test (names beginning with `test_`), and it
asserts the path‑checker exits 0 so downstream lanes see a green bar.
"""

import subprocess

_CHECKER = subprocess.check_output(
    ["python3", "tests/check_readme_paths.py"],
    cwd="/home/euphoria/euphoria-v2/work/cashflowagentai",
    text=True,
).strip()

def test_readme_paths_ok():
    """Assert the README path checker exits 0 (all quoted paths exist)."""
    assert _CHECKER.startswith("PASS: all"), (
        f"checker output was: {_CHECKER!r}"
    )
