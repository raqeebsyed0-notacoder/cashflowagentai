# Qafloor product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- Primary: the owner of a small trading company, roughly 10 to 15 staff, who is not a finance specialist. They sit inside a closed, invite-only room.
- Secondary: the director who approves or rejects payment packs; a tenant admin who is an invited viewer; Qa, an agent with no human login.
- Situation: they need to know when cash hits the floor before it happens, what changed this week, and what needs their decision now.

## Product Purpose

Qafloor tells an SME owner when cash hits the floor: the opening position, the large invoice, the 90-day forecast and the risk of waiting. It lets a director move a payment date and prepare an approval pack, with a content hash so the director approves exactly what was shown. It answers questions in a tenant room with tools and citations. Qa computes with the deterministic engine, prepares packs, and never approves, rejects or sends money.

Success: the owner opens the room at the start of the week, sees cash today and runway, sees what changed, and approves or rejects one clear action. Nothing is sent without a director decision.

## Positioning

A closed, invite-only cash room for 10 to 15 sample users, built on the CashFlowEngine AI engine, with a director approval gate before any simulated send and no real money movement. Qa prepares; the director decides. It is not public finance SaaS and not a bank feed.

## Operating Context

- Workspace: one deployment, one repo. Live at https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/
- Entry: sign in with an invite, or open /demo read-only.
- Language: English only in this build. Arabic is a roadmap item, not built. TBD whether Arabic ships first.
- Data: a sample ledger, labelled sample everywhere. Real tenant data is not wired to the dashboard yet (see Capabilities).
- Scale: 10 to 15 invited sample users, not public SaaS.

## Capabilities and Constraints

Confirmed:

- Routes: / landing, /login sign-in, /demo public read-only sample, /room tenant room, /room/agent agent cockpit, /chat Qa chat, /portal approval room, /approval/<id> approval screen, /settings model brain, /history decision history, /export, /hire, /invite, /admin/invites, /preflight/upload, /import, /terms, /privacy, /agent/status JSON.
- Roles: owner, director and viewer (invited tenant admin). There is no separate admin role.
- Qa tools: forecast, actions, prepare, simulate. Chat exposes forecast, actions and prepare. No approve, reject or real-send tool. A bridge action outside those four returns 404.
- Director approval is bound to a pack and a content hash. Any edit voids the pack. A second send is refused. A rejected pack is refused too.
- Money: no real money moves. /demo and the demo tenant /room are read-only. A send is simulated and labelled.
- Sign-in: hashed single-use invite and session tokens, tenant expiry, daily Qa quota, tenant and global kill switch, audit log.
- Model brain: the tenant connects their own Nous Portal key or their own API key, encrypted at rest, masked to four characters, never the founder or host key. Without a verified brain Qa is deterministic and says so.
- Tenancy: the tenant id comes from the session cookie, never from the request body.
- Engine: deterministic 90-day forecast from a dated ledger. Scenarios are base, late_30 (30 days late) and early_2pct (2 percent early payment).
- Build: two surfaces in one repo. The landing is React and Vite (Sora). The signed-in dashboard is server-rendered Python and HTML (Inter). The agent cockpit is its own aurora page.

Constraints and undecided:

- Real tenant data is not on any dashboard. A real tenant /room shows a workspace hub with only the tenant record, counts and an import preview; the sample forecast is never rendered for them. CSV import is preview-only and writes nothing. TBD: when the real ledger and forecast ship, and who signs off.
- No bank feed, no receivables or payables ledger, no VAT register, no payment processor. These are not built.
- No native mobile app. Responsive web only.
- Arabic is not built. TBD.
- Pricing and commercial terms: TBD. The founder rules price, not this card.
- Hosting target is Northflank. The Vercel build is a shop window with ephemeral state, never the system of record. TBD: production host and data residency.
- Real-data gates: isolation suite on Postgres, security review, UAE PDPL legal review, email deliverability, model clean-run rate, owner interviews. Until then, sample data only.

## Brand Commitments

- Name: Qafloor is the product name. CashFlowEngine AI is the engine and championship working name. CashFlow is the internal repo name. Do not swap them in customer copy.
- Voice: plain, direct, no hype. Qa says it prepares. The director decides. Nothing is called sent unless it is simulated and labelled.
- Assets: two SVG wordmarks, light and black, in app/frontend/src/assets; a PNG logo 05 in the portal static folder; the dashboard carries the wave-circle mark inline.
- Constraints: no real money movement; sample data labelled; no invented metrics or testimonials.

## Evidence on Hand

- Live demo: /demo and the demo tenant /room render the sample dashboard from app/src/cashflow/demo_case.py.
- Architecture: ARCHITECTURE.md at the Qafloor home root, written 2027-01-01 from live code.
- Design sources: design/dashboard-aurora/SPEC.md and design/dashboard-mockup/SPEC.md. Not deployed.
- Founder inputs: vault projects/qafloor/inputs/ (17 files) and projects/qf-floor/inputs/ (4 files), filed 2026-12-31.
- Tests: full suite 551 passed, 2 skipped on 2027-01-01 (t_36b71af0).
- Absences: no pricing page, no Arabic, no real-data import wiring, no mobile app, no public signup.

## Product Principles

1. The number must come from code, never from the model. Qa computes; the model writes wording only.
2. One decision, one owner. Qa prepares, the director approves, and nothing is sent without that decision.
3. Sample is labelled everywhere. A user must always know whether they see real or invented figures.
4. The room is closed. Invite-only, tenant-scoped, no public signup.
5. Say what is not built. A page that shows nothing real must say so plainly.

## Accessibility & Inclusion

- Known: web only. The dashboard has a skip link, aria labels and focus states, but a full accessibility audit is not on record. TBD: target WCAG level and audit date.
