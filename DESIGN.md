---
name: Qafloor
description: A closed cash room with a director approval gate. Sample data only; no money moves.
colors:
  canvas: "#04121B"
  surface: "#0A1620"
  surface-2: "#0E1C26"
  ink: "#FFFFFF"
  ink-soft: "#D8D8D2"
  muted: "#A0A09A"
  faint: "#7C7C77"
  line: "#24313A"
  accent: "#93C5FD"
  accent-fill: "#1D4ED8"
  accent-strong: "#BFDBFE"
  accent-soft: "rgba(147, 197, 253, 0.16)"
  danger: "#FF9B9B"
typography:
  display: {fontFamily: "Sora, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif", fontSize: "clamp(30px, 4vw, 52px)", fontWeight: 700, lineHeight: 1.05, letterSpacing: "-0.02em"}
  body: {fontFamily: "Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif", fontSize: "16px", fontWeight: 400, lineHeight: 1.6}
  small: {fontFamily: "Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif", fontSize: "14px", fontWeight: 400, lineHeight: 1.5}
  mono: {fontFamily: "ui-monospace, SFMono-Regular, Cascadia Code, monospace", fontSize: "0.86em"}
rounded:
  sm: "8px"
  md: "14px"
  lg: "16px"
  xl: "22px"
  xxl: "26px"
  pill: "999px"
spacing:
  base: "22px"
  gap: "14px"
  narrow: "12px"
  max: "1200px"
  sidebar: "244px"
components:
  button-primary: {backgroundColor: "{colors.accent-fill}", textColor: "#FFFFFF", rounded: "{rounded.pill}", padding: "12px 18px"}
  button-ghost: {backgroundColor: "rgba(255,255,255,0.07)", textColor: "{colors.ink}", rounded: "{rounded.pill}", padding: "12px 18px"}
  card: {backgroundColor: "{colors.surface}", textColor: "{colors.ink}", rounded: "{rounded.md}", padding: "22px"}
---

# Design System: Qafloor

**Ruling, Raqeeb, 2 January 2027: one look on every page.** The sign in page is the reference: the storm canvas, glass cards, white text. The only accent is cobalt: #1D4ED8 for buttons, #93C5FD for text, lines and icons. No green, no white page, no second theme. This covers the landing, sign in, sign up, demo, chain, birth, hire, chat and settings. Where a line below disagrees, this ruling wins.

## Overview

**Creative North Star: "The quiet control room."** A dark, calm page where the owner looks at cash and decisions, not at decoration. The live /demo is one long scroll with four anchor views: Overview, Forecast, Approvals and Ledger. It uses a storm backdrop, a 1440px max width, a 244px sticky sidebar, Sora and Inter, and one cobalt accent. The app shell, the legal pages, the invite pages and the branded 401 share one canvas, one accent, one type pair and one footer. **Key Characteristics:** high contrast dark canvas, quiet surfaces, thin lines, no heavy shadows, one accent per surface, large type at the top, dense but orderly data below.

## Colors

**The palette character.** One canvas (#04121B), one step up for raised panels (#0A1620), near-white ink, and one cobalt accent (#93C5FD). Cobalt marks the primary action and the positive direction; red marks a negative cash point. There is no second accent.

### Primary / Secondary / Neutral
- **Canvas** (#04121B): live page background and every shell page.
- **Surface** (#0A1620): raised panels and cards. **Surface 2** (#0E1C26) and **Surface 3** (#14262F) step up for hover and inset wells.
- **Ink** (#FFFFFF): all primary text and icons.
- **Ink soft** (#D8D8D2), **Muted** (#A0A09A), **Faint** (#7C7C77): text tiers.
- **Line** (#24313A), **Line soft** (#18242B), **Line strong** (#3A4A54): hairlines and borders.
- **Accent** (#93C5FD): primary button and positive values, with a 0.16 soft tint and a 0.42 line.
- **Accent strong** (#BFDBFE): hover, focus and saved state.
- **Danger** (#FF9B9B): negative cash and rejected states.
- **Warn** (#FFD08A): caution states.

**Named Rules.** One accent per surface. If a screen needs a second accent, it is a state, not a theme.

## Typography

**Fonts:** Sora 400 to 900 for display and Inter 400 to 900 for body, self-hosted variable fonts in the app shell and loaded from Google Fonts on the landing. A system mono handles metadata. There is no second type pair.

### Hierarchy
- **Display** (Sora 700, clamp(30px, 4vw, 52px), line 1.05, tracking -0.02em): page title and hero.
- **Body** (Inter 400, 16px, line 1.6): panel copy, legal copy and ledger text.
- **Small** (Inter 400, 14px, line 1.5): chart notes, assumptions, table captions and footers.
- **Mono** (ui-monospace, 0.86em): dates, ids and amounts that must align.

The dashboard sizes the page title with clamp. The legacy page scales every size with `calc(N * var(--u))`, where `--u` is `min(100vw / 1357, 100dvh / 871)`. Nothing there is a fixed desktop pixel.

## Layout

The live page is a single scroll: max-width 1440px, 22px page padding, a 244px sidebar plus a 1fr column with a 22px gap, and a sticky sidebar. The overview metric grid is 4 columns with a 14px gap; the scenario strip is 2 columns; chart notes are 3 columns with a 12px gap; the approval grid is 1.35fr plus 1fr with a 26px gap; figures are 2 columns. Breakpoints: below 1180px the metrics go to 2 columns and the approval grid stacks; below 900px the page becomes one column with 14px padding; below 560px the metrics, scenario strip, approval grid, chart notes and figures all stack. The app shell uses a 1120px max width, 64px navigation and a 22px spacing base. The landing is a normal document flow. No real-phone verification is on record. UNVERIFIED.

## Elevation & Depth

No heavy drop shadows. Depth comes from surface steps and a thin line, not blur. The live panel uses a soft layer (`rgba(4,18,27,0.92)`) and a 1px inner highlight, not a large shadow. **Shadow vocabulary:** the app shell `--shadow: 0 24px 60px rgba(0, 0, 0, 0.55)` on raised cards; the landing CTA uses `0 0 40px hsl(224 76% 48% / 0.45)` at rest and 0.65 on hover. The stage uses a radial and linear vignette, never a box shadow.

## Shapes

- **Radius:** 8px small, 14px standard, 16px cards, 22px large panels, 26px hero surfaces, pill full. One scale across the shell, legal, invite and 401 pages.
- **Borders:** 1px #24313A for the dark shell, 1px rgba(255,255,255,0.16) for glass on the landing.
- **Clipping:** pills and round icon buttons; no clipping of panel edges.

## Components

- **Primary button:** cobalt fill, white label, full pill, 12px 18px. One per view.
- **Ghost button:** white at 0.07, dark label, full pill, 12px 18px. Secondary action.
- **Sidebar nav:** 244px sticky panel with Overview, Forecast, Approvals and Ledger anchors, an Agent link when signed in, and a Sign in or Sign out control.
- **Hero:** title, one-line explanation, and two buttons (See the forecast, Review the approval pack).
- **Metric card:** label, large value, one-line sublabel. Four across: cash position, expected inflows, expected outflows, lowest point.
- **Scenario card:** base case closing at day 90, and late case low with first negative date.
- **Chart panel:** legend (base, late 30 days, floor AED 0), inline SVG chart, and three notes (opening, base low, late low).
- **Approval pack:** read-only badge, pack status, figures in two columns, draft, assumptions and content hash.
- **Ledger table:** date, description, direction, amount; totals for inflows, outflows and closing at day 90.
- **App shell form, table and card:** #04121B canvas, #0A1620 surface, 14px standard radius, Sora headings, Inter body, cobalt primary action.
- **Agent cockpit:** its own aurora page with soul, instructions, skills, brain card and Telegram panel; separate stylesheet, not a dashboard view.
- **Legacy dashboard.py page:** the earlier 835x230 chart with rail cards and a single scroll. It is imported by app.py for a branch that is unreachable for real tenants and is used by tests. It is not the live /demo and is test-only.

## Do's and Don'ts

### Do:
- Do keep the live page on one ink color plus surfaces, with cobalt as the only accent.
- Do label every figure as sample, with an as-of date and the read-only state.
- Do show a gap, not a zero, when a day is missing from the ledger.
- Do use one accent per surface and reserve the cobalt fill for the primary action.
- Do keep the 1440px and 244px measures so the layout stays proportional.

### Don't:
- Don't add a second accent, a purple gradient or a heavy drop shadow to the live page.
- Don't render a real tenant with sample figures. The real-tenant hub must say no forecast is loaded.
- Don't use "sent", "paid" or "delivered" for a simulated action.
- Don't put fixed desktop pixels where the live page uses clamp or the legacy page uses `--u`.
- Don't ship a block that answers no question on the first screen.