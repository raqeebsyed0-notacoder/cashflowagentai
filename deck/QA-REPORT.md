# Qafloor championship deck v2 - creative QA report

Date: 29 December 2026
Deck: `Qafloor_Championship_Deck_v2.pdf` - 14 pages, 960 x 540 pt, text based
Source: `deck/deck.html`, built by `deck/build_deck.py`
Template: Euphoria brand template, with the final Euphoria logo, Playfair Display, Inter and IBM Plex Mono, and the brand colours `#F5F3EF`, `#0A0A0A`, `#3290ED`.

## Plan check

- Business: Qafloor / CashFlowEngine AI.
- Channel: PDF pitch deck for the Create AI Agents Championship. No portal action was taken.
- Date: 29 December 2026. Submission due 4 January 2027.
- Goal: rebuild the deck to the brief's cover plus 12 content slides plus closing, with a labelled 2-minute demo slot on content slide 4.
- Audience: championship jury and portal reviewers, technical and non-technical.
- One message: a dated, arithmetic-checked answer that stops for a human decision.
- Judging number: `pdfinfo` reports 14 pages, inside the brief's 12 to 15 range; page 5 text contains `DEMO SLOT` and `SLIDE 4 OF 12`.
- Template: Euphoria brand template.

## Script checks

| Check | Result |
|---|---|
| Template: rendered from the Euphoria brand template | Pass |
| Logo: final light-bg logo on cream slides, final dark-bg logo on the dark cover and closing | Pass |
| Colours: sampled from `#F5F3EF`, `#0A0A0A`, `#3290ED`, white cards and the grey line | Pass |
| Fonts: Playfair Display for display, Inter for body, IBM Plex Mono for labels | Pass |
| Size and format: 16:9, 960 x 540 pt, 14 pages | Pass |
| Text: all copy is live text, not an image; page 5 carries the demo slot | Pass |
| Facts: every figure traced to `docs/EVIDENCE.md`, `docs/CHAMPIONSHIP_CANVAS.md`, `docs/AGENT_CARD.md` or `docs/BUSINESS_MODEL.md`; estimates labelled | Pass |
| Punctuation: no em dash or en dash anywhere in the deck | Pass |
| Client names: none. Competitor names appear only in the differentiation table, with no price or outcome claim | Pass |

## Fact traceability

| Figure in the deck | Source |
|---|---|
| 425 passed, 2 skipped, 0 failed, 169.76 s, commit c293e9f | `docs/EVIDENCE.md` 1.1 |
| 17 of 17 dispatches, nine verification verdicts, five crossings PASS, 73 figures reproduced | `docs/EVIDENCE.md` 1.3, `docs/AGENT_CARD.md` 3 |
| 0.107467 USD, 1,059,762 input tokens, 256,463 output tokens | `docs/EVIDENCE.md` 1.3, `docs/AGENT_CARD.md` 10, `docs/BUSINESS_MODEL.md` 3 |
| 15-tenant load test, isolation pass, 0 errors | `docs/EVIDENCE.md` 1.4 |
| 20 to 30 cases, 30 Dec 2026, owner Techie | `docs/EVIDENCE.md` 2, `docs/CHAMPIONSHIP_CANVAS.md` 12.4 |
| affordable in all three scenarios, tightest conservative, 365,000.00, 115,000.00, 250,000.00 | `docs/AGENT_CARD.md` 1 and 3.3 |
| AED 8 per hire day, 3 days 24, 7 days 56, 30 days 240; 300,000, 40%, 60,000, 0.5%, 120 clients, about 346M / 69M / 0.35M, AED 2,880 | `docs/BUSINESS_MODEL.md` 2 and 4, `docs/CHAMPIONSHIP_CANVAS.md` 2.3, `docs/pricing-decision-2026-12-29.md` |
| AED 25,000 to 40,000 first 90 days | `docs/BUSINESS_MODEL.md` 6 |
| 3 to 5 invited SMEs, Q1 2027 pilot | `docs/BUSINESS_MODEL.md` 7 |
| 5 to 50 staff, English first | `docs/CHAMPIONSHIP_CANVAS.md` 2.4, `docs/BUSINESS_MODEL.md` 6 |
| 60 to 90 seconds, founder story frame | `docs/BUSINESS_MODEL.md` 8 |
| 2-minute demo, 6-minute pitch, 4-minute deck, 1080p 16:9, face visible | Brief pages 9 and 10 (submission requirements, not metrics) |

## Look check

All 14 pages were rendered and checked. The automated DOM overflow check reported zero issues across all 14 slides. Visual inspection found no text overflow, no cut-off text, no content colliding with the footer, no overlapping boxes or columns, and no unreadable text.

Page 5 is the demo slot page. It is labelled `DEMO SLOT / SLIDE 4 OF 12` and carries the six-part 2-minute storyboard. No video is embedded; the PDF has 0 embedded files. That is intentional until the founder records the video. When the video exists, embed it on page 5, then re-run `pdfinfo` and the page 5 text check.

## Result

Pass. The deck is ready for founder review of exact copy. No portal action was taken and nothing was published. The founder story on page 13 is a frame for the founder's own words, not a biography. Estimates are labelled, and no metric is presented as measured when the repo has no measurement.
