"""VAT as a parameterised display field, not a tax determination.

The founder has not ruled the VAT law for this product. The default is the
UAE headline rate of 5 percent, used only so an amount can show a VAT line.
Every function takes the rate as a parameter and the caller decides the rate
and what the amount means (net or gross). Nothing here decides liability.

Amounts are Decimal and quantized to the currency's minor unit, so a KWD
amount keeps three decimals.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .dataset import quantize_money

DEFAULT_VAT_RATE = Decimal("5")
VAT_RATE_NOTE = (
    "Default UAE VAT rate 5 percent. The founder has not ruled the law; "
    "this is a display parameter, not a tax determination."
)

__all__ = [
    "DEFAULT_VAT_RATE",
    "VAT_RATE_NOTE",
    "VatBreakdown",
    "vat_breakdown",
    "vat_breakdown_inclusive",
]


@dataclass(frozen=True)
class VatBreakdown:
    net: Decimal
    rate: Decimal
    vat: Decimal
    gross: Decimal


def _rate(rate) -> Decimal:
    try:
        value = Decimal(str(rate))
    except InvalidOperation as exc:
        raise ValueError(f"VAT rate must be a number, got {rate!r}") from exc
    if value < 0 or value > 100:
        raise ValueError(f"VAT rate must be between 0 and 100, got {value}")
    return value


def vat_breakdown(
    amount,
    rate: Decimal = DEFAULT_VAT_RATE,
    currency: str = "AED",
) -> VatBreakdown:
    """VAT on a net amount: net, rate, VAT and gross.

    ``amount`` is the net figure. The rate is a percentage (5 means 5
    percent). The result is quantized to the currency's minor unit.
    """
    net = quantize_money(amount, currency)
    percent = _rate(rate)
    vat = quantize_money(net * percent / Decimal("100"), currency)
    gross = quantize_money(net + vat, currency)
    return VatBreakdown(net=net, rate=percent, vat=vat, gross=gross)


def vat_breakdown_inclusive(
    gross,
    rate: Decimal = DEFAULT_VAT_RATE,
    currency: str = "AED",
) -> VatBreakdown:
    """Split a VAT-inclusive amount into net, VAT and the gross total.

    Use this when the quoted total already includes VAT. The gross figure is
    kept as given (quantized to the currency); net and VAT are derived so
    net + VAT equals the gross exactly.
    """
    total = quantize_money(gross, currency)
    percent = _rate(rate)
    net = quantize_money(
        total * Decimal("100") / (Decimal("100") + percent), currency
    )
    vat = quantize_money(total - net, currency)
    return VatBreakdown(net=net, rate=percent, vat=vat, gross=total)