"""Sample invoice data for the demo core.

All values are invented and marked sample. The demo never references a real
merchant, client, or payment gateway.
"""

from datetime import date, timedelta
from decimal import Decimal

__all__ = ["sample_invoice"]

# Late (overdue) sample invoice designed to hit the discount cap exactly:
# BASE_RATE (2.0) + 200 * 0.1 = 22.0, min(22.0, 20) = 20.0.
_SAMPLE_DUE = date.today() - timedelta(days=200)
_SAMPLE_ID = "CMPD-2026-11-05-0001"


def sample_invoice() -> "Invoice":
    """Return an invented, sample-only invoice (never real merchant data)."""
    from .models import Invoice

    return Invoice(
        id=_SAMPLE_ID,
        supplier="Al Rajhi Supply Co.",
        client="AlMuntaqa Trading",
        currency="SAR",
        base_amount=Decimal("50000"),
        due_date=_SAMPLE_DUE,
    )
