# AI Agent Business Canvas — Qafloor (all 48 questions)

Source: `Create AI Agents Championship` brief, p. 33 (12 sections, 4 questions each, 48 total).
Written: 2026-12-29, commit `c293e9f`, repo `work/qf-prod`.

Label legend used in every answer:

- **[measured]** — observed in this repository or in a run recorded in the repo.
- **[estimate]** — our own arithmetic or judgement, not a measurement; the assumption is stated.
- **[not measured yet]** — no data exists at this commit; we will not present a number as fact.
- **[not observed]** — a claim about the world or the live host that has not been checked here.

Consistency: these answers are the same story the pitch deck and portal answers must tell.
Where the brief's PDF and the portal disagree, the portal's final published technical and
eligibility instructions outrank the PDF (brief p. 29).

---

## 1. Problem

1.1 What specific problem does your agent solve?
The Director cannot hold cash, receivables, payables, risk and a future scenario in one head at once, and the question "can we expand without a cash crisis?" gets answered from separate reports at different times. The agent produces one dated, arithmetic-checked answer with the tightest month named, and stops for a human decision before anything is approved or sent. **[measured]** The expansion question is the primary demonstration and is answered by code from a labelled sample company.

1.2 Who experiences it, and how often?
UAE and Gulf SME owners and finance generalists who keep their own books or use a bookkeeper, and who make cash decisions several times a week. In the prototype the user is the single human Director; in the intended product it is the owner or finance lead. **[estimate]** Frequency is a design assumption; no interview data exists.

1.3 What does this problem cost in time or money?
Not measured yet. The repo has no time study, cost-of-error estimate or interview notes, so no figure is claimed. The only cost figure recorded is a README figure of 0.107467 USD for 17 nodes including the lead and 17 children with zero workflows executed; it is a document claim, not re-verified (the run directory was absent on the 2026-12-29 forensic read). **[document claim]** A recorded working session on the cashflow profile cost USD 0.0213 by catalog arithmetic (10 turns, 58 calls, 40 minutes) **[estimate]**. That is the cost of the demonstration, not the cost of the problem.

1.4 What evidence confirms the problem exists?
Concept evidence only: a working sample-data workflow, a deterministic expansion answer, and an approval gate. No customer interviews, survey, pilot or willingness-to-pay record was found. **[not observed]** The problem is asserted from the product's purpose, not validated with a user; this is a named gap in `docs/research/championship-readiness.md`.

## 2. Market Opportunity

2.1 How large is the addressable market?
Estimated bottom-up, not measured: assume 300,000 UAE private-sector establishments, of which 40% would buy a monthly finance-assistant subscription, at the founder's AED 8 per hire day, taken as AED 240 per 30-day hire. That gives a rough annual TAM of about AED 346 million. **[estimate]** Every input is an assumption; no official establishment count or willingness-to-pay figure was verified at write time. The figure is for sizing conversation, not for a filing.

2.2 What evidence shows demand for the solution?
No demand evidence yet: no interviews, survey, pilot, waitlist or signed interest. The repo has a sample-data demo and a local free-model lane, which show the product can run, not that anyone wants it. **[not measured yet]** This is the weakest Canvas section and is stated as such.

2.3 What are your TAM, SAM and SOM estimates?
- TAM (all UAE establishments that could buy): about AED 346 million a year, from 300,000 × 40% × AED 240 × 12. **[estimate]**
- SAM (first segment: trading, retail and wholesale SMEs with 5–50 staff and an in-house bookkeeper, UAE only): about AED 69 million a year, from an assumed 60,000 such firms at the same 40% and AED 240 per 30-day hire. **[estimate]**
- SOM (year-one capture of 0.5% of SAM): about AED 0.35 million a year, roughly 120 clients at AED 240 × 12. **[estimate]**
All three are arithmetic from stated assumptions, with no external source verified. Replace the establishment counts and the 40% with official data before any external use.

2.4 Which market segment will you target first?
UAE trading, retail and wholesale SMEs with 5–50 staff and a bookkeeper, who already produce invoices and receivables and need a cash view before a decision. English only at first; Arabic is a roadmap item. **[estimate]** The segment is a choice, not a validated beachhead.

## 3. Solution

3.1 What task does the agent complete end to end?
The Director asks whether the business can afford to expand without creating a cash crisis. The lead breaks that into six analysis areas, specialists investigate, verification recomputes every figure, strategy weighs three options, the gate verifies the recommendation, and operations prepares the permitted workflows without executing them. The result is a dated answer, the tightest month, the buffer remaining, and a request for the Director's decision. **[measured]** The scenario runs and the decision point stops before execution.

3.2 Why use an agent instead of an app or chatbot?
The task needs several independent analyses plus recomputation and a gate between layers; a chatbot would answer from memory and an app would need every rule built and checked by hand. The agent splits the work by role, recomputes in code, and refuses to let an unverified figure reach the recommendation. **[measured]** Five crossings between lead, specialists, verification, strategy and reporting each have a guard that stops the lane.

3.3 What triggers it and what result does it deliver?
Trigger: the Director's question, entered as a scenario request or a Director decision on the review page. Result: a recommendation with three scenarios, the tightest balance, the buffer against the Director's threshold, the checks that ran, and a prepared-but-unexecuted workflow set. **[measured]** The recorded run returns `affordable` in all three scenarios, tightest conservative with 365000.00 lowest balance and 115000.00 above the 250000.00 buffer.

3.4 What is already working in your prototype?
The expansion scenario end to end up to the decision point; deterministic arithmetic and independent recomputation; the Director review screen; the approval gate with CSRF and tenant scoping; the audit chain; the demo command that records a run and stops at the decision. **[measured]** Not working: any real execution after approval, any live tenant sign-in on the host, and any end-to-end accuracy or cost measurement.

## 4. Current Solutions

4.1 How do users solve this problem today?
By hand in a spreadsheet, in accounting software reports, or by asking an accountant or bookkeeper; often a mix, with the cash view assembled before a decision. **[estimate]** This is a description of the common pattern, not a survey result.

4.2 What tools, processes or workarounds exist?
Accounting packages produce reports; spreadsheets model scenarios; bookkeepers provide judgement; bank statements show actuals. The workarounds are manual consolidation, manual re-checking and scheduling a human before a commitment. **[estimate]** No competitor was queried or scored this session.

4.3 Where do these alternatives fall short?
Reports are periodic rather than decision-shaped; spreadsheets are only as good as the re-checks; human help is slow and expensive per question. The gap the product claims is a dated, arithmetic-checked, single answer that names the tightest month and waits for approval. **[estimate]** This is a positioning claim, not a measured comparison.

4.4 What would make users switch?
A decision they can defend: one number, the tightest month, the buffer, the assumptions and the audit trail, produced faster than their current routine and with a clear limit on what it will not do. **[estimate]** Nothing here is a tested switch trigger; no user has been asked.

## 5. Target Audience

5.1 Who benefits directly from the agent?
The owner or finance lead who makes the cash decision, and secondarily the bookkeeper or accountant who would otherwise re-perform the work. **[estimate]** The paying user may be the owner while the daily user is the finance lead; the brief's p. 17 example is the same split.

5.2 Who uses it, and who pays for it?
In the prototype the Director uses it and the Director pays. In the intended product the finance lead uses it and the business owner or managing director pays, with the bookkeeper as an optional channel partner. **[estimate]** No pricing has been sold or tested; the founder decided AED 8 per hire day on 2026-12-29 (3 days 24, 7 days 56, 30 days 240), not yet offered.

5.3 Which industries or communities are targeted?
UAE trading, retail and wholesale SMEs first, then Saudi and wider MENA; English first, Arabic later. **[estimate]** No industry was surveyed or selected from data.

5.4 How will you reach your first users?
Direct outreach to SME owners and finance leads, through accounting firms and bookkeepers as channel partners, plus a sample-data pilot that the buyer runs on their own labelled sample. **[estimate]** No campaign, budget or partnership is signed; this is a plan.

## 6. Ideal Customer Persona

6.1 Describe your ideal user and their daily tasks.
An owner or finance lead of a 5–50 person trading or retail business who reviews invoices, receivables and payables daily, checks cash before any commitment, and answers the board or a lender in plain terms. **[estimate]** Persona is designed from the product's use case, not observed.

6.2 What frustrations or constraints do they face?
Fragmented reports, timing mismatch between periods, fear of a cash surprise, cost of accountant time, and the need to show a defensible number. Constraints include limited staff and no dedicated FP&A role. **[estimate]** No interview or survey confirms these.

6.3 How frequently would they use the agent?
Several times a week for checks and before decisions, not continuously. **[estimate]** Frequency is a design assumption; no usage data exists.

6.4 What proof do you have from real users?
None at this commit. No interview, observation, test, pilot or willingness-to-pay record exists. **[not measured yet]** The only user-like evidence is the internal design review and the recorded scenario run.

## 7. Key Differentiators

7.1 What makes your solution hard to replace?
The combination of deterministic arithmetic, an independent recomputation, a gate between layers, and an approval record that names a decision and its content hash; replacing it means replacing the checking, not just the chat. **[estimate]** No competitor comparison has been measured, so "hard to replace" is a design claim.

7.2 What unique data, workflow or capability helps?
The labelled sample data with source ids, the verification lane that recomputes every figure, the audit hash chain, and the prepared-but-unexecuted workflow set that turns an answer into a governed action. **[measured]** These exist in the repo; their uniqueness against rivals is asserted, not tested.

7.3 How is it better than existing alternatives?
Faster to a decision-grade answer than assembling reports by hand, and with the checking built in rather than added afterwards. **[estimate]** This is a relative claim with no measured comparison; the brief warns against unsupported claims and against negative portrayals of competitors.

7.4 How will you demonstrate measurable value?
A before/after on the same task: time and cost to the current manual routine versus the agent, with the case count, retries and the approval wait stated. **[not measured yet]** The measurement is defined but has not been run.

## 8. Competitors

8.1 Who are your direct and indirect competitors?
Direct: SME accounting and finance-automation products such as Wafeq (Gulf invoicing and accounting), Zoho Books and Sage Business Cloud Accounting. Indirect: spreadsheets, bookkeepers and general chatbots. **[estimate]** Positioning is from public understanding at write time; none of these was queried, scored or contacted this session.

8.2 What are their strengths and limitations?
Strengths: installed base, invoicing and compliance features, accountant relationships. Limitations, as generally positioned: they produce records and reports more than a decision-grade cash answer, and the user still does the consolidation and the judgement. **[estimate]** No feature or price check was performed; avoid turning this into a competitor attack.

8.3 How do features, costs and outcomes compare?
Not measured. We make no price or outcome claim about any competitor; the comparison we can defend is our own measured arithmetic and verification results versus an untested manual routine. **[not measured yet]**

8.4 What is your sustainable competitive edge?
The verification and audit layer plus the governed approval path: the value is the trustworthy decision record, not the model text. **[estimate]** Whether that is defensible against incumbents is an open risk, not a proven moat.

## 9. Go To Market Plan

9.1 How will you acquire your first customers?
A small, direct pilot with UAE trading and retail SMEs reached through their bookkeepers, using sample data and a fixed price, then a reference case from the first few users. **[estimate]** No prospect list, campaign or signed pilot exists.

9.2 Which channels and partnerships will you use?
Direct outreach and the accounting-firm/bookkeeper channel, with a simple portal (no WhatsApp card in this build) and a public sample room for self-serve trial. **[estimate]** Partnerships are named as a channel, not contracted.

9.3 What is your 6 to 12 month launch plan?
Phase 1 (now to Jan 2027): finish the submission, live judge access and the evidence pack. Phase 2 (Q1 2027): pilot with a small set of invited SMEs on sample data. Phase 3 (Q2 2027): paid pilots and a reference case. Phase 4 (H2 2027): wider UAE rollout and a MENA plan. **[estimate]** Dates are a plan; no milestone has been met except the prototype itself.

9.4 How will you measure adoption and retention?
Sign-ups, first task run, repeat use in a week, approval decisions taken, and paid conversion if a price is tested; retention by active accounts per month. **[not measured yet]** The metrics are defined; no baseline or target is claimed.

## 10. Commercial Model

10.1 Who pays, for what unit and at what price?
The business owner or managing director pays per hire day for one tenant, with a stated daily allowance and no unlimited use: top-up by buying another day at the same rate, no rollover, sandbox deleted when the last day ends. **[decided]** Founder ruling 2026-12-29: AED 8 per hire day, blocks of 3 days (24), 7 days (56) and 30 days (240), flat, no discount; quoted excluding UAE VAT 5%. Not yet offered or tested.

10.2 What does one completed task cost, including retries?
Not measured yet. The only recorded figure is a README figure of 0.107467 USD for a 17-node fleet run with the lead and 17 children, zero workflows executed; it is a document claim, not re-verified (run directory absent on the 2026-12-29 forensic read). A recorded CashFlow working session (10 turns, 87 messages, 58 calls, 40 minutes) cost USD 0.0213 (AED 0.08) by catalog arithmetic, not provider billing. Neither is a per-task cost, and neither may be divided to invent one. **[document claim / estimate]**

10.3 How do usage and customer volume affect margin?
Expected direction, not modelled: model and tool costs scale with use while hosting and the verification code are largely fixed per tenant, so margin improves with volume if the unit cost stays flat. **[estimate]** No margin curve, break-even or fixed/variable split has been measured.

10.4 How will you fund or sustain the solution?
Revenue from monthly subscriptions, with the champion prototype funded by the founder's own time and existing infrastructure; no external raise is planned or committed for this submission. **[estimate]** No funding amount, budget or spend is recorded; `PRODUCTION.md` records that a paid backup needs a card signup and is not done, with no spend.

## 11. Operational and Agent Model

11.1 Which models, tools and data does it use?
The Hermes runtime chooses MCP tool calls; the model writes prose and plans, while `CashFlowEngine` and the analysis modules compute the figures in Python. MCP exposes exactly four tools: `run_forecast`, `list_actions`, `prepare_pack`, `simulate_send`, with no approval tool. Data is the labelled sample company and labelled expansion scenario, plus the tenant's own imported sample or real data when that path is live. **[measured]** The model provider and tenant brain are configured per environment; the tenant Qa lane uses the tenant's own key, never the host key.

11.2 What are the workflow and approval points?
Trigger → plan → six specialists → verification → strategy → gate → prepared workflows → Director decision → (only after approval) permitted execution. Approval is required for anything that commits, moves money or contacts an outside party; the recorded run prepares three workflows and executes none. **[measured]** The portal gate is authenticated, CSRF-protected and tenant-scoped; the MCP approval path is the labelled stand-in command and is unsigned.

11.3 How are user data and access protected?
Sample data only in the demo; invite-only tenancy with hashed single-use invite and session tokens, tenant scoping, HttpOnly/SameSite cookies, security headers and CSRF on the room and approval POSTs. **[measured]** Limits: one shared director credential per instance, unsigned state writable by a writer, no DPA or data-residency statement, no `/terms` or `/privacy` at this commit, and no scheduled audit verification. Real customer data is out of scope until those are closed.

11.4 What tests, failures and retests prove reliability?
Full suite 425 passed, 2 skipped at `c293e9f` in 169.76 s; the recorded 17-node run with 17/17 dispatches, nine verdicts, five crossings passing, and 73 figures reproduced by independent recomputation; three consecutive runs with byte-identical artefacts. **[measured]** Known failures and gaps are disclosed: backup drill `ok=false` without an audit file, no uptime monitor, `/health` liveness only, immutable static assets, no migration runner, no `pip-audit` report, no live tenant sign-in observed. No end-to-end accuracy run has yet been retested.

## 12. Key Partners and Scale

12.1 Which partners or platforms are essential?
Hermes and the OMH runtime for the fleet, a model provider for prose and planning, a host with a persistent volume and backups for the tenant portal, and accounting firms/bookkeepers as the channel. **[estimate]** No partnership is signed and no host contract beyond the current free tier is documented; the current host is a platform-managed `*.code.run` endpoint.

12.2 What dependencies and risks could block growth?
Model cost and availability, host volume and backup, a single shared credential, no migration runner, no uptime monitor, and the absence of real-data legal review (PDPL, VAT/ZATCA, DPA). **[estimate]** These are named from the repo's own gap research, not from a risk assessment.

12.3 How will you handle more users and requests?
Per-instance isolation, a persistent volume, a tenant DB with expiry and quotas, a queue for the Qa worker with a concurrency cap, and a documented backup/restore drill. **[estimate]** The current build is one instance on one volume; horizontal scaling, load testing beyond the recorded 15-tenant direct-store test, and rate-limit tuning are not done.

12.4 What resources and milestones come next?
Milestones: a live judge test path with a real invite sign-in; 20–30 case results with accuracy, time and cost per task; a `pip-audit` report and pinned lockfile; a rehearsed backup restore with `ok=true`; then a paid pilot. Resources: one engineer plus model credit and hosting; no external funding committed. **[estimate]** The readiness plan sets these for 29 Dec 2026 – 4 Jan 2027; only the first is partly in motion at this commit.