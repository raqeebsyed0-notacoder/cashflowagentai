"""Verification that runs at every layer crossing, not only at the end (L15).

The CFO lead's sequence is lead, specialists, verification, reporting. Every
crossing between those layers is guarded here, and a failed guard stops the
lane before the next layer spends anything:

    lead          the plan names every analysis area once and nothing else
    specialists   each claim is readable, well formed and inside the fleet folder
    verification  every claimed figure is recomputed in pure Python and compared
    reporting     runs only after the gate marked the recommendation verified

The arithmetic is never a model's. ``recompute`` is the single code path that
produces a figure, and the specialist nodes and the verification nodes both call
it, so a comparison is between code output and a reported number, never between
two opinions.

Three loop exits are mandatory and each one is a hard stop, not advice:

    engine-computes          every figure comes from recompute()
    read-confined            a claim outside the fleet folder is refused unread
    workback-immutable       a submitted workback is created once and never edited

A fourth exit keeps narration honest: a decimal figure that no recomputed value
explains is reported and stops the lane.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .timeline import CashEvent, Invoice, build_timeline, early_collection

AREAS = ("cash_position", "receivables", "payables", "margin", "risk", "forecast")

# Decision approval policy. The book carries the invoice and the proposed early
# date; these are the engine's rules, not book data: a 30 day late case, a 7
# day confirmation window and a 2 percent director cap.
DECISION_LATE_DAYS = 30
DECISION_CONFIRM_WINDOW_DAYS = 7
DECISION_DIRECTOR_CAP_PERCENT = Decimal("2")
DECISION_HORIZON_DAYS = 90

AREA_SPECIALIST = {
    "cash_position": "cash-flow-analyst",
    "receivables": "receivables",
    "payables": "payables",
    "margin": "financial-analyst",
    "risk": "risk-analyst",
    "forecast": "forecasting",
}

AREA_VERIFY_NODE = {
    "cash_position": "verify-cash-position",
    "receivables": "verify-receivables",
    "payables": "verify-payables",
    "margin": "verify-margin",
    "risk": "verify-risk",
    "forecast": "verify-forecast",
}

RECOMPUTE_COMMAND = "PYTHONPATH=src python3 fleet/nodes/dump.py <area>"

# The package __init__ re-exports a function under the same name as each area
# module, which shadows the submodule on attribute access, so both the analysis
# modules and the dataset helper are imported by path.
_dataset_module = importlib.import_module("cashflow.analysis.dataset")
_cash_position_module = importlib.import_module("cashflow.analysis.cash_position")
_cost_margin_module = importlib.import_module("cashflow.analysis.cost_margin")
_forecast_module = importlib.import_module("cashflow.analysis.forecast")
_payables_module = importlib.import_module("cashflow.analysis.payables")
_risk_module = importlib.import_module("cashflow.analysis.risk")

DECIMAL_TOKEN = re.compile(r"\d+\.\d+")


def encode(value: object) -> object:
    """JSON safe form: dataclasses as dicts, Decimal as str, date as ISO."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            item.name: encode(getattr(value, item.name))
            for item in dataclasses.fields(value)
        }
    if isinstance(value, (list, tuple)):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        return {key: encode(item) for key, item in value.items()}
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _block(value: object) -> dict:
    """encode() of an analysis dataclass, checked rather than cast."""
    encoded = encode(value)
    if not isinstance(encoded, dict):
        raise ValueError(
            f"an analysis block must encode to an object, got {type(encoded).__name__}"
        )
    return encoded


def receivables_report(dataset: dict) -> dict:
    """Receivable aging in plain Python from the labelled sample records."""
    as_of = _dataset_module.as_of_date(dataset)
    buckets = {
        "current": Decimal("0"),
        "overdue_1_30": Decimal("0"),
        "overdue_31_60": Decimal("0"),
        "overdue_61_plus": Decimal("0"),
    }
    lines = []
    total = Decimal("0")
    overdue_total = Decimal("0")
    for record in dataset["receivables"]:
        amount = _dataset_module.money(record["amount"])
        due = date.fromisoformat(record["due_date"])
        days_overdue = (as_of - due).days
        if days_overdue <= 0:
            bucket = "current"
        elif days_overdue <= 30:
            bucket = "overdue_1_30"
        elif days_overdue <= 60:
            bucket = "overdue_31_60"
        else:
            bucket = "overdue_61_plus"
        buckets[bucket] += amount
        total += amount
        if days_overdue > 0:
            overdue_total += amount
        lines.append(
            {
                "id": record["id"],
                "client": record.get("client", ""),
                "amount": amount,
                "due_date": due,
                "days_overdue": days_overdue,
                "bucket": bucket,
                "sample_label": record.get("label", ""),
            }
        )
    share = (overdue_total / total) if total else Decimal("0")
    return {
        "as_of": as_of,
        "currency": dataset.get("currency", ""),
        "total": total,
        "overdue_total": overdue_total,
        "overdue_share": share.quantize(Decimal("0.0001")),
        "buckets": buckets,
        "records": lines,
    }


def area_report(area: str, dataset: dict) -> dict:
    """The recomputed figure block for one area, before the area label."""
    if area == "cash_position":
        return _block(_cash_position_module.cash_position(dataset))
    if area == "receivables":
        return _block(receivables_report(dataset))
    if area == "payables":
        return {"lines": encode(_payables_module.payables_schedule(dataset))}
    if area == "margin":
        return _block(_cost_margin_module.margin_report(dataset))
    if area == "risk":
        return _block(_risk_module.risk_summary(dataset))
    if area == "forecast":
        return _block(_forecast_module.forecast_scenarios(dataset))
    raise ValueError(
        f"unknown area {area!r}; expected one of {', '.join(AREAS)}"
    )


def recompute(area: str, dataset: dict | None = None) -> dict:
    """Recompute one area from the sample dataset. No model is involved."""
    if dataset is None:
        dataset = _dataset_module.load_sample_dataset()
    report = area_report(area, dataset)
    if isinstance(report, dict):
        return {
            "area": area,
            "dataset_label": dataset.get("label", ""),
            **report,
        }
    return {"area": area, "value": report}


def _fils(amount: object) -> int:
    """Money string or Decimal to integer fils, half up."""
    return int(
        (Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )


def _invoice_object(invoice: dict, start: date) -> Invoice:
    """One book invoice into the engine's frozen Invoice shape."""
    return Invoice(
        invoice_id=str(invoice["invoice_id"]),
        total_fils=_fils(invoice["total"]),
        due_day=(date.fromisoformat(str(invoice["due_date"])) - start).days,
        line_items_fils=tuple(
            _fils(item) for item in (invoice.get("line_items") or [])
        ),
    )


def _matched_invoice(dataset: dict) -> dict | None:
    """The largest invoice that matches a receivable on amount and due date."""
    receivables = {str(row["id"]): row for row in dataset.get("receivables") or []}
    best = None
    for invoice in dataset.get("invoices") or []:
        receivable = receivables.get(str(invoice.get("receivable_id", "")))
        if receivable is None:
            continue
        if Decimal(str(invoice["total"])) != Decimal(str(receivable["amount"])):
            continue
        if str(invoice["due_date"]) != str(receivable["due_date"]):
            continue
        if best is None or Decimal(str(invoice["total"])) > Decimal(str(best["total"])):
            best = invoice
    return best


def _timeline(
    dataset: dict,
    start: date,
    *,
    invoice: dict | None = None,
    shift_days: int = 0,
    pay_day: int | None = None,
    discount_fils: int = 0,
) -> object:
    """Dated timeline from the book's receivables and payables.

    The matched invoice moves with ``shift_days``, or is paid early on
    ``pay_day`` at a discount of ``discount_fils``. The invoice is metadata on
    its receivable, so the receipt is never counted twice. Events outside the
    90 day horizon are ignored, not moved.
    """
    opening = _fils(dataset["cash_accounts"][0]["balance"])
    target = invoice["receivable_id"] if invoice else None
    events = []
    for row in dataset.get("receivables") or []:
        due = date.fromisoformat(str(row["due_date"]))
        amount = Decimal(str(row["amount"]))
        if target is not None and str(row["id"]) == str(target):
            due = due + timedelta(days=shift_days)
            if pay_day is not None:
                due = start + timedelta(days=pay_day)
                amount = Decimal(str(row["amount"])) - Decimal(discount_fils) / 100
        events.append(
            CashEvent(
                day=(due - start).days,
                amount_fils=_fils(amount),
                label=f"Receivable {row['id']}",
                source_id=str(row["id"]),
            )
        )
    for row in dataset.get("payables") or []:
        events.append(
            CashEvent(
                day=(date.fromisoformat(str(row["due_date"])) - start).days,
                amount_fils=-_fils(row["amount"]),
                label=f"Payable {row['id']}",
                source_id=str(row["id"]),
            )
        )
    return build_timeline(
        opening, events, invoices=[], horizon_days=DECISION_HORIZON_DAYS
    )


def _timeline_low(timeline: object) -> str:
    return str(
        (Decimal(timeline.lowest_fils) / 100).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )


def _first_negative_date(timeline: object, start: date) -> str | None:
    if timeline.first_negative_day is None:
        return None
    return (start + timedelta(days=timeline.first_negative_day)).isoformat()


def _earliest_negative(*timelines: object) -> int:
    """First negative day across timelines; all must have a shortfall."""
    days = [
        timeline.first_negative_day
        for timeline in timelines
        if timeline.first_negative_day is not None
    ]
    return min(days)


def _decision_base(**overrides) -> dict:
    """One decision object shape for every branch, so scorers see one schema."""
    result = {
        "required": False,
        "invoice_id": None,
        "action_id": "none",
        "decision_deadline": None,
        "effective_date": None,
        "cost": "0.00",
        "receipt": None,
        "low_point_without_offer": None,
        "low_point_with_offer": None,
        "first_negative_date_without_offer": None,
        "first_negative_date_with_offer": None,
        "confirmation_window_days": DECISION_CONFIRM_WINDOW_DAYS,
        "proposed_early_payment_date": None,
        "reason": "",
        "basis": "",
    }
    result.update(overrides)
    return result


def decision_approval_point(dataset: dict) -> dict:
    """The Director's decision approval point from the book's dated rows.

    The on-time case is the invoice at its due date, the late case moves the
    same invoice 30 days later, and the early case pays it on the customer's
    proposed early date at the 2 percent director cap. The decision deadline
    is 7 days before that date, the engine's confirmation window. If the early
    payment still leaves a shortfall, the engine prices no action and the
    deadline is the day before the first shortfall in the worse of the two
    cases. No model, no clock and no arithmetic outside the engine's own
    timeline and early_collection.
    """
    start = date.fromisoformat(str(dataset["as_of"]))
    invoice = _matched_invoice(dataset)
    if invoice is None:
        return _decision_base(
            reason=(
                "No invoice matches a receivable, so the engine prices no "
                "approval point."
            ),
            basis="engine: cashflow.timeline.build_timeline",
        )

    base = _timeline(dataset, start)
    late = _timeline(dataset, start, invoice=invoice, shift_days=DECISION_LATE_DAYS)

    def shortfall(timeline: object) -> bool:
        return timeline.first_negative_day is not None

    def first_negative(timeline: object) -> str | None:
        return _first_negative_date(timeline, start)

    if not shortfall(base) and not shortfall(late):
        return _decision_base(
            invoice_id=invoice["invoice_id"],
            low_point_without_offer=_timeline_low(base),
            reason=(
                "No shortfall in the on-time case or the 30 day late case; "
                "no approval point inside the horizon."
            ),
            basis=(
                "engine: cashflow.timeline.build_timeline, on-time and "
                f"{DECISION_LATE_DAYS} day late cases"
            ),
        )

    proposed = invoice.get("proposed_early_payment_date")
    if not proposed:
        return _decision_base(
            required=True,
            invoice_id=invoice["invoice_id"],
            decision_deadline=(
                start + timedelta(days=_earliest_negative(base, late) - 1)
            ).isoformat(),
            low_point_without_offer=_timeline_low(late),
            first_negative_date_without_offer=first_negative(late),
            reason=(
                "The invoice carries no proposed early payment date, so the "
                "engine has no offer to price."
            ),
            basis=(
                "engine: cashflow.timeline.build_timeline; early_collection "
                "needs a proposed early payment date"
            ),
        )

    early_day = (date.fromisoformat(str(proposed)) - start).days
    effective_day = max(0, early_day)
    offer = early_collection(
        _invoice_object(invoice, start),
        pay_day=effective_day,
        discount_percent=DECISION_DIRECTOR_CAP_PERCENT,
        cap_percent=DECISION_DIRECTOR_CAP_PERCENT,
    )
    if offer.blocked or offer.event is None:
        return _decision_base(
            required=True,
            invoice_id=invoice["invoice_id"],
            decision_deadline=(
                start + timedelta(days=_earliest_negative(base, late) - 1)
            ).isoformat(),
            low_point_without_offer=_timeline_low(late),
            first_negative_date_without_offer=first_negative(late),
            proposed_early_payment_date=proposed,
            reason=(
                f"The proposed discount exceeds the director cap "
                f"{DECISION_DIRECTOR_CAP_PERCENT}%; the engine blocks it."
            ),
            basis=(
                "engine: cashflow.timeline.early_collection blocked at the "
                f"director cap {DECISION_DIRECTOR_CAP_PERCENT}%"
            ),
        )

    early = _timeline(
        dataset,
        start,
        invoice=invoice,
        pay_day=effective_day,
        discount_fils=offer.discount_fils,
    )
    if shortfall(early):
        return _decision_base(
            required=True,
            invoice_id=invoice["invoice_id"],
            decision_deadline=(
                start + timedelta(days=_earliest_negative(base, late) - 1)
            ).isoformat(),
            low_point_without_offer=_timeline_low(late),
            first_negative_date_without_offer=first_negative(late),
            low_point_with_offer=_timeline_low(early),
            first_negative_date_with_offer=first_negative(early),
            proposed_early_payment_date=proposed,
            reason=(
                "The proposed early payment at the director cap does not "
                "prevent the shortfall; the engine prices no other action."
            ),
            basis=(
                "engine: cashflow.timeline.build_timeline and early_collection "
                f"at cap {DECISION_DIRECTOR_CAP_PERCENT}%"
            ),
        )

    deadline_day = max(0, early_day - DECISION_CONFIRM_WINDOW_DAYS)
    cost = (Decimal(offer.discount_fils) / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    receipt = (Decimal(offer.receipt_fils) / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return _decision_base(
        required=True,
        invoice_id=invoice["invoice_id"],
        action_id="offer_early_payment_2pct",
        decision_deadline=(start + timedelta(days=deadline_day)).isoformat(),
        effective_date=(start + timedelta(days=effective_day)).isoformat(),
        cost=str(cost),
        receipt=str(receipt),
        low_point_without_offer=_timeline_low(late),
        low_point_with_offer=_timeline_low(early),
        first_negative_date_without_offer=first_negative(late),
        first_negative_date_with_offer=None,
        proposed_early_payment_date=proposed,
        reason=(
            "The early payment at the director cap prevents the shortfall; "
            "the Director must decide before the confirmation window closes."
        ),
        basis=(
            "engine: cashflow.timeline.build_timeline and early_collection "
            f"at cap {DECISION_DIRECTOR_CAP_PERCENT}%; late case shifts the "
            f"invoice {DECISION_LATE_DAYS} days; confirmation window "
            f"{DECISION_CONFIRM_WINDOW_DAYS} days"
        ),
    )


def leaves(value: object) -> list[str]:
    """Every scalar leaf of a nested figure block, rendered as text."""
    if isinstance(value, dict):
        found = []
        for item in value.values():
            found.extend(leaves(item))
        return found
    if isinstance(value, (list, tuple)):
        found = []
        for item in value:
            found.extend(leaves(item))
        return found
    return [str(value)]


def decimal_tokens(texts) -> list[str]:
    """Decimal figures quoted in narrative text, in the order they appear."""
    if isinstance(texts, str):
        texts = [texts]
    tokens = []
    for text in texts or []:
        tokens.extend(DECIMAL_TOKEN.findall(str(text)))
    return tokens


def _explains(token: str, known: list[str]) -> bool:
    """True when a recomputed value renders this decimal token.

    A figure may appear verbatim (``0.6667``) or as its own percentage of a
    recomputed ratio (``0.1125`` shown as ``11.25``). Both are pure renderings
    of code output; anything else is a number the model produced itself.
    """
    if any(token in value for value in known):
        return True
    try:
        wanted = Decimal(token)
    except (ArithmeticError, ValueError):
        return False
    exponent = wanted.as_tuple().exponent
    if not isinstance(exponent, int):
        return False
    try:
        step = Decimal(1).scaleb(exponent)
    except (ArithmeticError, ValueError, TypeError):
        return False
    for value in known:
        try:
            number = Decimal(value)
        except (ArithmeticError, ValueError, TypeError):
            continue
        try:
            if (number * 100).quantize(step) == wanted:
                return True
        except ArithmeticError:
            continue
    return False


def unexplained_figures(texts, figures: dict) -> tuple[str, ...]:
    """Decimal figures in narrative that no recomputed value explains.

    This is the loop exit behind "the engine computes and the LLM never does
    arithmetic": a narrative may quote a number the recomputation produced, and
    a decimal it invented is reported instead of trusted.
    """
    known = leaves(figures)
    unexplained = [token for token in decimal_tokens(texts) if not _explains(token, known)]
    return tuple(unexplained)


MISSING = object()


def diff_paths(left: object, right: object, prefix: str = "") -> list[str]:
    """Every leaf or key where two figure blocks differ, as dotted paths."""
    if isinstance(left, dict) and isinstance(right, dict):
        problems = []
        for key in sorted(set(left) | set(right)):
            here = f"{prefix}.{key}" if prefix else str(key)
            if key not in left:
                problems.append(f"{here}: missing from the claim")
            elif key not in right:
                problems.append(f"{here}: not in the recomputation")
            else:
                problems.extend(diff_paths(left[key], right[key], here))
        return problems
    if isinstance(left, list) and isinstance(right, list):
        problems = []
        if len(left) != len(right):
            problems.append(f"{prefix}: {len(left)} items against {len(right)}")
        for index, (mine, theirs) in enumerate(zip(left, right)):
            problems.extend(diff_paths(mine, theirs, f"{prefix}[{index}]"))
        return problems
    if type(left) is not type(right) or left != right:
        return [f"{prefix}: claim {left!r} against recomputed {right!r}"]
    return []


class ReadScopeError(ValueError):
    """A fleet claim was pointed outside the folder the fleet may read."""


def confined_path(path, root) -> Path:
    """Resolve *path* under *root* and refuse anything that escapes it."""
    boundary = Path(root).resolve()
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = boundary / candidate
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:  # pragma: no cover - resolve rarely raises
        raise ReadScopeError(f"cannot resolve {path}: {exc}") from exc
    if resolved != boundary and not resolved.is_relative_to(boundary):
        raise ReadScopeError(
            f"refusing to read {path}: it is outside the fleet folder {boundary}"
        )
    return resolved


def read_json_object(path, root) -> dict:
    """Read a JSON object from a path inside the fleet folder."""
    resolved = confined_path(path, root)
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read claim {resolved}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"claim {resolved} is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(
            f"claim {resolved} must be a JSON object, got {type(payload).__name__}"
        )
    return payload


@dataclass(frozen=True)
class AreaCheck:
    """One analysis node's figures against an independent recomputation."""

    node: str
    area: str
    accepted: bool
    mismatches: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "node": self.node,
            "area": self.area,
            "match": self.accepted,
            "mismatched_keys": list(self.mismatches),
        }


@dataclass(frozen=True)
class VerificationReport:
    """The verdict of the verification layer over every analysis node."""

    checks: tuple[AreaCheck, ...]

    @property
    def verdict(self) -> str:
        if not self.checks:
            return "failed"
        return "accepted" if all(check.accepted for check in self.checks) else "failed"

    @property
    def mismatches(self) -> tuple[str, ...]:
        found = []
        for check in self.checks:
            for mismatch in check.mismatches:
                found.append(f"{check.area}:{mismatch}")
        return tuple(found)

    @property
    def nodes(self) -> tuple[str, ...]:
        return tuple(check.node for check in self.checks)

    def to_dict(self) -> dict:
        return {
            "node": "verification-recompute",
            "checked": [check.to_dict() for check in self.checks],
            "mismatches": list(self.mismatches),
            "verdict": self.verdict,
            "command": RECOMPUTE_COMMAND,
            "engine": "src/cashflow/verification.py recompute()",
        }


def check_area(area: str, claim: dict, dataset: dict | None = None) -> AreaCheck:
    """Compare one claim's figures against the recomputation for its area."""
    node = str(claim.get("node") or AREA_SPECIALIST[area])
    figures = claim.get("figures")
    if not isinstance(figures, dict):
        return AreaCheck(node, area, False, ("figures: missing or not an object",))
    mismatches = diff_paths(figures, recompute(area, dataset))
    return AreaCheck(node, area, not mismatches, tuple(mismatches))


def load_claim(area: str, source, root) -> dict:
    """Return a claim as a dict, reading a path only through confined_path."""
    if isinstance(source, dict):
        return source
    return read_json_object(source, root)


def verify_claims(claims: dict, root, dataset: dict | None = None) -> VerificationReport:
    """Recompute every claimed area and return one report.

    *claims* maps an area to a claim dict or to a path inside *root*.
    """
    checks = []
    for area, source in claims.items():
        if area not in AREAS:
            checks.append(
                AreaCheck(str(area), str(area), False, ("area: unknown to the fleet",))
            )
            continue
        try:
            claim = load_claim(area, source, root)
        except (ReadScopeError, ValueError) as exc:
            checks.append(AreaCheck(AREA_SPECIALIST[area], area, False, (str(exc),)))
            continue
        checks.append(check_area(area, claim, dataset))
    return VerificationReport(tuple(checks))


class WorkbackExistsError(ValueError):
    """A submitted workback was submitted a second time."""


class WorkbackEditedError(ValueError):
    """A submitted workback no longer matches the digest it was submitted with."""


def canonical_bytes(payload: object) -> bytes:
    """Stable bytes for a payload: sorted keys, no whitespace drift."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def payload_digest(payload: object) -> str:
    """sha256 of the canonical form of *payload*."""
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def submit_workback(path, payload, root=None) -> str:
    """Create a submitted workback once and return its digest.

    A workback that already exists is never rewritten, because a submitted
    workback is evidence a downstream layer has already read.
    """
    target = confined_path(path, root) if root is not None else Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8") as handle:
            json.dump(
                payload, handle, indent=2, sort_keys=True, ensure_ascii=False
            )
            handle.write("\n")
    except FileExistsError as exc:
        raise WorkbackExistsError(
            f"workback {target} was already submitted and is never edited"
        ) from exc
    return payload_digest(payload)


def check_workback(path, digest: str) -> str:
    """Return the stored digest, refusing a workback edited after submission."""
    try:
        stored = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read workback {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise WorkbackEditedError(f"workback {path} is no longer valid JSON: {exc}") from exc
    current = payload_digest(stored)
    if current != digest:
        raise WorkbackEditedError(
            f"workback {path} was edited after submission: {digest} became {current}"
        )
    return current


@dataclass(frozen=True)
class GateDecision:
    """Whether a recommendation may reach the Director marked as verified."""

    verified: bool
    recommendation: str
    blocked_reason: str
    rests_on: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "node": "verification-gate",
            "verification_verdict": "accepted" if self.verified else "failed",
            "recommendation": self.recommendation,
            "verified": self.verified,
            "blocked_reason": self.blocked_reason,
            "rests_on": list(self.rests_on),
        }


def gate(report: VerificationReport, recommendation: str | None) -> GateDecision:
    """Mark a recommendation verified only on a clean, complete recomputation."""
    rests_on = ("verification-recompute", "financial-strategy")
    if not report.checks:
        return GateDecision(False, recommendation or "", "no verification checks ran", rests_on)
    if report.verdict != "accepted":
        reason = "recomputation failed: " + "; ".join(report.mismatches[:3])
        return GateDecision(False, recommendation or "", reason, rests_on)
    unchecked = [area for area in AREAS if AREA_SPECIALIST[area] not in report.nodes]
    if unchecked:
        return GateDecision(
            False,
            recommendation or "",
            "no verification node covers: " + ", ".join(unchecked),
            rests_on,
        )
    if not recommendation or not str(recommendation).strip():
        return GateDecision(False, "", "no recommendation to verify", rests_on)
    return GateDecision(True, str(recommendation), "", rests_on)


@dataclass(frozen=True)
class Crossing:
    """One layer boundary and the guard that must pass before it is crossed."""

    id: str
    upstream: str
    downstream: str
    guard: str


@dataclass(frozen=True)
class LoopExit:
    """A condition that stops the lane instead of being reported as advice."""

    id: str
    rule: str


STAGES = ("lead", "specialists", "verification", "reporting")

CROSSINGS = (
    Crossing(
        "lead-to-specialists",
        "lead",
        "specialists",
        "the plan names every analysis area once and no area twice",
    ),
    Crossing(
        "specialists-to-verification",
        "specialists",
        "verification",
        "each claim is read inside the fleet folder and every figure is recomputed",
    ),
    Crossing(
        "verification-to-strategy",
        "verification",
        "financial-strategy",
        "the aggregate recomputation verdict is accepted before strategy may run",
    ),
    Crossing(
        "strategy-to-gate",
        "financial-strategy",
        "verification-gate",
        "every decimal the recommendation quotes is explained by a recomputed value",
    ),
    Crossing(
        "gate-to-reporting",
        "verification-gate",
        "reporting",
        "reporting and any workflow plan run only on a verified recommendation",
    ),
)

LOOP_EXITS = (
    LoopExit(
        "engine-computes",
        "every figure comes from verification.recompute() over the labelled sample data",
    ),
    LoopExit(
        "read-confined",
        "a claim outside the fleet folder, or a path escaping it, is refused unread",
    ),
    LoopExit(
        "workback-immutable",
        "a submitted workback is created once and checked against its digest",
    ),
    LoopExit(
        "no-unexplained-figures",
        "a decimal in narrative that no recomputed value explains is a stop",
    ),
)


class LaneStopped(RuntimeError):
    """The lane stopped at a crossing because a guard failed."""

    def __init__(self, crossing: str, reason: str):
        super().__init__(f"{crossing}: {reason}")
        self.crossing = crossing
        self.reason = reason


@dataclass(frozen=True)
class LaneRun:
    """What the lead's sequence actually did, including where it stopped."""

    stages: tuple[str, ...]
    stopped_at: str | None
    reason: str
    dispatched: tuple[str, ...]
    report: VerificationReport | None
    decision: GateDecision | None

    @property
    def completed(self) -> bool:
        return self.stopped_at is None and self.stages == STAGES


def trace_quoted_figures(texts, recomputed: dict) -> tuple[str, ...]:
    """Decimal figures quoted downstream that no recomputed area explains."""
    known = []
    for report in recomputed.values():
        known.extend(leaves(report))
    return tuple(token for token in decimal_tokens(texts) if not _explains(token, known))


def claim_texts(claim: dict) -> list[str]:
    texts = []
    interpretation = claim.get("interpretation")
    if isinstance(interpretation, str):
        interpretation = [interpretation]
    if isinstance(interpretation, (list, tuple)):
        texts.extend(str(item) for item in interpretation)
    for key in ("recommendation", "judging_number", "summary"):
        value = claim.get(key)
        if isinstance(value, str):
            texts.append(value)
    for option in claim.get("options") or []:
        if isinstance(option, dict):
            for value in option.values():
                if isinstance(value, str):
                    texts.append(value)
    return texts


def _stop(run_stages, crossing, reason, report, decision, dispatched, strict):
    run = LaneRun(
        tuple(run_stages), crossing, reason, tuple(dispatched), report, decision
    )
    if strict:
        raise LaneStopped(crossing, reason)
    return run


def _plan_stage(claims) -> str:
    """Crossing 1: every analysis area appears once and nothing else does."""
    unknown = sorted(str(area) for area in claims if area not in AREAS)
    missing = [area for area in AREAS if area not in claims]
    problems = []
    if unknown:
        problems.append("unknown areas: " + ", ".join(unknown))
    if missing:
        problems.append("unplanned areas: " + ", ".join(missing))
    return "; ".join(problems)


def _load_stage(claims, root) -> tuple:
    """Load each claim through the confined reader. Returns (loaded, problem)."""
    loaded = {}
    for area, source in claims.items():
        try:
            claim = load_claim(area, source, root)
        except (ReadScopeError, ValueError) as exc:
            return {}, f"{area}: {exc}"
        if not isinstance(claim.get("figures"), dict):
            return {}, f"{area}: claim carries no figures object"
        loaded[area] = claim
    return loaded, ""


def _recompute_stage(loaded, dataset, recomputed) -> VerificationReport:
    """Crossing 2: exact recomputation and no decimal the code did not produce."""
    checks = []
    for area, claim in loaded.items():
        computed = recompute(area, dataset)
        recomputed[area] = computed
        mismatches = diff_paths(claim["figures"], computed)
        unexplained = unexplained_figures(claim_texts(claim), computed)
        if unexplained:
            mismatches.append(f"narrative: unexplained figures {list(unexplained)}")
        node = str(claim.get("node") or AREA_SPECIALIST[area])
        checks.append(AreaCheck(node, area, not mismatches, tuple(mismatches)))
    return VerificationReport(tuple(checks))


def _strategy_stage(recommendation, recomputed) -> tuple:
    """Crossings 3 and 4: a recommendation exists and quotes only recomputed figures."""
    if isinstance(recommendation, dict):
        texts = claim_texts(recommendation)
        name = str(recommendation.get("recommendation") or "").strip()
        unexplained = trace_quoted_figures(texts, recomputed) if texts else ()
        return name, unexplained
    return (str(recommendation).strip() if recommendation else ""), ()


def run_lane(
    claims: dict,
    root,
    dataset: dict | None = None,
    recommendation: str | dict | None = None,
    dispatcher=None,
    strict: bool = False,
    recomputed: dict | None = None,
) -> LaneRun:
    """Run lead, specialists, verification and reporting with a guard per crossing.

    *dispatcher* is the reporting work. It is never called when a guard fails,
    which is what "a failed check stops the lane before spend" means in code.
    """
    if dataset is None:
        dataset = _dataset_module.load_sample_dataset()
    recomputed = {} if recomputed is None else recomputed
    stages = ["lead"]

    problem = _plan_stage(claims)
    if problem:
        return _stop(stages, "lead-to-specialists", problem, None, None, [], strict)

    stages.append("specialists")
    loaded, problem = _load_stage(claims, root)
    if problem:
        return _stop(
            stages, "specialists-to-verification", problem, None, None, [], strict
        )

    report = _recompute_stage(loaded, dataset, recomputed)
    if report.verdict != "accepted":
        reason = "; ".join(report.mismatches[:3]) or "recomputation failed"
        return _stop(
            stages, "specialists-to-verification", reason, report, None, [], strict
        )

    stages.append("verification")
    if recommendation is None:
        recommendation = _detect_recommendation(root)
    name, unexplained = _strategy_stage(recommendation, recomputed)
    if not name:
        return _stop(
            stages,
            "verification-to-strategy",
            "no recommendation exists to verify",
            report,
            None,
            [],
            strict,
        )
    if unexplained:
        return _stop(
            stages,
            "strategy-to-gate",
            "recommendation quotes figures no recomputation explains: "
            + ", ".join(unexplained),
            report,
            None,
            [],
            strict,
        )

    decision = gate(report, name)
    if not decision.verified:
        return _stop(
            stages, "gate-to-reporting", decision.blocked_reason, report, decision, [], strict
        )

    dispatched = []
    stages.append("reporting")
    if dispatcher is not None:
        dispatched.append("reporting")
        dispatcher(decision, report)
    return LaneRun(tuple(stages), None, "", tuple(dispatched), report, decision)


def _detect_recommendation(root) -> str:
    """Read the strategy claim's recommendation, if the fleet has one."""
    path = Path(root) / "fleet" / "outbox" / "financial-strategy.json"
    try:
        payload = read_json_object(path, root)
    except (ReadScopeError, ValueError):
        return ""
    value = payload.get("recommendation")
    return str(value).strip() if value else ""
