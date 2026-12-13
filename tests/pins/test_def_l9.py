"""Defect pins owned by L9 (later wave) — marker-free characterizations.

Convention C4: DEF-4 → L9. This is a characterization pin: it asserts the
CURRENT (defective) behavior so it passes while the defect exists and fails
loudly when a future fix lands (then the pin is consciously updated). A strict
xfail left in place by a fix lane flips to a failure and breaks C2, so this
uses marker-free characterization instead.

WHEN DEFECTS ARE PRESENT: test passes (pins the defective behavior)
WHEN DEFECTS ARE FIXED: test fails loudly → the pin must be consciously updated
"""
import inspect


def test_def_4_approval_guard():
    """DEF-4: The approval guard has a defect — pay() does not verify approved_by.

    DEF-4 characterization: update when DEF-4 is fixed.

    Current defective behavior: pay() checks only invoice.status against
    {APPROVED, DISPATCHED} and does NOT verify approved_by — payments can be
    applied to invoices that were never genuinely approved by a human.
    """
    from cashflow.engine import CashFlowEngine

    # Get the source code of the pay() method
    source = inspect.getsource(CashFlowEngine.pay)

    # Current defective behavior: pay() does NOT verify approved_by.
    # It checks only invoice.status, never approved_by.
    assert "approved_by" not in source, "DEF-4: pay() should verify approved_by, but it only checks status"
