"""Apply the expansion plan to the three forecast scenarios, in pure Decimal.

The forecast in ``src/cashflow/analysis/forecast.py` models the business as it
is today. The expansion adds three things on top of that close, month by
month: a one-off launch cost in month one, a fixed monthly total cost from
month one, and revenue that ramps to its full run rate over the ramp months.
Nothing here calls a model, the clock or the network, so the same sample data
always produces the same decision figures.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
SCENARIOS = ("conservative", "expected", "optimistic")
REQUIRED_KINDS = (
    ("one_off_capex", "capex"),
    ("monthly_total_cost", "monthly_cost"),
    ("monthly_revenue_full_ramp", "full_ramp_revenue"),
    ("ramp_months", "ramp_months"),
    ("minimum_cash_policy", "policy_buffer"),
)


def q(value) -> Decimal:
    """Quantize a money or ratio value the way the analysis modules do."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ExpansionPlan:
    """The Director's expansion request, read from labelled sample records."""

    capex: Decimal
    monthly_cost: Decimal
    full_ramp_revenue: Decimal
    ramp_months: int
    policy_buffer: Decimal
    source_ids: dict

    def sources(self, field: str) -> list[str]:
        """The record id the plan field was read from."""
        return [self.source_ids[field]]


def load_plan(request: dict) -> ExpansionPlan:
    """Read and check the expansion plan, refusing an unlabelled record."""
    by_kind = {record.get("kind"): record for record in request.get("records", [])}
    missing = [kind for kind, _ in REQUIRED_KINDS if kind not in by_kind]
    if missing:
        raise ValueError("expansion request is missing: " + ", ".join(missing))
    for kind, field in REQUIRED_KINDS:
        record = by_kind[kind]
        if record.get("sample") is not True or not str(record.get("label", "")).startswith("SAMPLE"):
            raise ValueError(f"expansion record {field} is not labelled sample data")
    ramp = int(by_kind["ramp_months"]["months"])
    if ramp < 1:
        raise ValueError("ramp_months must be at least 1")
    return ExpansionPlan(
        capex=q(by_kind["one_off_capex"]["amount"]),
        monthly_cost=q(by_kind["monthly_total_cost"]["amount"]),
        full_ramp_revenue=q(by_kind["monthly_revenue_full_ramp"]["amount"]),
        ramp_months=ramp,
        policy_buffer=q(by_kind["minimum_cash_policy"]["amount"]),
        source_ids={field: str(by_kind[kind]["id"]) for kind, field in REQUIRED_KINDS},
    )


def ramp_share(month: int, ramp_months: int) -> Decimal:
    """The share of full run rate revenue a month earns while it ramps."""
    reached = min(month, ramp_months)
    return Decimal(reached) / Decimal(ramp_months)


@dataclass(frozen=True)
class ExpansionMonth:
    """One month of the expansion close."""

    month_index: int
    incremental_revenue: Decimal
    incremental_cost: Decimal
    net_cash_flow: Decimal
    closing_cash: Decimal


@dataclass(frozen=True)
class ExpansionScenario:
    """One forecast scenario with the expansion applied."""

    scenario: str
    months: int
    opening_cash: Decimal
    closing_cash: Decimal
    minimum_cash: Decimal
    headroom: Decimal
    verdict: str
    monthly: tuple


def apply_plan(plan: ExpansionPlan, base: dict) -> ExpansionScenario:
    """Add the expansion to one forecast scenario close."""
    opening = q(base["opening_cash"])
    previous = opening
    rows = []
    for row in base["monthly"]:
        index = int(row["month_index"])
        revenue = q(plan.full_ramp_revenue * ramp_share(index, plan.ramp_months))
        cost = q(plan.monthly_cost)
        net = q(Decimal(str(row["net_cash_flow"])) + revenue - cost)
        spend = plan.capex if index == 1 else Decimal("0")
        closing = q(previous + net - spend)
        rows.append(ExpansionMonth(index, revenue, cost, net, closing))
        previous = closing
    minimum = min([opening] + [row.closing_cash for row in rows])
    headroom = q(minimum - plan.policy_buffer)
    verdict = "affordable" if headroom >= 0 else "not_affordable"
    return ExpansionScenario(
        scenario=str(base.get("scenario", "")),
        months=int(base["months"]),
        opening_cash=opening,
        closing_cash=previous,
        minimum_cash=minimum,
        headroom=headroom,
        verdict=verdict,
        monthly=tuple(rows),
    )


def apply_all(plan: ExpansionPlan, base_scenarios: dict) -> dict:
    """Apply the plan to conservative, expected and optimistic."""
    missing = [name for name in SCENARIOS if name not in base_scenarios]
    if missing:
        raise ValueError("forecast scenarios missing: " + ", ".join(missing))
    return {name: apply_plan(plan, base_scenarios[name]) for name in SCENARIOS}


def summarise(scenarios: dict) -> dict:
    """The one line answer: affordable, affordable with conditions, or not."""
    verdicts = {name: scenario.verdict for name, scenario in scenarios.items()}
    tightest = min(scenarios.values(), key=lambda scenario: scenario.headroom)
    if all(verdict == "affordable" for verdict in verdicts.values()):
        verdict = "affordable"
    elif scenarios["expected"].verdict == "affordable":
        verdict = "affordable_with_conditions"
    else:
        verdict = "not_affordable"
    return {
        "verdict": verdict,
        "rule": (
            "affordable only when the lowest opening or closing cash in every "
            "scenario stays at or above the policy buffer; affordable with "
            "conditions when only the conservative scenario falls below it"
        ),
        "tightest_scenario": tightest.scenario,
        "tightest_headroom": str(tightest.headroom),
        "scenario_verdicts": verdicts,
    }
