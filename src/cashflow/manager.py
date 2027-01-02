#!/usr/bin/env python3
"""Qafloor Manager service.

One service in the qafloor-sandboxes project. It holds the Northflank token and
the OpenRouter key as its own secrets, creates and runs sandboxes through the
existing SandboxManager, runs the expiry sweep, and signs every request it sends
to the website with its Ed25519 key.

The website verifies a manager request over method, path, body, time and a
one-time nonce. The manager never prints a secret. The admin API is internal;
the create path is the same SandboxManager.create the service exposes.
"""
from __future__ import annotations

import base64
import json
import os
import secrets as pysecrets
import threading
from datetime import datetime
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cashflow.web.sandbox import (  # noqa: E402
    AGENTS,
    PLAN_1GB,
    PROFILE_TOOLSETS,
    ROLE_SKILLS,
    HttpNorthflankClient,
    SandboxManager,
    SandboxError,
    TemplateManifest,
    ProfileSpec,
)

PROJECT = os.environ.get("QF_PROJECT", "qafloor-sandboxes")
PUBLIC_KEY_PATH = Path(os.environ.get("QF_PUBLIC_KEY", "/app/manager-public-key.pem"))
PRIVATE_KEY_PATH = Path(os.environ.get("QF_PRIVATE_KEY", "/app/manager-private-key.pem"))
IDLE_SECONDS = int(os.environ.get("QF_IDLE_SECONDS", "1200"))
MAX_ALIVE = int(os.environ.get("QF_MAX_ALIVE", "12"))
JUDGE_READY = int(os.environ.get("QF_JUDGE_READY", "2"))


def load_private_key() -> Ed25519PrivateKey:
        env_key = os.environ.get("QF_PRIVATE_KEY")
        if env_key:
            return Ed25519PrivateKey.from_private_bytes(base64.b64decode(env_key.strip()))
        if PRIVATE_KEY_PATH.exists():
            return Ed25519PrivateKey.from_private_bytes(
                base64.b64decode(PRIVATE_KEY_PATH.read_text().strip())
            )
        key = Ed25519PrivateKey.generate()
        PRIVATE_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        PRIVATE_KEY_PATH.write_text(base64.b64encode(key.private_bytes_raw()).decode())
        PRIVATE_KEY_PATH.chmod(0o600)
        return key


def load_public_key() -> Ed25519PublicKey:
    env_key = os.environ.get("QF_PUBLIC_KEY")
    if env_key:
        return Ed25519PublicKey.from_public_bytes(base64.b64decode(env_key.strip()))
    if PUBLIC_KEY_PATH.exists():
        return Ed25519PublicKey.from_public_bytes(
            base64.b64decode(PUBLIC_KEY_PATH.read_text().strip())
        )
    key = load_private_key()
    PUBLIC_KEY_PATH.write_text(base64.b64encode(key.public_key().public_bytes_raw()).decode())
    PUBLIC_KEY_PATH.chmod(0o644)
    return key.public_key()


def signed_headers(private_key: Ed25519PrivateKey, method: str, path: str, body: bytes) -> dict[str, str]:
    """Sign method, path, body, time and a one-time nonce."""
    timestamp = str(int(time.time()))
    nonce = pysecrets.token_hex(16)
    signed = "\n".join([method, path, timestamp, nonce, body.decode("utf-8", "replace")]).encode()
    return {
        "X-QF-Method": method,
        "X-QF-Path": path,
        "X-QF-Timestamp": timestamp,
        "X-QF-Nonce": nonce,
        "X-QF-Signature": base64.b64encode(private_key.sign(signed)).decode(),
    }


def _header(headers: dict[str, str], name: str) -> str:
    if name in headers:
        return headers[name]
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return ""


def verify_headers(private_key_public: Ed25519PublicKey, headers: dict[str, str], body: bytes,
                   seen_nonces: set[str] | None = None) -> tuple[bool, str]:
    timestamp = _header(headers, "X-QF-Timestamp")
    nonce = _header(headers, "X-QF-Nonce")
    signature = _header(headers, "X-QF-Signature")
    if not timestamp or not nonce or not signature:
        return False, "missing signature header"
    try:
        if abs(int(time.time()) - int(timestamp)) > 60:
            return False, "stale timestamp"
    except ValueError:
        return False, "bad timestamp"
    if seen_nonces is not None:
        if nonce in seen_nonces:
            return False, "replayed nonce"
        seen_nonces.add(nonce)
    signed = "\n".join(
        [_header(headers, "X-QF-Method"), _header(headers, "X-QF-Path"), timestamp, nonce,
         body.decode("utf-8", "replace")]
    ).encode()
    try:
        private_key_public.verify(base64.b64decode(signature), signed)
    except Exception:  # noqa: BLE001
        return False, "bad signature"
    return True, ""


def template() -> TemplateManifest:
    manifest = json.loads(Path(os.environ.get("QF_TEMPLATE_MANIFEST", "/app/qa-sandbox-template/team-manifest.json")).read_text())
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


REPO_DEFAULT_COMMIT = "9c881d76ef7f6180dd0dbcfb3692ba0bfcf011a6"


def worker_run_script(book_b64: str, question: str, commit: str = REPO_DEFAULT_COMMIT) -> str:
    """One bash script that builds the team and runs the worker.

    No environment is passed: Northflank ignores the deployment env field, and
    the project secret group injects QAFLOOR_DEMO_OPENROUTER_KEY into every
    service. The book travels base64 inside the script, and every write is
    under /tmp because the image runs as hermes and /app is not writable.
    """
    return f"""set -euo pipefail
export HERMES_HOME=/tmp/qf-home
export QAFLOOR_SANDBOX_HOME=/tmp/qf-home
export QAFLOOR_APP_SRC=/tmp/qf/src
mkdir -p /tmp/qf-home
python3 - <<'PY'
import io, os, pathlib, shutil, tarfile, urllib.request
commit = {commit!r}
url = f"https://github.com/raqeebsyed0-notacoder/cashflowagentai/archive/{{commit}}.tar.gz"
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
import base64, pathlib
pathlib.Path("/tmp/book.json").write_bytes(base64.b64decode({book_b64!r}))
print("book written")
PY
python3 /tmp/qf/qa-sandbox-template/worker_cli.py \\
  --book /tmp/book.json --question "{question}" \\
  --home /tmp/qf-home --tag run > /tmp/run.log 2>&1
echo "RUN_EXIT=$?"
echo "RUN_RESULT: $(grep -h '^{{"status"' /tmp/run.log | tail -1)"
"""


class Manager:
    def __init__(self) -> None:
        self.client = HttpNorthflankClient(os.environ["QAFLOOR_NORTHFLANK_TOKEN"])
        self.sandboxes = SandboxManager(
            self.client,
            project=PROJECT,
            template=template(),
            max_alive=MAX_ALIVE,
            judge_ready=JUDGE_READY,
        )
        self.private_key = load_private_key()
        self.public_key = load_public_key()
        self.seen_nonces: set[str] = set()
        self._stop = threading.Event()
        threading.Thread(target=self._sweep, daemon=True).start()

    def _sweep(self) -> None:
        while not self._stop.wait(60):
            try:
                self._sweep_once()
            except Exception as exc:  # noqa: BLE001
                print(f"sweep error: {type(exc).__name__}", flush=True)

    @staticmethod
    def _age_seconds(record) -> float:
        """Seconds since last use, or since creation when never used.

        SandboxRecord.created_at is an ISO string, so it has to be parsed
        before it can be subtracted from the clock.
        """
        now = time.time()
        stamp = record.last_used_at or record.created_at
        if isinstance(stamp, str):
            try:
                stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
            except ValueError:
                stamp = now
        return max(0.0, now - float(stamp))

    def _sweep_once(self) -> None:
        now = time.time()
        for record in list(self.sandboxes.records()):
            age = self._age_seconds(record)
            if record.demo and age > 86400:
                try:
                    self.sandboxes.wipe(record.service_id)
                except SandboxError:
                    pass
            elif age > IDLE_SECONDS:
                try:
                    self.sandboxes.pause(record.service_id)
                except SandboxError:
                    pass

    def create(self, body: dict[str, Any]) -> dict[str, Any]:
        env = body.get("env") or {}
        record = self.sandboxes.create(
            customer_id=body["customer_id"],
            hire_id=body.get("hire_id"),
            demo=bool(body.get("demo", False)),
            plan=body.get("plan", PLAN_1GB),
            command=body.get("command"),
            env={str(k): str(v) for k, v in env.items()},
        )
        try:
            service = self.client.get_service(PROJECT, record.service_id)
            name = service.get("name") or record.service_id
        except Exception:  # noqa: BLE001
            name = record.service_id
        return {
            "service_id": record.service_id,
            "name": name,
            "service_name": name,
            "volume_id": record.volume_id,
            "customer_id": record.customer_id,
            "plan": record.plan,
            "birth_seconds": record.birth_seconds,
        }

    def wipe(self, service_id: str, hire_ends_at: float | None = None,
             is_demo: bool | None = None) -> dict[str, Any]:
        """Wipe one sandbox. The gate admits an ended hire or a demo/test copy;
        the caller passes hire_ends_at or is_demo so the wipe is never silent
        about why it is allowed.
        """
        record = next((r for r in self.sandboxes.records() if r.service_id == service_id), None)
        if record is None:
            raise SandboxError(f"unknown sandbox {service_id}")
        receipt = self.sandboxes.wipe_sandboxes(
            record.customer_id,
            reason="manager wipe",
            hire_ends_at=hire_ends_at,
            is_demo=record.demo if is_demo is None else is_demo,
            actor="manager",
            sandbox_id=service_id,
        )
        return {"wiped": True, "service_id": service_id, "receipt": receipt}

    def run_command(self, body: dict[str, Any]) -> str:
        """One worker run in a fresh sandbox; the JSONL events are its logs."""
        book_b64 = body["book_b64"]
        script = worker_run_script(
            book_b64,
            body["question"],
            os.environ.get("QF_REPO_COMMIT", REPO_DEFAULT_COMMIT),
        )
        packed = (
            "echo "
            + base64.b64encode(script.encode()).decode()
            + " | base64 -d > /tmp/qf-run.sh && bash /tmp/qf-run.sh"
        )
        command = "/bin/bash -c '" + packed + "'"
        # No env: Northflank drops the deployment env field, and the project
        # secret group qf-secrets injects the OpenRouter key into every service.
        record = self.sandboxes.create(
            customer_id=body.get("customer_id", "qf-run"),
            hire_id=body.get("hire_id"),
            demo=True,
            plan=body.get("plan", PLAN_1GB),
            command=command,
            env={},
        )
        try:
            service = self.client.get_service(PROJECT, record.service_id)
            name = service.get("name") or record.service_id
        except Exception:  # noqa: BLE001
            name = record.service_id
        return {
            "run_id": record.service_id,
            "service_id": record.service_id,
            "name": name,
            "service_name": name,
        }

    def events(self, run_id: str) -> list[dict[str, Any]]:
        raw = self._logs(run_id)
        events: list[dict[str, Any]] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        return events

    def _logs(self, service_id: str) -> str:
        token = os.environ["QAFLOOR_NORTHFLANK_TOKEN"]
        url = f"https://api.northflank.com/v1/projects/{PROJECT}/services/{service_id}/logs"
        req = urllib.request.Request(url, method="GET")
        req.add_header("Authorization", "Bearer " + token)
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.read().decode(errors="replace")

    def list(self) -> list[dict[str, Any]]:
        return [
            {
                "service_id": r.service_id,
                "customer_id": r.customer_id,
                "plan": r.plan,
                "created_at": r.created_at,
            }
            for r in self.sandboxes.records()
        ]


MANAGER: Manager | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = "QafloorManager/1"

    def _send(self, code: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _auth(self, method: str, body: bytes) -> tuple[bool, str]:
        ok, reason = verify_headers(
            MANAGER.public_key,
            {
                "X-QF-Method": method,
                "X-QF-Path": self.path,
                **{k: v for k, v in self.headers.items() if k.lower().startswith("x-qf-")},
            },
            body,
            seen_nonces=MANAGER.seen_nonces,
        )
        if ok:
            return True, ""
        if self.headers.get("X-QF-Admin-Token") == os.environ.get("QF_ADMIN_TOKEN"):
            return True, "admin"
        return False, reason

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"ok": True, "project": PROJECT, "sweep": "running"})
        elif self.path == "/v1/public-key":
            self._send(200, {"public_key_b64": base64.b64encode(
                MANAGER.public_key.public_bytes_raw()).decode()})
        elif self.path == "/v1/sandboxes":
            ok, reason = self._auth("GET", b"")
            if not ok:
                self._send(401, {"error": reason})
                return
            self._send(200, {"sandboxes": MANAGER.list()})
        elif self.path.startswith("/v1/runs/"):
            ok, reason = self._auth("GET", b"")
            if not ok:
                self._send(401, {"error": reason})
                return
            run_id = self.path.split("/")[-1]
            self._send(200, {"run_id": run_id, "events": MANAGER.events(run_id)})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        if self.path == "/v1/sandboxes":
            ok, reason = verify_headers(
                MANAGER.public_key,
                {
                    "X-QF-Method": "POST",
                    "X-QF-Path": self.path,
                    **{k: v for k, v in self.headers.items() if k.lower().startswith("x-qf-")},
                },
                body,
                seen_nonces=MANAGER.seen_nonces,
            )
            # The manager signs its own calls; the admin token is the separate
            # internal guard for calls that do not carry a manager signature.
            if not ok and self.headers.get("X-QF-Admin-Token") != os.environ.get("QF_ADMIN_TOKEN"):
                self._send(401, {"error": reason})
                return
            try:
                self._send(200, MANAGER.create(json.loads(body or b"{}")))
            except SandboxError as exc:
                self._send(409, {"error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                self._send(500, {"error": type(exc).__name__})
        elif self.path.startswith("/v1/sandboxes/") and self.path.endswith("/wipe"):
            ok, reason = self._auth("POST", body)
            if not ok:
                self._send(401, {"error": reason})
                return
            service_id = self.path.split("/")[3]
            payload = json.loads(body or b"{}")
            try:
                self._send(200, MANAGER.wipe(
                    service_id,
                    hire_ends_at=payload.get("hire_ends_at"),
                    is_demo=payload.get("is_demo"),
                ))
            except Exception as exc:  # noqa: BLE001
                self._send(500, {"error": type(exc).__name__, "detail": str(exc)[:400]})
        elif self.path.startswith("/v1/sandboxes/") and self.path.endswith("/runs"):
            ok, reason = self._auth("POST", body)
            if not ok:
                self._send(401, {"error": reason})
                return
            try:
                self._send(200, MANAGER.run_command(json.loads(body or b"{}")))
            except Exception as exc:  # noqa: BLE001
                self._send(500, {"error": type(exc).__name__})
        else:
            self._send(404, {"error": "not found"})

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)


def main() -> int:
    global MANAGER
    MANAGER = Manager()
    port = int(os.environ.get("QF_PORT", "8080"))
    print(f"manager ready on :{port} project {PROJECT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())