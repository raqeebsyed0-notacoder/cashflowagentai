"""Reconciliation of an opening balance, movements and a closing balance.

The opening balance is only trustworthy when it ties to the ledger. This
module produces one explicit warning when it does not, so an unexplained
opening never propagates silently into a forecast or a report.

All figures are Decimal; integer fils also work because Decimal accepts int.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

__all__ = ["Reconciliation", "reconcile"]


@dataclass(frozen=True)
class Reconciliation:
    opening: Decimal
    movements: Decimal
    closing: Decimal
    difference: Decimal
    balanced: bool

    @property
    def warning(self) -> str:
        """One line for the report or the UI, empty when balanced."""
        if self.balanced:
            return ""
        return (
            f"Opening {self.opening} + movements {self.movements} does not "
            f"match closing {self.closing} (difference {self.difference})."
        )


def _dec(value, label: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{label} must be a number, got {value!r}") from exc


def reconcile(
    opening,
    movements,
    closing,
) -> Reconciliation:
    """Check opening + movements against closing and return the difference.

    ``movements`` is the net of the ledger (in minus out). A non-zero
    difference is reported, never absorbed.
    """
    opening_dec = _dec(opening, "opening")
    movements_dec = _dec(movements, "movements")
    closing_dec = _dec(closing, "closing")
    difference = closing_dec - (opening_dec + movements_dec)
    return Reconciliation(
        opening=opening_dec,
        movements=movements_dec,
        closing=closing_dec,
        difference=difference,
        balanced=difference == 0,
    )