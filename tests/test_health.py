"""P8: /health is platform liveness and /ready is the readiness probe.

/health must stay 200 while the process answers: the platform treats a 503
there as "no healthy upstream" and takes the whole site offline. These tests
start a real server on a loopback port and check both endpoints. /health
returns 200 "ok" when the tenant DB, audit file and sweep are healthy, and
200 "degraded: <component> <reason>" when one is missing, stopped, stale or
erroring. /ready returns 200 "ok" while the tenant DB and audit are
usable, or 503 naming a failed serving component; the sweep is not part of
it. The reply carries no tenant data.

The sweep is reported on /health, not /ready: a stopped, stale or erroring
sweep keeps /ready at 200 because the portal serves, and shows up in the
/health body as "degraded: sweep ...". Isolation: each test gets a throwaway
tenant DB and audit file under tmp_path and a real sweep thread with a short
interval, stopped in teardown. The suite-wide CASHFLOW_AUDIT_FILE pin in
conftest.py is overridden per test.
"""

from __future__ import annotations

import http.client
import threading
import time

import pytest

import cashflow.web.app as web
from cashflow import expiry_sweep
from cashflow.expiry_sweep import (
    reset_sweep_status,
    start_sweep_thread,
    sweep_status,
)
from cashflow.health import health_report, prepare_storage
from cashflow.tenancy import TenantStore


@pytest.fixture()
def env(tmp_path, monkeypatch, healthy_storage):
    """Healthy storage plus a real server; a test can break one component."""
    web.Handler.session = web.AppraisalSession(tmp_path / "approvals.json")
    server = web.Server(web.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield {
        "port": server.server_address[1],
        "tmp": tmp_path,
        "db": healthy_storage["db"],
        "audit": healthy_storage["audit"],
        "stop": healthy_storage["stop"],
    }
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def request(port: int, method: str = "GET", path: str = "/health"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path)
        response = conn.getresponse()
        body = response.read().decode("utf-8", "replace")
        return response.status, {k.lower(): v for k, v in response.getheaders()}, body
    finally:
        conn.close()


def wait_until(predicate, timeout: float = 3.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_health_ok_when_storage_and_sweep_are_ready(env) -> None:
    status, _headers, body = request(env["port"])
    assert status == 200, body
    assert body.strip() == "ok"
    rstatus, _headers, rbody = request(env["port"], path="/ready")
    assert rstatus == 200, rbody
    assert rbody.strip() == "ok"


def test_health_stays_200_when_a_component_fails(env, monkeypatch) -> None:
    # /health is the platform liveness probe and must never go red, or the
    # platform answers 503 for the whole site; /ready carries the 503.
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(env["tmp"] / "gone.db"))
    status, _headers, body = request(env["port"])
    assert status == 200
    assert body.startswith("degraded: tenant_db missing")
    rstatus, _headers, rbody = request(env["port"], path="/ready")
    assert rstatus == 503
    assert "tenant_db missing" in rbody


def test_health_503_when_tenant_db_missing(env, monkeypatch) -> None:
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(env["tmp"] / "gone.db"))
    status, _headers, body = request(env["port"], path="/ready")
    assert status == 503
    assert "tenant_db missing" in body


def test_health_503_when_audit_missing(env) -> None:
    env["audit"].unlink()
    status, _headers, body = request(env["port"], path="/ready")
    assert status == 503
    assert "audit missing" in body


def test_health_stays_200_when_the_sweep_stops(env) -> None:
    # The sweep is optional for serving. A stopped sweep must not fail
    # /ready, or the platform restarts a process that cannot fix it.
    env["stop"].set()
    assert wait_until(lambda: sweep_status()["running"] is False)
    status, _headers, body = request(env["port"], path="/ready")
    assert status == 200, body
    assert body.strip() == "ok"
    hstatus, _headers, hbody = request(env["port"], path="/health")
    assert hstatus == 200
    assert hbody.startswith("degraded: sweep stopped"), hbody


def test_ready_ok_with_no_sweep_thread_at_all(env) -> None:
    # The regression this protects: before, a sweep that never started made
    # /ready 503 and the platform restarted the container in a loop.
    reset_sweep_status()
    status, _headers, body = request(env["port"], path="/ready")
    assert status == 200, body
    assert body.strip() == "ok"
    hstatus, _headers, hbody = request(env["port"], path="/health")
    assert hstatus == 200
    assert hbody.startswith("degraded: sweep stopped"), hbody


def test_ready_ok_and_health_reports_the_degraded_sweep_reason(env) -> None:
    from cashflow.expiry_sweep import mark_sweep_degraded

    mark_sweep_degraded(
        "Northflank sandbox manager unavailable; no expired hires waiting",
        deferred=0,
    )
    status, _headers, body = request(env["port"], path="/ready")
    assert status == 200, body
    assert body.strip() == "ok"
    hstatus, _headers, hbody = request(env["port"], path="/health")
    assert hstatus == 200
    assert "degraded: sweep stopped: Northflank sandbox manager unavailable" in hbody, hbody


def test_health_stays_200_when_the_sweep_tick_is_stale(env, monkeypatch) -> None:
    # The sweep ticks every 60s; age the last tick past the 2x interval grace
    # without waiting for a tick that never comes. Stale is a degradation,
    # not a readiness failure: /ready stays 200 and /health names it.
    monkeypatch.setitem(expiry_sweep._STATUS, "last_tick", time.time() - 100000)
    status, _headers, body = request(env["port"], path="/ready")
    assert status == 200, body
    assert body.strip() == "ok"
    hstatus, _headers, hbody = request(env["port"], path="/health")
    assert hstatus == 200
    assert "sweep stale" in hbody, hbody


def test_health_stays_200_when_the_last_sweep_tick_errored(env, monkeypatch) -> None:
    monkeypatch.setitem(
        expiry_sweep._STATUS, "last_error", "deletion sweep: RuntimeError: boom"
    )
    status, _headers, body = request(env["port"], path="/ready")
    assert status == 200, body
    assert body.strip() == "ok"
    hstatus, _headers, hbody = request(env["port"], path="/health")
    assert hstatus == 200
    assert "sweep last_tick_error" in hbody, hbody


def test_health_body_carries_no_tenant_data(env) -> None:
    store = TenantStore(env["db"])
    tenant = store.create_tenant("Secret Customer Name", daily_qa_quota=3, ttl_days=30)
    store.close()
    status, _headers, body = request(env["port"])
    assert status == 200
    rstatus, _headers, rbody = request(env["port"], path="/ready")
    assert rstatus == 200
    for text in (body, rbody):
        assert "Secret Customer Name" not in text
        assert str(env["db"]) not in text
        assert "tenants.db" not in text
        assert tenant["id"] not in text


def test_health_head_mirrors_get_and_keeps_content_length(env, monkeypatch) -> None:
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(env["tmp"] / "gone.db"))
    get_status, _headers, get_body = request(env["port"], path="/ready")
    head_status, head_headers, head_body = request(env["port"], method="HEAD", path="/ready")
    assert head_status == get_status == 503
    assert head_body == ""
    assert int(head_headers["content-length"]) == len(get_body.encode("utf-8"))


def test_prepare_storage_creates_missing_files(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "new" / "tenants.db"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "new" / "audit.jsonl"))
    problems = prepare_storage()
    assert problems == []
    assert (tmp_path / "new" / "tenants.db").is_file()
    assert (tmp_path / "new" / "audit.jsonl").is_file()
    report = health_report()
    assert report["checks"]["tenant_db"]["ok"] is True
    assert report["checks"]["audit"]["ok"] is True


def test_health_report_lists_every_failed_component(env, monkeypatch) -> None:
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(env["tmp"] / "gone.db"))
    env["audit"].unlink()
    env["stop"].set()
    assert wait_until(lambda: sweep_status()["running"] is False)
    report = health_report()
    assert report["ok"] is False
    assert set(report["failed"]) == {"tenant_db", "audit", "sweep"}
    assert report["checks"]["tenant_db"]["reason"] == "missing"
    assert report["checks"]["audit"]["reason"] == "missing"
    assert report["checks"]["sweep"]["reason"] == "stopped"


def test_reset_sweep_status_clears_the_sweep_probe(env) -> None:
    env["stop"].set()
    assert wait_until(lambda: sweep_status()["running"] is False)
    reset_sweep_status()
    assert sweep_status()["running"] is False
    status, _headers, body = request(env["port"], path="/ready")
    assert status == 200, body
    assert body.strip() == "ok"
    hstatus, _headers, hbody = request(env["port"], path="/health")
    assert hstatus == 200
    assert "degraded: sweep stopped" in hbody


def _free_port() -> int:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_qafloor_sweep_zero_boots_and_reports_disabled(tmp_path) -> None:
    """The app must boot with QAFLOOR_SWEEP=0 and say why on /health.

    Regression: the disabled path crashed with UnboundLocalError before it
    could mark the status, so the process exited instead of serving. This
    starts the real server the way main does, with a throwaway DB.
    """
    import os
    import signal
    import subprocess
    import sys
    import time
    import urllib.request
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    port = _free_port()
    env = dict(os.environ)
    env.update({
        "PYTHONPATH": str(repo / "src"),
        "QAFLOOR_TENANT_DB": str(tmp_path / "tenants.db"),
        "CASHFLOW_AUDIT_FILE": str(tmp_path / "audit.jsonl"),
        "HOST": "127.0.0.1",
        "PORT": str(port),
        "QAFLOOR_SWEEP": "0",
    })
    env.pop("QAFLOOR_NORTHFLANK_TOKEN", None)
    log = (tmp_path / "server.log").open("w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "cashflow.web.app"],
        env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.time() + 15
        body = ""
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/ready", timeout=2
                ) as response:
                    assert response.status == 200
                    body = response.read().decode()
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise AssertionError(f"server did not answer /ready: {body}")
        assert body.strip() == "ok"
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/health", timeout=3
        ) as response:
            assert response.status == 200
            health = response.read().decode()
        assert health.startswith(
            "degraded: sweep stopped: disabled by QAFLOOR_SWEEP=0"
        ), health
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)
        log.close()