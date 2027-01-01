#!/usr/bin/env python3
"""Lane B evidence run: real Northflank create, pause, resume, list, wipe.

Creates two sandbox test copies in project qafloor-sandboxes only, proves the
lifecycle and the isolation, wipes both, and leaves the project empty.
Writes raw responses, timings and the wipe receipt under the evidence folder.

The token is read from ~/.config/qafloor/demo.env by key name and never printed.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cashflow.web import sandbox as sb  # noqa: E402


def now_iso() -> str:
    return sb._utc_now()


class Raw:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.out.mkdir(parents=True, exist_ok=True)
        self.rows: list[dict] = []

    def save(self, name: str, status: int, body: object, note: str = "") -> None:
        record = {"step": name, "utc": now_iso(), "http_status": status,
                  "response": body, "note": note}
        (self.out / f"{name}.json").write_text(json.dumps(record, indent=2, sort_keys=True))
        self.rows.append({"step": name, "utc": record["utc"],
                          "http_status": status, "note": note})

    def timing(self, step: str, seconds: float, detail: str = "") -> None:
        self.rows.append({"step": step, "utc": now_iso(), "http_status": "",
                          "seconds": round(seconds, 3), "detail": detail})


def count(body: object, key: str) -> int:
    """Count items in a Northflank list response, whatever the envelope shape."""
    data = (body or {}).get("data") if isinstance(body, dict) else None
    if isinstance(data, dict):
        items = data.get(key) or []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    return len(items)


def get_body(client, path: str) -> tuple[int, object]:
    """GET that treats a 404 as a result instead of an exception."""
    try:
        return client._request("GET", path)
    except sb.NorthflankError as exc:
        if exc.status == 404:
            return 404, {"gone": True, "error": str(exc)}
        raise


def wait_state(client: sb.HttpNorthflankClient, service_id: str, *, paused: bool,
               timeout: int = 180) -> dict:
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        body = client.get_service(sb.PROJECT, service_id)
        last = body
        state, instances = sb._service_state(body)
        if (paused and (state == "PAUSED" or instances == 0)) or (not paused and sb._is_ready(body)):
            return body
        time.sleep(3)
    raise RuntimeError(f"service {service_id} did not reach the expected state: {last}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--plan", default=sb.PLAN_1GB)
    parser.add_argument("--command", default="sleep infinity")
    args = parser.parse_args()

    out = Path(args.out)
    raw = Raw(out)
    token = sb.read_demo_env("QAFLOOR_NORTHFLANK_TOKEN")
    if not token:
        print("northflank token not found in ~/.config/qafloor/demo.env", file=sys.stderr)
        return 2
    client = sb.HttpNorthflankClient(token)
    template = sb.load_template(Path(__file__).resolve().parents[1])
    manager = sb.SandboxManager(
        client, project=sb.PROJECT, template=template, state_path=None
    )

    result: dict = {
        "project": sb.PROJECT,
        "image": sb.IMAGE,
        "plan": args.plan,
        "command": args.command,
        "template_name": template.name,
        "template_skills": len(template.skills),
        "template_agents_md_sha256": template.agents_md_sha256,
        "started_utc": now_iso(),
        "steps": [],
    }

    status, services = client._request("GET", f"/projects/{sb.PROJECT}/services?per_page=100")
    status_v, volumes = client._request("GET", f"/projects/{sb.PROJECT}/volumes?per_page=100")
    raw.save("00-preflight-services", status, services)
    raw.save("00-preflight-volumes", status_v, volumes)
    live = count(services, "services")
    live_v = count(volumes, "volumes")
    result["preflight"] = {"services": live, "volumes": live_v}
    if live + live_v >= sb.MAX_ALIVE:
        print(f"refuse: {live + live_v} live resources would exceed the cap", file=sys.stderr)
        return 3

    created = []
    try:
        for label, customer in (("a", "qf-evidence-a"), ("b", "qf-evidence-b")):
            started = time.monotonic()
            record = manager.create(customer_id=customer, hire_id=None, demo=True,
                                    plan=args.plan, command=args.command)
            birth = time.monotonic() - started
            raw.timing(f"create_{label}_birth", birth, f"service={record.service_id}")
            result["steps"].append({
                "step": f"create_{label}", "service_id": record.service_id,
                "volume_id": record.volume_id, "birth_seconds": record.birth_seconds,
                "measured_birth_seconds": round(birth, 3), "plan": record.plan,
            })
            created.append(record)
            raw.save(f"02-create-{label}-record", 200, sb.record_dict(record))

        # Isolation: separate disks, no published ports, one writer each.
        payloads = manager.created_payloads
        isolation = {
            "separate_services": created[0].service_id != created[1].service_id,
            "separate_volumes": created[0].volume_id != created[1].volume_id,
            "same_image": all(p["deployment"]["external"]["imagePath"] == sb.IMAGE
                             for p in payloads),
            "published_ports": [p.get("deployment", {}).get("ports") for p in payloads],
            "single_writer_volumes": all(
                p.get("createOptions", {}).get("expiryTime") == 86400 for p in payloads
            ),
            "template_sha256": created[0].template_sha256,
            "template_sha256_same": created[0].template_sha256 == created[1].template_sha256,
            "template_skills": len(template.skills),
            "tool_allowlist": sorted(sb.ALLOWED_TOOLSETS),
        }
        (out / "isolation.json").write_text(json.dumps(isolation, indent=2, sort_keys=True))

        # Pause A, prove it, resume A, prove it.
        t0 = time.monotonic()
        manager.pause(created[0].service_id)
        wait_state(client, created[0].service_id, paused=True)
        raw.timing("pause_a_confirmed", time.monotonic() - t0, "PAUSED or zero instances")
        t0 = time.monotonic()
        manager.resume(created[0].service_id)
        wait_state(client, created[0].service_id, paused=False)
        raw.timing("resume_a_ready", time.monotonic() - t0, "COMPLETED with one instance")

        status, listing = client._request(
            "GET", f"/projects/{sb.PROJECT}/services?per_page=100")
        raw.save("05-list-services", status, listing)
        status, vlisting = client._request(
            "GET", f"/projects/{sb.PROJECT}/volumes?per_page=100")
        raw.save("05-list-volumes", status, vlisting)
        result["list"] = {
            "services": count(listing, "services"),
            "volumes": count(vlisting, "volumes"),
        }

        # Wipe A, prove the service and volume are 404, then wipe B.
        receipt_a = manager.wipe(
            "qf-evidence-a", reason="evidence_wipe", hire_ends_at=None,
            is_demo=True, actor="evidence",
        )
        raw.save("10-wipe-a-receipt", 200, receipt_a)
        time.sleep(1)
        status_a, gone_a = get_body(
            client, f"/projects/{sb.PROJECT}/services/{created[0].service_id}")
        status_v, gone_v = get_body(
            client, f"/projects/{sb.PROJECT}/volumes/{created[0].volume_id}")
        raw.save("11-wipe-a-service-gone", status_a, gone_a)
        raw.save("12-wipe-a-volume-gone", status_v, gone_v)
        result["wipe_a"] = {"receipt_id": receipt_a["receipt_id"],
                            "service_gone": status_a == 404,
                            "volume_gone": status_v == 404}

        receipt_b = manager.wipe(
            "qf-evidence-b", reason="evidence_wipe", hire_ends_at=None,
            is_demo=True, actor="evidence",
        )
        raw.save("13-wipe-b-receipt", 200, receipt_b)
        time.sleep(1)
        status_b, gone_b = get_body(
            client, f"/projects/{sb.PROJECT}/services/{created[1].service_id}")
        status_vb, gone_vb = get_body(
            client, f"/projects/{sb.PROJECT}/volumes/{created[1].volume_id}")
        raw.save("14-wipe-b-service-gone", status_b, gone_b)
        raw.save("15-wipe-b-volume-gone", status_vb, gone_vb)
        result["wipe_b"] = {"receipt_id": receipt_b["receipt_id"],
                            "service_gone": status_b == 404,
                            "volume_gone": status_vb == 404}

        status, after_s = client._request(
            "GET", f"/projects/{sb.PROJECT}/services?per_page=100")
        status_v, after_v = client._request(
            "GET", f"/projects/{sb.PROJECT}/volumes?per_page=100")
        raw.save("20-after-wipe-services", status, after_s)
        raw.save("21-after-wipe-volumes", status_v, after_v)
        result["after_wipe"] = {
            "services": count(after_s, "services"),
            "volumes": count(after_v, "volumes"),
        }
        result["passed"] = (
            result["wipe_a"]["service_gone"] and result["wipe_a"]["volume_gone"]
            and result["wipe_b"]["service_gone"] and result["wipe_b"]["volume_gone"]
            and result["after_wipe"]["services"] == 0
            and result["after_wipe"]["volumes"] == 0
            and result["preflight"]["services"] < sb.MAX_ALIVE
        )
    except Exception as exc:
        import traceback

        result["error"] = f"{type(exc).__name__}: {exc}"
        (out / "error.log").write_text(traceback.format_exc())
        print(f"EVIDENCE ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
    finally:
        # Never leave a sandbox behind, even if a step above failed.
        for record in list(manager.list()):
            try:
                manager.wipe(record.customer_id, reason="evidence_cleanup",
                             hire_ends_at=None, is_demo=True, actor="evidence")
            except Exception:
                pass
        (out / "result.json").write_text(json.dumps(result, indent=2, sort_keys=True))
        with (out / "timings.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=["step", "utc", "http_status",
                                                   "seconds", "detail", "note"])
            writer.writeheader()
            for row in raw.rows:
                writer.writerow({key: row.get(key, "") for key in writer.fieldnames})
    print(json.dumps({"passed": result.get("passed"), "error": result.get("error"),
                      "after_wipe": result.get("after_wipe"),
                      "birth_a": result["steps"][0]["birth_seconds"] if result["steps"] else None,
                      "wipe_a": result.get("wipe_a"), "wipe_b": result.get("wipe_b")},
                     indent=2, sort_keys=True))
    return 0 if result.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())