# src/cashflow/web

CashFlowEngine **approval screen** (demo core, stdlib-only).

The in-process `cashflow` engine has no web dependency, so this package is a
minimal stdlib HTTP surface over it: one page, one JSON receipt file, nothing
networked.

## Layout

| Path | Purpose |
|---|---|
| `app.py` | `http.server` surface: GET/POST approval routes, JSON receipt persistence, template rendering. |
| `templates/approval.html` | The approval page (tokens `@TOKEN@`, server-side substituted). |
| `static/style.css` | Page stylesheet. |
| `data/approvals.json` | Runtime receipt (created on first decision; written to repository root at `data/approvals.json`). |

## Routes

| Route | Verb | Effect |
|---|---|---|
| `/approval/<invoice_id>` | GET | Sample draft + dynamic discount + approve/reject form. A saved decision is shown back. |
| `/approval/<invoice_id>` | POST | `decision=approve|reject` (+ `by=…`). Saves the receipt to `data/approvals.json` and re-renders with the state change. |
| `/static/style.css` | GET | Stylesheet. |

## Decision semantics (engine guards preserved)

- Approve from `PENDING_APPROVAL` → `APPROVED` (recorded as `approved_by`).
- Reject from `PENDING_APPROVAL` → `REJECTED` (terminal: never dispatched).
- A non-APPROVED invoice can never be paid/reconciled (engine `PaymentGuardError`).
- Only one sample invoice is served: `CMPD-2026-11-05-0001` (invented sample data,
  no real merchant/gateway references).

## Run

```bash
python3 src/cashflow/web/app.py            # http://127.0.0.1:8123
# then open http://127.0.0.1:8123/approval/CMPD-2026-11-05-0001
```

## Verification

- Demo core checker stays green: `PYTHONPATH=src python3 -m pytest tests/test_flow.py -q` (8 passed).
- Wire verification: GET route returns `200` with the draft + discount; approve
  POST records `PENDING_APPROVAL -> APPROVED` in `data/approvals.json` and the
  re-rendered page shows the saved decision and new status; reject follows the
  same path to `REJECTED`.

C3: This tree follows append-only entries; rebase or overwrite is never performed.