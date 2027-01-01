"""End-to-end demo flow and guards for CashFlowEngine (demo core).

Full run: INGESTED -> RISK_SCORED -> DRAFTED -> PENDING_APPROVAL -> APPROVED
           -> DISPATCHED -> PARTIALLY_PAID -> RECONCILED

Guards (proof the rules hold):
  - discount never exceeds 20% (capped)
  - reject from PENDING_APPROVAL never reaches dispatch
  - pay / reconcile refuse an invoice that is not APPROVED
"""

# Make `import cashflow` resolve when pytest is invoked as `python -m pytest
# repo/tests/test_flow.py` from the repository root (src is not on sys.path
# by default in that invocation).
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import datetime as dt
from decimal import Decimal

import pytest

from cashflow import engine as cf
from cashflow.discount import DISCOUNT_CAP, BASE_RATE, compute_dynamic_discount
from cashflow.models import Status, Invoice
from cashflow.sample import sample_invoice

TODAY = dt.date.today()


@pytest.fixture(scope="module", autouse=True)
def _hermetic_audit_file(tmp_path_factory):
    """Keep every bare ``cf.CashFlowEngine()`` in this module in a temp file."""
    previous = os.environ.get("CASHFLOW_AUDIT_FILE")
    os.environ["CASHFLOW_AUDIT_FILE"] = str(
        tmp_path_factory.mktemp("flow-audit") / "audit.jsonl"
    )
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("CASHFLOW_AUDIT_FILE", None)
        else:
            os.environ["CASHFLOW_AUDIT_FILE"] = previous

# Full flow, quoted as one acceptance run.
_FULL_STATES = [
    Status.INGESTED,
    Status.RISK_SCORED,
    Status.DRAFTED,
    Status.PENDING_APPROVAL,
    Status.APPROVED,
    Status.DISPATCHED,
    Status.PARTIALLY_PAID,
    Status.RECONCILED,
]


@pytest.fixture
def engine_and_invoice():
    """Build the complete demo run and return the engine + invoice."""
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv, today=TODAY)
    e.draft(inv, today=TODAY)
    e.hold(inv)
    e.approve(inv, by="manager-1")
    e.dispatch(inv, by="dispatcher-1")
    e.pay(inv, by="operator-1", amount=inv.net_amount)
    e.reconcile(inv)
    return e, inv


def test_sample_invoice_runs_ingested_to_reconciled(engine_and_invoice):
    e, inv = engine_and_invoice

    assert inv.status == Status.RECONCILED
    # Discount cap demonstration: 2.0 + 200*0.1 = 22.0 -> capped at 20.
    assert inv.discount_rate == Decimal("20")
    assert inv.discount_amount == Decimal("10000")
    assert inv.net_amount == Decimal("40000")
    assert inv.days_overdue == 200
    assert inv.risk_score == 200
    # Gulf Arabic draft keeps the payment placeholder, never a real link.
    assert "{{PAYMENT_LINK}}" in inv.draft_text
    assert "https://" not in inv.draft_text

    states = [a["to"] for a in e.audit]
    assert states == _FULL_STATES
    assert e.invoices[inv.id].status == Status.RECONCILED


def test_discount_caps_at_20():
    base = Decimal("10000")
    res = compute_dynamic_discount("x", base, TODAY - dt.timedelta(days=200))
    assert res.discount_rate == DISCOUNT_CAP
    assert res.discount_amount == base * DISCOUNT_CAP / Decimal("100")
    assert res.net_amount == base - base * DISCOUNT_CAP / Decimal("100")

    # Even further overdue invoices stay capped.
    far = compute_dynamic_discount("y", base, TODAY - dt.timedelta(days=400))
    assert far.discount_rate == DISCOUNT_CAP


def test_discount_base_rate_grows_daily_until_cap():
    # 0 days -> base_rate; 10 days -> 3.0; 30 days -> 5.0 (blueprint formula).
    assert compute_dynamic_discount("a", Decimal("1000"), TODAY, today=TODAY).discount_rate == Decimal("2")
    assert compute_dynamic_discount("b", Decimal("1000"), TODAY - dt.timedelta(days=10), today=TODAY).discount_rate == Decimal("3")
    assert compute_dynamic_discount("c", Decimal("1000"), TODAY - dt.timedelta(days=30), today=TODAY).discount_rate == Decimal("5")


def test_reject_blocks_dispatch():
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv, today=TODAY)
    e.draft(inv, today=TODAY)
    e.hold(inv)
    e.reject(inv, by="manager-2")

    assert inv.status == Status.REJECTED
    assert inv.status != Status.APPROVED
    assert inv.status != Status.DISPATCHED
    assert inv.status != Status.PARTIALLY_PAID
    assert inv.is_terminal()


def test_pay_requires_approval():
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv, today=TODAY)
    e.draft(inv, today=TODAY)
    e.hold(inv)

    with pytest.raises(cf.PaymentGuardError):
        e.pay(inv, by="operator-1")
    assert inv.status == Status.PENDING_APPROVAL  # unchanged
    assert inv.payments == []


def test_pay_without_approval_gated_before_dispatch():
    """Unpaid-approval guard: a non-APPROVED invoice must never be paid."""
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv, today=TODAY)
    e.draft(inv, today=TODAY)
    e.hold(inv)
    e.reject(inv, by="manager-3")

    with pytest.raises(cf.PaymentGuardError):
        e.pay(inv, by="operator-1")
    assert inv.status == Status.REJECTED


def test_draft_holds_payment_placeholder():
    e = cf.CashFlowEngine()
    inv = sample_invoice()
    e.ingest(inv)
    e.risk_score(inv, today=TODAY)
    e.draft(inv, today=TODAY)

    draft = inv.draft_text
    assert "{{PAYMENT_LINK}}" in draft
    # The draft must never fabricate a real payment gateway URL.
    assert "https://" not in draft
    assert "paymob" not in draft.lower()
    assert "stc" not in draft.lower()
    assert "mada" not in draft.lower()


def test_terminal_states_are_reached_only_via_bundle(engine_and_invoice):
    _, inv = engine_and_invoice
    assert inv.is_terminal()
