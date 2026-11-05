"""CashFlowEngine demo core — in-process invoice lifecycle engine.

Stdlib-only by design (no FastAPI, no DB, no external calls). The demo
drives a sample invoice through INGESTED -> ... -> RECONCILED and enforces
three guards: discount cap, reject-blocks-dispatch, and unpaid-approval.

Public surface: Invoice, Status, compute_dynamic_discount, render_draft,
CashFlowEngine.
"""

from .discount import BASE_RATE, DISCOUNT_CAP, compute_dynamic_discount
from .gulf import render_draft
from .models import Invoice, Status, TRANSITIONS
from .sample import sample_invoice

__all__ = [
    "Invoice",
    "Status",
    "TRANSITIONS",
    "BASE_RATE",
    "DISCOUNT_CAP",
    "compute_dynamic_discount",
    "render_draft",
    "sample_invoice",
    "CashFlowEngine",
]

from .engine import CashFlowEngine, PaymentGuardError  # noqa: E402  (after class defs)
