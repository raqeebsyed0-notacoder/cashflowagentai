#!/usr/bin/env python3
"""Qafloor per-day hire CLI: start a hire, see status/warning, expire it.

No payment: the hire is recorded as a labelled test/sample. The expiry deletes
one tenant's sandbox and writes a receipt; other tenants are untouched.

Examples:
  python scripts/qafloor_hire.py hire --tenant <id> --days 3
  python scripts/qafloor_hire.py status --tenant <id>
  python scripts/qafloor_hire.py expire --tenant <id>
  python scripts/qafloor_hire.py expire-due
  python scripts/qafloor_hire.py receipt --tenant <id>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from cashflow.tenancy import TenantStore  # noqa: E402


def _store(path: str) -> TenantStore:
    return TenantStore(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/qafloor-tenants.db")
    sub = parser.add_subparsers(dest="cmd", required=True)

    hire = sub.add_parser("hire", help="start an N-day test/sample hire")
    hire.add_argument("--tenant", required=True)
    hire.add_argument("--days", type=int, required=True)
    hire.add_argument("--email", default=None,
                      help="inbox for the day N-1 warning and the expiry receipt")

    status = sub.add_parser("status", help="show hire status and the warning")
    status.add_argument("--tenant", required=True)

    expire = sub.add_parser("expire", help="delete an expired sandbox and write the receipt")
    expire.add_argument("--tenant", required=True)
    expire.add_argument("--force", action="store_true",
                        help="delete even if the hire has not expired (operator cleanup)")

    due = sub.add_parser("expire-due", help="delete every expired hire")
    due.add_argument("--limit", type=int, default=None)

    receipt = sub.add_parser("receipt", help="show a deletion receipt")
    receipt.add_argument("--tenant", required=True)

    args = parser.parse_args()
    store = _store(args.db)
    try:
        if args.cmd == "hire":
            print(json.dumps(store.hire_tenant(args.tenant, args.days,
                                             contact_email=args.email),
                            default=str))
        elif args.cmd == "status":
            print(json.dumps(store.hire_status(args.tenant), default=str))
        elif args.cmd == "expire":
            print(json.dumps(store.expire_tenant(args.tenant, force=args.force),
                            default=str))
        elif args.cmd == "expire-due":
            print(json.dumps(store.expire_due_tenants(args.limit), default=str))
        elif args.cmd == "receipt":
            print(json.dumps(store.deletion_receipt(args.tenant), default=str))
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())