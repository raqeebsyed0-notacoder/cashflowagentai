"""Deterministic analysis over the labelled sample financials (L13).

One module per financial area: cash position, payables, cost and margin, risk
signals and the forecasting basis. Every figure is pure Python over
``src/demo/samples/financials/sample_company.json`` with no model call in the
computation path, so a verifier can recompute it independently.
"""

from .cash_position import CashPosition, cash_position, payable_total, receivable_total, total_cash
from .cost_margin import MarginReport, break_even_revenue, margin_report
from .dataset import SAMPLE_FINANCIALS_PATH, as_of_date, load_sample_dataset, load_dataset_file, money, validate_sample_labels
from .forecast import ForecastMonth, ScenarioForecast, forecast_basis, forecast_scenarios, scenario_forecast
from .payables import PayableLine, PayablePriority, days_until_due, payable_priority, payables_schedule
from .risk import RiskSignal, RiskSummary, risk_signals, risk_summary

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
]
