# Business model — Qafloor / CashFlowEngine AI

Written: 2026-12-29, commit `c293e9f`, repo `work/qf-prod`.

This is a prototype business model, not a filed plan. Every number is labelled:
**[measured]** = observed or recorded in the repo, **[estimate]** = our arithmetic or
judgement with the assumption stated, **[not measured yet]** = no data exists. No external
source was verified at write time: the web search tool was unavailable in this environment,
so market figures below are bottom-up estimates, not quoted market reports. Replace them
with official counts before any external use.

The product: an AI CFO for UAE SMEs. A Director asks a cash question; the Hermes lead plans
it, specialists investigate, verification recomputes every figure, strategy weighs options,
the gate verifies, and the Director approves before any workflow is prepared for execution.
The arithmetic is code; the model writes prose. Sample data only; simulated send; no money
moves. **[measured]** See `README.md` and `DEMO.md`.

---

## 1. The offer

- **What is sold:** a monthly CFO-assistant seat for one business (tenant), covering the
  cash, receivables, payables, risk and scenario questions the Director asks, with a
  prepared, approved, unexecuted workflow set.
- **Who pays:** the business owner or managing director; the daily user is usually the
  finance lead. **[estimate]**
- **What is not sold:** real banking or payment execution, tax filing, audit, or legal
  advice. Sending is simulated; no money moves. **[measured]**
- **Why an agent rather than software:** the decision needs several analyses plus recomputation
  and a gate between layers; the agent separates those roles and refuses an unverified figure.
  **[measured]** for the design; **[estimate]** for the buyer benefit.

## 2. Price — founder ruling 2026-12-29, not yet tested with a buyer

| Item | Value | Label |
|---|---|---|
| Price | **AED 8 per hire day** | **[decided]** founder ruling 2026-12-29; not offered or tested with a buyer |
| Hire blocks | 3 days AED 24; 7 days AED 56; 30 days AED 240 | **[decided]** arithmetic, flat, no discount |
| Unit | one tenant, one calendar day, with a stated daily allowance (code default 20 Qa questions, `daily_qa_quota`) | **[decided]**; the allowance number is the code default, not a tested limit |
| Unlimited use | none: allowance per day, top-up by buying another day at the same rate, no rollover | **[decided]** |
| Expiry | when the last day ends the sandbox is deleted and a deletion receipt is written | **[measured]** design in `docs/legal/data-terms.md` |
| Credits | charged on a delivered answer only; a question refused for missing data costs nothing | **[decided]** pre-flight gate, card t_fb033982 |
| Add-ons | per-run or per-task heavy use — not priced | **[not measured yet]** |
| VAT | price quoted excluding UAE VAT 5%; not implemented in the app | **[decided]** cited term; no VAT logic in the import or analysis path |
| Discounts | none | **[decided]** |

See `docs/pricing-decision-2026-12-29.md` and `docs/cost-per-day-2026-12-29.md`. The earlier
AED 199 per month estimate is withdrawn. A per-task price is still deliberately not set:
cost per task is not measured, so a per-task price would be invented.

## 3. Unit economics

| Line | Value | Label |
|---|---|---|
| Revenue per tenant per day | AED 8 (30-day hire AED 240) | **[decided]** founder ruling 2026-12-29 |
| Model cost per completed task | not measured | **[not measured yet]** |
| Retries per task | not measured | **[not measured yet]** |
| Token cost of a recorded working session | USD 0.0213 (AED 0.08) for 10 turns, 87 messages, 58 calls, 40 min on the cashflow profile | **[estimate]** catalog arithmetic, not provider billing (forensic report 2026-12-29) |
| Hosting per tenant per day | real bill USD 0 for 29 Nov to 29 Dec 2026; list equivalent USD 3.60 a month = AED 0.435 a day for the whole service (0.44 alone, 0.09 at 5 tenants) | **[measured]** bill; **[estimate]** list equivalent; database list price unknown |
| Human review of consequential decisions | every consequential decision by the Director; the Director's time is not monetised | **[measured]** design; cost not measured |
| Cost of the recorded fleet run | 0.107467 USD for one 17-node run per README | **[document claim]** not re-verified; the run directory was absent on the 2026-12-29 forensic read |
| Gross margin | hosting plus tokens under about 0.5 AED per tenant-day against an 8 AED day | **[estimate]**; database list price and support minutes unknown |
| Break-even | cannot be computed without fixed costs, hosting and retention | **[not measured yet]** |

Direction, not a result: model and tool costs scale with use while much of the verification
and hosting is fixed per tenant, so margin should improve with volume if unit cost stays flat.
That is an **[estimate]**. The README run cost is a fleet run, not a per-task cost, and must
not be divided by seventeen.

What is needed to make this real: one completed task with model, tool and hosting cost plus
retries; a fixed/variable cost split; support minutes; and churn. Until then the honest
statement is: price is a founder decision not yet tested, cost per task is unmeasured, and
the margin is known only as far as the hosting bill and the forensic session allow.

## 4. Market — TAM, SAM, SOM with sources

All figures are annual, AED, bottom-up. Assumptions are stated so they can be replaced.

| Measure | Value | Method | Source status |
|---|---:|---|---|
| TAM — UAE establishments that could buy | about AED 346M | 300,000 establishments × 40% buying × AED 240 per 30-day hire × 12 | **[estimate]** establishment count and 40% are assumptions; no external source verified |
| SAM — first segment: trading, retail, wholesale, 5–50 staff, UAE only | about AED 69M | 60,000 such firms × 40% × AED 240 × 12 | **[estimate]** segment count and 40% are assumptions |
| SOM — year-one capture at 0.5% of SAM | about AED 0.35M, roughly 120 clients | 0.5% × AED 69M ÷ (240 × 12) | **[estimate]** capture rate is a judgement |

Sources to verify before external use, and what each would settle: UAE Ministry of Economy or
IMF/World Bank SME establishment counts (the 300,000 and 60,000 bases); a pricing or
willingness-to-pay study (the 40% and the AED 8 per day acceptance); and a bottom-up sales-capacity
calculation (the 0.5% capture). None of these was checked here. The market is UAE first, then
MENA; the numbers above are UAE only.

Sanity check for a reader: at AED 240 × 12, one client is worth AED 2,880 a year, so about
120 clients produce the SOM. That is a small base, which is why the segment and the capture
rate, not the market size, are the real risks.

## 5. Competitors (2–3)

Positioning is from general public understanding at write time. **No competitor was queried,
scored or contacted, and no competitor price was checked.** Treat the table as a starting map,
not a verified comparison.

| Competitor | What it is | Strengths | Limitations, as generally positioned | How Qafloor differs |
|---|---|---|---|---|
| Wafeq | Gulf invoicing, accounting and compliance for SMEs | Local invoicing, tax and compliance features, accountant familiarity | Reports and records more than a decision-grade cash answer; the user still consolidates and judges | One dated answer with the tightest month and a recomputation gate; approval before action |
| Zoho Books | Cloud accounting and automation for small businesses | Broad feature set, integrations, established base | Accounting software plus automations; the CFO question and its checks sit around it, not inside a verified decision flow | Agent workflow with independent recomputation and an audit trail; not a general ledger replacement |
| Sage Business Cloud Accounting | Mid-market accounting software | Mounting installed base, accounting depth, accountant channel | Record-keeping and reporting; the decision-grade scenario and human approval gate are not its centre | CFO decision framing plus a prepared-but-unexecuted workflow set and a named approval record |

Avoid turning this into a competitor attack: the brief asks for strengths, limitations and
positioning, and forbids unsupported claims and negative portrayals. The defensible claim is
ours: measured arithmetic and verification results versus an untested manual routine.

## 6. Go to market

- **Beachhead:** UAE trading, retail and wholesale SMEs with 5–50 staff and a bookkeeper,
  English first. **[estimate]**
- **First users:** a small direct pilot with invited SMEs on sample data, reached through
  their bookkeepers, with a fixed price and a defined success test (a decision-grade answer
  and a measured time/cost comparison). **[estimate]** No prospect list or signed pilot exists.
- **Channels:** direct outreach to owners and finance leads; accounting firms and bookkeepers
  as channel partners; the public `/demo` sample room for self-serve trial; referral from the
  first pilot users. The build is a pure portal with no WhatsApp card. **[measured]** for the
  product; channel mix is a plan. **[estimate]**
- **Partnerships:** accounting/bookkeeping practices, and later a host or platform partner.
  None signed. **[not observed]**
- **Launch budget estimate:** no marketing spend is committed. A rough first-90-days outlay of
  AED 25,000–40,000 (hosting, model credit, content and outreach) is an **estimate** for
  planning; it is not quoted from a vendor or a budget, and any paid backup or hosting spend
  needs the founder's approval. **[estimate]**
- **Adoption metrics:** sign-ups, first task run, repeat use within a week, approval decisions
  taken, paid conversion if a price is tested, and active accounts per month. The metrics are
  defined; no baseline or target is claimed. **[not measured yet]**

## 7. Roadmap and funding

| Phase | Window | Measurable milestone | Owner |
|---|---|---|---|
| 1. Submission readiness | now – 4 Jan 2027 | live judge access, 20–30 case results with accuracy/time/cost, `pip-audit`, pinned lockfile, clean restore drill | Techie / Phobia |
| 2. Pilot | Q1 2027 | 3–5 invited SMEs on sample data, first completed tasks and a time/cost comparison | founder + Techie |
| 3. Paid pilots | Q2 2027 | first paid conversion at a tested price, one reference case | founder |
| 4. UAE rollout | H2 2027 | repeatable onboarding, retention baseline, MENA plan | founder + team |

Funding: the submission is founder-funded on existing infrastructure; no external raise is
planned or committed for it. No funding amount is recorded. A paid Northflank backup needs a
card signup and is not done, with no spend (`PRODUCTION.md`). Any host, backup or model spend
above the current free tier is a founder decision, not a seat decision. **[measured]** for the
spend status; **[estimate]** for the roadmap timing.

Risks to the plan: model cost and availability; one shared director credential; no migration
runner, no uptime monitor and no restore rehearsal on live data; and the absence of real-data
legal review (PDPL, VAT/ZATCA, DPA). These are named from the repo's own gap research, not
from a risk assessment. **[measured]** as repo facts; **[estimate]** as business risk.

## 8. Founder story — frame for the founder's own words

I have no verified biography for Raqeeb, so I will not invent one. Any personal history written
here would be fiction, and the brief asks for an authentic story. This section is the frame the
pitch needs; Raqeeb should replace it with his own words.

The story must answer five things:

1. **The moment:** what specific cash or decision situation made the problem real to the founder.
2. **Why now:** why an agent with verified arithmetic is useful now, not five years ago.
3. **Why this team:** the skills that build it, the industry or operational knowledge, and who
   owns AI development, product delivery and customer learning.
4. **The long-term vision:** from a single Director's decision tool to a wider finance workforce,
   and what that must not become (autonomous money movement without approval).
5. **The gap and how it is covered:** what the team cannot yet do alone (for example design,
   growth or legal review) and which partner or hire covers it.

Suggested shape for the deck: 60–90 seconds, one concrete situation, one decision it changed,
one thing the team built because of it, and one limit stated openly. No lengthy personal history
and no unrelated career list (brief p. 27).

## 9. What would change these numbers

- A verified establishment count and a pricing test: the 40% conversion and the AED 8 per day price.
- One completed task with real retries and hosting: cost per task, and therefore margin.
- A pilot with signed users: conversion, retention and whether the segment is right.
- A second tenant and a measured restore: whether the single-instance model scales or must split.

Until those exist, the business model is a hypothesis with a clear price hypothesis, and the
strongest measured facts are the demo run cost, the 425-test suite and the absence of demand
evidence.