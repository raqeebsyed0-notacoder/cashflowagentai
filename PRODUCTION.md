# Qafloor production readiness, invite-only beta

Date 2026-12-24. Pattern Mission Not Task + Short Leash + Board Meeting, GOP.
OMH omh-cto-loop, omh-verification-gate.

## What production ready means here
Closed room for 10 to 15 invited sample users. Not public SaaS. Not real
finance data. Live Qa workflow, exact figures, sample labelled, director
approval, refusal before approval, simulate once.

## Built
- Tenancy `src/cashflow/tenancy.py`: invite-only, roles owner/director/viewer,
  hashed single-use invite and session tokens, tenant expiry, daily Qa quota,
  tenant and global kill switch, audit log, tenant-scoped packs and approvals,
  export and delete. SQLite WAL persistent store now.
- Postgres mirror `db/schema_postgres.sql`: design sketch, tenant_id every
  table, RLS forced. Not applied live, auth-before-tenant-context and
  composite FK gaps named by critique. SQLite is the live store.
- Portal: selected logo 05 as-is, black white identity, `/room`, `/login`,
  `/invite/accept` tenant session, security headers incl HSTS, rate limits on
  agent bridge and invite accept, login fail limit.
- Agent bridge: forecast, actions, prepare, simulate. No approval route.
- CSV import `src/cashflow/import_csv.py`: validation, dedupe, Decimal totals,
  sample/real label required.
- Notify `src/cashflow/notify.py`: pack-ready email hook, dry-run outbox when
  SMTP unconfigured, no figures in email.
- Qa template `qa-template/`: own Nous free lane, never founder key, never
  approves, four tools, quota, stop conditions.
- Ops `scripts/qafloor_ops.py`: create tenant, invite, kill, backup, restore,
  15-user load and isolation test.

## Proof
- Tenancy tests 24, import/notify tests 13, bridge and portal tests green in
  scoped run 63 passed plus two-tenant portal test.
- Load test 15 tenants concurrent, isolation pass, 0 errors.
- Backup and restore drill readable.
- Full suite 264 passed, 2 skipped, 3 failed pre-existing at HEAD fa0e4e7
  (nested audit, readme paths since fixed, CSRF lifecycle).

## Hosted truth
- Vercel test https://qafloor-test.vercel.app is shop window only. State is
  ephemeral per instance, pack can disappear. Never system of record.
- Oracle tenancy raqeeb21, Riyadh, already exists. Always Free VM capacity
  hunter running, no VM yet, no PAYG. When VM lands: Docker portal, tenant DB
  on persistent volume, Qa worker concurrency cap 2, WAHA stack shares host.
- Northflank backup needs Raqeeb card signup. Not done, no spend.
- Hermes Qa not yet pointed at bridge. Needs VM or server access route.

## Gates before real data
Isolation suite green on hosted Postgres, security review, UAE PDPL legal
review, email deliverability test, free model 19 of 20 clean tool runs,
owner interviews. Any gate missing, sample data only.

## Kill rules
Cross-tenant leak stops invites. Hosted proof fails twice by 30 Dec, local
demo. 50 LinkedIn notes under 3 replies and 0 interviews parks scale.
Freeze 1 Jan, submit 4 Jan only with Raqeeb go.
