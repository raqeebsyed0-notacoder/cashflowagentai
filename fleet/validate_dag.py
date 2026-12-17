#!/usr/bin/env python3
"""Validate a cashflow fleet DAG and print every problem it finds.

Usage:
    python3 fleet/validate_dag.py [path]

With no path the default is fleet/expansion-dag.json next to this script's
parent, i.e. the repo root.  Exit code 0 means the graph is valid, 1 means
at least one problem was reported.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dag_lib import load_graph, validate_graph  # noqa: E402

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "fleet" / "expansion-dag.json"


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    path = Path(args[0]) if args else DEFAULT_PATH

    try:
        graph = load_graph(path)
    except ValueError as exc:
        print(f"PROBLEM: {exc}")
        print("FAILED 1 problem")
        return 1

    problems = validate_graph(graph)
    for problem in problems:
        print(f"PROBLEM: {problem}")

    if problems:
        print(f"FAILED {len(problems)} problems")
        return 1

    print(f"OK {len(graph['nodes'])} nodes")
    return 0


if __name__ == "__main__":
    sys.exit(main())