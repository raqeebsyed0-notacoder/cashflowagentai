"""Book-aware recompute for a customer book, through CashFlow's own engine.

The five agents do not compute. A figure they report must carry a tool call
behind it. This tool is that call: it takes the customer's book file and one
area, builds the engine dataset from the book's rows, and returns what
``verification.recompute`` produces for that area, together with the rows the
figure came from.

Book shape (the file the customer uploads or the one the portal stores):

    as_of         ISO date, the position date
    currency      ISO code, one currency for the whole book
    cash_balance  decimal string, opening cash
    receivables[] id, client, amount, due_date, optional invoice_id and line_items
    payables[]    id, supplier, category, amount, due_date
    invoices[]    metadata for the decision block. The decision block is
                  computed from these rows by verification, so the book tool
                  returns it as the area decision_approval_point
    costs         monthly_revenue, cost_of_sales, operating_expenses

There is no sample-data fallback and no invented default. A book missing a
required key, an area the engine does not know, or an area whose input the book
does not carry is refused with the reason. The caller gets no number.

Every figure is the engine's own output over the book's rows. This module does
no arithmetic of its own.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from . import verification

TOOL_NAME = "qfloor_recompute"

AREAS = verification.AREAS

# The book tool covers the six analysis areas plus the decision approval point,
# which is computed from the same book by verification's own timeline code.
BOOK_AREAS = AREAS + ("decision_approval_point",)

REQUIRED_BOOK_KEYS = ("as_of", "currency", "cash_balance", "costs")
COST_KEYS = ("monthly_revenue", "cost_of_sales", "operating_expenses")

# Collections each area reads, in the order they are returned as source rows.
AREA_SOURCE_COLLECTIONS = {
    "cash_position": ("cash_accounts", "receivables", "payables", "costs"),
    "receivables": ("receivables",),
    "payables": ("payables",),
    "margin": ("costs",),
    "risk": ("cash_accounts", "receivables", "payables", "costs"),
    "forecast": ("forecast_assumptions", "receivables", "payables", "costs"),
    "decision_approval_point": (
        "cash_accounts",
        "receivables",
        "payables",
        "costs",
        "invoices",
    ),
}


class BookError(ValueError):
    """The book is not usable for a recompute. This carries no number."""


def load_book(path: str | Path) -> dict:
    """Read a customer book and check the keys the engine needs."""
    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise BookError(f"cannot read book {target}: {exc}") from exc
    try:
        book = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BookError(f"book {target} is not valid JSON: {exc}") from exc
    if not isinstance(book, dict):
        raise BookError(
            f"book {target} must be a JSON object, got {type(book).__name__}"
        )
    missing = [key for key in REQUIRED_BOOK_KEYS if key not in book]
    if missing:
        raise BookError("book is missing required key(s): " + ", ".join(missing))
    for key in ("receivables", "payables"):
        if key in book and not isinstance(book[key], list):
            raise BookError(
                f"book {key!r} must be an array, got {type(book[key]).__name__}"
            )
    costs = book["costs"]
    if not isinstance(costs, dict):
        raise BookError("book 'costs' must be an object")
    missing_costs = [key for key in COST_KEYS if key not in costs]
    if missing_costs:
        raise BookError("book costs is missing required key(s): " + ", ".join(missing_costs))
    try:
        date.fromisoformat(str(book["as_of"]))
    except ValueError as exc:
        raise BookError(f"book 'as_of' is not an ISO date: {book['as_of']!r}") from exc
    if not str(book["currency"] or "").strip():
        raise BookError("book 'currency' is empty")
    if not str(book["cash_balance"] or "").strip():
        raise BookError("book 'cash_balance' is empty")
    return book


def book_dataset(book: dict) -> dict:
    """Map a customer book onto the engine dataset shape.

    The mapping is the same one the eval runner uses for its books: one cash
    account, the receivables and payables rows as labelled records, and the
    cost block. The labels name the book, so a customer figure is never
    described as sample data.
    """
    receivables = [
        {
            "id": row["id"],
            "label": f"book receivable {row['id']}",
            "client": row.get("client", ""),
            "amount": str(row["amount"]),
            "due_date": row["due_date"],
        }
        for row in book.get("receivables", [])
    ]
    payables = [
        {
            "id": row["id"],
            "label": f"book payable {row['id']}",
            "supplier": row.get("supplier", ""),
            "category": row.get("category", ""),
            "amount": str(row["amount"]),
            "due_date": row["due_date"],
        }
        for row in book.get("payables", [])
    ]
    cash_accounts = [
        {"id": "CASH-001", "label": "book cash", "balance": str(book["cash_balance"])}
    ]
    costs = {key: str(book["costs"][key]) for key in COST_KEYS}
    invoices = [
        {
            "invoice_id": row["invoice_id"],
            "receivable_id": row["receivable_id"],
            "total": str(row["total"]),
            "due_date": row["due_date"],
            "line_items": [str(item) for item in row.get("line_items") or []],
            "proposed_early_payment_date": row.get("proposed_early_payment_date"),
        }
        for row in book.get("invoices", [])
    ]
    return {
        "label": str(book.get("label") or "customer book"),
        "sample": False,
        "currency": str(book["currency"]),
        "as_of": str(book["as_of"]),
        "cash_accounts": cash_accounts,
        "receivables": receivables,
        "payables": payables,
        "costs": costs,
        "invoices": invoices,
    }


def _rows_for(dataset: dict, collection: str):
    if collection == "costs":
        return dataset["costs"]
    if collection == "forecast_assumptions":
        return dataset.get("forecast_assumptions") or {}
    return list(dataset.get(collection) or [])


def source_rows(area: str, dataset: dict) -> dict:
    """The book rows one area's figure was computed from."""
    if area not in BOOK_AREAS:
        raise BookError(f"unknown area {area!r}; expected one of {', '.join(BOOK_AREAS)}")
    return {
        collection: _rows_for(dataset, collection)
        for collection in AREA_SOURCE_COLLECTIONS[area]
    }


def _refusal(reason: str) -> dict:
    return {"ok": False, "refused": True, "tool": TOOL_NAME, "reason": reason}


def recompute_book(book_path: str | Path, area: str) -> dict:
    """Recompute one area for a customer book, returning figure and source rows."""
    try:
        book = load_book(book_path)
        dataset = book_dataset(book)
        if area not in BOOK_AREAS:
            raise BookError(
                f"unknown area {area!r}; expected one of {', '.join(BOOK_AREAS)}"
            )
        if area == "decision_approval_point":
            for key in ("receivables", "payables"):
                if key not in book or not isinstance(book[key], list):
                    raise BookError(
                        f"area decision_approval_point needs {key}, which this "
                        "book does not carry"
                    )
            if "invoices" not in book or not isinstance(book["invoices"], list):
                raise BookError(
                    "area decision_approval_point needs invoices, which this "
                    "book does not carry"
                )
            figure = verification.decision_approval_point(dataset)
        else:
            if area == "forecast" and not dataset.get("forecast_assumptions"):
                raise BookError(
                    "area forecast needs forecast_assumptions, which this book "
                    "does not carry"
                )
            figure = verification.recompute(area, dataset)
        return {
            "ok": True,
            "tool": TOOL_NAME,
            "area": area,
            "book": {
                "label": dataset["label"],
                "as_of": dataset["as_of"],
                "currency": dataset["currency"],
                "rows": {
                    collection: len(dataset.get(collection) or [])
                    for collection in ("cash_accounts", "receivables", "payables")
                },
            },
            # JSON safe: Decimal becomes a string, exactly as the engine's own
            # encoded blocks do. For every area but receivables the engine block
            # is already encoded, so this equals verification.recompute directly.
            "figure": verification.encode(figure),
            "source_rows": verification.encode(source_rows(area, dataset)),
        }
    except BookError as exc:
        return _refusal(str(exc))
    except (KeyError, TypeError, ValueError) as exc:
        return _refusal(f"the engine could not compute {area!r} from this book: {exc}")