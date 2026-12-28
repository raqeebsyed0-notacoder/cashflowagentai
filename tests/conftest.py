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
