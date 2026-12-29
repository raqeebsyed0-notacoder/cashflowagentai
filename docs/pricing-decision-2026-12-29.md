# Qafloor pricing decision — 2026-12-29

Founder ruling (Raqeeb, 2026-12-29), recorded by omh-tui. Labels: [decided] = founder ruling; [proposed] = waiting on the founder; [estimate] / [measured] / [unknown] as usual.

## Decided

- Price: **AED 8 per hire day**.
- Hire blocks: 3 days AED 24; 7 days AED 56; 30 days AED 240. Flat, no discount.
- Unit: one tenant, one calendar day, with a stated daily allowance (code default `daily_qa_quota` = 20 Qa questions a day). No unlimited use.
- Settlement: allowance per day, count per day, no rollover; top-up by buying another day or an extra allowance at the same rate, logged in the audit trail.
- Expiry: when the last day ends the sandbox is deleted and a deletion receipt is written (tenant, hire days, start, expiry, usage).
- Credits: charged on a delivered answer only; a question refused for missing data costs nothing (pre-flight gate, card t_fb033982).
- Buyer: the business owner or managing director. The bookkeeper is the channel, not the payer.
- VAT: price quoted excluding UAE VAT 5% (not implemented in the app).
- The earlier AED 199 per month estimate is withdrawn; any doc or deck still quoting it is stale.

## Proposed, waiting on the founder

- Contracting entity: the founder's licensed UAE company (name not yet given to me).
- Governing law: UAE (already the clause in `docs/legal/terms-of-service.md`).
- Pilot: the paid pilot is the 3-day hire (AED 24), fee credited to a longer hire if he continues.
- Refunds: none for a started day; monthly-style cancellation is simply not renewing.
- Submission time: 2 January 2027 rather than 4 January.

## Real cost behind the price (sources)

- Hosting: actual Northflank bill USD 0 for 29 Nov to 29 Dec 2026; list equivalent USD 3.60 a month = AED 0.435 a day for the whole service, before the database (list price unknown). Source: founder's read of the Northflank billing console, 2026-12-29; `docs/cost-per-day-2026-12-29.md`.
- Tokens: one recorded CashFlow working session (10 turns, 87 messages, 58 calls, 40 minutes) = USD 0.0213 (AED 0.08) by catalog arithmetic, not provider billing. Source: `CASH-FLOW-FORENSICS-2026-12-29.md`.
- The USD 0.107467 figure for a 17-node fleet run is a README claim, not an observed measurement (run directory absent on the forensic read). Relabelled in EVIDENCE, CANVAS, AGENT_CARD, BUSINESS_MODEL and the deck.
- Northflank is temporary; a shift to a sovereign UAE server is possible later (`docs/hosting-direction-2026-12-29.md`).

## Files updated with this ruling

- `docs/BUSINESS_MODEL.md` (price section, unit economics, TAM/SAM/SOM at AED 240 per 30-day hire)
- `docs/CHAMPIONSHIP_CANVAS.md` (1.3, 2.1, 2.3, 5.2, 10.1, 10.2)
- `docs/EVIDENCE.md`, `docs/AGENT_CARD.md` (run cost relabelled document claim)
- `deck/build_deck.py` -> `deck/deck.html` -> `Qafloor_Championship_Deck_v2.pdf`
- `docs/cost-per-day-2026-12-29.md` (decision block appended)
