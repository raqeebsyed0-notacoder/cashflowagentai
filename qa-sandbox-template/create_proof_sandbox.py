#!/usr/bin/env python3
"""Create one real Northflank sandbox and run the test file through its CLI.

The sandbox starts from the pinned Hermes image, clones the public repo at a
fixed commit, builds the five-agent team with the real model, and runs the
worker twice: the stressed book and the healthy book. This script reads the
sandbox logs and writes the raw proof.
"""
from __future__ import annotations

import base64
import json
import os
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

REPO = "raqeebsyed0-notacoder/Qafloor"
COMMIT = os.environ.get("QF_REPO_COMMIT", "3ec5452c4c2277ea1ace7962ddae42d69a8d7772")
MODEL = os.environ.get("QF_MODEL", "deepseek/deepseek-v4.1-flash-1214")
TENANT = os.environ.get("QF_TENANT_ID", "qf-step2-proof")
QUESTION = "Can we afford to expand?"
PROJECT = "qafloor-sandboxes"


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


COMMAND = r"""
set -euo pipefail
cd /app
python3 - <<'PY'
import io, os, pathlib, shutil, tarfile, urllib.request
commit = os.environ["QF_REPO_COMMIT"]
url = f"https://github.com/{REPO}/archive/{commit}.tar.gz"
data = urllib.request.urlopen(url, timeout=180).read()
tarfile.open(fileobj=io.BytesIO(data)).extractall("/tmp/qfrepo")
src = next(p for p in pathlib.Path("/tmp/qfrepo").iterdir() if p.is_dir())
shutil.copytree(src, "/app/qf", dirs_exist_ok=True)
print("repo ready", src)
PY
export HERMES_HOME=/app/team-home
export QAFLOOR_SANDBOX_HOME=/app/team-home
export QAFLOOR_APP_SRC=/app/qf/src
python3 /app/qf/qa-sandbox-template/build_team.py \
  --home /app/team-home \
  --base-url https://openrouter.ai/api/v1 \
  --model "$QF_MODEL" \
  --plugin-source /app/qf/qa-sandbox-template/vendor \
  --app-root /app/qf > /tmp/build.log 2>&1
python3 - <<'PY'
import base64, os, pathlib
pathlib.Path("/tmp/stressed.json").write_bytes(base64.b64decode(os.environ["QF_BOOK_STRESSED_B64"]))
pathlib.Path("/tmp/healthy.json").write_bytes(base64.b64decode(os.environ["QF_BOOK_HEALTHY_B64"]))
PY
python3 /app/qf/qa-sandbox-template/worker_cli.py \
  --book /tmp/stressed.json --question "$QF_QUESTION" \
  --home /app/team-home --tag stressed > /tmp/stressed.log 2>&1
echo "STRESSED_EXIT=$?"
python3 /app/qf/qa-sandbox-template/worker_cli.py \
  --book /tmp/healthy.json --question "$QF_QUESTION" \
  --home /app/team-home --tag healthy > /tmp/healthy.log 2>&1
echo "HEALTHY_EXIT=$?"
echo "STRESSED_RESULT: $(grep -h '^{"status"' /tmp/stressed.log | tail -1)"
echo "HEALTHY_RESULT: $(grep -h '^{"status"' /tmp/healthy.log | tail -1)"
""".strip()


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


def main() -> int:
    nf_token = secrets()["QAFLOOR_NORTHFLANK_TOKEN"]
    key = secrets()["QAFLOOR_DEMO_OPENROUTER_KEY"]
    stressed = Path("/tmp/qfbooks/stressed.json").read_bytes()
    healthy = Path("/tmp/qfbooks/healthy.json").read_bytes()
    client = HttpNorthflankClient(nf_token)
    manager = SandboxManager(client, project=PROJECT, template=template(), max_alive=12)
    env = {
        "OPENROUTER_API_KEY": key,
        "QF_MODEL": MODEL,
        "QF_REPO_COMMIT": COMMIT,
        "QF_TENANT_ID": TENANT,
        "QF_QUESTION": QUESTION,
        "QF_BOOK_STRESSED_B64": base64.b64encode(stressed).decode(),
        "QF_BOOK_HEALTHY_B64": base64.b64encode(healthy).decode(),
    }
    print("creating sandbox ...", flush=True)
    record = manager.create(
        customer_id=TENANT,
        hire_id="hire-step2",
        demo=True,
        plan=PLAN_1GB,
        command=COMMAND,
        env=env,
    )
    print("sandbox", record.service_id, "birth", record.birth_seconds, flush=True)

    deadline = time.time() + 900
    body = ""
    while time.time() < deadline:
        time.sleep(15)
        body = logs(PROJECT, record.service_id)
        if "STRESSED_RESULT:" in body and "HEALTHY_RESULT:" in body:
            break
    proof = Path("/home/euphoria/euphoria-v2/work/ops/qafloor-finish-2027-01-01/evidence/step2-cli-proof.txt")
    proof.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "Qafloor step 2: one real Northflank sandbox answers the test file via CLI\n"
        f"commit {COMMIT} model {MODEL} tenant {TENANT}\n"
        f"service {record.service_id} birth {record.birth_seconds}s\n"
        "The sandbox built the five-agent team with the real model and ran the worker\n"
        "on the stressed book and the healthy book. Raw sandbox log follows.\n"
        "================================================================================\n"
    )
    proof.write_text(header + body, encoding="utf-8")
    print("wrote", proof, "bytes", proof.stat().st_size)
    print(body[-3000:])
    return 0 if "STRESSED_RESULT:" in body and "HEALTHY_RESULT:" in body else 1


if __name__ == "__main__":
    raise SystemExit(main())