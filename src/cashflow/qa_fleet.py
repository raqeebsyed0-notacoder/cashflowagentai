"""The specialist checks Qa shows behind its answer.

Behind Qa, six specialist lanes each recompute one area of the labelled sample
dataset in pure code, through ``cashflow.verification.recompute``. A reply
carries all six: one figure and a one-line finding per lane.

No figure here comes from a model and no arithmetic is done to build one. Each
figure is a leaf of the recomputation itself, and each finding quotes leaves of
the same block, so a reader can follow every number back to the sample data and
the verification layer can compare it again.

If one lane cannot recompute, that lane is marked stopped and shows no figure.
The reply says so plainly and the other lanes still stand. Nothing here
approves, rejects or sends, and nothing here is real accounts: the dataset is
labelled sample and simulated.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import verification

__all__ = [
    "FleetChecks",
    "SpecialistCheck",
    "specialist_checks",
]

#: Display labels, in the order the six lanes run.
AREA_LABELS = {
    "cash_position": "Cash position",
    "receivables": "Receivables",
    "payables": "Payables",
    "margin": "Margin",
    "risk": "Risk",
    "forecast": "Forecast",
}


@dataclass(frozen=True)
class SpecialistCheck:
    """One specialist lane: its figure, its one-line finding, its status."""

    area: str
    label: str
    figure: str
    finding: str
    status: str  # "ok" or "stopped"
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "area": self.area,
            "label": self.label,
            "figure": self.figure,
            "finding": self.finding,
            "status": self.status,
        }


@dataclass(frozen=True)
class FleetChecks:
    """The six checks behind one Qa answer, plus the sample they rest on."""

    sample_label: str
    checks: tuple[SpecialistCheck, ...]

    @property
    def all_ok(self) -> bool:
        return all(check.ok for check in self.checks)

    @property
    def stopped(self) -> tuple[str, ...]:
        return tuple(check.area for check in self.checks if not check.ok)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_label": self.sample_label,
            "all_ok": self.all_ok,
            "stopped": list(self.stopped),
            "checks": [check.to_dict() for check in self.checks],
        }


def _figure(area: str, report: dict[str, Any]) -> tuple[str, str]:
    """Return (figure, one-line finding) for one recomputed area.

    Both values are leaves of ``report`` or counts over its lines. No arithmetic
    is applied to a figure: the caller renders exactly what the code produced.
    """
    if area == "cash_position":
        return (
            str(report["net_position"]),
            f"{report['available_cash']} available, "
            f"{report['expected_inflows']} expected in and "
            f"{report['due_outflows']} due out inside "
            f"{report['horizon_days']} days.",
        )
    if area == "receivables":
        return (
            str(report["total"]),
            f"{report['overdue_total']} overdue, "
            f"{report['overdue_share']} of the total.",
        )
    if area == "payables":
        lines = report["lines"]
        if not lines:
            raise ValueError("payables schedule is empty, no total to show")
        critical = sum(1 for line in lines if line["level"] == "CRITICAL")
        return (
            str(lines[-1]["cumulative_amount"]),
            f"{len(lines)} lines in the schedule, {critical} at CRITICAL.",
        )
    if area == "margin":
        return (
            str(report["operating_margin_pct"]),
            f"Operating profit {report['operating_profit']} on revenue "
            f"{report['monthly_revenue']}.",
        )
    if area == "risk":
        return (
            str(report["max_severity"]),
            f"Worst signal is {report['highest_code']} at "
            f"{report['max_severity']} of 3; total severity "
            f"{report['total_severity']} across five checks.",
        )
    if area == "forecast":
        expected = report["expected"]
        conservative = report["conservative"]
        return (
            str(expected["minimum_cash"]),
            f"Expected closes at {expected['closing_cash']}; conservative "
            f"closes at {conservative['closing_cash']}.",
        )
    raise ValueError(f"no specialist check for area {area!r}")


def specialist_checks(dataset: dict | None = None) -> FleetChecks:
    """Recompute every area and build the six checks.

    A lane that raises is reported as stopped with an empty figure. The failure
    is carried, never swallowed into a guessed number.
    """
    reports: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    for area in verification.AREAS:
        try:
            reports[area] = verification.recompute(area, dataset)
        except Exception as exc:  # noqa: BLE001 - a lane stop is the result
            errors[area] = f"{type(exc).__name__}: {exc}"

    sample_label = ""
    if reports:
        sample_label = str(next(iter(reports.values())).get("dataset_label", ""))

    checks: list[SpecialistCheck] = []
    for area in verification.AREAS:
        label = AREA_LABELS.get(area, area.replace("_", " ").title())
        if area in errors:
            checks.append(
                SpecialistCheck(
                    area=area,
                    label=label,
                    figure="",
                    finding=f"Not shown: {errors[area]}",
                    status="stopped",
                    error=errors[area],
                )
            )
            continue
        figure, finding = _figure(area, reports[area])
        checks.append(
            SpecialistCheck(
                area=area,
                label=label,
                figure=figure,
                finding=finding,
                status="ok",
            )
        )
    return FleetChecks(sample_label=sample_label, checks=tuple(checks))