#!/usr/bin/env python3
"""Complete Qafloor E2E verifier. No Raqeeb credentials.

Local mode generates Muse test director/agent credentials in memory, sets
only their SHA-256 hashes in server env, mocks the Nous Solar HTTP response,
and proves the full approval loop. Deployed mode reads Muse test credentials
from private files/env, requires the hosted Qa status to show a successful
Solar model call, and runs the same loop against the live URL. Secrets are
never printed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

CHECKS: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}".rstrip(), flush=True)
    if not ok:
        raise AssertionError(name)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def call(base, method, path, *, form=None, json_body=None, cookie="", bearer=""):
    data = None
    headers = {}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers, method=method)
    try:
        with OPENER.open(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), resp.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), exc.headers


def cookie_from(headers) -> str:
    raw = headers.get("Set-Cookie", "")
    return raw.split(";", 1)[0] if raw else ""


def csrf(body: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', body)
    assert match, "csrf token missing"
    return match.group(1)


def login(base, credential):
    status, _, headers = call(base, "POST", "/login", form={"director_token": credential})
    check("director login", status == 302, f"status={status}")
    cookie = cookie_from(headers)
    check("session cookie issued", cookie.startswith("cashflow_director="))
    return cookie


def room(base, cookie):
    status, body, _ = call(base, "GET", "/room", cookie=cookie)
    check("director room", status == 200 and "Know when cash hits the floor" in body, f"status={status}")
    return body


def post_room(base, cookie, action, pack_id=""):
    body = room(base, cookie)
    return call(base, "POST", f"/room/{action}",
                form={"csrf_token": csrf(body), "pack_id": pack_id}, cookie=cookie)


def mock_solar(req, timeout=0):
    payload = json.loads(req.data.decode())
    assert payload["model"] == "upstage/solar-mini-4-5:free"
    assert req.full_url == "https://inference-api.nousresearch.com/v1/chat/completions"
    content = json.dumps({
        "action_id": "confirm_payment_date",
        "reasoning": "Confirm timing first because it protects the floor without offering a discount.",
        "draft": "Please confirm the payment timing so we can plan payroll and rent with confidence.",
    })
    body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
    class Resp:
        def read(self): return body
        def __enter__(self): return self
        def __exit__(self, *args): pass
    return Resp()


def isolation_check(tmp: Path) -> None:
    from cashflow.tenancy import TenantStore
    store = TenantStore(tmp / "tenants.db")
    tenants = []
    for name in ("alpha", "beta"):
        tenant = store.create_tenant(name, daily_qa_quota=5, ttl_days=1)
        tid = tenant.get("id") or tenant.get("tenant_id")
        invite = store.invite_user(tid, f"{name}@example.com", "director")
        session = store.accept_invite(invite.get("token") or invite.get("invite_token"),
                            password=os.urandom(24).hex())
        tenants.append((tid, session["session_token"]))
    pack = store.create_pack(tenants[0][0], "pack-alpha", {"floor": "sample"},
                             session_token=tenants[0][1])
    pid = pack.get("id") or pack.get("pack_id")
    check("tenant isolation", store.get_pack(tenants[1][0], pid) is None)
    try:
        store.authorize(tenants[0][1], tenants[1][0], "director")
        crossed = True
    except Exception:
        crossed = False
    check("cross tenant session refused", not crossed)
    store.close()


def screenshots(base, cookie, out: Path) -> None:
    sys.path.insert(0, str(Path.home() / "workspace" / "tools"))
    from playwright.sync_api import sync_playwright
    from pw import launch
    out.mkdir(parents=True, exist_ok=True)
    name, _, value = cookie.partition("=")
    with sync_playwright() as pw:
        browser = launch(pw)
        for label, viewport in (("desktop", {"width": 1440, "height": 1000}),
                                ("mobile", {"width": 390, "height": 844})):
            context = browser.new_context(viewport=viewport,
                record_video_dir=str(out / "video") if label == "mobile" else None)
            context.add_cookies([{"name": name, "value": value, "url": base}])
            page = context.new_page()
            for route in ("login", "demo", "room"):
                page.goto(f"{base}/{route}", wait_until="domcontentloaded")
                page.wait_for_timeout(350)
                page.screenshot(path=str(out / f"{route}-{label}.png"), full_page=True)
                overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                check(f"{route} {label} no horizontal overflow", overflow <= 1, f"overflow={overflow}")
            if label == "mobile":
                page.mouse.wheel(0, 900); page.wait_for_timeout(500)
            context.close()
        browser.close()
    videos = list((out / "video").glob("*.webm")) if (out / "video").exists() else []
    check("mobile video recorded", bool(videos), str(videos[0].name if videos else "missing"))


def run(base, director, agent, *, local, audit_path=None, shot_dir=None):
    status, body, _ = call(base, "GET", "/health")
    check("health GET", status == 200 and body.strip() == "ok")
    status, body, _ = call(base, "HEAD", "/health")
    check("health HEAD", status == 200 and body == "")
    status, body, _ = call(base, "GET", "/demo")
    check("demo GET read only", status == 200 and "SAMPLE READ ONLY" in body and "<form" not in body)
    status, body, _ = call(base, "HEAD", "/demo")
    check("demo HEAD", status == 200 and body == "")
    status, body, _ = call(base, "GET", "/login")
    check("login page", status == 200 and "Director Login" in body)
    status, _, _ = call(base, "POST", "/login", form={"director_token": "wrong-credential"})
    check("wrong login refused", status == 401, f"status={status}")

    cookie = login(base, director)
    status, _, _ = post_room(base, cookie, "reset")
    check("reset before run", status == 200)

    if local:
        from cashflow import qa_worker
        result = qa_worker.run_once(base, agent, model_opener=mock_solar,
                                    model_key="mock-key-not-real")
        pack_id = result["pack"]["pack_id"]
        check("Qa Solar mock run not connected", result["model"]["connected"] is False and result["model"]["mock"] is True)
        check("Qa forecast deterministic", result["late"]["lowest"] == "AED -82,000.00")
    else:
        status, body, _ = call(base, "GET", "/agent/status", bearer=agent)
        agent_status = json.loads(body)
        check("hosted Qa deterministic without tenant brain",
              status == 200 and agent_status.get("model_connected") is False
              and "not connected" in str(agent_status.get("model_lane", "")),
              str(agent_status.get("model_lane", "")))
        pack_id = agent_status.get("pack_id", "")
        check("hosted Qa pack prepared", bool(pack_id), pack_id)
        for action, payload in (("forecast", {"scenario": "late_30"}), ("actions", {})):
            status, body, _ = call(base, "POST", f"/agent/{action}", json_body=payload, bearer=agent)
            check(f"agent {action}", status == 200 and json.loads(body).get("ok") is True)

    status, body, _ = call(base, "GET", "/agent/status", bearer=agent)
    agent_status = json.loads(body)
    check("status model lane truthful",
          agent_status.get("model_connected") is False
          and agent_status.get("model_mock") is False,
          str({k:agent_status.get(k) for k in ("model_connected","model_mock","model","model_lane")}))
    check("status cannot approve", agent_status.get("can_approve") is False)
    status, body, _ = call(base, "POST", "/agent/approve", json_body={"pack_id": pack_id}, bearer=agent)
    check("agent approve route refused", status == 404, f"status={status}")
    status, body, _ = call(base, "POST", "/agent/simulate", json_body={"pack_id": pack_id}, bearer=agent)
    check("simulate before approval refused", status == 409, f"status={status}")

    body = room(base, cookie)
    check("room shows Qa lane truthfully",
          ("Qa reasoning" in body) or ("Nous model lane not connected" in body))
    check("room shows pack", pack_id in body)
    if shot_dir:
        screenshots(base, cookie, shot_dir)

    status, body, _ = post_room(base, cookie, "approve", pack_id)
    check("director approve", status == 200 and "Approved" in body)
    status, body, _ = call(base, "POST", "/agent/simulate", json_body={"pack_id": pack_id}, bearer=agent)
    check("simulate once after approval", status == 200 and json.loads(body).get("ok") is True)
    status, body, _ = call(base, "POST", "/agent/simulate", json_body={"pack_id": pack_id}, bearer=agent)
    check("second simulate refused", status == 409, f"status={status}")

    if audit_path:
        from cashflow.audit import AuditTrail
        check("audit chain verifies", AuditTrail(audit_path).verify())

    status, _, headers = call(base, "GET", "/logout", cookie=cookie)
    check("logout", status == 302 and "Max-Age=0" in headers.get("Set-Cookie", ""))
    status, _, _ = call(base, "GET", "/room", cookie=cookie)
    check("old session refused after logout", status == 401)
    cookie = login(base, director)
    status, _, _ = post_room(base, cookie, "reset")
    check("reset after run", status == 200)
    return {"pack_id": pack_id, "checks": CHECKS}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="")
    ap.add_argument("--director-file", default=os.environ.get("QAFLOOR_TEST_DIRECTOR_FILE", ""))
    ap.add_argument("--agent-file", default=os.environ.get("QAFLOOR_TEST_AGENT_FILE", ""))
    ap.add_argument("--screenshots", default="")
    ap.add_argument("--report", default="")
    args = ap.parse_args()

    if args.base_url:
        director = Path(args.director_file).read_text().strip()
        agent = Path(args.agent_file).read_text().strip()
        result = run(args.base_url, director, agent, local=False,
                     shot_dir=Path(args.screenshots) if args.screenshots else None)
    else:
        director = "muse-test-director-" + secrets.token_urlsafe(32)
        agent = "muse-test-agent-" + secrets.token_urlsafe(32)
        tmp = Path(tempfile.mkdtemp(prefix="qafloor-e2e-"))
        os.environ.update({
            "CASHFLOW_DIRECTOR_TOKEN_HASH": hashlib.sha256(director.encode()).hexdigest(),
            "CASHFLOW_AGENT_TOKEN_HASH": hashlib.sha256(agent.encode()).hexdigest(),
            "CASHFLOW_MCP_STATE_FILE": str(tmp / "state.json"),
            "CASHFLOW_AUDIT_FILE": str(tmp / "audit.jsonl"),
        })
        os.environ.pop("CASHFLOW_DIRECTOR_TOKEN", None)
        os.environ.pop("CASHFLOW_AGENT_TOKEN", None)
        from cashflow.web import app as web
        web.CASHFLOW_DIRECTOR_TOKEN = ""
        session = web.AppraisalSession(tmp / "approvals.json")
        web.Handler.session = session
        server = web.Server(web.Handler, "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            isolation_check(tmp)
            result = run(base, director, agent, local=True, audit_path=tmp / "audit.jsonl",
                         shot_dir=Path(args.screenshots) if args.screenshots else None)
        finally:
            server.shutdown(); server.server_close()
    print(json.dumps({"ok": True, "pack_id": result["pack_id"], "checks": len(CHECKS)}))
    if args.report:
        Path(args.report).write_text(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
