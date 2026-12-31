# Qafloor landing page spec (derived from the Sentinel AI / MotionSites prompt)
Derived from the 29 Dec Sentinel prompt input filed at projects/qafloor/inputs/2026-12-29-Sentinel AI prompt MD.md; not a founder input.
Date 2026-12-31.

Source: the 29 Dec Sentinel AI prompt MD (a prompt, not a Qafloor document), verified start and end 2026-12-29; original design: https://motionsites.ai/design/sentinel-ai-hero.
Use for: GET / of the Qafloor app (the judge-facing front door).
Stack decision (founder choice 2026-12-29): LITERAL stack from the prompt — its own frontend app in `frontend/` using React + Vite + TypeScript + Tailwind CSS + shadcn/ui + @splinetool/react-spline and @splinetool/runtime. Build with Vite to static files; the Qafloor Python app serves the built output at `/` (index.html at `/`, assets under `/assets/`). Node v24 / npm 10 are installed on this host. Same tokens, layout, copy structure and animations as below.
Copy: replace SENTINEL AI with Qafloor. Keep the numbers/claims honest: sample data, no funds move, estimates labelled. Suggested copy is at the end; the founder may edit wording.

## Original prompt, verbatim

Create a full-screen dark hero landing page for a security company called "SENTINEL AI" using React, Vite, TypeScript, Tailwind CSS, shadcn/ui, and an embedded Spline 3D scene as the background. The tech stack uses @splinetool/react-spline and @splinetool/runtime for the 3D embed. Here is every detail:

1. FONTS: Load "Sora" from Google Fonts with weights 300, 400, 500, 600, 700. Add to index.html: <link href="https://fonts.googleapis.com/css2?family=Sora:wght@300;400;500;600;700&display=swap" rel="stylesheet">. Use 'Sora' as the primary sans-serif font everywhere.

2. GLOBAL CSS (index.css): Define CSS variables for shadcn/ui theming in :root -- --background: 0 0% 10%; --foreground: 0 0% 98%; --card: 0 0% 10%; --card-foreground: 0 0% 98%; --popover: 0 0% 10%; --popover-foreground: 0 0% 98%; --primary: 0 0% 98%; --primary-foreground: 0 0% 9%; --secondary: 0 0% 14.9%; --secondary-foreground: 0 0% 98%; --muted: 0 0% 14.9%; --muted-foreground: 0 0% 63.9%; --accent: 0 0% 14.9%; --accent-foreground: 0 0% 98%; --destructive: 0 62.8% 30.6%; --destructive-foreground: 0 0% 98%; --border: 0 0% 14.9%; --input: 0 0% 14.9%; --ring: 0 0% 83.1%; --chart-1: 220 70% 50%; --chart-2: 160 60% 45%; --chart-3: 30 80% 55%; --chart-4: 280 65% 60%; --chart-5: 27 87% 67%; --radius: 0.75rem; --sidebar-background: 0 0% 10%; --sidebar-foreground: 240 4.8% 95.9%; --sidebar-primary: 224.3 76.3% 48%; --sidebar-primary-foreground: 0 0% 100%; --sidebar-accent: 240 3.7% 15.9%; --sidebar-accent-foreground: 240 4.8% 95.9%; --sidebar-border: 240 3.7% 15.9%; --sidebar-ring: 217.2 91.2% 59.8%. Apply border-color to all elements via * { @apply border-border; }. Body styles: font-family 'Sora', system-ui, sans-serif; background-color #000; color #fff; -webkit-font-smoothing antialiased; overflow-x hidden. Add cursor-pointer to button elements.

3. TAILWIND CONFIG: Extend fontFamily sans to ['Sora', 'system-ui', 'sans-serif']. Add shadcn/ui color tokens (border, input, ring, background, foreground, primary, secondary, destructive, muted, accent, popover, card -- each with DEFAULT and foreground variants using hsl(var(--...))). Border radius: lg = var(--radius), md = calc(var(--radius) - 2px), sm = calc(var(--radius) - 4px). Add keyframes: fade-up (from opacity 0 translateY(30px) to opacity 1 translateY(0)), fade-down (from opacity 0 translateY(-20px) to opacity 1 translateY(0)), fade-in (from opacity 0 to opacity 1). Add animations: fade-up 1s cubic-bezier(0.22,1,0.36,1) forwards, fade-down 0.9s cubic-bezier(0.22,1,0.36,1) forwards, fade-in 1.2s ease forwards. Include tailwindcss-animate plugin.

4. PAGE LAYOUT: Single full-viewport section (h-screen w-full relative overflow-hidden). Background layers stacked:
- A dark base (bg-[#0a0a0a]) with an embedded Spline 3D scene as the full-bleed background. The scene URL is https://prod.spline.design/TAjF5cL6QvD7TgZs/scene.splinecode. The <Spline> component from @splinetool/react-spline fills the section (absolute inset-0 w-full h-full) and is interactive -- it reacts to mouse movement.
- A transparent grid overlay div (absolute inset-0 pointer-events-none) that uses two 1px linear gradients (rgba(255,255,255,0.06)) with background-size: 60px 60px; background-position: 0 0;
- A radial vignette overlay (absolute inset-0 pointer-events-none) with background: radial-gradient(ellipse at center, transparent 30%, rgba(0,0,0,0.85) 100%)
- A dark overlay at rgba(0,0,0,0.3) (absolute inset-0 bg-black/30 pointer-events-none)

5. HERO CONTENT (centered, z-10, flex flex-col items-center justify-center h-full text-center px-6):
- A pill badge above the heading: inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/5 backdrop-blur-sm px-4 py-1.5 text-[12px] font-medium tracking-[0.14em] uppercase text-white/70. Inside, a small green dot (h-1.5 w-1.5 rounded-full bg-[#00C46A]) followed by the text "AI Security Platform".
- H1 heading: "We implement security correctly." styled with text-[clamp(2.6rem,8vw,6.5rem)] leading-[1.05] font-light tracking-[-0.03em] text-white max-w-[90%]. The word "security" should be italic and font-normal (not bold).
- Paragraph below heading (mt-6): "Sentinel AI audits your stack, closes the gaps attackers actually use, and keeps watch around the clock -- so your team can ship without looking over its shoulder." styled max-w-[560px] mx-auto text-[15px] md:text-[17px] leading-[1.6] text-white/60 font-light.
- Buttons row (mt-10 flex flex-col sm:flex-row items-center gap-4): Primary "Get a Quote" button -- rounded-full bg-[#00C46A] px-8 py-3.5 text-[14px] font-semibold text-white shadow-[0_0_40px_rgba(0,196,106,0.45)] transition-all duration-300 hover:bg-[#00D973] hover:shadow-[0_0_60px_rgba(0,196,106,0.65)] hover:scale-[1.03] active:scale-[0.98]. Include an arrow icon after the text (use a lucide ArrowRight or ArrowUpRight at size 16-18, strokeWidth 2.5, inline-flex items-center gap-2). Secondary "Watch the demo" button -- rounded-full border border-white/20 bg-white/5 backdrop-blur-md px-8 py-3.5 text-[14px] font-medium text-white/90 transition-all duration-300 hover:bg-white/10 hover:border-white/35 hover:scale-[1.03] active:scale-[0.98].

6. NAVBAR (fixed top-0 left-0 right-0 z-50 flex items-center justify-between px-6 md:px-10 py-5): Logo on the left: "SENTINEL AI" text-[18px] font-bold tracking-[0.08em] uppercase. Nav links in the center (hidden on mobile, hidden md:flex items-center gap-10): The five nav links are "Services", "Work", "Process", "About", "Contact" -- each text-[13px] font-normal text-white/70 hover:text-white transition-colors duration-200. Right side (flex items-center gap-6): phone number "+1 (212) 555-0147" text-[13px] text-white/70 hidden lg:block, then a "Book a Call" button: rounded-full bg-white/10 backdrop-blur-md border border-white/20 px-5 py-2 text-[13px] font-medium text-white hover:bg-white/20 transition-all duration-200.

7. BOTTOM BAR (absolute bottom-0 left-0 right-0 z-20 flex items-end justify-between px-6 md:px-10 pb-8 md:pb-10 pointer-events-none, with buttons inside using pointer-events-auto): Bottom-left text block: first line "AI Security" text-[11px] md:text-[12px] font-medium tracking-[0.18em] uppercase text-white/60, second line "Implementation" with tracking-[0.08em] and no uppercase, mt-1. Bottom-right "View Demo" button: pointer-events-auto rounded-full bg-white/10 backdrop-blur-md border border-white/20 px-5 py-2.5 text-[13px] font-medium text-white hover:bg-white/20 transition-all duration-200.

8. ANIMATIONS: Apply staggered entrance animations with opacity-0 initial state -- navbar animate-fade-down delay-200, badge animate-fade-up delay-300, h1 animate-fade-up delay-500, paragraph animate-fade-up delay-700, buttons animate-fade-up delay-900, bottom bar animate-fade-up delay-[1100ms].

9. RESPONSIVE: Use Tailwind responsive prefixes (md: and lg:) for padding, font sizes, and visibility. Nav links hidden on mobile (hidden md:flex), phone/CTA hidden on small screens (hidden md:inline-flex or hidden lg:block), heading scales via clamp, buttons stack vertically on mobile (flex-col sm:flex-row). No hamburger menu on mobile -- the nav links and CTA simply hide (hidden md:flex / hidden md:inline-flex)

## Qafloor adaptation (use these, not the Sentinel copy)

Stack: `work/qf-prod/frontend/` (Vite React TS + Tailwind + shadcn/ui scaffolding + @splinetool/react-spline). Build output committed or served by the Python app at `/`. Keep Spline failure fallback (iframe-free: wrap the Spline component in an error boundary / check load, show the #0a0a0a base + grid + vignette).
CTAs: "Open the demo" -> `/demo`, "Director sign in" -> `/login`, "View Demo" -> `/demo`. Nav links scroll to sections on the same page or link to real routes only.

- Logo: "QA FLOOR" (or the Qafloor knot logo image + wordmark QA FLOOR), same 18px bold tracking 0.08em uppercase.
- Nav links (5): What it does, How it works, Evidence, Security, Contact. Each may scroll to a short section on the same page or point to existing routes; nothing dead.
- Right side: no phone number; replace "Book a Call" with "Sign in" pill linking to the sign-in page; keep "hidden md:inline-flex".
- Pill badge text: "AI FINANCE CONTROL" with the green dot.
- H1: "Cash moves only when you say so." with "say" italic and font-normal (same clamp/leading/tracking as the prompt).
- Paragraph: "Qafloor watches your invoices, cash position and forecast, drafts the next move with the evidence behind it, and waits for one human director to approve. Sample data, no funds move."
- Primary CTA: "Open the demo" with arrow icon, same green pill and glow, links to the demo route.
- Secondary CTA: "Director sign in" with same glass pill, links to the sign-in page.
- Bottom-left text block: first line "HUMAN-APPROVED", second line "Finance" (tracking 0.08em, no uppercase).
- Bottom-right: "View Demo" button linking to the demo route.
- Footer line (must exist somewhere visible, small text): "Estimates from stated assumptions. Not financial advice. No funds move. Sample data."
- Spline scene URL: use https://prod.spline.design/TAjF5cL6QvD7TgZs/scene.splinecode loaded with the Spline runtime script; if the scene fails to load, keep the #0a0a0a base with the grid and vignette so the hero still renders.
- Animations: same keyframes and delays (fade-down navbar 200ms, fade-up badge 300ms, h1 500ms, paragraph 700ms, buttons 900ms, bottom bar 1100ms).

## Verify

- Headless screenshot at 1440x900 and 390x844: heading, pill, two CTAs visible, no overlap with the bottom bar.
- GET / returns 200 with this page (never the 401 text).
- Both CTAs resolve to real routes (demo and sign-in) and return 200.
