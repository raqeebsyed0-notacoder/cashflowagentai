"""Suite-wide hermeticity for the audit trail.

``CashFlowEngine()`` with no argument resolves its audit file through
``cashflow.audit.default_audit_path()``, whose fallback is the repository's
runtime file ``data/audit.jsonl``.  Many tests build a bare engine, so the
suite would otherwise append into the working tree (and, before L11-R, into
``$HOME``).

This session-scoped autouse fixture pins ``CASHFLOW_AUDIT_FILE`` to a
throwaway directory for the whole run and restores whatever was there before.
``monkeypatch`` cannot be used here: it is function-scoped only.
"""

from __future__ import annotations

import os

import pytest


@pytest.fixture(scope="session", autouse=True)
def _hermetic_audit_file(tmp_path_factory):
    """Point the default audit path at a temp directory for the whole suite."""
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
