"""The hire plan catalogue and the daily question quota.

Prices are the ones Raqeeb ruled on 2027-01-01: 7 days AED 56, 15 days
AED 120, 30 days AED 240, and the 3 day plan at AED 24 stays. Every plan
carries 20 questions a day.

Nothing here moves money. A hire is recorded as a labelled test/sample with
no amount, no gateway and no charge; the catalogue only states what a plan
is and what it costs. The paid checkout is a separate lane and must stay
out of this module.
"""

from __future__ import annotations

from typing import Any

#: Questions one tenant may ask in a day, on every plan.
DAILY_QA_QUESTIONS = 20

#: The catalogue, shortest plan first. Keys are days; values are AED prices.
PLAN_PRICES: dict[int, int] = {
    3: 24,
    7: 56,
    15: 120,
    30: 240,
}

PLAN_DAYS: tuple[int, ...] = tuple(PLAN_PRICES)


def plan_catalogue() -> list[dict[str, Any]]:
    """The plans a customer can choose, shortest first.

    Each entry carries the days, the price in whole AED, the human label and
    the daily question quota. It is data, not a promise: the price follows
    the ruled list, and no plan here charges anything by itself.
    """
    return [
        {
            "days": days,
            "price_aed": PLAN_PRICES[days],
            "label": f"{days} days",
            "daily_qa_questions": DAILY_QA_QUESTIONS,
        }
        for days in PLAN_DAYS
    ]


def plan_for_days(days: int) -> dict[str, Any]:
    """One catalogue plan, or ValueError when there is none.

    The test hire deliberately accepts any whole number of days (it is a
    labelled sample with no price), so this strict lookup is for the paid
    catalogue, not for hire_tenant.
    """
    if isinstance(days, bool) or not isinstance(days, int):
        raise ValueError("days must be a whole number of days")
    if days not in PLAN_PRICES:
        raise ValueError(
            f"no plan for {days} days; choose one of {list(PLAN_DAYS)}"
        )
    return {
        "days": days,
        "price_aed": PLAN_PRICES[days],
        "label": f"{days} days",
        "daily_qa_questions": DAILY_QA_QUESTIONS,
    }


def is_catalogue_plan(days: int) -> bool:
    """True when ``days`` is one of the ruled plans."""
    return not isinstance(days, bool) and isinstance(days, int) and days in PLAN_PRICES