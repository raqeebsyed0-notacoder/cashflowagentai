#!/usr/bin/env python3
"""Recompute one analysis area and verdict one specialist claim against it.

Every figure this prints comes from ``cashflow.verification.recompute``, the same
pure Python path the specialists quote and the verification nodes compare. No
model is asked for a number here, so the answer cannot drift with a model.

    PYTHONPATH=src python3 fleet/nodes/verify_area.py AREA [--claim PATH]

Exit 0 when the claim and the recomputation are identical, 1 when they differ or
the claim cannot be read, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from cashflow import verification  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("area", choices=verification.AREAS)
    parser.add_argument(
        "--claim",
        default=None,
        help="claim file to verdict (default: fleet/outbox/<specialist>.json)",
    )
    parser.add_argument("--root", default=str(REPO_ROOT), help="folder the claim must stay inside")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    claim_path = Path(args.claim) if args.claim else (
        root / "fleet" / "outbox" / f"{verification.AREA_SPECIALIST[args.area]}.json"
    )

    try:
        claim = verification.read_json_object(claim_path, root)
    except (verification.ReadScopeError, ValueError) as exc:
        print(f"FAIL {args.area}: {exc}", file=sys.stderr)
        return 1

    check = verification.check_area(args.area, claim)
    payload = {
        "node": verification.AREA_VERIFY_NODE[args.area],
        "claim": str(claim_path),
        "command": f"PYTHONPATH=src python3 fleet/nodes/dump.py {args.area}",
        "engine": "src/cashflow/verification.py recompute()",
        **check.to_dict(),
    }
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if check.accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
