#!/usr/bin/env python3
"""Qa bridge CLI: the tenant agent's only route to Qafloor tools.

Four commands only: forecast, actions, prepare, simulate. There is
deliberately no approve command; approval belongs to the director in the
portal. Configuration comes from the environment:

    QAFLOOR_BRIDGE_URL    portal base URL, bridge posts /agent/<command>
    QAFLOOR_TENANT_ID     tenant id header, quota and kill switch enforced
    QAFLOOR_TENANT_TOKEN  tenant token, sent as a bearer token

The token is never printed, logged or accepted as a CLI argument.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Mapping

COMMAND_TO_TOOL = {
    "forecast": "run_forecast",
    "actions": "list_actions",
    "prepare": "prepare_pack",
    "simulate": "simulate_send",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qafloor_bridge",
        description="Qafloor Qa bridge. Four commands. Approval is portal only.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    forecast = sub.add_parser("forecast", help="run a cash forecast")
    forecast.add_argument("--scenario", default="base")

    sub.add_parser("actions", help="list actions inside the director cap")

    prepare = sub.add_parser("prepare", help="prepare an approval pack")
    prepare.add_argument("--action-id", required=True)

    simulate = sub.add_parser(
        "simulate", help="simulate sending an already approved pack"
    )
    simulate.add_argument("--pack-id", required=True)

    return parser


def _arguments(args: argparse.Namespace) -> dict:
    if args.command == "forecast":
        return {"scenario": args.scenario}
    if args.command == "prepare":
        return {"action_id": args.action_id}
    if args.command == "simulate":
        return {"pack_id": args.pack_id}
    return {}


def call_bridge(
    command: str,
    arguments: dict,
    *,
    environ: Mapping[str, str] | None = None,
    opener=None,
) -> dict:
    """POST one tool call to the tenant bridge and return the JSON reply."""
    if command not in COMMAND_TO_TOOL:
        raise ValueError(f"unknown command: {command!r}")
    env = os.environ if environ is None else environ
    url = env.get("QAFLOOR_BRIDGE_URL", "").strip()
    token = env.get("QAFLOOR_TENANT_TOKEN", "").strip()
    if not url:
        raise RuntimeError("QAFLOOR_BRIDGE_URL is not set")
    if not token:
        raise RuntimeError("QAFLOOR_TENANT_TOKEN is not set")

    payload = json.dumps(arguments).encode("utf-8")
    url = url.rstrip("/") + f"/agent/{command}"
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "X-Tenant-Id": env.get("QAFLOOR_TENANT_ID", ""),
        },
        method="POST",
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"bridge refused the call (HTTP {exc.code})") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError(f"bridge call failed ({type(exc).__name__})") from None


def main(argv: list[str] | None = None, *, environ=None, opener=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = call_bridge(
            args.command, _arguments(args), environ=environ, opener=opener
        )
    except (RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
