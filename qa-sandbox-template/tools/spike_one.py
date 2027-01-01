#!/usr/bin/env python3
"""Spike: run one real Hermes one-shot against the model stub."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path("/home/euphoria/euphoria-v2/.hermes/profiles/techie-the-full-stack-developer/cache/scratch/qf-spike")
STUB = Path("/home/euphoria/euphoria-v2/work/product/Qafloor/app-worktrees/qf-finish-20270101/qa-sandbox-template/tools/fake_model_stub.py")
HOME = BASE / "home"
PORT = 8766


def wait_port(port: int, timeout: float = 10.0) -> None:
    import socket
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise SystemExit("stub did not start")


def main() -> int:
    log = BASE / "log2.jsonl"
    log.write_text("", encoding="utf-8")
    stub = subprocess.Popen(
        [sys.executable, str(STUB), str(BASE / "scenario.json"), str(PORT), str(log)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        wait_port(PORT)
        env = dict(os.environ, HERMES_HOME=str(HOME))
        run = subprocess.run(
            ["hermes", "-p", "spike", "chat", "--oneshot", "-q", "hello there",
             "-m", "fake-lead", "-Q", "--format", "text"],
            cwd="/tmp", env=env, capture_output=True, text=True, timeout=90,
        )
        print("EXIT", run.returncode)
        print("STDOUT", run.stdout[-3000:])
        print("STDERR", run.stderr[-3000:])
        print("LOG", log.read_text()[-2000:] if log.exists() else "none")
        return run.returncode
    finally:
        stub.terminate()
        try:
            stub.wait(timeout=5)
        except subprocess.TimeoutExpired:
            stub.kill()


if __name__ == "__main__":
    raise SystemExit(main())