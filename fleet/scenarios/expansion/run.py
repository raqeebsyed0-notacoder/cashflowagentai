#!/usr/bin/env python3
"""Run the expansion decision end to end and stop at the Director's decision.

One command:

    python3 fleet/scenarios/expansion/run.py                      # newest run
    python3 fleet/scenarios/expansion/run.py --run-id <run-id>
    python3 fleet/scenarios/expansion/run.py --run-dir .omh/runtime/runs/<run-id>

It reads one recorded fleet run, recomputes every figure in code, writes the
decision artefact and the transcript, validates both and exits 0 only when the
answer holds. It never approves, dispatches or executes anything itself: the
run ends at the Director's decision.

The dispatch half of the scenario is the lead's: `fleet/expansion-dag.json` is
the graph, and the lead dispatches it with `delegate_task` as its README
documents. This command is what turns that recorded run into a decision.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

DIR = Path(__file__).resolve().parent
ROOT = DIR.parents[2]
for entry in (str(DIR), str(ROOT / "src")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import artefact as builder  # noqa: E402
import verify_scenario  # noqa: E402


def runs_dir() -> Path:
    """The repository's directory of collected fleet runs."""
    return ROOT / builder.RUNS_DIR


def list_runs() -> list:
    """Collected runs, newest name first."""
    if not runs_dir().exists():
        return []
    found = [path for path in runs_dir().iterdir() if (path / "run.json").exists()]
    return sorted(found, key=lambda path: path.name, reverse=True)


def resolve_run(args) -> Path:
    """Turn --run-dir, --run-id or nothing into one run directory."""
    if args.run_dir:
        path = Path(args.run_dir).expanduser()
        return path if path.is_absolute() else ROOT / path
    if args.run_id:
        return runs_dir() / args.run_id
    found = list_runs()
    if not found:
        raise SystemExit(f"no collected runs under {runs_dir()}")
    return found[0]


def write_outputs(artefact: dict, transcript: str, out_dir: Path, report: str) -> dict:
    """Write the artefact, the transcript and the validation report."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "artefact": out_dir / "artefact.json",
        "transcript": out_dir / "transcript.txt",
        "validation": out_dir / "validation.txt",
    }
    paths["artefact"].write_text(json.dumps(artefact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    paths["transcript"].write_text(transcript, encoding="utf-8")
    paths["validation"].write_text(report + "\n", encoding="utf-8")
    return {name: str(path) for name, path in paths.items()}


def main(argv=None) -> int:
    """Build, write, validate and print one expansion decision."""
    parser = argparse.ArgumentParser(description="answer the expansion question from a recorded run")
    parser.add_argument("--run-id", help="a run directory name under .omh/runtime/runs")
    parser.add_argument("--run-dir", help="an explicit run directory")
    parser.add_argument("--out", help="where to write the artefact (default: this folder/out/<run>)")
    parser.add_argument("--json", action="store_true", help="print the artefact instead of the transcript")
    args = parser.parse_args(argv)
    run_dir = resolve_run(args)
    required = [run_dir / "run.json", run_dir / "delegation.json", run_dir / "evidence" / "index.json"]
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        print("scenario cannot run, the run directory is incomplete:")
        for path in missing:
            print(f"  missing {path}")
        return 2
    artefact = builder.build(run_dir)
    transcript = builder.render(artefact)
    rows = verify_scenario.run_checks(artefact)
    report, ok = verify_scenario.report(rows)
    run_id = str(artefact["source_run"]["run_id"])
    out_dir = Path(args.out) if args.out else DIR / "out" / str(artefact["scenario_id"])
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    paths = write_outputs(artefact, transcript, out_dir, report)
    if args.json:
        print(json.dumps(artefact, indent=2, sort_keys=True))
    else:
        print(transcript, end="")
        print("")
        print(report)
    print("")
    print(f"artefact   {paths['artefact']}")
    print(f"transcript {paths['transcript']}")
    print(f"validation {paths['validation']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
