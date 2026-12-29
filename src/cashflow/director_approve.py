"""Director-only approval command. Stand-in for the portal.

Usage: python -m cashflow.director_approve <pack_id> [--yes]

This is deliberately not an MCP tool. The CashFlow agent cannot approve
anything. In the real product this approval happens in the portal, signed
in as the director. Here the command stands in for that portal step and
binds approval to pack_id plus the pack content hash at approval time.

The director is shown the pack figures, draft, assumptions and content
hash, and must type the pack_id or yes to approve. --yes skips the typed
confirmation for tests and scripted demo only, and is refused unless a
test-mode environment variable (CASHFLOW_TEST_MODE or QAFLOOR_TEST_MODE)
is set. It is labelled as such in the output.

Limit: the state file is director territory and unsigned. Anyone with
write access to it can forge an approval. Accepted for this sample data
prototype only, not production, approval here is not tamper proof. A
portal with authenticated director identity replaces it before real data.
Sample data only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .mcp_server import _content_hash, audit_log, load_state, save_state, state_lock

LIMIT_LINE = (
    "Limit: state file is director territory and unsigned, anyone with "
    "write access can forge approval. Sample data prototype only, not "
    "production, not tamper proof."
)

# --yes is a non-interactive shortcut for tests and scripted demos. It is
# refused unless an explicit test-mode variable is set, so a shell or a
# scripted run cannot approve a pack just by passing a flag.
TEST_MODE_ENV_VARS = ("CASHFLOW_TEST_MODE", "QAFLOOR_TEST_MODE", "TEST_MODE")


def _test_mode_enabled() -> bool:
    """True when an explicit test-mode variable is set to a truthy value."""
    return any(
        os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")
        for name in TEST_MODE_ENV_VARS
    )


def _show_pack(pack: dict) -> None:
    print(f"Pack: {pack['pack_id']}")
    print(f"Action: {pack['action_id']}")
    print("Figures:")
    print(json.dumps(pack["figures"], indent=2, sort_keys=True))
    print("Draft:")
    print(pack["draft"])
    print("Assumptions:")
    for assumption in pack["assumptions"]:
        print(f"- {assumption}")
    print(f"Content hash: {pack.get('content_hash')}")
    print(LIMIT_LINE)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cashflow.director_approve",
        description=(
            "Director-only approval, stand-in for the portal. "
            "The agent has no approval tool. Shows the pack and requires "
            "typed confirmation."
        ),
    )
    parser.add_argument("pack_id", help="Pack ID returned by prepare_pack")
    parser.add_argument(
        "--yes", action="store_true",
        help="Skip typed confirmation. Tests and scripted demo only, labelled.",
    )
    args = parser.parse_args(argv)

    # --yes is refused unless a test-mode variable is set: a plain shell must
    # not be able to approve a pack without a human in the loop.
    if args.yes and not _test_mode_enabled():
        try:
            audit_log("director_approve", "refused", pack_id=args.pack_id,
                      reason="--yes requires a test-mode environment variable")
        except Exception:
            pass
        print("Refused: --yes is for tests and scripted demo only. "
              "Set CASHFLOW_TEST_MODE=1 when a non-interactive run is intended.",
              file=sys.stderr)
        return 1

    try:
        with state_lock():
            state = load_state()
            pack = state["packs"].get(args.pack_id)
            if pack is None:
                audit_log("director_approve", "refused", pack_id=args.pack_id,
                          reason="unknown pack")
                print(f"Refused: unknown pack_id {args.pack_id!r}.", file=sys.stderr)
                return 1
            if args.pack_id in state["approvals"]:
                audit_log("director_approve", "refused", pack_id=args.pack_id,
                          reason="already approved")
                print(f"Refused: pack {args.pack_id} is already approved.",
                      file=sys.stderr)
                return 1
            content_hash = _content_hash(pack)
            if pack.get("content_hash") != content_hash:
                audit_log("director_approve", "refused", pack_id=args.pack_id,
                          reason="pack hash mismatch")
                print("Refused: pack content does not match its stored hash.",
                      file=sys.stderr)
                return 1

            _show_pack(pack)
            if args.yes:
                print("Approved via --yes flag (tests and scripted demo only, "
                      "no typed confirmation).")
            else:
                try:
                    typed = input(
                        f"Type the pack_id {args.pack_id} or yes to approve: "
                    ).strip()
                except EOFError:
                    typed = ""
                if typed != args.pack_id and typed.lower() != "yes":
                    audit_log("director_approve", "refused", pack_id=args.pack_id,
                              reason="confirmation not given")
                    print("Aborted: confirmation not given. Nothing approved.")
                    return 1

            director_email = os.environ.get("CASHFLOW_DIRECTOR_EMAIL", "").strip()
            approved_by = director_email or "director (portal stand-in command)"
            state["approvals"][args.pack_id] = {
                "content_hash": content_hash,
                "approved_by": approved_by,
                "approved_by_email": director_email,
                "test_mode": args.yes,
            }
            save_state(state)
            audit_log("director_approve", "ok", pack_id=args.pack_id,
                      content_hash=content_hash, yes_flag=args.yes,
                      test_mode=_test_mode_enabled())
            if args.yes:
                print(f"Approved {args.pack_id} at content hash {content_hash}. "
                      "Director-only stand-in for the portal, approved in test "
                      "mode with --yes (no typed confirmation). Sample data only.")
            else:
                print(f"Approved {args.pack_id} at content hash {content_hash}. "
                      "Director-only stand-in for the portal. Sample data only.")
            print(LIMIT_LINE)
            return 0
    except Exception as exc:  # corrupt state, missing keys, IO errors
        reason = f"{type(exc).__name__}: {exc}"
        try:
            audit_log("director_approve", "refused", pack_id=args.pack_id,
                      reason=reason)
        except Exception:
            pass
        print(f"Refused: {reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
