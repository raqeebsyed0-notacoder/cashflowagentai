"""Risk signals: five deterministic checks with a 0 to 3 severity each.

Thresholds, all measured over the labelled sample dataset:

* overdue_receivables: overdue share of total receivables; 3 at 0.5 or more,
  2 at 0.3, 1 at 0.1, else 0.
* overdue_payables: overdue payables divided by available cash; 3 at 0.10 or
  more, 2 at 0.05, 1 above 0, else 0.
* customer_concentration: largest receivable share; 2 at 0.4 or more, 1 at
  0.25, else 0.
* cash_coverage: the cash position coverage ratio; 3 below 1.0, 2 below 1.5,
  1 below 2.0, else 0. A coverage of 0 means there are no outflows to cover.
* gross_margin: gross margin percent; 3 below 25, 2 below 30, 1 below 35,
  else 0.

Every signal carries the record ids it was computed from, so a verifier can
follow the figure back to the sample data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from .cash_position import cash_position
from .dataset import as_of_date, money


@dataclass(frozen=True)
class RiskSignal:
    code: str
    severity: int
    measure: Decimal
    note: str
    evidence_ids: tuple[str, ...]


def risk_signals(dataset: dict, as_of: date | None = None) -> list[RiskSignal]:
    """Return five risk signals in fixed order."""
    ref_date = as_of_date(dataset, as_of)
    total_cash_available = sum(money(r["balance"]) for r in dataset["cash_accounts"])

    # 1) overdue_receivables
    overdue_rec = [
        r for r in dataset["receivables"]
        if date.fromisoformat(r["due_date"]) < ref_date
    ]
    rec_total = sum(money(r["amount"]) for r in dataset["receivables"])
    if rec_total == Decimal("0"):
        overdue_measure = Decimal("0")
        overdue_severity = 0
    else:
        overdue_measure = (
            sum(money(r["amount"]) for r in overdue_rec) / rec_total
        ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if overdue_measure >= Decimal("0.5"):
            overdue_severity = 3
        elif overdue_measure >= Decimal("0.3"):
            overdue_severity = 2
        elif overdue_measure >= Decimal("0.1"):
            overdue_severity = 1
        else:
            overdue_severity = 0
    overdue_evidence = tuple(r["id"] for r in overdue_rec)

    # 2) overdue_payables
    overdue_pay = [
        p for p in dataset["payables"]
        if date.fromisoformat(p["due_date"]) < ref_date
    ]
    pay_total = sum(money(p["amount"]) for p in dataset["payables"])
    if pay_total == Decimal("0") or total_cash_available == Decimal("0"):
        payable_measure = Decimal("0")
        payable_severity = 0
    else:
        payable_measure = (
            sum(money(p["amount"]) for p in overdue_pay) / total_cash_available
        ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if payable_measure >= Decimal("0.10"):
            payable_severity = 3
        elif payable_measure >= Decimal("0.05"):
            payable_severity = 2
        elif payable_measure > Decimal("0"):
            payable_severity = 1
        else:
            payable_severity = 0
    payable_evidence = tuple(p["id"] for p in overdue_pay)

    # 3) customer_concentration
    rec_amounts = [(r["id"], money(r["amount"])) for r in dataset["receivables"]]
    if rec_total == Decimal("0"):
        conc_measure = Decimal("0")
        conc_severity = 0
        conc_evidence = ()
    else:
        largest_id, largest_amount = max(rec_amounts, key=lambda x: x[1])
        conc_measure = (largest_amount / rec_total).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        if conc_measure >= Decimal("0.4"):
            conc_severity = 2
        elif conc_measure >= Decimal("0.25"):
            conc_severity = 1
        else:
            conc_severity = 0
        # collect ALL receivables from the client of the largest one
        largest_client = next(
            r["client"] for r in dataset["receivables"] if r["id"] == largest_id
        )
        conc_evidence = tuple(
            r["id"] for r in dataset["receivables"] if r["client"] == largest_client
        )

    # 4) cash_coverage
    cp = cash_position(dataset, as_of=ref_date)
    cov_measure = cp.coverage_ratio
    if cov_measure == Decimal("0"):
        cov_severity = 0
    elif cov_measure < Decimal("1.0"):
        cov_severity = 3
    elif cov_measure < Decimal("1.5"):
        cov_severity = 2
    elif cov_measure < Decimal("2.0"):
        cov_severity = 1
    else:
        cov_severity = 0
    # evidence_ids = ids of payables due within 30 days of as_of
    cutoff = ref_date + timedelta(days=30)
    within_30 = [
        p for p in dataset["payables"]
        if date.fromisoformat(p["due_date"]) <= cutoff
    ]
    cov_evidence = tuple(p["id"] for p in within_30)

    # 5) gross_margin
    monthly_revenue = money(dataset["costs"]["monthly_revenue"])
    cost_of_sales = money(dataset["costs"]["cost_of_sales"])
    if monthly_revenue == Decimal("0"):
        gm_measure = Decimal("0")
        gm_severity = 0
    else:
        gm_measure = ((monthly_revenue - cost_of_sales) / monthly_revenue * 100).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        if gm_measure < Decimal("25"):
            gm_severity = 3
        elif gm_measure < Decimal("30"):
            gm_severity = 2
        elif gm_measure < Decimal("35"):
            gm_severity = 1
        else:
            gm_severity = 0
    gm_evidence = ("costs",)

    return [
        RiskSignal(
            code="overdue_receivables",
            severity=overdue_severity,
            measure=overdue_measure,
            note="",
            evidence_ids=overdue_evidence,
        ),
        RiskSignal(
            code="overdue_payables",
            severity=payable_severity,
            measure=payable_measure,
            note="",
            evidence_ids=payable_evidence,
        ),
        RiskSignal(
            code="customer_concentration",
            severity=conc_severity,
            measure=conc_measure,
            note="",
            evidence_ids=conc_evidence,
        ),
        RiskSignal(
            code="cash_coverage",
            severity=cov_severity,
            measure=cov_measure,
            note="",
            evidence_ids=cov_evidence,
        ),
        RiskSignal(
            code="gross_margin",
            severity=gm_severity,
            measure=gm_measure,
            note="",
            evidence_ids=gm_evidence,
        ),
    ]


@dataclass(frozen=True)
class RiskSummary:
    signals: tuple[RiskSignal, ...]
    max_severity: int
    total_severity: int
    highest_code: str


def risk_summary(dataset: dict, as_of: date | None = None) -> RiskSummary:
    signals = tuple(risk_signals(dataset, as_of=as_of))
    max_sev = max((s.severity for s in signals), default=0)
    total_sev = sum(s.severity for s in signals)
    # highest_code: first signal with max_severity, '' when all zero
    highest = ""
    if max_sev > 0:
        for s in signals:
            if s.severity == max_sev:
                highest = s.code
                break
    return RiskSummary(
        signals=signals,
        max_severity=max_sev,
        total_severity=total_sev,
        highest_code=highest,
    )