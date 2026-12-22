"""Tests for cashflow.analysis submodules.

Hand-computed expected values against load_sample_dataset(), as_of 2026-10-15, currency SAR.
"""

from copy import deepcopy
from datetime import date

from decimal import Decimal

import pytest

from cashflow.analysis.dataset import load_sample_dataset, validate_sample_labels
from cashflow.analysis.cash_position import (
    cash_position,
    payable_total,
    receivable_total,
    total_cash,
)
from cashflow.analysis.payables import payable_priority, payables_schedule
from cashflow.analysis.cost_margin import margin_report, break_even_revenue
from cashflow.analysis.risk import risk_summary
from cashflow.analysis.forecast import forecast_basis, scenario_forecast, forecast_scenarios


def dataset():
    return load_sample_dataset()


def test_dataset_loads_and_totals():
    d = dataset()
    # sample identity and reference date come from the file, never the clock
    assert d["sample"] is True
    assert d["currency"] == "SAR"
    assert d["as_of"] == "2026-10-15"
    assert len(d["receivables"]) == 4
    assert len(d["payables"]) == 5
    # cash_accounts 250000.00 + 150000.00
    assert total_cash(d) == Decimal("400000.00")
    # receivables total
    assert receivable_total(d) == Decimal("450000.00")
    # payables total
    assert payable_total(d) == Decimal("285000.00")


def test_every_sample_record_is_labelled():
    d = dataset()
    assert validate_sample_labels(d) == []
    # explicit sweep: every record in every collection carries the label pair
    records = (
        [d]
        + d["cash_accounts"]
        + d["receivables"]
        + d["payables"]
        + [d["costs"]]
        + list(d["forecast_assumptions"]["scenarios"].values())
    )
    for record in records:
        assert record["sample"] is True
        assert record["label"].startswith("SAMPLE")


def test_unlabelled_record_is_reported():
    d = deepcopy(dataset())
    # pop 'sample' from receivables[1]
    receivables = d["receivables"]
    receivables[1].pop("sample")
    d["receivables"] = receivables
    assert validate_sample_labels(d) == ["receivables[1]"]


def test_cash_position_30_day_horizon():
    d = dataset()
    cp = cash_position(d, as_of=date(2026, 10, 15), horizon_days=30)
    assert cp.available_cash == Decimal("400000.00")
    assert cp.expected_inflows == Decimal("390000.00")
    assert cp.due_outflows == Decimal("255000.00")
    assert cp.net_position == Decimal("535000.00")
    assert cp.coverage_ratio == Decimal("3.0980")
    assert cp.monthly_operating_outflow == Decimal("265000.00")
    assert cp.months_covered == Decimal("1.5094")


def test_cash_position_10_day_horizon():
    d = dataset()
    cp = cash_position(d, as_of=date(2026, 10, 15), horizon_days=10)
    assert cp.available_cash == Decimal("400000.00")
    # cutoff 2026-10-25: AR-001 180000 + AR-002 120000
    assert cp.expected_inflows == Decimal("300000.00")
    # cutoff 2026-10-25: AP-001 45000 + AP-004 15000
    assert cp.due_outflows == Decimal("60000.00")
    assert cp.net_position == Decimal("640000.00")
    # (400000 + 300000) / 60000 = 11.6667
    assert cp.coverage_ratio == Decimal("11.6667")


def test_cash_position_zero_outflows():
    d = deepcopy(dataset())
    d["payables"] = []
    cp = cash_position(d, as_of=date(2026, 10, 15), horizon_days=30)
    assert cp.available_cash == Decimal("400000.00")
    assert cp.expected_inflows == Decimal("390000.00")
    assert cp.due_outflows == Decimal("0.00")
    assert cp.net_position == Decimal("790000.00")
    # No outflows to cover: the guard returns 0 instead of dividing by zero.
    assert cp.coverage_ratio == Decimal("0")
    assert cp.monthly_operating_outflow == Decimal("265000.00")
    assert cp.months_covered == Decimal("1.5094")


def test_payables_priority_order():
    d = dataset()
    schedule = payables_schedule(d, as_of=date(2026, 10, 15))
    ids = [line.id for line in schedule]
    assert ids == ["AP-001", "AP-004", "AP-002", "AP-003", "AP-005"]
    days = [line.days_until_due for line in schedule]
    assert days == [-14, 3, 13, 21, 66]
    scores = [line.score for line in schedule]
    assert scores == [5, 3, 3, 1, 0]
    levels = [line.level for line in schedule]
    assert levels == ["CRITICAL", "HIGH", "HIGH", "MEDIUM", "LOW"]
    cumul = [line.cumulative_amount for line in schedule]
    assert cumul == [Decimal("45000.00"), Decimal("60000.00"), Decimal("180000.00"), Decimal("255000.00"), Decimal("285000.00")]


def test_payable_priority_unknown_category():
    p = {"id": "AP-X", "supplier": "X", "category": "other", "amount": "1000.00", "due_date": "2026-12-31"}
    result = payable_priority(p, date(2026, 10, 15))
    assert result.category_weight == 0
    assert result.base_score == 0
    assert result.score == 0
    assert result.level == "LOW"


def test_payable_priority_boundary_days():
    as_of = date(2026, 10, 15)
    template = {"id": "AP-B", "supplier": "B", "category": "supplier", "amount": "1000.00"}
    # exactly 7 days: base 2 (due within 7), supplier weight 0 -> score 2, MEDIUM
    seven = payable_priority({**template, "due_date": "2026-10-22"}, as_of)
    assert (seven.base_score, seven.category_weight, seven.score, seven.level) == (2, 0, 2, "MEDIUM")
    # exactly 30 days: base 1 -> score 1, MEDIUM
    thirty = payable_priority({**template, "due_date": "2026-11-14"}, as_of)
    assert (thirty.base_score, thirty.score, thirty.level) == (1, 1, "MEDIUM")
    # 31 days: base 0 -> score 0, LOW
    thirty_one = payable_priority({**template, "due_date": "2026-11-15"}, as_of)
    assert (thirty_one.base_score, thirty_one.score, thirty_one.level) == (0, 0, "LOW")
    # due today: not overdue, base 2
    due_today = payable_priority({**template, "due_date": "2026-10-15"}, as_of)
    assert (due_today.base_score, due_today.score) == (2, 2)


def test_margin_report_figures():
    d = dataset()
    mr = margin_report(d)
    assert mr.gross_margin == Decimal("120000.00")
    assert mr.gross_margin_pct == Decimal("40.00")
    assert mr.operating_profit == Decimal("35000.00")
    assert mr.operating_margin_pct == Decimal("11.67")
    assert mr.break_even_revenue == Decimal("212500.00")
    assert mr.cost_of_sales_share_pct == Decimal("67.92")
    assert mr.operating_expenses_share_pct == Decimal("32.08")


def test_break_even_revenue_raises_on_zero_pct():
    assert break_even_revenue(Decimal("85000"), Decimal("40")) == Decimal("212500.00")
    with pytest.raises(ValueError):
        break_even_revenue(Decimal("85000"), Decimal("0"))


def test_risk_summary_figures():
    d = dataset()
    rs = risk_summary(d, as_of=date(2026, 10, 15))
    codes = [s.code for s in rs.signals]
    assert codes == ["overdue_receivables", "overdue_payables", "customer_concentration", "cash_coverage", "gross_margin"]
    severities = [s.severity for s in rs.signals]
    assert severities == [3, 3, 2, 0, 0]
    measures = [s.measure for s in rs.signals]
    # 0.6667, 0.1125, 0.4000, 3.0980, 40.0000
    assert measures[0] == Decimal("0.6667")
    assert measures[1] == Decimal("0.1125")
    assert measures[2] == Decimal("0.4000")
    assert measures[3] == Decimal("3.0980")
    assert measures[4] == Decimal("40.0000")
    assert rs.total_severity == 8
    assert rs.max_severity == 3
    assert rs.highest_code == "overdue_receivables"
    # evidence tuples
    assert rs.signals[0].evidence_ids == ("AR-001", "AR-002")
    assert rs.signals[1].evidence_ids == ("AP-001",)
    assert rs.signals[2].evidence_ids == ("AR-001",)
    assert rs.signals[3].evidence_ids == ("AP-001", "AP-002", "AP-003", "AP-004")
    assert rs.signals[4].evidence_ids == ("costs",)


def test_risk_guards_on_empty_portfolio():
    from decimal import Decimal
    from copy import deepcopy
    d = deepcopy(dataset())
    d["receivables"] = []
    d["payables"] = []
    rs = risk_summary(d, as_of=date(2026, 10, 15))
    severities = [s.severity for s in rs.signals]
    measures = [s.measure for s in rs.signals]
    # All severities should be 0 when portfolio is empty
    assert all(s == 0 for s in severities), f"severities: {severities}"
    # Portfolio-dependent measures should be 0:
    # overdue_receivables, overdue_payables, customer_concentration
    assert measures[0] == Decimal("0"), f"overdue_receivables measure: {measures[0]}"
    assert measures[1] == Decimal("0"), f"overdue_payables measure: {measures[1]}"
    assert measures[2] == Decimal("0"), f"customer_concentration measure: {measures[2]}"
    # cash_coverage measure should be 0 when no outflows (my fix)
    assert measures[3] == Decimal("0"), f"cash_coverage measure: {measures[3]}"
    # gross_margin measure reflects business profitability, not portfolio size
    assert rs.total_severity == 0
    assert rs.max_severity == 0
    assert rs.highest_code == ""


def test_forecast_scenarios_figures():
    d = dataset()
    fs = forecast_scenarios(d, as_of=date(2026, 10, 15))
    # conservative
    c = fs["conservative"]
    assert c.closing_cash == Decimal("817450.00")
    assert c.minimum_cash == Decimal("400000.00")
    assert [m.net_cash_flow for m in c.monthly] == [Decimal("140000.00"), Decimal("139150.00"), Decimal("138300.00")]
    # expected
    e = fs["expected"]
    assert e.closing_cash == Decimal("911050.00")
    assert e.minimum_cash == Decimal("400000.00")
    assert [m.net_cash_flow for m in e.monthly] == [Decimal("170000.00"), Decimal("170350.00"), Decimal("170700.00")]
    # optimistic
    o = fs["optimistic"]
    assert o.closing_cash == Decimal("953200.00")
    assert o.minimum_cash == Decimal("400000.00")
    assert [m.net_cash_flow for m in o.monthly] == [Decimal("182000.00"), Decimal("184400.00"), Decimal("186800.00")]


def test_forecast_scenarios_ordered_conservative_expected_optimistic():
    d = dataset()
    fs = forecast_scenarios(d, as_of=date(2026, 10, 15))
    assert fs["conservative"].closing_cash < fs["expected"].closing_cash < fs["optimistic"].closing_cash


def test_forecast_basis_inputs():
    basis = forecast_basis(dataset())
    assert basis["opening_cash"] == Decimal("400000.00")
    assert basis["receivables_total"] == Decimal("450000.00")
    assert basis["monthly_revenue"] == Decimal("300000.00")
    # 180000.00 / 300000.00
    assert basis["cogs_ratio"] == Decimal("0.6000")
    assert basis["operating_expenses"] == Decimal("85000.00")
    assert basis["currency"] == "SAR"


def test_forecast_unknown_scenario_raises():
    d = dataset()
    with pytest.raises(ValueError):
        scenario_forecast(d, "invalid")


def test_figures_are_repeatable():
    """Two runs over the same dataset must produce identical figures."""
    first = forecast_scenarios(dataset(), as_of=date(2026, 10, 15))
    second = forecast_scenarios(dataset(), as_of=date(2026, 10, 15))
    for name in ("conservative", "expected", "optimistic"):
        assert first[name].closing_cash == second[name].closing_cash
        assert [m.net_cash_flow for m in first[name].monthly] == [
            m.net_cash_flow for m in second[name].monthly
        ]
    assert cash_position(dataset()).net_position == cash_position(dataset()).net_position


def test_forecast_monthly_commitment():
    d = dataset()
    fs = scenario_forecast(d, "conservative", as_of=date(2026, 10, 15), monthly_commitment=Decimal("50000"))
    assert fs.closing_cash == Decimal("667450.00")
    assert [m.net_cash_flow for m in fs.monthly] == [Decimal("90000.00"), Decimal("89150.00"), Decimal("88300.00")]


def test_computation_path_has_no_llm():
    import pathlib
    analysis_dir = pathlib.Path(__file__).resolve().parents[1] / "src" / "cashflow" / "analysis"
    forbidden = {"openai", "anthropic", "requests", "urllib", "socket", "http://", "https://", "date.today"}
    for py_file in sorted(analysis_dir.glob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        for substr in forbidden:
            assert substr not in text, f"{py_file.name} contains forbidden substring: {substr}"