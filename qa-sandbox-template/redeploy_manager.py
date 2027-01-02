#!/usr/bin/env python3
"""Redeploy the Qafloor manager from a commit and report startup log lines only."""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

TOKEN_FILE = Path("/home/euphoria/.config/qafloor/demo.env")
PROJECT = "qafloor-sandboxes"
NAME = "qafloor-manager-v2"
COMMIT = "9c881d76ef7f6180dd0dbcfb3692ba0bfcf011a6"
IMAGE = "python:3.12-slim"


def env_map() -> dict[str, str]:
    out = {}
    for line in TOKEN_FILE.read_text().splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v.strip().strip('"').strip("'")
    return out


def api(path: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("https://api.northflank.com/v1" + path, method=method, data=data)
    req.add_header("Authorization", "Bearer " + env_map()["QAFLOOR_NORTHFLANK_TOKEN"])
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode(errors="replace")
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode(errors="replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"_raw": raw[:500]}


def clone_command(commit: str) -> str:
    inner = (
        "python3 -c \\\"import urllib.request,tarfile,io,shutil,pathlib; "
        "d=urllib.request.urlopen('https://github.com/raqeebsyed0-notacoder/cashflowagentai/archive/"
        + commit
        + ".tar.gz').read(); tarfile.open(fileobj=io.BytesIO(d)).extractall('/tmp/r'); "
        "shutil.copytree(next(p for p in pathlib.Path('/tmp/r').iterdir() if p.is_dir()), '/app', dirs_exist_ok=True)\\\" "
        "&& pip install cryptography -q && PYTHONPATH=/app/src python -m cashflow.manager"
    )
    return "/bin/bash -c \"" + inner + "\""


def main() -> int:
    print("deleting old manager ...")
    for attempt in range(8):
        status, _ = api(f"/projects/{PROJECT}/services/{NAME}", "DELETE")
        time.sleep(8)
        status, _ = api(f"/projects/{PROJECT}/services/{NAME}")
        print("delete attempt", attempt, "get status", status)
        if status == 404:
            break
    spec = {
        "name": NAME,
        "description": "Qafloor sandbox manager with signed runs and wipe",
        "billing": {"deploymentPlan": "nf-compute-50"},
        "deployment": {
            "instances": 1,
            "docker": {"configType": "customCommand", "customCommand": clone_command(COMMIT)},
            "ports": [{"containerPort": 8080, "protocol": "http"}],
            "storage": {"ephemeralStorage": {"storageSize": 2048}, "shmSize": 64},
            "external": {"imagePath": IMAGE},
        },
        "createOptions": {"expiryTime": 86400},
    }
    print("creating manager at", COMMIT, "...")
    status, payload = api(f"/projects/{PROJECT}/services/deployment", "POST", spec)
    print("create status", status)
    if status not in (200, 201):
        print(json.dumps(payload)[:400])
        return 2
    sid = payload["data"]["id"] if payload.get("data") else NAME
    print("service id:", sid)
    deadline = time.time() + 240
    log = ""
    while time.time() < deadline:
        time.sleep(10)
        status, payload = api(f"/projects/{PROJECT}/services/{sid}/logs?tail=100")
        data = payload.get("data")
        entries = data.get("logs") if isinstance(data, dict) else (data or [])
        log = "\n".join((e.get("log") or "") for e in entries if isinstance(e, dict))
        if "manager ready on :8080" in log:
            break
        if "KeyError" in log or "Traceback" in log:
            break
    for line in log.splitlines():
        if any(k in line for k in ("manager ready", "KeyError", "Traceback", "Error", "Running on", "Uvicorn")):
            print("LOG:", line.strip()[:200])
    print("READY:", "manager ready on :8080" in log)
    return 0 if "manager ready on :8080" in log else 1


if __name__ == "__main__":
    raise SystemExit(main())