"""Approval-guard regression tests for CashFlowEngine.

Pins (DEF-1/6/11 scope): (a) pay() refuses when approved_by is empty even if status=APPROVED/DISPATCHED;
    (b) failed/invalid approve() leaves approved_by unchanged; (c) cancel(reason="x") stores reason.
"""

import pytest

from cashflow import engine as cf
from cashflow.models import Status, Invoice


def sample_invoice():
    return Invoice(id="inv-001", supplier="Acme", client="Euphoria")


# ---- (a) pay() refuses when approved_by is empty even if status claims APPROVED/DISPATCHED ----

def test_pay_refuses_without_approved_by_after_approve():
    """Pay must reject an invoice that was approved but has empty approved_by."""
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv)  # move through lifecycle to APPROVED
    e.draft(inv)
    e.hold(inv)
    e.approve(inv, by="manager-1")  # this sets approved_by = "manager-1"
    # Now overwrite approved_by to empty to simulate never genuinely approved
    inv.approved_by = ""

    with pytest.raises(cf.PaymentGuardError, match="no approved_by set"):
        e.pay(inv, by="operator-1")
    assert inv.status == Status.APPROVED  # unchanged


def test_pay_refuses_without_approved_by_after_dispatch():
    """Pay must reject an invoice that was dispatched but has empty approved_by."""
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv)
    e.draft(inv)
    e.hold(inv)
    e.approve(inv, by="manager-1")
    e.dispatch(inv, by="dispatcher-1")  # status -> DISPATCHED, approved_by = "manager-1"
    # Now overwrite approved_by to empty
    inv.approved_by = ""

    with pytest.raises(cf.PaymentGuardError, match="no approved_by set"):
        e.pay(inv, by="operator-1")
    assert inv.status == Status.DISPATCHED  # unchanged


# ---- (b) a failed approve() (invalid transition) leaves approved_by unchanged ----

def test_approve_invalid_transition_leaves_approved_by_unchanged():
    """If approve() cannot transition (invalid), approved_by must remain as-is."""
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    # inv.status is INGESTED; approve() calls _transition to APPROVED
    # which is not a valid transition from INGESTED (PENDING_APPROVAL is the successor)
    # _transition will raise InvariantError before setting approved_by

    with pytest.raises(cf.InvariantError, match="illegal transition"):
        e.approve(inv, by="manager-1")
    # approved_by must remain unchanged (still "")
    assert inv.approved_by == ""


# ---- (c) cancel(reason="x") stores "x" into invoice.cancelled_reason ----

def test_cancel_stores_reason_from_approved():
    """Cancel must store the given reason into invoice.cancelled_reason."""
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv)
    e.draft(inv)
    e.hold(inv)
    e.approve(inv, by="manager-1")
    # status is now APPROVED

    e.cancel(inv, reason="customer requested")

    assert inv.cancelled_reason == "customer requested"
    assert inv.status == Status.CANCELLED


def test_cancel_stores_reason_from_dispatched():
    """Cancel must store the given reason when starting from DISPATCHED."""
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv)
    e.draft(inv)
    e.hold(inv)
    e.approve(inv, by="manager-1")
    e.dispatch(inv, by="dispatcher-1")
    # status is now DISPATCHED

    e.cancel(inv, reason="duplicate order")

    assert inv.cancelled_reason == "duplicate order"
    assert inv.status == Status.CANCELLED
