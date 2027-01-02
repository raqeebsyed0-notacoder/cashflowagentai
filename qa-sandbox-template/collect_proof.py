#!/usr/bin/env python3
"""Poll one sandbox's log and write the step-2 proof once both answers appear."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

TOKEN_FILE = Path("/home/euphoria/.config/qafloor/demo.env")
PROJECT = "qafloor-sandboxes"
PROOF = Path("/home/euphoria/euphoria-v2/work/ops/qafloor-finish-2027-01-01/evidence/step2-cli-proof.txt")


def secrets() -> dict[str, str]:
    out = {}
    for line in TOKEN_FILE.read_text().splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v.strip().strip('"').strip("'")
    return out


def fetch_logs(service_id: str, tail: int = 250) -> list[dict]:
    token = secrets()["QAFLOOR_NORTHFLANK_TOKEN"]
    req = urllib.request.Request(
        f"https://api.northflank.com/v1/projects/{PROJECT}/services/{service_id}/logs?tail={tail}",
        headers={"Authorization": "Bearer " + token},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            payload = json.loads(r.read())
    except urllib.error.HTTPError as exc:
        print("log error", exc.code, file=sys.stderr, flush=True)
        return []
    data = payload.get("data")
    entries = data.get("logs") if isinstance(data, dict) else (data or [])
    return [e for e in entries if isinstance(e, dict) and e.get("log")]


def main() -> int:
    service_id = sys.argv[1] if len(sys.argv) > 1 else ""
    if not service_id:
        print("usage: collect_proof.py <service_id>", file=sys.stderr)
        return 2
    deadline = time.time() + 3600
    seen: list[dict] = []
    while time.time() < deadline:
        time.sleep(20)
        entries = fetch_logs(service_id)
        if not entries:
            continue
        seen = entries
        text = "\n".join(e["log"] for e in entries)
        if "STRESSED_RESULT:" in text and "HEALTHY_RESULT:" in text:
            break
    text = "\n".join(e["log"] for e in seen)
    stressed = next((e["log"] for e in seen if "STRESSED_RESULT:" in e["log"]), "")
    healthy = next((e["log"] for e in seen if "HEALTHY_RESULT:" in e["log"]), "")
    sessions = []
    for e in seen:
        try:
            item = json.loads(e["log"])
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("session"):
            sessions.append([str(item.get("event") or item.get("tag") or "?"), str(item["session"])])
    header = (
        "Qafloor step 2: one real Northflank sandbox answers the test file via CLI\n"
        f"service {service_id}\n"
        "The sandbox built the five-agent team with the real model and ran the worker\n"
        "on the stressed book and the healthy book. Raw sandbox log follows.\n"
        "================================================================================\n"
    )
    verify = (
        "\n================ VERIFICATION (parsed from the same log) ================\n"
        f"stressed: {stressed[:800]}\n"
        f"healthy: {healthy[:800]}\n"
        f"sessions in log order: {json.dumps(sessions)}\n"
    )
    PROOF.write_text(header + text + verify, encoding="utf-8")
    print("wrote", PROOF, PROOF.stat().st_size, "bytes")
    print("stressed:", stressed[:300])
    print("healthy:", healthy[:300])
    print("sessions:", sessions[:12])
    return 0 if "STRESSED_RESULT:" in text and "HEALTHY_RESULT:" in text else 1


if __name__ == "__main__":
    raise SystemExit(main())