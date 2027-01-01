"""The one place a payment company can be plugged in, and the test-mode label.

Nothing in this build moves money. Checkout is clearly labelled test mode and
records a hire as a labelled test/sample: no amount, no gateway and no charge.
The module below is the single place where a real payment provider would be
wired in later: one environment variable, one function, one place in the checkout
page. A payment company is added by setting QAFLOOR_PAYMENT_PROVIDER and adding
its handler to ``handlers``; nothing else in the app changes.

The module is pure: it never contacts a provider and never raises for a missing
configuration, so a checkout can be shown and tested without a gateway.
"""

from __future__ import annotations

import os
from typing import Callable

__all__ = [
    "PAYMENT_PROVIDER_ENV",
    "CHECKOUT_LABEL",
    "TEST_MODE_LABEL",
    "payment_provider",
    "payment_configured",
    "checkout_is_test_mode",
    "handlers",
    "charge_test",
]

#: The only environment variable a payment company plugs into.
PAYMENT_PROVIDER_ENV = "QAFLOOR_PAYMENT_PROVIDER"

#: What the customer sees on the checkout, in plain words.
TEST_MODE_LABEL = "Test mode"

#: The sentence under it, so no one mistakes a test for a real payment.
CHECKOUT_LABEL = (
    "Test mode. No card, no bank and no real payment. Nothing is charged, "
    "no money moves and no payment company is contacted."
)


def payment_provider() -> str:
    """The name of the payment company configured, or "none".

    Read from the environment at call time, so changing it needs no restart
    of the code and no redeploy to test the wiring.
    """
    return (os.environ.get(PAYMENT_PROVIDER_ENV) or "").strip()


def payment_configured() -> bool:
    """True when a payment company is named in the environment."""
    return bool(payment_provider())


def checkout_is_test_mode() -> bool:
    """True unless a provider is explicitly configured for a live charge.

    The default and the tested state is test mode. A real charge needs both a
    named provider and an explicit switch, so a missing value can never turn
    the checkout into a live payment by accident.
    """
    return payment_provider() == "" or os.environ.get(
        "QAFLOOR_PAYMENT_LIVE", "") != "on"


#: The handler a provider would supply. Each takes a reference and returns a
#: receipt dict with no amount and no gateway until a real one is wired.
Handler = Callable[[str], dict]

#: The slots a real provider fills in. Empty in this build on purpose.
handlers: dict[str, Handler] = {}


def charge_test(reference: str) -> dict:
    """Record one labelled test checkout, with no amount and no charge.

    This is the whole of the "payment" in the test checkout: a reference, a
    label and a receipt the customer can see. It never calls a provider.
    """
    if not reference or not str(reference).strip():
        raise ValueError("reference must not be empty")
    return {
        "reference": str(reference).strip(),
        "mode": "test",
        "label": TEST_MODE_LABEL,
        "provider": payment_provider() or "none",
        "amount_aed": None,
        "charged": False,
        "moved_money": False,
    }