#!/usr/bin/env python3
"""Run the manager locally against the real Northflank API and test the auth and wipe paths.

Creates one throwaway sandbox with a signed request, wipes it with a signed
request, and checks that unsigned calls are refused. Prints pass/fail lines only.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cashflow.manager import signed_headers  # noqa: E402

ENV_FILE = Path("/home/euphoria/.config/qafloor/demo.env")
KEY_FILE = Path("/home/euphoria/.config/qafloor/manager-private.key")
BASE = "http://127.0.0.1:8098"
PROJECT = "qafloor-sandboxes"


def env_map() -> dict[str, str]:
    out = {}
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v.strip().strip('"').strip("'")
    return out


def call(path: str, method: str = "POST", body: bytes = b"", headers: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(BASE + path, method=method, data=body or None)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"_raw": raw[:300]}


def main() -> int:
    secrets = env_map()
    private_b64 = KEY_FILE.read_text().strip()
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_b64))
    env = {
        **os.environ,
        "QF_PROJECT": PROJECT,
        "QAFLOOR_NORTHFLANK_TOKEN": secrets["QAFLOOR_NORTHFLANK_TOKEN"],
        "QF_PRIVATE_KEY": private_b64,
        "QF_PUBLIC_KEY": Path("/home/euphoria/.config/qafloor/manager-public.key").read_text().strip(),
        "QF_PORT": "8098",
        "QF_ADMIN_TOKEN": "test-admin-token",
        "QF_TEMPLATE_MANIFEST": str(Path(__file__).resolve().parents[1] / "qa-sandbox-template/team-manifest.json"),
        "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "cashflow.manager"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        for _ in range(40):
            time.sleep(1)
            try:
                status, _ = call("/health", "GET")
                if status == 200:
                    break
            except Exception:  # noqa: BLE001
                pass
        else:
            print("manager did not start")
            try:
                print(proc.stdout.read()[:2000] if proc.stdout else "")
            except Exception:  # noqa: BLE001
                pass
            return 1

        def signed(path: str, body: dict, bad_key: bool = False) -> tuple[int, dict]:
            raw = json.dumps(body).encode()
            headers = signed_headers(private_key, "POST", path, raw)
            if bad_key:
                headers["X-QF-Signature"] = base64.b64encode(b"bad" * 8).decode()
            return call(path, "POST", raw, headers)

        results = []
        status, body = call("/v1/sandboxes", "POST", b"{}", {})
        results.append(("unsigned create refused", status == 401, status))
        status, body = signed("/v1/sandboxes", {"book_b64": "", "question": "x"}, bad_key=True)
        results.append(("bad signature refused", status == 401, status))
        status, body = signed("/v1/sandboxes", {
            "book_b64": base64.b64encode(b'{"cash_balance":"1000"}').decode(),
            "question": "Can we afford to expand?",
            "customer_id": "qf-auth-test",
        })
        results.append(("signed create works", status == 200, status))
        if status == 200:
            print("create body:", json.dumps(body)[:400])
        service_id = body.get("service_id") if status == 200 else None
        if service_id:
            time.sleep(3)
            status, body = call(f"/v1/sandboxes/{service_id}/wipe", "POST", b"{}", {})
            results.append(("unsigned wipe refused", status == 401, status))
            status, body = signed(f"/v1/sandboxes/{service_id}/wipe", {"is_demo": True})
            if status != 200:
                print("wipe body:", json.dumps(body)[:400])
            results.append(("signed wipe works", status == 200 and body.get("wiped") is True, status))
        status, body = call("/v1/sandboxes/unknown/wipe", "POST", b"{}", {})
        results.append(("unsigned wipe on unknown refused", status == 401, status))
        for name, ok, code in results:
            print(("PASS" if ok else "FAIL"), name, "http", code)
        return 0 if all(ok for _, ok, _ in results) else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())