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


def test_def_1_approval_gate_bypassable():
    """DEF-1: The approval gate is bypassable.

    DEF-1 characterization: update when DEF-1 is fixed.

    Current defective behavior: ingest() does not check the status transition
    guard. A fresh invoice already marked APPROVED is registered without
    rejection — the approval gate is bypassable.
    """
    from cashflow import CashFlowEngine, sample_invoice
    from cashflow.models import Status

    e = CashFlowEngine()
    inv = sample_invoice()
    inv.status = Status.APPROVED

    # Current defective behavior: ingest() does not check the status guard.
    # An invoice already marked APPROVED is registered without rejection.
    e.ingest(inv)
    assert inv in e.invoices.values(), "DEF-1: ingest() should reject APPROVED invoices via approval gate"


def test_def_6_engine_state():
    """DEF-6: Engine state defect affecting engine state management and audit trail consistency.

    DEF-6 characterization: update when DEF-6 is fixed.

    Current defective behavior: dispatch() requires a 'by' argument and
    raises TypeError when it is missing — the engine's state management
    cannot drive the lifecycle end-to-end.
    """
    from cashflow import CashFlowEngine, sample_invoice

    e = CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv)
    e.draft(inv)
    e.hold(inv)
    e.approve(inv, by="manager-1")

    # Current defective behavior: dispatch() requires a 'by' argument and
    # raises TypeError when one is not provided.
    with pytest.raises(TypeError):
        e.dispatch(inv)
