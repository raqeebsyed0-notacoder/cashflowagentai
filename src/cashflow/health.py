"""Health answers: liveness on /health, readiness on /ready.

The hosting platform treats a 503 on /health as "no healthy upstream" and
takes the whole site offline, so /health stays 200 while the process answers.
It carries the component report in the body: "ok" when the tenant DB, audit
file and expiry sweep are healthy, and "degraded: <component> <reason>" when
one is not.

/ready is the readiness probe for monitors and deploys. It returns 200 "ok"
only when all three components pass, and 503 "unhealthy: <component>
<reason>" naming every failed component otherwise.

The reply carries component names and short reason codes only. No tenant data,
no file contents and no paths, so both endpoints stay public and data-free.

The expiry sweep publishes its last tick and last error through
cashflow.expiry_sweep, which the background thread updates after every pass.
/ready fails when the sweep is not running, has not tick yet, is stale or its
last tick errored, so a sweep that silently stops also fails readiness.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from cashflow.expiry_sweep import sweep_status
from cashflow.paths import audit_path, tenant_db_path

# A sweep tick is allowed to be this stale before /health calls it dead, and
# a sweep that has not ticked yet gets this long to finish its first pass.
STALE_SECONDS = 120.0
MIN_TICK_SECONDS = 1.0


def _tenant_db_check() -> dict[str, Any]:
    """Open the tenant database and read one row from its tenants table."""
    path = tenant_db_path()
    if not path.is_file():
        return {"ok": False, "reason": "missing"}
    try:
        conn = sqlite3.connect(str(path), timeout=2)
        try:
            conn.execute("SELECT 1 FROM tenants LIMIT 1").fetchone()
        finally:
            conn.close()
        return {"ok": True, "reason": "ok"}
    except Exception as exc:  # noqa: BLE001 - any failure means not ready
        return {"ok": False, "reason": type(exc).__name__}


def _audit_check() -> dict[str, Any]:
    """The audit file must exist and end on a complete, parseable record."""
    path = audit_path()
    try:
        if not path.is_file():
            return {"ok": False, "reason": "missing"}
        size = path.stat().st_size
        if size == 0:
            # No event yet: the file is valid and the first append fills it.
            return {"ok": True, "reason": "empty"}
        with path.open("rb") as handle:
            handle.seek(max(0, size - 65536))
            tail = handle.read().decode("utf-8", "replace")
        lines = [line for line in tail.splitlines() if line.strip()]
        if not lines:
            return {"ok": False, "reason": "unreadable"}
        json.loads(lines[-1])
        return {"ok": True, "reason": "ok"}
    except (OSError, ValueError, UnicodeDecodeError):
        return {"ok": False, "reason": "unreadable"}


def _sweep_check() -> dict[str, Any]:
    """The expiry sweep must be running, current and error-free."""
    status = sweep_status()
    if not status.get("running"):
        return {"ok": False, "reason": "stopped"}
    last_tick = status.get("last_tick")
    interval = float(status.get("interval") or 300.0)
    if last_tick is None:
        started = float(status.get("started_at") or time.time())
        if time.time() - started < max(interval * 2, STALE_SECONDS):
            return {"ok": True, "reason": "starting"}
        return {"ok": False, "reason": "not_started"}
    age = time.time() - float(last_tick)
    if age > max(interval * 2, STALE_SECONDS):
        return {"ok": False, "reason": "stale"}
    if status.get("last_error"):
        return {"ok": False, "reason": "last_tick_error"}
    return {"ok": True, "reason": "ok"}


def health_report() -> dict[str, Any]:
    """Check all three components and return the full report.

    The report is internal: it carries booleans and reason codes, never data.
    """
    checks = {
        "tenant_db": _tenant_db_check(),
        "audit": _audit_check(),
        "sweep": _sweep_check(),
    }
    failed = [name for name, check in checks.items() if not check["ok"]]
    return {"ok": not failed, "checks": checks, "failed": failed}


def _detail(report: dict[str, Any]) -> str:
    return "; ".join(
        f"{name} {report['checks'][name]['reason']}" for name in report["failed"]
    )


def health_response() -> tuple[int, str]:
    """Readiness answer for GET /ready: 503 with the failing components.

    Never used as the process liveness probe. The hosting platform probes
    /health; a 503 there takes every route offline with "no healthy upstream",
    so readiness lives on its own path for monitors.
    """
    report = health_report()
    if report["ok"]:
        return 200, "ok"
    return 503, f"unhealthy: {_detail(report)}"


def liveness_response() -> tuple[int, str]:
    """Liveness answer for GET /health: always 200 while the process answers.

    Body is "ok" when every component is ready and "degraded: <detail>" when
    one is not, with component names and reason codes only. A degraded body
    must never turn the platform probe red, because the platform answers 503
    for the whole site when a probe fails.
    """
    report = health_report()
    if report["ok"]:
        return 200, "ok"
    return 200, f"degraded: {_detail(report)}"


def prepare_storage() -> list[str]:
    """Create the tenant database and the audit file when they are missing.

    Called once at startup so a first run does not answer 503 before its
    first write and the sweep starts against an initialised store. Returns a
    list of problems (empty when the storage is usable); the caller logs them
    and /health reports them.
    """
    problems: list[str] = []
    db = tenant_db_path()
    try:
        Path(db).parent.mkdir(parents=True, exist_ok=True)
        if not Path(db).exists():
            from cashflow.tenancy import TenantStore

            store = TenantStore(db)
            store.close()
    except Exception as exc:  # noqa: BLE001
        problems.append(f"tenant_db {type(exc).__name__}: {exc}")
    audit = audit_path()
    try:
        audit.parent.mkdir(parents=True, exist_ok=True)
        if not audit.exists():
            audit.touch()
    except OSError as exc:
        problems.append(f"audit {exc}")
    return problems