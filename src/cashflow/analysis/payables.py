"""Payables with due dates and a deterministic payment priority.

Rule table, applied to every payable in the dataset:

* base score: 3 when overdue, 2 when due within 7 days, 1 when due within 30
  days, 0 otherwise.
* category weight: payroll 2, rent 2, tax 2, utilities 1, anything else 0.
* level: CRITICAL at score 4 or more, HIGH at 3, MEDIUM at 1 or 2, LOW at 0.

The schedule is ordered by level, then due date, then id, and carries a
running total so a payables specialist can see how far the cash goes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .dataset import money, as_of_date

LEVEL_CRITICAL = 'CRITICAL'
LEVEL_HIGH = 'HIGH'
LEVEL_MEDIUM = 'MEDIUM'
LEVEL_LOW = 'LOW'

CATEGORY_WEIGHTS = {'payroll': 2, 'rent': 2, 'tax': 2, 'utilities': 1}


def days_until_due(due_date: date, as_of: date) -> int:
    return (due_date - as_of).days


LEVEL_RANK = {
    LEVEL_CRITICAL: 0,
    LEVEL_HIGH: 1,
    LEVEL_MEDIUM: 2,
    LEVEL_LOW: 3,
}


@dataclass(frozen=True)
class PayablePriority:
    base_score: int
    category_weight: int
    score: int
    level: str


@dataclass(frozen=True)
class PayableLine:
    id: str
    supplier: str
    category: str
    amount: Decimal
    due_date: date
    days_until_due: int
    base_score: int
    category_weight: int
    score: int
    level: str
    cumulative_amount: Decimal


def payable_priority(payable: dict, as_of: date) -> PayablePriority:
    days = days_until_due(date.fromisoformat(payable['due_date']), as_of)

    if days < 0:
        base_score = 3
    elif days <= 7:
        base_score = 2
    elif days <= 30:
        base_score = 1
    else:
        base_score = 0

    category = payable.get('category', '')
    category_weight = CATEGORY_WEIGHTS.get(category, 0)
    score = base_score + category_weight

    if score >= 4:
        level = LEVEL_CRITICAL
    elif score == 3:
        level = LEVEL_HIGH
    elif score >= 1:
        level = LEVEL_MEDIUM
    else:
        level = LEVEL_LOW

    return PayablePriority(base_score=base_score, category_weight=category_weight, score=score, level=level)


def payables_schedule(dataset: dict, as_of: date | None = None) -> list[PayableLine]:
    accounting_as_of = as_of_date(dataset, as_of)

    payables = dataset.get('payables', [])

    scored_lines: list[PayableLine] = []
    for p in payables:
        priority = payable_priority(p, accounting_as_of)
        amount = money(p['amount'])
        due_date = date.fromisoformat(p['due_date'])
        days = days_until_due(due_date, accounting_as_of)
        scored_lines.append(
            PayableLine(
                id=p['id'],
                supplier=p['supplier'],
                category=p['category'],
                amount=amount,
                due_date=due_date,
                days_until_due=days,
                base_score=priority.base_score,
                category_weight=priority.category_weight,
                score=priority.score,
                level=priority.level,
                cumulative_amount=Decimal('0'),
            )
        )

    # Sort by (LEVEL_RANK[level], due_date, id)
    scored_lines.sort(key=lambda l: (LEVEL_RANK[l.level], l.due_date, l.id))

    # Compute cumulative amounts (after sort order is fixed)
    running_total = Decimal('0')
    result: list[PayableLine] = []
    for line in scored_lines:
        running_total += line.amount
        result.append(
            PayableLine(
                id=line.id,
                supplier=line.supplier,
                category=line.category,
                amount=line.amount,
                due_date=line.due_date,
                days_until_due=line.days_until_due,
                base_score=line.base_score,
                category_weight=line.category_weight,
                score=line.score,
                level=line.level,
                cumulative_amount=running_total,
            )
        )

    return result