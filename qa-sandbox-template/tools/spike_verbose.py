#!/usr/bin/env python3
"""Probe the stub and a verbose Hermes one-shot, with a hard bound."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path("/home/euphoria/euphoria-v2/.hermes/profiles/techie-the-full-stack-developer/cache/scratch/qf-spike")
STUB = Path("/home/euphoria/euphoria-v2/work/product/Qafloor/app-worktrees/qf-finish-20270101/qa-sandbox-template/tools/fake_model_stub.py")
HOME = BASE / "home"
PORT = 8767


def main() -> int:
    log = BASE / "log3.jsonl"
    log.write_text("", encoding="utf-8")
    stub = subprocess.Popen(
        [sys.executable, str(STUB), str(BASE / "scenario.json"), str(PORT), str(log)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        time.sleep(1.5)
        print("STUB OUT:", stub.stdout.read() if stub.poll() is not None else "running")
        curl = subprocess.run(
            ["curl", "-sS", "-m", "5", "-X", "POST", f"http://127.0.0.1:{PORT}/v1/chat/completions",
             "-H", "content-type: application/json",
             "-d", json.dumps({"model": "fake-lead", "messages": [{"role": "user", "content": "hi"}]})],
            capture_output=True, text=True, timeout=15,
        )
        print("CURL", curl.returncode, curl.stdout[:800], curl.stderr[:500])
        env = dict(os.environ, HERMES_HOME=str(HOME))
        run = subprocess.run(
            ["hermes", "-p", "spike", "chat", "--oneshot", "-q", "hello there",
             "-m", "fake-lead", "-Q", "--format", "text", "-v"],
            cwd="/tmp", env=env, capture_output=True, text=True, timeout=45,
        )
        print("HERMES EXIT", run.returncode)
        print("STDOUT", run.stdout[-4000:])
        print("STDERR", run.stderr[-4000:])
        print("STUB LOG", log.read_text()[-2000:] if log.exists() else "none")
        return 0
    finally:
        stub.terminate()
        try:
            stub.wait(timeout=5)
        except subprocess.TimeoutExpired:
            stub.kill()


if __name__ == "__main__":
    raise SystemExit(main())