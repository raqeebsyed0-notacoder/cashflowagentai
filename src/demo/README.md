# CashFlowEngine — sample-data demo core

Demonstrates the full invoice lifecycle of the **CashFlowEngine AI** GCC
B2B receivables fleet on **in-process SQLite** (stdlib only) using a
labelled sample dataset. No external database, no third-party runtime
package — just Python 3.12 + `sqlite3`.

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

- `GCC SME — Dubai` — 45,000.00 AED, due 2026-10-01 (10 days overdue), base rate 5%.
- `SAUDI ENTERPRISE — Riyadh` — 120,000.00 SAR, due 2026-01-15 (294 days overdue),
  base rate 8% → the discount hits the **20% cap**.

## Quick start

```text
APPROVAL SCREEN · GCC SME — Dubai
  Invoice : GCC-0107  (INV-2026-0107)
  Client  : Al-Amal Logistics LLC
  Amount  : 45,000.00 AED  due 2026-10-01  (35 days overdue)
  Discount: min(20, ...) = 5.50%  -> 2,475.00 AED off  -> net 42,525.00 AED
  ...
  Decision: approve (a)  /  reject (r)  /  quit (q)
```
cd /home/euphoria/euphoria-v2/work/audit/cashflowagentai-2026-11-05/repo

# 1. Install the test runner only
python3 -m pip install -r requirements.txt

# 2. Run the demo (auto-approve non-interactively)
python src/demo/demo.py --samples src/demo/samples --yes

# 3. Rerun the acceptance tests
python3 -m pytest repo/tests/test_flow.py -q
```

The demo runner prints the **approval screen** per sample:

```
APPROVAL SCREEN · GCC SME — Dubai
  Invoice : GCC-0107  (INV-2026-0107)
  Client  : Al-Amal Logistics LLC
  Amount  : 45,000.00 AED  due 2026-10-01  (10 days overdue)
  Discount: min(20, ...) = 6.00%  -> 2,700.00 AED off  -> net 42,300.00 AED
  ...
  Decision: approve (a)  /  reject (r)  /  quit (q)
```

For an **interactive** (human-manager) session, run with `--interactive`
(prompts for approve/reject/quit). The test suite drives the same
`run_demo` path but always auto-approves.

## Flow implemented (blueprint §3)

```
INGESTED -> RISK_SCORED -> DRAFTED -> PENDING_APPROVAL -> APPROVED -> DISPATCHED -> RECONCILED
```

Rules honoured:

- **Discount cap 20**: `min(20.0, base_rate + days_overdue * 0.1)`.
- **Gulf-Arabic draft** keeps the literal placeholder `{{PAYMENT_LINK}}`
  (never filled in the sample data).
- **Reject-no-dispatch**: `dispatch()` refuses a campaign that never reached
  `APPROVED` (rejected → `CANCELLED`).
- **Paid-without-approval**: `settle_payment()` refuses an invoice that is not
  `DISPATCHED` (i.e. not approved then dispatched).
- **Sample-labelled**: `src/demo/samples/*.json` all carry a `label`.

## Acceptance criteria

| Criterion | How it is verified |
|---|---|
| README paths exist | the repo READMEs (README.md, technical.md, artifacts/README.md) list only real files |
| Sample invoice flows to paid mark | pytest `test_sample_invoice_runs_ingested_to_reconciled` |
| Approval screen works | pytest `test_approval_screen_works` + demo run |
| Checker reruns tests | `python3 -m pytest repo/tests/test_flow.py -q` |
| reject-no-dispatch | pytest `test_reject_no_dispatch` |
| paid-without-approval refused | pytest `test_paid_without_approval_refused` |
| cap 20 | pytest `test_discount_cap_20` |
| placeholder kept | pytest `test_gulf_draft_keeps_payment_placeholder` |
