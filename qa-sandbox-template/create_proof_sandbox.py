#!/usr/bin/env python3
"""Create one real Northflank sandbox and run the test file through its CLI.

The sandbox starts from the pinned Hermes image, clones the public repo at a
fixed commit, builds the five-agent team with the real model, and runs the
worker twice: the stressed book and the healthy book. This script reads the
sandbox logs and writes the raw proof.

Env is not passed in the deployment payload: Northflank ignores that field for
deployments, and the project secret group qf-secrets injects the two keys into
every service. The book and the question travel inside the one-line command so
the sandbox needs nothing but the inherited keys.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]  # the app worktree
APP_SRC = WORKSPACE / "src"
sys.path.insert(0, str(APP_SRC))

from cashflow.web.sandbox import (  # noqa: E402
    AGENTS,
    PLAN_1GB,
    PROFILE_TOOLSETS,
    ROLE_SKILLS,
    HttpNorthflankClient,
    SandboxManager,
    TemplateManifest,
    ProfileSpec,
)

REPO = "raqeebsyed0-notacoder/cashflowagentai"
COMMIT = os.environ.get("QF_REPO_COMMIT", "8fb686267e084bf2a393088437571c2a789ebb13")
MODEL = os.environ.get("QF_MODEL", "deepseek/deepseek-v4.1-flash-1214")
TENANT = os.environ.get("QF_TENANT_ID", "qf-step2-proof")
QUESTION = "Can we afford to expand?"
PROJECT = "qafloor-sandboxes"
BOOKS = Path("/tmp/qfbooks")


def secrets() -> dict[str, str]:
    env: dict[str, str] = {}
    for line in Path("/home/euphoria/.config/qafloor/demo.env").read_text().splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            env[key] = value.strip().strip('"').strip("'")
    return env


def template() -> TemplateManifest:
    manifest = json.loads((WORKSPACE / "qa-sandbox-template/team-manifest.json").read_text())
    profiles = {
        name: ProfileSpec(
            name=name,
            skills=ROLE_SKILLS[name],
            toolsets=PROFILE_TOOLSETS[name],
            delegates=(name == "lead"),
        )
        for name in ("lead", *AGENTS)
    }
    return TemplateManifest(
        name="qf-five-agent-v1",
        skills=tuple(manifest["skills"]),
        profiles=profiles,
        agents_md_sha256=manifest["agents_md_sha256"],
        delegation_backend="profile_routes",
        delegation_profiles=AGENTS,
    )


def build_script(book_b64: str, healthy_b64: str, question: str) -> str:
    """One bash script. No env, no /app writes, everything under /tmp."""
    return f"""set -euo pipefail
export HERMES_HOME=/tmp/qf-home
export QAFLOOR_SANDBOX_HOME=/tmp/qf-home
export QAFLOOR_APP_SRC=/tmp/qf/src
mkdir -p /tmp/qf-home
python3 - <<'PY'
import io, os, pathlib, shutil, tarfile, urllib.request
commit = os.environ["QF_REPO_COMMIT"]
url = f"https://github.com/{REPO}/archive/{{commit}}.tar.gz"
data = urllib.request.urlopen(url, timeout=180).read()
tarfile.open(fileobj=io.BytesIO(data)).extractall("/tmp/qfrepo")
src = next(p for p in pathlib.Path("/tmp/qfrepo").iterdir() if p.is_dir())
shutil.copytree(src, "/tmp/qf", dirs_exist_ok=True)
print("repo ready", src)
PY
python3 /tmp/qf/qa-sandbox-template/build_team.py \\
  --home /tmp/qf-home \\
  --base-url https://openrouter.ai/api/v1 \\
  --model "${{QF_MODEL:-deepseek/deepseek-v4.1-flash-1214}}" \\
  --plugin-source /tmp/qf/qa-sandbox-template/vendor \\
  --app-root /tmp/qf > /tmp/build.log 2>&1
echo "BUILD_EXIT=$?"
python3 - <<'PY'
import base64, os, pathlib
pathlib.Path("/tmp/stressed.json").write_bytes(base64.b64decode({book_b64!r}))
pathlib.Path("/tmp/healthy.json").write_bytes(base64.b64decode({healthy_b64!r}))
print("books written")
PY
python3 /tmp/qf/qa-sandbox-template/worker_cli.py \\
  --book /tmp/stressed.json --question "{question}" \\
  --home /tmp/qf-home --tag stressed > /tmp/stressed.log 2>&1
echo "STRESSED_EXIT=$?"
python3 /tmp/qf/qa-sandbox-template/worker_cli.py \\
  --book /tmp/healthy.json --question "{question}" \\
  --home /tmp/qf-home --tag healthy > /tmp/healthy.log 2>&1
echo "HEALTHY_EXIT=$?"
echo "STRESSED_RESULT: $(grep -h '^{{"status"' /tmp/stressed.log | tail -1)"
echo "HEALTHY_RESULT: $(grep -h '^{{"status"' /tmp/healthy.log | tail -1)"
"""


def run_command(book_b64: str, healthy_b64: str, question: str) -> str:
    script = build_script(book_b64, healthy_b64, question)
    packed = "echo " + base64.b64encode(script.encode()).decode() + " | base64 -d > /tmp/qf-run.sh && bash /tmp/qf-run.sh"
    return "/bin/bash -c '" + packed + "'"


def logs(project: str, service_id: str, since: float | None = None) -> str:
    token = secrets()["QAFLOOR_NORTHFLANK_TOKEN"]
    paths = [
        f"/projects/{project}/services/{service_id}/logs",
        f"/services/{service_id}/logs",
    ]
    last = ""
    for path in paths:
        params = "?since=" + str(int(since)) if since else ""
        req = urllib.request.Request(
            "https://api.northflank.com/v1" + path + params, method="GET"
        )
        req.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return response.read().decode(errors="replace")
        except urllib.error.HTTPError as exc:
            last = f"{path} -> {exc.code}: {exc.read().decode(errors='replace')[:400]}"
        except Exception as exc:  # noqa: BLE001
            last = f"{path} -> {exc}"
    return last


def log_entries(body: str) -> list[dict]:
    """The newest page is a JSON object with data as a list of log lines."""
    try:
        payload = json.loads(body)
    except ValueError:
        return []
    data = payload.get("data")
    if isinstance(data, dict):
        entries = data.get("logs") or data.get("data") or []
    else:
        entries = data or []
    out = []
    for entry in entries:
        if isinstance(entry, dict) and entry.get("log"):
            out.append(entry["log"])
    return out


def session_sequence(body: str) -> list[tuple[str, str]]:
    """Every log line that carries a Hermes session id, in log order."""
    out = []
    for line in log_entries(body):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        session = item.get("session")
        if session:
            out.append((str(item.get("event") or item.get("tag") or "?"), str(session)))
    return out


def main() -> int:
    nf_token = secrets()["QAFLOOR_NORTHFLANK_TOKEN"]
    BOOKS.mkdir(parents=True, exist_ok=True)
    stressed = Path("/tmp/qfbooks/stressed.json").read_bytes()
    healthy = Path("/tmp/qfbooks/healthy.json").read_bytes()
    client = HttpNorthflankClient(nf_token)
    manager = SandboxManager(client, project=PROJECT, template=template(), max_alive=12)
    record = manager.create(
        customer_id=TENANT,
        hire_id="hire-step2",
        demo=True,
        plan=PLAN_1GB,
        command=run_command(
            base64.b64encode(stressed).decode(),
            base64.b64encode(healthy).decode(),
            QUESTION,
        ),
        env={},
    )
    print("sandbox", record.service_id, "birth", record.birth_seconds, flush=True)

    deadline = time.time() + 900
    body = ""
    entries: list[str] = []
    while time.time() < deadline:
        time.sleep(15)
        body = logs(PROJECT, record.service_id)
        entries = log_entries(body)
        if any("STRESSED_RESULT:" in e for e in entries) and any("HEALTHY_RESULT:" in e for e in entries):
            break
    proof = Path("/home/euphoria/euphoria-v2/work/ops/qafloor-finish-2027-01-01/evidence/step2-cli-proof.txt")
    proof.parent.mkdir(parents=True, exist_ok=True)
    raw = "\n".join(entries)
    stressed_line = next((e for e in entries if "STRESSED_RESULT:" in e), "")
    healthy_line = next((e for e in entries if "HEALTHY_RESULT:" in e), "")
    sessions = session_sequence(body)
    header = (
        "Qafloor step 2: one real Northflank sandbox answers the test file via CLI\n"
        f"commit {COMMIT} model {MODEL} tenant {TENANT}\n"
        f"service {record.service_id} birth {record.birth_seconds}s\n"
        "The sandbox built the five-agent team with the real model and ran the worker\n"
        "on the stressed book and the healthy book. Raw sandbox log follows.\n"
        "================================================================================\n"
    )
    verify = (
        "\n================ VERIFICATION (parsed from the same log) ================\n"
        f"stressed line: {stressed_line[:400]}\n"
        f"healthy line: {healthy_line[:400]}\n"
        f"sessions in log order: {json.dumps(sessions)}\n"
    )
    proof.write_text(header + raw + verify, encoding="utf-8")
    print("wrote", proof, "bytes", proof.stat().st_size)
    print(stressed_line[:600])
    print(healthy_line[:600])
    print("sessions:", sessions)
    return 0 if "STRESSED_RESULT:" in raw and "HEALTHY_RESULT:" in raw else 1


if __name__ == "__main__":
    raise SystemExit(main())