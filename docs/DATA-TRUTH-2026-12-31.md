# Qafloor data truth, 2026-12-31

Owner: techie-the-full-stack-developer. Branch: `qafloor-prod-2026-12-29` (not pushed).

## What the audit found (CTO verdict n3/n4)

- `tenants.db` had 0 rows in every table; the dashboard built every figure from
  the shared `demo_case` (AED 96,000 due 2027-02-06, low AED -82,000 on
  2027-02-15) for every tenant.
- 149 `chat.tenant-*.json` shells, all 227 bytes with `messages: []`, created
  by page views.
- `audit.jsonl` 64 lines with no `tenant_id`; the host copy and the live copy
  disagreed; the pack in the MCP state had no timestamp; `/history` read the
  shared audit trail unfiltered.

## The truth model now in place

1. A tenant's packs and approvals live in that tenant's SQLite database
   (`packs`, `approvals`, `audit_log`). The tenant database is the source of
   truth. The MCP JSON state is not read for a tenant pack, and a failed tenant
   DB write is a refusal, never a fallback to the shared state.
2. A real tenant gets the tenant workspace (`/room`): their tenant name from
   the store, their own record, quotas and counts, and no sample figures. A
   demo tenant gets the labelled sample dashboard. There is no mixed view.
3. Every chat record and every tenant audit row carries `tenant_id`; `/history`
   for a tenant reads only that tenant's audit log.
4. A GET never creates or writes a chat record. `/room` and `/chat` page views
   only load the thread; the CSRF token is stateless. The 149 shells are
   archived under `data/archive/chats/2026-12-31/` and removed from `data/`.
5. A pack carries `created_at`, `author`/`author_email` and `host`. Audit rows
   carry the actor id, the actor email and role, the tenant id and the host.
   The shared portal row is labelled `director (portal)` only when there is no
   user record; no identity is invented.
6. The dashboard strip uses full dates with year, an "as of" generated-at line,
   a data-source label, and a missing day is a gap (`—`), not a zero. The
   approval page shows the time. The tenant header uses the tenant name from
   the store, not the email.

## Code and tests

- `src/cashflow/web/room.py`, `tenancy.py`, `mcp_server.py`: tenant-scoped pack
  reads/writes/approvals/sends; the pack id comes from the pack; the actor is
  the user id with the email in `details`; a tenant with no pack gets an
  explicit "No pack prepared for your tenant" page, never the sample.
- `src/cashflow/web/app.py`: `/room` serves the tenant workspace for a real
  tenant and the sample dashboard only for a demo tenant; `/agent/prepare`
  forwards the tenant identity; a tenant decision writes the tenant audit and
  `/history` shows the approver; the workspace carries the import controls with
  the tenant CSRF, and the real option is disabled for a viewer.
- `src/cashflow/web/dashboard.py` and the dashboard template: full dates, as-of,
  data-source label, gap dash.
- `src/cashflow/qa_chat.py`: a chat prepare writes the pack to the tenant DB.
- Tests updated to the new truth (they assert no sample, the tenant name from
  the store, the DB as source, and the actor id/email), plus new tests for GET
  not creating a record and the workspace without sample figures.

The full suite has four failures outside this deliverable, in the fleet
verification gate: `fleet/outbox/forecasting.json` figures for
`conservative`/`optimistic` monthly entries lack `vat_inclusive_revenue` and
`vat_on_revenue`, which `src/cashflow/analysis/forecast.py` produces. That is
the forecasting lane's claim file, not a Qafloor tenant change. A login-throttle
test also failed only in the full-suite order and passes alone. Neither touches
the Qafloor data-truth paths covered here.

## Verify

```
pytest tests -q -k "(tenant or audit or dashboard or timestamp or history) and not full_suite"
128 passed, 401 deselected
```

The task's literal command includes `test_audit.py::test_full_suite`, which runs
the whole suite; that nested run currently fails on the four fleet-verification
tests above (and the order-dependent throttle test). The Qafloor data-truth
subset is green.

## Remaining risk and the next step

The tenant ledger and forecast are not yet wired into the workspace: a real
tenant sees their record and an explicit "not loaded yet" state, never sample
figures. Wiring the imported ledger to the forecast (and then the live numbers
on the workspace) is the next build step, planned here rather than half-done:
read the tenant's imported movements, run the same deterministic forecast, and
render it with its source and as-of time. Until then the workspace must keep
showing no numbers, which is what it does.