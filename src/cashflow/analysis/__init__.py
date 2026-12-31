"""Deterministic analysis over the labelled sample financials (L13).

One module per financial area: cash position, payables, cost and margin, risk
signals and the forecasting basis. Every figure is pure Python over
``src/demo/samples/financials/sample_company.json`` with no model call in the
computation path, so a verifier can recompute it independently.
"""

from .cash_position import CashPosition, cash_position, currency_totals, payable_total, receivable_total, total_cash
from .cost_margin import MarginReport, break_even_revenue, margin_report
from .dataset import (
    CURRENCY_EXPONENTS,
    SAMPLE_FINANCIALS_PATH,
    as_of_date,
    currency_exponent,
    dataset_currencies,
    load_sample_dataset,
    load_dataset_file,
    money,
    quantize_money,
    require_single_currency,
    validate_sample_labels,
)
from .forecast import ForecastMonth, ScenarioForecast, forecast_basis, forecast_scenarios, scenario_forecast
from .payables import PayableLine, PayablePriority, days_until_due, payable_priority, payables_schedule
from .reconciliation import Reconciliation, reconcile
from .risk import RiskSignal, RiskSummary, risk_signals, risk_summary
from .vat import DEFAULT_VAT_RATE, VatBreakdown, vat_breakdown, vat_breakdown_inclusive

__all__ = [
    "CashPosition",
    "cash_position",
    "payable_total",
    "receivable_total",
    "total_cash",
    "MarginReport",
    "break_even_revenue",
    "margin_report",
    "SAMPLE_FINANCIALS_PATH",
    "as_of_date",
    "load_sample_dataset",
    "load_dataset_file",
    "money",
    "validate_sample_labels",
    "ForecastMonth",
    "ScenarioForecast",
    "forecast_basis",
    "forecast_scenarios",
    "scenario_forecast",
    "PayableLine",
    "PayablePriority",
    "days_until_due",
    "payable_priority",
    "payables_schedule",
    "RiskSignal",
    "RiskSummary",
    "risk_signals",
    "risk_summary",
    "CURRENCY_EXPONENTS",
    "currency_exponent",
    "dataset_currencies",
    "quantize_money",
    "require_single_currency",
    "currency_totals",
    "DEFAULT_VAT_RATE",
    "VatBreakdown",
    "vat_breakdown",
    "vat_breakdown_inclusive",
    "Reconciliation",
    "reconcile",
]
