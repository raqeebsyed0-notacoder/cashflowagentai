"""Defect pins owned by L7 (later wave) — marker-free characterizations.

Convention C4: DEF-2/5/7/8 → L7. These are characterization pins: each test
asserts the CURRENT (defective) behavior so it passes while the defect
exists and fails loudly when a future fix lands (then the pin is consciously
updated). A strict xfail left in place by a fix lane flips to a failure and
breaks C2, so these use marker-free characterization instead.

WHEN DEFECTS ARE PRESENT: tests pass (they pin the defective behavior)
WHEN DEFECTS ARE FIXED: tests fail loudly → the pin must be consciously updated
"""
import pytest


def test_def_2_restart_after_saved_decision():
    """DEF-2: Approval screen cannot restart after any saved decision.

    DEF-2 characterization: update when DEF-2 is fixed.

    Current defective behavior: _restore_saved_decision sets invoice.status
    to APPROVED on a fresh, un-ingested invoice; then _ensure_base_state runs
    the full ingest → risk_score → … sequence against it, causing
    InvariantError: illegal transition APPROVED -> RISK_SCORED at startup.
    """
    from cashflow import CashFlowEngine, sample_invoice
    from cashflow.models import Status

    e2 = CashFlowEngine()
    inv2 = sample_invoice()
    e2.ingest(inv2)

    # Simulate the _restore_saved_decision behaviour: set status to APPROVED
    # and approved_by from a saved decision (as the app does on restart).
    inv2.status = Status.APPROVED
    inv2.approved_by = "manager-1"

    # Current defective behavior: risk_score raises InvariantError because
    # the invoice is already APPROVED (illegal transition APPROVED -> RISK_SCORED).
    with pytest.raises(Exception) as exc_info:
        e2.risk_score(inv2)
    assert "illegal transition" in str(exc_info.value).lower() or "APPROVED" in str(exc_info.value), \
        "DEF-2: restart after saved decision should raise InvariantError on APPROVED invoice"


def test_def_5_action_url_never_substituted():
    """DEF-5: The approval form action URL is never substituted.

    DEF-5 characterization: update when DEF-5 is fixed.

    Current defective behavior: render_template substitutes INVOICE_ID before
    DECISION_BODY is injected, so @INVOICE_ID@ survives into the form action
    URL. A browser therefore posts to /approval/@INVOICE_ID@.
    """
    from cashflow.web.app import render_template, DECISION_FORM_HTML

    ctx = {
        "APP_TITLE": "test",
        "INVOICE_ID": "TEST-INVOICE-001",
        "SUPPLIER": "test-supplier",
        "CLIENT": "test-client",
        "CURRENCY": "SAR",
        "AMOUNT": "50,000.00 SAR",
        "DUE_DATE": "2026-12-01",
        "DAYS_OVERDUE": "5",
        "DISCOUNT_RATE": "10.0%",
        "DISCOUNT_AMOUNT": "5,000.00 SAR",
        "NET_AMOUNT": "45,000.00 SAR",
        "DRAFT": "<ol class='draft-list'><li>test</li></ol>",
        "STATUS": "PENDING_APPROVAL",
        "DECISION": "Pending",
        "DECISION_BY": "—",
        "DECISION_AT": "—",
        "DECISION_BODY": DECISION_FORM_HTML.replace("@BY@", "manager-1"),
        "AUDIT": "<p class='muted'>No decision recorded yet.</p>",
        "SAVED": False,
    }
    body = render_template("approval.html", **ctx)

    # Current defective behavior: @INVOICE_ID@ survives in the form action
    # because render_template processes INVOICE_ID before DECISION_BODY.
    assert "@INVOICE_ID@" in body, "DEF-5: action URL should have proper substitution, not unsubstituted @INVOICE_ID@ placeholder"
