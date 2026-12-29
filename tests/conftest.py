"""Suite-wide hermeticity for the audit trail.

``CashFlowEngine()`` with no argument resolves its audit file through
``cashflow.audit.default_audit_path()``, whose fallback is the repository's
runtime file ``data/audit.jsonl``.  Many tests build a bare engine, so the
suite would otherwise append into the working tree (and, before L11-R, into
``$HOME``).

This session-scoped autouse fixture pins ``CASHFLOW_AUDIT_FILE`` to a
throwaway directory for the whole run and restores whatever was there before.
``monkeypatch`` cannot be used here: it is function-scoped only.

A second session-scoped autouse fixture removes the SMTP variables for the
whole run. A test that wants mail passes an explicit environment mapping (or an
injected fake sender) to the notifier, so no test can send real mail from an
operator's configured server.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

_SMTP_VARS = (
    "QAFLOOR_SMTP_HOST",
    "QAFLOOR_SMTP_PORT",
    "QAFLOOR_SMTP_USER",
    "QAFLOOR_SMTP_PASS",
    "QAFLOOR_SMTP_USERNAME",
    "QAFLOOR_SMTP_PASSWORD",
    "QAFLOOR_MAIL_FROM",
    "QAFLOOR_SMTP_FROM",
    "QAFLOOR_SMTP_TLS",
)


@pytest.fixture(scope="session", autouse=True)
def _hermetic_audit_file(tmp_path_factory):
    """Point the default audit path at a temp directory for the whole run."""
    previous = os.environ.get("CASHFLOW_AUDIT_FILE")
    directory = tmp_path_factory.mktemp("audit-env")
    os.environ["CASHFLOW_AUDIT_FILE"] = str(directory / "audit.jsonl")
    try:
        yield str(directory / "audit.jsonl")
    finally:
        if previous is None:
            os.environ.pop("CASHFLOW_AUDIT_FILE", None)
        else:
            os.environ["CASHFLOW_AUDIT_FILE"] = previous


@pytest.fixture(scope="session", autouse=True)
def _hermetic_smtp_config():
    """Remove the SMTP configuration for the whole run.

    Tests that exercise the sender build a notifier with an explicit mapping or
    an injected fake sender, so the ambient server must not apply.
    """
    saved = {name: os.environ.pop(name) for name in _SMTP_VARS
             if name in os.environ}
    try:
        yield
    finally:
        for name, value in saved.items():
            os.environ[name] = value


@pytest.fixture()
def healthy_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A writable tenant DB, audit file and a running expiry sweep.

    /health is a readiness probe: an instance is healthy only when all three
    are present and the sweep is ticking. Tests that hit /health use this so
    they exercise the healthy path instead of a half-configured one.
    """
    import time

    from cashflow.expiry_sweep import (
        reset_sweep_status,
        start_sweep_thread,
        sweep_status,
    )
    from cashflow.tenancy import TenantStore

    db = tmp_path / "tenants.db"
    audit = tmp_path / "audit.jsonl"
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(db))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(audit))
    monkeypatch.delenv("QAFLOOR_SWEEP", raising=False)
    store = TenantStore(db)
    audit.touch()
    thread, stop = start_sweep_thread(TenantStore(db), interval=60)
    deadline = time.time() + 5
    while time.time() < deadline and sweep_status()["last_tick"] is None:
        time.sleep(0.01)
    try:
        yield {"db": db, "audit": audit, "store": store, "stop": stop,
               "thread": thread}
    finally:
        stop.set()
        thread.join(timeout=5)
        store.close()
        reset_sweep_status()
