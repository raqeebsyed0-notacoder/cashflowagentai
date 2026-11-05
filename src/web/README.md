# Approval screen (src/web)

Human-in-the-loop approval gate for the CashFlowEngine sample-data demo core.

## What it shows

For every labelled sample invoice the screen renders the four things the
approval gate exists to decide:

1. **Sample label** — e.g. `GCC SME — Dubai` / `SAUDI ENTERPRISE — Riyadh`
   (the `label` field from `src/demo/samples/*.json`).
2. **Draft** — the Gulf-Arabic message draft, with the `{{PAYMENT_LINK}}`
   placeholder kept untouched.
3. **Discount** — dynamic early-settlement discount breakdown:
   `rate% off → amount off → net payable`.
4. **Approval** — `Approve` / `Reject` buttons.

## Rules honoured by the UI

- Decide only from `PENDING_APPROVAL`; the buttons disable once the invoice
  reaches a terminal state (`APPROVED`, `REJECTED`, `RECONCILED`,
  `DISPATCHED`, `PARTIALLY_PAID`, `CANCELLED`).
- Approving records `approved_by=manager-1` and moves the invoice to
  `APPROVED` (then the screen shows the saved state back).
- Rejecting moves the invoice to `REJECTED` (terminal, never dispatched).

## Run

```bash
cd /home/euphoria/euphoria-v2/work/audit/cashflowagentai-2026-11-05/repo
python3 -m src.web.server          # listens on 127.0.0.1:8000
```

Then open <http://127.0.0.1:8000/>.

## Acceptance

```bash
# demo core still green
python3 -m pytest repo/tests/test_flow.py -q

# sample-data demo still flows to the paid mark
python3 src/demo/demo.py --samples src/demo/samples

# approval screen serves the page and saved state round-trips
python3 -m pytest repo/src/web/test_server.py -q
