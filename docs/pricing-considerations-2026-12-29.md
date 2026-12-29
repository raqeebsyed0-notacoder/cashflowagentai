# Qafloor pricing — what must be considered before a price is set

> Historical checklist. Superseded 2026-12-29: founder ruled AED 8 per hire day (3 days 24, 7 days 56, 30 days 240) in `docs/pricing-decision-2026-12-29.md`. The AED 199 references below are the old estimate.

Status: working checklist for the pricing proposal. Raqeeb alone sets the price (hard stop).
Labels: measured / estimate / unknown — no invented numbers. Date: 2026-12-29.

## 1. What is sold, to whom
1. Product scope as it exists today: public sample demo, forecasts from stated assumptions, director approval, no funds move, no bank integration, sample data. What a buyer actually gets on day one.
2. Buyer: who signs and pays — SME director/owner, the bookkeeper as channel, or both.
3. Segment and geography: MENA, stating exactly which countries the evidence covers. Currency: AED / SAR / USD.
4. Wrapper rule: CashFlow is sold fourth under the AI Admin Department wrapper, never alone. The price must fit that wrapper offer.
5. Pilot first: every module earns one small paid pilot sold warm and delivered with evidence before automation. Roadmap: paid pilots Q2 2027.
6. The price in the repo today: AED 199 per tenant per month is an untested estimate (BUSINESS_MODEL.md). Nothing has been offered, tested or seen by a buyer.

## 2. Cost and margin the price must cover
7. Variable cost per task / run: 0.107467 USD for one recorded 17-node fleet run (measured); per-task cost for real usage is not measured yet — measure before any per-task pricing.
8. Fixed hosting and infra per tenant per month: not measured.
9. Human cost: onboarding, support minutes, time to first value.
10. Payment collection cost: bank transfer vs processor fees in MENA; who pays.
11. VAT and tax treatment: VAT not implemented; price assumed exclusive of VAT today. KSA 15%, UAE 5% — confirm the contracting entity's jurisdiction.
12. E-invoicing obligation if selling in KSA (ZATCA) or UAE — check with the law skills.
13. Data storage and retention cost per tenant (tenant data per day/month; deletion at expiry).
14. Customer acquisition cost (CAC) and sales cycle length; warm intro via bookkeepers is the claimed channel, cost unknown.
15. Unit economics formula to fill: price − (hosting + task cost + support + payment fees + tax) = margin per tenant per month, labelled with which inputs are measured, estimated or unknown.

## 3. Value and willingness to pay
16. Value metric: what scales with the value the buyer gets — tenants, users/seats, scenarios or forecasts, tasks, or per decision pack.
17. Evidence of willingness to pay: none yet. Van Westendorp or a simple price ladder with warm contacts — must be a real test, not an assumption.
18. Competitor and anchor prices for SME accounting / cash-flow / forecasting tools in MENA: none checked yet; any figure needs a dated source.
19. Price framing: the cost of a cash crunch or an accountant hour as the anchor; sell the outcome, not the software.
20. Price signals quality: a finance tool priced too low loses trust.

## 4. Packaging and structure
21. Tiers: free public demo (sample data) → paid pilot → subscription. State exactly what is in each.
22. Billing cadence: per-day hire (the legal docs mention a per-day hire agreement), monthly, annual; annual discount.
23. Structure: per tenant vs per seat vs usage add-ons; setup fee or not.
24. Limits, overage, what happens at the limit.
25. Discount policy, grandfathering, price change policy.
26. Refund, cancellation, trial length.

## 5. Legal, compliance and risk (use Claude law skills)
27. The limits line must match what is sold: "Estimates from stated assumptions. Not financial advice. No funds move. Sample data."
28. Data protection: KSA PDPL / UAE PDPL — lawful basis, retention, deletion at expiry, data export; the data protection addendum (DPA) a buyer may demand before paying.
29. Contracting entity, governing law and jurisdiction clause (legal docs currently say UAE), payment terms.
30. Invoicing and VAT obligations; consumer vs business buyer relevance.
31. No client naming anywhere in the price material.
32. Authority: the seat proposes, Raqeeb rules. Nothing goes on the pricing page or deck without his yes.

## 6. Proof to collect before the price is locked
33. What the price test measures: acceptance at 2–3 price points, time to first value, support minutes, cost per task, churn.
34. Kill / change rule: e.g. if fewer than X of Y warm pilots accept at price P, change the price or the value metric — state the number before testing.
35. Championship context: deadline 4 January 2027; Business Viability is 20% of the jury score. BUSINESS_MODEL.md and the deck (AED 199 estimate) must reconcile with whatever is proposed.

## Sources read for this list
- work/qf-prod/docs/BUSINESS_MODEL.md (price estimate, unit economics, go to market, roadmap)
- work/qf-prod/docs/CHAMPIONSHIP_CANVAS.md (business viability, gaps)
- work/AGENTS.md Work contract (revenue order, pilot first, no price until Raqeeb rules)
- Claude skills on this machine: ~/.claude/skills/pricing (SKILL.md + references), legal-risk-assessment, review-contract, compliance-check
