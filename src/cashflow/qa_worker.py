"""Qa agent worker.

Forecast and actions come from deterministic Qafloor tools. When
NOUS_PORTAL_API_KEY is configured, Nous Solar reasons over that output,
chooses one listed action and drafts wording. Without a successful model
call Qa uses the deterministic chooser and status says model not connected.
Qa prepares, then stops. Qa cannot approve or simulate before approval.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request


def _post(base_url: str, token: str, action: str, payload: dict, opener=None, run_id: str = "") -> dict:
    request = urllib.request.Request(
        base_url.rstrip("/") + f"/agent/{action}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Qa-Run-Id": run_id},
        method="POST",
    )
    open_url = opener or urllib.request.urlopen
    with open_url(request, timeout=30) as response:
        return json.loads(response.read().decode())


def run_once(base_url: str, token: str, opener=None, model_opener=None) -> dict:
    """One Qa run through the real HTTP bridge. Stops before approval."""
    import uuid
    run_id = "qa-" + uuid.uuid4().hex[:12]
    base = _post(base_url, token, "forecast", {"scenario": "base"}, opener, run_id)
    late = _post(base_url, token, "forecast", {"scenario": "late_30"}, opener, run_id)
    actions = _post(base_url, token, "actions", {}, opener, run_id)
    from cashflow.qa_model import choose_action
    model = choose_action(base, late, actions, opener=model_opener)
    chosen = model["action_id"]
    pack = _post(base_url, token, "prepare",
                 {"action_id": chosen, "qa_model": model}, opener, run_id)
    return {"run_id": run_id, "base": base, "late": late, "actions": actions,
            "model": model, "pack": pack,
            "status": "Prepared, waiting for director"}


def start_background(port: int) -> threading.Thread | None:
    """Start Qa beside the portal on hosted deploys.

    Same service by design: shared state, no second free-tier service, no
    token for Raqeeb to copy. If no agent token is configured, mint an
    ephemeral in-process one; it never leaves the process.
    """
    if os.environ.get("QAFLOOR_QA_WORKER", "1") == "0":
        return None
    if not os.environ.get("CASHFLOW_AGENT_TOKEN"):
        import secrets
        os.environ["CASHFLOW_AGENT_TOKEN"] = secrets.token_urlsafe(32)
    token = os.environ["CASHFLOW_AGENT_TOKEN"]
    interval = max(300, int(os.environ.get("QAFLOOR_QA_INTERVAL_SECONDS", "21600")))

    def loop() -> None:
        time.sleep(2)
        while True:
            try:
                result = run_once(f"http://127.0.0.1:{port}", token)
                print(f"[qa] run pack={result['pack'].get('pack_id')} "
                      f"model_connected={result['model'].get('connected')} "
                      f"status={result['status']}", flush=True)
            except Exception as exc:  # worker failure must not kill portal
                print(f"[qa] run failed {type(exc).__name__}: {exc}", flush=True)
            time.sleep(interval)

    thread = threading.Thread(target=loop, name="qa-worker", daemon=True)
    thread.start()
    return thread


def main() -> None:
    """Standalone worker entry for a second Northflank service if ever used."""
    base_url = os.environ["QAFLOOR_BRIDGE_URL"]
    token = os.environ["CASHFLOW_AGENT_TOKEN"]
    interval = max(300, int(os.environ.get("QAFLOOR_QA_INTERVAL_SECONDS", "21600")))
    while True:
        print(json.dumps(run_once(base_url, token)["pack"], sort_keys=True), flush=True)
        time.sleep(interval)


if __name__ == "__main__":
    main()
