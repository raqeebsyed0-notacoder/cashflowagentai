"""Defect pins owned by L6 (later wave) — marker-free characterizations.

Convention C4: DEF-1/6/11 → L6. These are characterization pins: each test
asserts the CURRENT (defective) behavior so it passes while the defect
exists and fails loudly when a future fix lands (then the pin is consciously
updated). A strict xfail left in place by a fix lane flips to a failure and
breaks C2, so these use marker-free characterization instead.

WHEN DEFECTS ARE PRESENT: tests pass (they pin the defective behavior)
WHEN DEFECTS ARE FIXED: tests fail loudly → the pin must be consciously updated
"""
import pytest


def test_def_1_approval_gate_not_bypassable():
    """DEF-1: The approval gate is not bypassable.

    DEF-1 characterization: update when DEF-1 is fixed.

    Corrected behavior: ingest() rejects invoices that do not have
    status INGESTED via the approval gate check using _transition.
    """
    from cashflow import CashFlowEngine, sample_invoice
    from cashflow.models import Status, InvariantError

    e = CashFlowEngine()
    inv = sample_invoice()
    inv.status = Status.APPROVED

    # Corrected behavior: ingest() rejects APPROVED invoices via the
    # approval gate check using _transition.
    with pytest.raises(InvariantError):
        e.ingest(inv)


def test_def_6_engine_state():
    """DEF-6: Engine state consistency after approval gate fix.

    DEF-6 characterization: update when DEF-6 is fixed.

    Corrected behavior: after the approval gate fix, dispatching an
    invoice with the required 'by' argument succeeds and drives the
    lifecycle end-to-end without state inconsistencies.
    """
    from cashflow import CashFlowEngine, sample_invoice
    from cashflow.models import Status

    e = CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv)
    e.draft(inv)
    e.hold(inv)
    e.approve(inv, by="manager-1")

    # Corrected behavior: dispatch with 'by' argument succeeds.
    e.dispatch(inv, by="dispatcher-1")
    assert inv.status == Status.DISPATCHED
