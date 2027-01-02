"""Whether a free-text question has a data basis in the answers Qafloor gives.

A question is answered only when it names something the answer can actually
produce: a figure from the forecast, an action, a pack, or the page's own meta
answer. Anything else is refused plainly, with what is missing, so a question
about a person's contact details never comes back as a cash analysis.

The rule is deliberately positive. A list of refused questions would miss new
ones; a list of what can be answered catches every question that does not name
one of those topics.
"""

from __future__ import annotations

from dataclasses import dataclass

REFUSAL_PREFIX = "I do not have that."

#: The figures and actions one chat or demo answer can carry, as a person
#: would name them. Kept in one place so the chat page and the demo page refuse
#: the same questions for the same reason.
DATA_TOPICS = (
    "opening balance",
    "opening",
    "closing balance",
    "closing",
    "low point",
    "lowest",
    "balance",
    "negative",
    "forecast",
    "cash",
    "invoice",
    "due date",
    "owe",
    "owing",
    "receivable",
    "payable",
    "early payment",
    "2 percent",
    "discount",
    "late",
    "30 days",
    "action",
    "option",
    "recommend",
    "prepare",
    "pack",
)

#: The page's own meta answers: what the product is, not a figure.
META_PHRASES = (
    "what can you do",
    "what can i ask",
    "what are you able to",
    "what can you help with",
    "what do you do",
    "which tools",
    "what tools",
    "how do you work",
)


@dataclass(frozen=True)
class Refusal:
    """The plain refusal and the one thing that is missing."""

    text: str
    missing: tuple[str, ...]


def _lowered(text: str) -> str:
    return " ".join(str(text).lower().split())


def has_data_basis(text: str, topics: tuple[str, ...] = DATA_TOPICS) -> bool:
    """True when the question names something the answer can produce."""
    lowered = _lowered(text)
    if any(phrase in lowered for phrase in META_PHRASES):
        return True
    return any(topic in lowered for topic in topics)


def is_meta(text: str) -> bool:
    """True when the question asks what the product is, not for a figure."""
    lowered = _lowered(text)
    return any(phrase in lowered for phrase in META_PHRASES)


def refusal(*, missing: str, held: str,
            can_answer: tuple[str, ...]) -> Refusal:
    """The plain refusal: no such fact, what is missing, what we hold."""
    return Refusal(
        text=(
            f"{REFUSAL_PREFIX} I do not hold {missing}. "
            f"I hold {held} only. "
            f"I can answer about: {', '.join(can_answer)}. "
            f"Ask about one of those and I will answer from the tools."
        ),
        missing=(missing,),
    )