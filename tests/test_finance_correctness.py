"""Finance correctness: no mixed-currency sums, per-currency minor units,
VAT as a parameterised display field, and opening-balance reconciliation.

Run with the rest of the suite. These tests use the pure analysis modules,
so they need no server and no network.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from cashflow.analysis.cash_position import cash_position, currency_totals
from cashflow.analysis.dataset import load_sample_dataset, quantize_money
from cashflow.analysis.forecast import (
    forecast_basis,
    forecast_scenarios,
    scenario_forecast,
)
from cashflow.analysis.reconciliation import reconcile
from cashflow.analysis.vat import vat_breakdown, vat_breakdown_inclusive


def dataset(currency="SAR", cash="400000.00", receivables="450000.00",
            payables="285000.00", revenue="300000.00", cogs="180000.00",
            opex="85000.00", months=3):
    """The sample shape with explicit amounts, for focused tests."""
    return {
        "sample": True,
        "label": f"SAMPLE {currency} finance test",
        "currency": currency,
        "as_of": "2026-10-15",
        "cash_accounts": [
            {"id": "CASH-001", "label": "SAMPLE cash", "sample": True,
             "balance": cash},
        ],
        "receivables": [
            {"id": "AR-001", "label": "SAMPLE receivable", "sample": True,
             "amount": receivables, "due_date": "2026-11-01"},
        ],
        "payables": [
            {"id": "AP-001", "label": "SAMPLE payable", "sample": True,
             "amount": payables, "due_date": "2026-11-01"},
        ],
        "costs": {
            "label": "SAMPLE costs", "sample": True,
            "monthly_revenue": revenue,
            "cost_of_sales": cogs,
            "operating_expenses": opex,
        },
        "forecast_assumptions": {
            "label": "SAMPLE assumptions", "sample": True,
            "horizon_months": months,
            "scenarios": {
                name: {
                    "label": f"SAMPLE {name}", "sample": True,
                    "collection_rate": "0.5",
                    "revenue_growth_monthly": "0",
                    "cost_growth_monthly": "0",
                }
                for name in ("conservative", "expected", "optimistic")
            },
        },
    }


def test_currency_totals_group_mixed_currencies_instead_of_summing():
    mixed = dataset(currency="AED", cash="1000.00", receivables="250.00")
    # One record carried in another currency, as an importer would allow.
    mixed["receivables"][0]["currency"] = "USD"

    totals = currency_totals(mixed)
    assert set(totals) == {"AED", "USD"}
    assert totals["AED"]["cash"] == Decimal("1000.00")
    assert totals["AED"]["receivables"] == Decimal("0.00")
    assert totals["USD"]["receivables"] == Decimal("250.00")
    # There is no single blended total anywhere in the result.
    assert all(set(totals[currency]) == {"cash", "receivables", "payables"}
               for currency in totals)


def test_cash_position_refuses_mixed_currencies():
    mixed = dataset(currency="AED", cash="1000.00", receivables="250.00")
    mixed["receivables"][0]["currency"] = "USD"

    with pytest.raises(ValueError, match="mixed currencies refused"):
        cash_position(mixed)
    with pytest.raises(ValueError, match="mixed currencies refused"):
        forecast_basis(mixed)
    with pytest.raises(ValueError, match="mixed currencies refused"):
        scenario_forecast(mixed, "expected")


def test_three_decimal_currency_keeps_third_decimal():
    # KWD has three decimals. A hard-coded 0.01 quantize would drop this.
    kwd = dataset(
        currency="KWD",
        cash="1000.001",
        receivables="500.002",
        payables="0.000",
        revenue="1000.000",
        cogs="400.000",
        opex="200.000",
        months=2,
    )

    basis = forecast_basis(kwd)
    assert basis["opening_cash"] == Decimal("1000.001")
    assert basis["opening_cash"].as_tuple().exponent == -3

    month = scenario_forecast(kwd, "expected").monthly[0]
    # 500.002 * 0.5 / 2 = 125.0005, which at 3 decimals is 125.001.
    assert month.inflow == Decimal("125.001")
    assert month.closing_cash == Decimal("1525.002")
    assert month.closing_cash.as_tuple().exponent == -3

    # The same amount in AED is a 2-decimal currency and rounds to 1.23.
    assert quantize_money("1.234", "KWD") == Decimal("1.234")
    assert quantize_money("1.234", "AED") == Decimal("1.23")


def test_vat_is_a_parameterised_display_field_not_a_cash_change():
    base = forecast_scenarios(load_sample_dataset())
    month = base["expected"].monthly[0]
    assert month.revenue == Decimal("300000.00")
    assert month.vat_on_revenue == Decimal("15000.00")
    assert month.vat_inclusive_revenue == Decimal("315000.00")
    # Net cash flow is unchanged: VAT is a pass-through.
    assert month.net_cash_flow == Decimal("170000.00")
    assert base["expected"].closing_cash == Decimal("911050.00")

    zero = forecast_scenarios(dataset(), vat_rate="0")["expected"].monthly[0]
    assert zero.vat_on_revenue == Decimal("0.00")
    assert zero.vat_inclusive_revenue == zero.revenue


def test_vat_breakdown_net_and_inclusive():
    net = vat_breakdown("1000.00", 5, "AED")
    assert net.net == Decimal("1000.00")
    assert net.rate == Decimal("5")
    assert net.vat == Decimal("50.00")
    assert net.gross == Decimal("1050.00")

    fifteeen = vat_breakdown("1000.00", 15, "AED")
    assert fifteeen.vat == Decimal("150.00")
    assert fifteeen.gross == Decimal("1150.00")

    inclusive = vat_breakdown_inclusive("1050.00", 5, "AED")
    assert inclusive.net == Decimal("1000.00")
    assert inclusive.vat == Decimal("50.00")
    assert inclusive.gross == Decimal("1050.00")

    with pytest.raises(ValueError):
        vat_breakdown("1000.00", -1, "AED")
    with pytest.raises(ValueError):
        vat_breakdown("1000.00", 101, "AED")


def test_vat_keeps_three_decimals_in_kwd():
    breakdown = vat_breakdown("1000.001", 5, "KWD")
    assert breakdown.net == Decimal("1000.001")
    assert breakdown.vat == Decimal("50.000")
    assert breakdown.gross == Decimal("1050.001")
    assert breakdown.gross.as_tuple().exponent == -3


def test_reconciliation_warns_when_opening_plus_movements_do_not_match():
    bad = reconcile("1000", "250", "1200")
    assert bad.balanced is False
    assert bad.difference == Decimal("-50")
    assert bad.warning == (
        "Opening 1000 + movements 250 does not match closing 1200 "
        "(difference -50)."
    )

    good = reconcile("1000", "250", "1250")
    assert good.balanced is True
    assert good.warning == ""


def test_forecast_reconciliation_is_silent_when_it_ties():
    result = forecast_scenarios(dataset())["expected"]
    assert result.warnings == ()
    assert result.opening_cash + sum(
        (month.net_cash_flow for month in result.monthly), Decimal("0")
    ) == result.closing_cash


def test_forecast_warns_when_reconciliation_is_unbalanced(monkeypatch):
    import dataclasses

    import cashflow.analysis.forecast as forecast_module

    real_reconcile = forecast_module.reconcile

    def unbalanced(opening, movements, closing):
        result = real_reconcile(opening, movements, closing)
        return dataclasses.replace(
            result, balanced=False, difference=Decimal("1.00")
        )

    monkeypatch.setattr(forecast_module, "reconcile", unbalanced)
    result = forecast_scenarios(dataset())["expected"]
    assert result.warnings
    assert "does not match" in result.warnings[0]