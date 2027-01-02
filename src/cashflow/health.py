"""Health answers: liveness on /health, readiness on /ready.

The hosting platform treats a 503 on /health as "no healthy upstream" and
takes the whole site offline, so /health stays 200 while the process answers.
It carries the full component report in the body: "ok" when the tenant DB,
audit file and expiry sweep are healthy, and "degraded: <component> <reason>"
when one is not.

/ready is the serving probe for monitors and deploys. It returns 200 "ok"
while the portal can serve, which means the tenant DB and the audit file are
usable. The expiry sweep is deliberately not part of it: a sweep that cannot
run is a degradation to report on /health, not a reason to take the site
offline. Restarting the platform cannot install a missing Northflank token,
so failing /ready on a stopped sweep only produces a restart loop.

The reply carries component names and short reason codes only. No tenant data,
no file contents and no paths, so both endpoints stay public and data-free.

The expiry sweep publishes its last tick, last error, deferred count and a
degraded reason through cashflow.expiry_sweep, which the background thread
updates after every pass. /health reports the sweep as ok when it is running,
current and error-free, and as "degraded: sweep <reason>" when it is stopped,
stale, erroring or intentionally off with a reason.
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
    """The sweep state, for /health. Readiness never depends on it."""
    status = sweep_status()
    reason = status.get("degraded_reason")
    if reason:
        # Off on purpose (no sandbox manager, or disabled) or off after a
        # crash. Both are reported, neither is silent.
        return {"ok": False, "reason": f"stopped: {reason}"}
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
    /health uses it, so a stopped sweep shows up as degraded there.
    """
    checks = {
        "tenant_db": _tenant_db_check(),
        "audit": _audit_check(),
        "sweep": _sweep_check(),
    }
    failed = [name for name, check in checks.items() if not check["ok"]]
    return {"ok": not failed, "checks": checks, "failed": failed}


def readiness_report() -> dict[str, Any]:
    """Check what a serving instance must have: the tenant DB and audit.

    The expiry sweep is absent by design. It is optional for serving, and a
    sweep that is stopped, stale or off is a degradation /health reports, not
    a reason to fail readiness and restart a platform that cannot fix it.
    """
    checks = {
        "tenant_db": _tenant_db_check(),
        "audit": _audit_check(),
    }
    failed = [name for name, check in checks.items() if not check["ok"]]
    return {"ok": not failed, "checks": checks, "failed": failed}


def _detail(report: dict[str, Any]) -> str:
    return "; ".join(
        f"{name} {report['checks'][name]['reason']}" for name in report["failed"]
    )


def readiness_response() -> tuple[int, str]:
    """Readiness answer for GET /ready: 200 while the portal serves.

    200 "ok" when the tenant DB and audit file are usable. 503 "unhealthy:
    <component> <reason>" naming every failed serving component otherwise.
    The expiry sweep never gates this; /health carries its state.
    """
    report = readiness_report()
    if report["ok"]:
        return 200, "ok"
    return 503, f"unhealthy: {_detail(report)}"


def liveness_response() -> tuple[int, str]:
    """Liveness answer for GET /health: always 200 while the process answers.

    Body is "ok" when every component is ready and "degraded: <detail>" when
    one is not, with component names and reason codes only. A degraded body
    must never turn the platform probe red, because the platform answers 503
    for the whole site when a probe fails. The sweep is one of those
    components, so a stopped sweep reads "degraded: sweep ...".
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