# Qafloor cost per tenant-day — measured 2026-12-29

Source: founder read of the Northflank account billing (console figures reported to omh-tui on 2026-12-29, from Muse's read).
Billing period reported: 29 Nov to 29 Dec 2026. Holder: Raqeeb Syed. Account: Developer Sandbox, $0/month, $20 managed-resources allowance, 2 services, 2 databases, 1 project.

## What the bill actually says (measured)

| Line | Amount | Label |
|---|---|---|
| Actual charge for the period | $0 | measured |
| Invoices / prorated charges | none | measured |
| Egress, build, storage | $0 | measured |

## List equivalent for the qafloor-beta service (founder figure, not a charge)

| Resource | Rate | Qafloor | List price |
|---|---|---|---|
| CPU | $12 per vCPU per month | 1 vCPU share | $1.20 |
| Memory | $6 per GB per month | 0.25 GB share | $1.50 |
| Volume qafloor-beta-data | $0.15 per GB per month | 6 GB | $0.90 |
| Total before the database | | | **$3.60 / month** |
| Egress | $0.06/GB, first 100 GB free | | $0 |
| Database | rate not given | 1 database | unknown |

The $3.60 is inside the $20 managed-resources allowance, which is why the bill is $0 today. It is the number to use for a plan if the allowance disappears.

## Conversion (AED pegged at 3.6725 per USD)

- $3.60/month = **AED 13.22/month** = **AED 0.435/day for the whole service**.
- Per tenant-day by occupancy, one shared service: 1 tenant 0.44; 3 tenants 0.15; 5 tenants 0.09; 10 tenants 0.04; 20 tenants 0.02 AED.
- Hosting is a fixed cost, not a per-seat cost. It falls with occupancy.

## What this does to the price

- Founder ceiling: **8 to 9 AED per hire day** (2026-12-29). At 8 AED/day the hosting share is under 6% even with one tenant, under 1.2% at 5 tenants. Hosting cannot be the reason to go above it.
- Price is therefore a value price: cheap enough that an owner spends without thinking, paid by day because the job ends and the sandbox self-destructs.
- Cost lines still unknown: database list price, token cost on our default free model (tenant answers use the tenant's own model key, so that bill is his), support minutes. Labelled unknown, not estimated.

## Settlement (how "no unlimited" works)

- One hire day = one tenant + a stated daily allowance. The meter already exists in code: `daily_qa_quota` (default 20 questions per day) and the `quota_usage` table; each Qa question consumes 1; exhausted = the day stops.
- Top-up = buy another day or an extra allowance at the same unit rate, logged in the audit trail.
- No rollover, no open tap. On the last day ending, expiry deletes the sandbox and writes the deletion receipt (tenant, hire days, start, expiry, usage).
- Credits are charged on a delivered answer only: refused for missing data (pre-flight gate, card t_fb033982) means 0 charged.

## Token cost of a real CashFlow working session (forensic report, 2026-12-29)

Source: `CASH-FLOW-FORENSICS-2026-12-29.md` on the local `cashflow` profile, read by founder 2026-12-29.
Observed from local files: 5 sessions, 10 turns, 87 messages, 58 API calls, 40 min 49 s wall clock.
Tokens: 116,596 input, 7,969 output, 422,656 cache read, 3,200 reasoning.
Model: `deepseek/deepseek-v4.1-flash-1214` on Nous.
Catalog arithmetic at the recorded rates (input $0.1272/M, output $0.6156/M, cache read $0.0036/M): **USD 0.02125829** per whole session, about 2.13 cents = **AED 0.078**.
Label: catalog arithmetic, not provider billing (Hermes cost status unknown, no invoice seen).

Correction to earlier note: the USD 0.107467 figure for the 17-node fleet run is a README document claim. The run directory is absent on the node, so it is **not** an observed measurement and is not used for pricing.

What it means: a full active hire-day of talking (10 turns, a cash review, two approval attempts) costs about **AED 0.08** in tokens. With the host share (0.44 AED/day whole service) the total cost of one tenant-day is under 0.6 AED even alone, and about 1 to 6 percent of an 8 AED day. The 8 to 9 AED band is far above cost; it is a value price, not a cost price.

## Numbers still to come from the founder

- The exact per-day price inside the 8 to 9 band.
- The database list price (ask Muse on the next read).
