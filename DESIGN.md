---
name: Qafloor
description: A closed cash room with a director approval gate. Sample data only; no money moves.
colors:
  canvas: "#04121B"
  ink: "#FFFFFF"
  glass: "rgba(255,255,255,0.11)"
  glass-strong: "rgba(255,255,255,0.17)"
  line: "rgba(255,255,255,0.16)"
  accent: "hsl(119 99% 46%)"
  accent-soft: "rgba(52,211,153,0.16)"
  danger: "#FF9B9B"
  shell-accent: "#3290ED"
typography:
  display: {fontFamily: "Sora, system-ui, sans-serif", fontSize: "clamp(30px, 4vw, 52px)", fontWeight: 700, lineHeight: 1.05, letterSpacing: "-0.02em"}
  headline: {fontFamily: "Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif", fontSize: "clamp(30px, 4vw, 52px)", fontWeight: 600, lineHeight: 1.1, letterSpacing: "-0.02em"}
  body: {fontFamily: "Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif", fontSize: "16px", fontWeight: 400, lineHeight: 1.6}
  small: {fontFamily: "Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif", fontSize: "13px", fontWeight: 400, lineHeight: 1.5}
  mono: {fontFamily: "ui-monospace, SFMono-Regular, Cascadia Code, monospace", fontSize: "0.86em"}
rounded:
  sm: "10px"
  md: "16px"
  lg: "22px"
  pill: "999px"
spacing:
  base: "22px"
  gap: "14px"
  narrow: "12px"
  max: "1440px"
  sidebar: "244px"
components:
  button-primary: {backgroundColor: "{colors.accent}", textColor: "#04121B", rounded: "{rounded.pill}", padding: "12px 18px"}
  button-ghost: {backgroundColor: "rgba(255,255,255,0.07)", textColor: "{colors.ink}", rounded: "{rounded.pill}", padding: "12px 18px"}
  card-glass: {backgroundColor: "{colors.glass-strong}", textColor: "{colors.ink}", rounded: "{rounded.lg}", padding: "22px"}
  metric-card: {backgroundColor: "{colors.glass}", textColor: "{colors.ink}", rounded: "{rounded.md}", padding: "16px 18px"}
---

# Design System: Qafloor

## Overview

**Creative North Star: "The quiet control room."** A dark, calm page where the owner looks at cash and decisions, not at decoration. The live /demo is one long scroll with four anchor views: Overview, Forecast, Approvals and Ledger. It uses a storm backdrop, a 1440px max width, a 244px sticky sidebar, Sora and Inter, and one green accent. The app shell keeps a black-and-white editorial look with blue actions. The landing keeps the founder's green CTA. Three surfaces, three palettes, one product truth: Qa computes, the director decides. **Key Characteristics:** high contrast dark canvas, glass panels, thin white lines, no heavy shadows, one accent per surface, large type at the top, dense but orderly data below.

## Colors

**The palette character.** Nearly black-teal, near-white, and one green. Glass is white at low alpha, never an opaque card. Green marks the primary action and the positive direction; red marks a negative cash point. Blue is the app-shell action color. The legacy Python-rendered dashboard uses #0A0D12 with no green; it is test-only and not the live page.

### Primary / Secondary / Neutral
- **Canvas** (#04121B): live page background and the legacy page's #0A0D12.
- **Ink** (#FFFFFF): all primary text and icons.
- **Glass** (rgba(255,255,255,0.11)): panels and cards.
- **Glass strong** (rgba(255,255,255,0.17)): raised panels and the hero surface.
- **Line** (rgba(255,255,255,0.16)): hairlines and borders.
- **Muted** (rgba(255,255,255,0.74)) and **Faint** (rgba(255,255,255,0.54)): text tiers.
- **Accent** (hsl(119 99% 46%)): primary button and positive values, with a 0.16 soft tint and a 0.42 line.
- **Danger** (#FF9B9B): negative cash and rejected states.
- **Shell accent** (#3290ED light / #1F6FBD dark): app-shell buttons and links, with #5AA9F5 / #175A99 for hover and focus.

**Named Rules.** One accent per surface. If a screen needs a second accent, it is a state, not a theme.

## Typography

**Fonts:** Sora 400 to 700 and Inter 400 to 700 from Google Fonts on the live page. Questrial and Playfair Display are local in the app shell. A system mono handles metadata.

### Hierarchy
- **Display** (Sora 700, clamp(30px, 4vw, 52px), line 1.05, tracking -0.02em): page title and hero.
- **Headline** (Inter 600, same clamp): section headings such as "Cash position and expected flows".
- **Body** (Inter 400, 16px, line 1.6): panel copy and ledger text.
- **Small** (Inter 400, 13px, line 1.5): chart notes, assumptions and table captions.
- **Mono** (ui-monospace, 0.86em): dates, ids and amounts that must align.

The dashboard sizes the page title with clamp. The legacy page scales every size with `calc(N * var(--u))`, where `--u` is `min(100vw / 1357, 100dvh / 871)`. Nothing there is a fixed desktop pixel.

## Layout

The live page is a single scroll: max-width 1440px, 22px page padding, a 244px sidebar plus a 1fr column with a 22px gap, and a sticky sidebar. The overview metric grid is 4 columns with a 14px gap; the scenario strip is 2 columns; chart notes are 3 columns with a 12px gap; the approval grid is 1.35fr plus 1fr with a 26px gap; figures are 2 columns. Breakpoints: below 1180px the metrics go to 2 columns and the approval grid stacks; below 900px the page becomes one column with 14px padding; below 560px the metrics, scenario strip, approval grid, chart notes and figures all stack. The app shell uses a 1120px max width, 64px navigation and a 16px base text step. The landing is a normal document flow. No real-phone verification is on record. UNVERIFIED.

## Elevation & Depth

No heavy drop shadows. Depth comes from glass, blur and a thin light line. The live panel uses a soft layer (`rgba(4,18,27,0.92)`) and a 1px inner highlight, not a large shadow. **Shadow vocabulary:** the app shell `--shadow: 0 24px 60px rgba(0,0,0,0.55)` on raised cards; the landing CTA uses `0 0 40px hsl(119 99% 46% / 0.45)` at rest and 0.65 on hover. The stage uses a radial and linear vignette, never a box shadow.

## Shapes

- **Radius:** live panels 22px, cards 16px, small controls 10px, pills full; the app shell uses 14px standard and 8px small; the legacy dashboard uses 24u to 26u cards and 18u pills.
- **Borders:** 1px white at 0.16 alpha for glass, 1px #242424 for the dark shell, 1px #E5E5E5 for the light shell.
- **Clipping:** pills and round icon buttons; no clipping of glass edges.

## Components

- **Primary button:** green fill, dark label, full pill, 12px 18px. One per view.
- **Ghost button:** white at 0.07, dark label, full pill, 12px 18px. Secondary action.
- **Sidebar nav:** 244px sticky panel with Overview, Forecast, Approvals and Ledger anchors, an Agent link when signed in, and a Sign in or Sign out control.
- **Hero:** title, one-line explanation, and two buttons (See the forecast, Review the approval pack).
- **Metric card:** label, large value, one-line sublabel. Four across: cash position, expected inflows, expected outflows, lowest point.
- **Scenario card:** base case closing at day 90, and late case low with first negative date.
- **Chart panel:** legend (base, late 30 days, floor AED 0), inline SVG chart, and three notes (opening, base low, late low).
- **Approval pack:** read-only badge, pack status, figures in two columns, draft, assumptions and content hash.
- **Ledger table:** date, description, direction, amount; totals for inflows, outflows and closing at day 90.
- **App shell form, table and card:** black surface, 14px radius, blue accent buttons, Playfair display headings, Questrial body.
- **Agent cockpit:** its own aurora page with soul, instructions, skills, brain card and Telegram panel; separate stylesheet, not a dashboard view.
- **Legacy dashboard.py page:** the earlier 835x230 chart with rail cards and a single scroll. It is imported by app.py for a branch that is unreachable for real tenants and is used by tests. It is not the live /demo.

## Do's and Don'ts

### Do:
- Do keep the live page on one ink color plus glass, with green as the only accent.
- Do label every figure as sample, with an as-of date and the read-only state.
- Do show a gap, not a zero, when a day is missing from the ledger.
- Do use one accent per surface and reserve green for the primary action.
- Do keep the 1440px and 244px measures so the layout stays proportional.

### Don't:
- Don't add a second accent, a purple gradient or a heavy drop shadow to the live page.
- Don't render a real tenant with sample figures. The real-tenant hub must say no forecast is loaded.
- Don't use "sent", "paid" or "delivered" for a simulated action.
- Don't put fixed desktop pixels where the live page uses clamp or the legacy page uses `--u`.
- Don't ship a block that answers no question on the first screen.
