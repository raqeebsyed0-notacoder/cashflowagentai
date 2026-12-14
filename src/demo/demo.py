"""Sample-dataset loader + full demo flow for the CashFlowEngine demo core.

The labelled sample set (src/demo/samples) carries a `label` field for every
invoice: the Gulf SME (Dubai) and the Saudi enterprise (Riyadh). The demo
runner walks the dataset through the engine and prints the approval screen
that the human manager drives:

    APPROVAL SCREEN -> approve / reject / quit -> DISPATCH -> RECONCILED

For scripted (non-interactive) runs -- the default in the demo CLI and the
acceptance checker -- decisions are auto-approved.
"""

from __future__ import annotations

import os
import sys
import json
import argparse
import pathlib
from datetime import date
from decimal import Decimal

REFERENCE_DATE = date(2026, 10, 15)  # Pinned reference date for consistent overdue demonstration

# Make `import cashflow` resolve when the demo is executed as a script
# (e.g. `python3 src/demo/demo.py`), without requiring a package install.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cashflow import CashFlowEngine, PaymentGuardError
from cashflow.discount import BASE_RATE, DISCOUNT_CAP, compute_dynamic_discount
from cashflow.models import Status

SAMPLE_DIR = pathlib.Path(__file__).resolve().parent / "samples"


def load_sample_files(samples_dir: str | pathlib.Path = SAMPLE_DIR) -> list[dict]:
    """Read every labelled *.json in the samples directory."""
    root = pathlib.Path(samples_dir)
    files = sorted(root.glob("*.json"))
    if not files:
        raise SystemExit(f"no sample JSON under {root}")
    samples = []
    for f in files:
        payload = json.loads(f.read_text(encoding="utf-8"))
        samples.append({
            "label": payload.get("label", f.stem),
            "client_name": payload.get("client_name", "Client"),
            "path": str(f),
            "payload": payload,
        })
    return samples


def _fmt_amount(value: Decimal, currency: str) -> str:
    return f"{value:,.2f} {currency}"


def _days_overdue(due_date: date, today: date) -> int:
    return max(0, (today - due_date).days)


def _build_invoice(payload: dict, idx: int) -> "Invoice":
    """Build a cashflow Invoice from a labelled sample payload."""
    from cashflow.models import Invoice

    return Invoice(
        id=f"CMPD-DEMO-{idx:03d}",
        supplier="Sample Supplier",
        client=payload.get("client_name", "Client"),
        currency=payload.get("currency", "SAR"),
        base_amount=Decimal(str(payload.get("amount", 0))),
        due_date=date.fromisoformat(payload["due_date"]),
    )


def _build_approval_screen(sample: dict, invoice, discount, now: date) -> str:
    lines = []
    lines.append("=" * 72)
    lines.append(f"APPROVAL SCREEN  ·  {sample['label']}")
    lines.append("=" * 72)
    lines.append(f"  Invoice : {sample['payload'].get('invoice_number', 'N/A')}  "
                 f"({sample['payload'].get('erp_invoice_id', 'N/A')})")
    lines.append(f"  Client  : {sample['client_name']}")
    lines.append(f"  Amount  : {_fmt_amount(invoice.base_amount, invoice.currency)}  "
                 f"due {invoice.due_date.isoformat()}  "
                 f"({_days_overdue(invoice.due_date, now)} days overdue)")
    lines.append(f"  Discount: min(20, {BASE_RATE} + "
                 f"{_days_overdue(invoice.due_date, now)} * 0.1) = {discount:.2f}%  "
                 f"-> {invoice.discount_amount:,.2f} {invoice.currency} off  "
                 f"-> net {_fmt_amount(invoice.net_amount, invoice.currency)}")
    lines.append("  Dialect : gulf  |  Status: PENDING_APPROVAL")
    lines.append("-" * 72)
    lines.append("  Gulf-Arabic draft (payment link stays {{PAYMENT_LINK}}):")
    for paragraph in str(invoice.draft_text).split("\n"):
        lines.append(f"      {paragraph}")
    lines.append("-" * 72)
    lines.append("  Decision: approve (a)  /  reject (r)  /  quit (q)")
    lines.append("=" * 72)
    return "\n".join(lines)


def _decision(screen: str, interactive: bool, yes: bool) -> str:
    if not interactive or yes:
        return "a"  # scripted run: auto-approve
    # In interactive mode, try to prompt the user; gracefully fall back to
    # auto-approve if stdin is unavailable (e.g. test suites, CI).
    try:
        choice = input("  > ").strip().lower()
    except EOFError:
        return "a"  # no input available: auto-approve
    if choice in ("a", "r", "q"):
        return choice
    print("  please choose a / r / q")
    # Recurse to try again after the prompt
    return _decision(screen, interactive, yes)


def run_demo(samples_dir: str | pathlib.Path = SAMPLE_DIR,
             interactive: bool = False,
             yes: bool = True) -> dict:
    """Run the labelled-sample demo through the engine end to end.

    Returns a dict with: samples, outcomes, engine. The engine is the
    in-memory CashFlowEngine (no database involved).
    """
    from cashflow.models import Invoice

    samples = load_sample_files(samples_dir)
    engine = CashFlowEngine()
    outcomes: list[dict] = []
    today = REFERENCE_DATE

    print("=" * 72)
    print("  CASH FLOW ENGINE — SAMPLE-DATA DEMO CORE (in-process)")
    print(f"  Samples : {len(samples)}  ·  today {today.isoformat()}")
    print("=" * 72)

    for idx, sample in enumerate(samples, 1):
        payload = sample["payload"]
        invoice = _build_invoice(payload, idx)
        engine.ingest(invoice)

        discount = compute_dynamic_discount(
            invoice.id, invoice.base_amount, invoice.due_date, today=today
        ).discount_rate
        engine.risk_score(invoice, today=today)

        engine.draft(invoice, today=today)
        engine.hold(invoice)

        outcomes.append({
            "step": "ingest+risk+draft+hold",
            "label": sample["label"],
            "status": invoice.status,
            "discount_rate": str(invoice.discount_rate),
            "discount_amount": str(invoice.discount_amount),
            "net_amount": str(invoice.net_amount),
            "placeholder_kept": "{PAYMENT_LINK}" in invoice.draft_text,
        })

        screen = _build_approval_screen(sample, invoice, discount, today)
        print(screen)
        choice = _decision(screen, interactive, yes)
        if choice == "q":
            outcomes.append({"step": "aborted", "label": sample["label"]})
            break
        if choice == "r":
            engine.reject(invoice, by="manager-1")
            outcomes.append({"step": "rejected", "label": sample["label"],
                             "status": invoice.status})
            continue

        engine.approve(invoice, by="manager-1")
        outcomes.append({"step": "approved", "label": sample["label"],
                         "status": invoice.status})
        engine.dispatch(invoice, by="dispatcher-1")
        outcomes.append({"step": "dispatched", "label": sample["label"],
                         "status": invoice.status})
        try:
            engine.pay(invoice, by="operator-1", amount=invoice.net_amount)
        except PaymentGuardError as exc:
            outcomes.append({"step": "pay-refused", "label": sample["label"],
                             "reason": str(exc)})
            continue
        outcomes.append({"step": "paid", "label": sample["label"],
                         "status": invoice.status})
        engine.reconcile(invoice, actor="recon-1")
        outcomes.append({"step": "reconciled", "label": sample["label"],
                         "status": invoice.status})
        print(f"  [settled] invoice -> {invoice.status} (paid mark reached)")

    return {"samples": samples, "outcomes": outcomes, "engine": engine}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="CashFlowEngine sample-data demo core (in-process state machine)")
    parser.add_argument("--samples", default=str(SAMPLE_DIR),
                        help="directory containing labelled sample JSON files")
    parser.add_argument("--interactive", action="store_true", default=False,
                        help="prompt for approval decisions (default: auto-approve)")
    args = parser.parse_args(argv)

    result = run_demo(samples_dir=args.samples, interactive=args.interactive, yes=not args.interactive)
    samples_count = len(result["samples"])
    labels = {o["label"] for o in result["outcomes"]}
    reconciled = {o["label"] for o in result["outcomes"] if o["step"] == "reconciled"}
    paid = len(reconciled)
    print(f"\nDemo summary: {paid}/{samples_count} sample invoice(s) flowed to the paid mark (RECONCILED).")
    return 0 if paid == samples_count else 1


if __name__ == "__main__":
    raise SystemExit(main())
