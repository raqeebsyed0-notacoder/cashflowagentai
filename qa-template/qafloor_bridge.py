#!/usr/bin/env python3
"""Qa bridge CLI: the tenant agent's only route to Qafloor tools.

Five commands only: forecast, actions, prepare, simulate, read. There is
deliberately no approve command; approval belongs to the director in the
portal. Configuration comes from the environment:

    QAFLOOR_BRIDGE_URL    portal base URL, bridge posts /agent/<command>
    QAFLOOR_TENANT_ID     tenant id header, quota and kill switch enforced
    QAFLOOR_TENANT_TOKEN  tenant token, sent as a bearer token (fallback)
    QAFLOOR_TENANT_TOKEN_FILE  path to a 0600 file holding the token; preferred
    QAFLOOR_UPLOAD_ROOT   the tenant upload root for the read command

The token is never printed, logged or accepted as a CLI argument. When a
token file is set it is preferred over the environment variable and must be
private (mode 0600); the environment variable is the fallback for callers
that cannot use a file. The read command refuses any path that is absolute,
contains a parent component or resolves outside the upload root, including
through a symlink, before it sends anything.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from confined_read import UploadPathRefused, resolve_upload

MAX_READ_BYTES = 20 * 1024 * 1024

COMMAND_TO_TOOL = {
    "forecast": "run_forecast",
    "actions": "list_actions",
    "prepare": "prepare_pack",
    "simulate": "simulate_send",
    "read": "read_upload",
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

    read = sub.add_parser(
        "read", help="read one uploaded file inside the tenant upload root"
    )
    read.add_argument("--path", required=True, help="path inside the tenant upload root")

    return parser


def _arguments(args: argparse.Namespace) -> dict:
    if args.command == "forecast":
        return {"scenario": args.scenario}
    if args.command == "prepare":
        return {"action_id": args.action_id}
    if args.command == "simulate":
        return {"pack_id": args.pack_id}
    if args.command == "read":
        return {"path": args.path}
    return {}


def _token_from_file(path: str) -> str:
    """Read the tenant token from a private file, or refuse.

    The file must be mode 0600 (no group and no other bits). A token that is
    readable by another user is not accepted, so the file cannot leak through
    a shared directory even when the process table is readable.
    """
    token_path = Path(path)
    try:
        mode = token_path.stat().st_mode
    except FileNotFoundError:
        raise RuntimeError(f"QAFLOOR_TENANT_TOKEN_FILE does not exist: {path}") from None
    if mode & 0o077:
        raise RuntimeError(
            "QAFLOOR_TENANT_TOKEN_FILE is not private "
            f"(mode {oct(mode & 0o777)}); set it to 0600"
        )
    token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("QAFLOOR_TENANT_TOKEN_FILE is empty")
    return token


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
    token_file = env.get("QAFLOOR_TENANT_TOKEN_FILE", "").strip()
    if token_file:
        token = _token_from_file(token_file)
    else:
        token = env.get("QAFLOOR_TENANT_TOKEN", "").strip()
    if not url:
        raise RuntimeError("QAFLOOR_BRIDGE_URL is not set")
    if not token:
        raise RuntimeError("QAFLOOR_TENANT_TOKEN is not set")

    if command == "read":
        root = env.get("QAFLOOR_UPLOAD_ROOT", "").strip()
        if not root:
            raise RuntimeError("QAFLOOR_UPLOAD_ROOT is not set")
        try:
            target = resolve_upload(root, arguments.get("path", ""))
        except UploadPathRefused as exc:
            # Refused before any request is built: a traversal never leaves
            # this process.
            raise RuntimeError(str(exc)) from None
        # Send the canonical relative name, so the server resolves it against
        # its own root with the same rule.
        arguments = {"path": os.path.relpath(target, Path(root).resolve())}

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
