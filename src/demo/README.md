# CashFlowEngine — sample-data demo core

Demonstrates the full invoice lifecycle of the **CashFlowEngine AI** GCC
B2B receivables fleet using a labelled sample dataset. No external database required.

## What the demo core contains

| Path | Purpose |
|---|---|
| `src/cashflow/__init__.py` | Package entry (`cashflow`) |
| `src/cashflow/discount.py` | Dynamic discount: `min(20.0, base_rate + days_overdue * 0.1)` |
| `src/cashflow/engine.py` | `CashFlowEngine` — lifecycle, approval gate, dispatch, settlement |
| `src/cashflow/gulf.py` | Gulf-Arabic draft builder (keeps `{{PAYMENT_LINK}}`) |
| `src/cashflow/models.py` | `Invoice`, `Status`, transitions |
| `src/cashflow/sample.py` | Sample invoice fixture |
| `src/demo/demo.py` | Sample-dataset loader + full demo flow with the approval screen |
| `src/demo/samples/gcc_sme.json` | **Label: `GCC SME — Dubai`** (45,000 AED, 10 days overdue) |
| `src/demo/samples/saudi_enterprise.json` | **Label: `SAUDI ENTERPRISE — Riyadh`** (120,000 SAR, cap-20 sample) |
| `src/demo/README.md` | This file |
| `tests/test_flow.py` | End-to-end acceptance suite |
| `requirements.txt` | `pytest>=8.0` (test runner only) |

## Sample-labelled dataset

Every sample invoice carries a `label` field:

- `GCC SME — Dubai` — 45,000.00 AED, due 2026-10-05 (10 days overdue), base rate 5%, discount 3.00%.
- `SAUDI ENTERPRISE — Riyadh` — 120,000.00 SAR, due 2026-04-01 (197 days overdue), base rate 8.00% → the discount hits the **20% cap**.

## Quick start

Run the demo non-interactively by default (auto-approves when the `--interactive` flag is not passed):

```bash
python src/demo/demo.py --samples src/demo/samples
```

Pass `--interactive` to prompt for approval decisions:
```bash
python src/demo/demo.py --samples src/demo/samples --interactive
```

The `--yes` flag controls auto-approval behavior: by default (`--yes` KEPT, lane owns the decision), the demo auto-approves all decisions in non-interactive mode. This was decided in L5 and is the lane's ownership.
```

## Flow implemented (blueprint §3)

```text
INGESTED -> RISK_SCORED -> DRAFTED -> PENDING_APPROVAL -> APPROVED -> DISPATCHED -> RECONCILED
```

Rules honoured:

- **Discount cap 20**: `min(20.0, base_rate + days_overdue * 0.1)`.
- **Gulf-Arabic draft** keeps the literal placeholder `{{PAYMENT_LINK}}` (never filled in the sample data).
- **Reject-no-dispatch**: `dispatch()` refuses a campaign that never reached `APPROVED` (rejected → `REJECTED` (terminal)).
- **Paid-without-approval**: `pay()` refuses an invoice that is not `DISPATCHED` (i.e. not approved then dispatched).
- **Sample-labelled**: `src/demo/samples/*.json` all carry a `label`.

## Acceptance criteria

| Criterion | How it is verified |
|---|---|
| README paths exist | the repo READMEs (README.md, technical.md, artifacts/README.md) list only real files |
| Sample invoice flows to paid mark | pytest `test_sample_invoice_runs_ingested_to_reconciled` |
| Approval screen works | pytest `test_terminal_states_are_reached_only_via_bundle` |
| Reject blocks dispatch | pytest `test_reject_blocks_dispatch` |
| Paid without approval refused | pytest `test_pay_without_approval_gated_before_dispatch` |
| Discount cap 20 | pytest `test_discount_caps_at_20` |
| Placeholder kept | pytest `test_draft_holds_payment_placeholder` |
| Discount grows daily until cap | pytest `test_discount_base_rate_grows_daily_until_cap` |
