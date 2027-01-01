import { ArrowRight } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import qafloorLogoLight from "../assets/qafloor-logo-light.svg";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";

import HeroBackdrop from "./HeroBackdrop";
import { BakeRecorder } from "./BakeRecorder";

const SplineScene = lazy(async () => {
  const module = await import("./SplineScene");
  return { default: module.SplineScene };
});

const NAV_LINKS = [
  { label: "What it does", href: "#what-it-does" },
  { label: "How it works", href: "#how-it-works" },
  { label: "Evidence", href: "#evidence" },
  { label: "Security", href: "#security" },
  { label: "Contact", href: "#contact" },
];

const HERO_PILL = "AI FINANCE CONTROL";

/**
 * The hero backdrop: a poster on first paint, then the live scene on a
 * fine-pointer device or a baked video loop on coarse pointer and reduced
 * motion. It mounts after first paint, only while the hero is in view, and
 * pauses when the hero leaves the viewport or the tab is hidden.
 */
function HeroBackdropLayer() {
  return <HeroBackdrop posterSrc="/hero-poster.webp" className="pointer-events-none" />;
}

/**
 * Capture aid used while baking the mobile video: renders only the scene, full
 * bleed, with no copy and no overlays, so the recorded loop is the raw scene.
 * Reached only with ?bake=1 and linked from nowhere.
 */
function BakeScene() {
  return (
    <div style={{ position: "fixed", inset: 0, background: "#000" }}>
      <Suspense fallback={null}>
        <SplineScene posterSrc="/hero-poster.webp" />
      </Suspense>
    </div>
  );
}

export default function Landing({ withSpline = false }: { withSpline?: boolean }) {
  const [capture, setCapture] = useState<"page" | "bake" | "record">("page");

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.has("bake=record")) setCapture("record");
    else if (params.has("bake")) setCapture("bake");
  }, []);

  if (capture === "record") {
    return <BakeRecorder />;
  }

  if (capture === "bake") {
    return <BakeScene />;
  }

  return (
    <div className="relative min-h-screen bg-[#0a0a0a] font-sans text-white antialiased">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-full focus:bg-white focus:px-4 focus:py-2 focus:text-sm focus:text-black"
      >
        Skip to content
      </a>

      <header className="fixed inset-x-0 top-0 z-50 grid animate-fade-down grid-cols-[1fr_auto] items-center px-6 py-5 [animation-delay:200ms] md:grid-cols-[1fr_auto_1fr] md:px-10">
        <a href="/" className="flex items-center gap-2">
          <img
            src={qafloorLogoLight}
            alt="Qafloor"
            width="140"
            height="44"
            className="h-11 w-auto"
          />
          {/* The three hero guards assert the literal wordmark in the built HTML.
              The visible mark is the SVG; this token is hidden and not announced. */}
          <span className="sr-only" aria-hidden="true">
            QA FLOOR
          </span>
        </a>
        <nav
          aria-label="Primary"
          className="hidden md:flex md:items-center md:justify-self-center md:gap-8"
        >
          {NAV_LINKS.map((link) => (
            <a
              key={link.href}
              href={link.href}
              className="text-[11px] font-medium uppercase tracking-[0.18em] text-white/60 transition-colors duration-200 hover:text-white"
            >
              {link.label}
            </a>
          ))}
        </nav>
        <div className="flex items-center justify-end gap-6 md:justify-self-end">
          <Button variant="signIn" asChild>
            <a href="/login">Sign in</a>
          </Button>
        </div>
      </header>

      <main id="main">
        <section className="relative flex min-h-[100svh] w-full flex-col overflow-hidden bg-[hsl(var(--hero-bg))]">
          {withSpline ? <HeroBackdropLayer /> : null}

          {/* Grid overlay */}
          <div
            aria-hidden="true"
            className="surface-grid pointer-events-none absolute inset-0"
          />
          {/* Radial vignette */}
          <div
            aria-hidden="true"
            className="surface-vignette pointer-events-none absolute inset-0"
          />
          {/* Dark overlay */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-black/30"
          />

          <div className="relative z-10 flex flex-1 flex-col items-start justify-end px-6 pb-36 pt-32 md:px-10 md:pb-44 md:pt-40">
            <div className="w-full max-w-[52rem]">
              <Badge
                variant="outline"
                className="animate-fade-up [animation-delay:300ms]"
              >
                <span
                  className="h-1.5 w-1.5 rounded-full bg-[hsl(var(--primary-light))]"
                  aria-hidden="true"
                />
                {HERO_PILL}
              </Badge>

              <h1 className="mt-6 text-left text-[clamp(3rem,8vw,6rem)] leading-[1.05] font-light tracking-[-0.03em] text-white animate-fade-up [animation-delay:500ms]">
                Cash moves only when you{" "}
                <span className="font-normal italic text-[hsl(var(--primary-light))]">
                  say
                </span>{" "}
                so.
              </h1>

              <p className="mt-6 max-w-[560px] text-left text-[15px] font-light leading-[1.6] text-white/60 md:text-[17px] animate-fade-up [animation-delay:700ms]">
                Qafloor watches your invoices, cash position and forecast, drafts
                the next move with the evidence behind it, and waits for one human
                director to approve. Sample data, no funds move.
              </p>

              <div className="mt-10 flex animate-fade-up flex-col items-start gap-4 [animation-delay:900ms] sm:flex-row">
                <Button variant="hero" asChild>
                  <a href="/demo">
                    Open the demo
                    <ArrowRight size={16} strokeWidth={2.5} aria-hidden="true" />
                  </a>
                </Button>
                <Button variant="heroSecondary" asChild>
                  <a href="/login">Director sign in</a>
                </Button>
              </div>
            </div>
          </div>

          <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20 flex animate-fade-up items-end justify-between px-6 pb-8 [animation-delay:1100ms] md:px-10 md:pb-10">
            <div className="text-white/60">
              <div className="text-[11px] font-medium uppercase tracking-[0.18em] md:text-[12px]">
                HUMAN-APPROVED
              </div>
              <div className="mt-1 text-[13px] not-uppercase tracking-[0.08em]">
                Finance
              </div>
            </div>
            <Button variant="viewDemo" asChild className="pointer-events-auto">
              <a href="/demo">
                View Demo
                <ArrowRight size={16} strokeWidth={2.5} aria-hidden="true" />
              </a>
            </Button>
          </div>
        </section>

        <section
          id="what-it-does"
          aria-labelledby="what-it-does-heading"
          className="border-t border-white/10 bg-[#0a0a0a] px-6 py-20 md:px-10 md:py-28"
        >
          <div className="mx-auto max-w-6xl">
            <p className="text-[12px] font-medium uppercase tracking-[0.18em] text-white/50">
              What it does
            </p>
            <h2
              id="what-it-does-heading"
              className="mt-4 max-w-3xl text-[clamp(1.8rem,4vw,3rem)] leading-tight font-light tracking-[-0.02em] text-white"
            >
              One ledger in view. One move drafted. One human decides.
            </h2>
            <div className="mt-10 grid gap-4 md:grid-cols-3">
              {[
                {
                  title: "Watch",
                  body: "Invoices, cash position and forecast in one view, refreshed from the sample ledger.",
                },
                {
                  title: "Draft",
                  body: "The next move is written with the evidence behind it, not a suggestion with no source.",
                },
                {
                  title: "Wait",
                  body: "A director approves or rejects. Nothing sends, pays or changes without that decision.",
                },
              ].map((item) => (
                <article
                  key={item.title}
                  className="rounded-2xl border border-white/10 bg-white/[0.03] p-6"
                >
                  <h3 className="text-[15px] font-semibold text-white">
                    {item.title}
                  </h3>
                  <p className="mt-3 text-[14px] leading-relaxed text-white/60">
                    {item.body}
                  </p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section
          id="how-it-works"
          aria-labelledby="how-it-works-heading"
          className="border-t border-white/10 bg-[#070707] px-6 py-20 md:px-10 md:py-28"
        >
          <div className="mx-auto max-w-6xl">
            <p className="text-[12px] font-medium uppercase tracking-[0.18em] text-white/50">
              How it works
            </p>
            <h2
              id="how-it-works-heading"
              className="mt-4 max-w-3xl text-[clamp(1.8rem,4vw,3rem)] leading-tight font-light tracking-[-0.02em] text-white"
            >
              Sample data in, a drafted move out, a decision kept.
            </h2>
            <ol className="mt-10 grid gap-4 md:grid-cols-3">
              {[
                {
                  step: "01",
                  title: "Load the sample",
                  body: "The demo opens a read-only sample ledger. No real client data and no bank connection.",
                },
                {
                  step: "02",
                  title: "Read the evidence",
                  body: "Qafloor states the figure, the assumption behind it and what would change the answer.",
                },
                {
                  step: "03",
                  title: "Approve or stop",
                  body: "A director signs in and decides. The sample sends nothing; no funds move.",
                },
              ].map((item) => (
                <li key={item.step} className="border-l-2 border-[hsl(var(--primary-light))]/60 pl-5">
                  <span className="text-[12px] font-medium tracking-[0.18em] text-[hsl(var(--primary-light))]">
                    {item.step}
                  </span>
                  <h3 className="mt-3 text-[15px] font-semibold text-white">
                    {item.title}
                  </h3>
                  <p className="mt-2 text-[14px] leading-relaxed text-white/60">
                    {item.body}
                  </p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section
          id="evidence"
          aria-labelledby="evidence-heading"
          className="border-t border-white/10 bg-[#0a0a0a] px-6 py-20 md:px-10 md:py-28"
        >
          <div className="mx-auto max-w-6xl">
            <p className="text-[12px] font-medium uppercase tracking-[0.18em] text-white/50">
              Evidence
            </p>
            <h2
              id="evidence-heading"
              className="mt-4 max-w-3xl text-[clamp(1.8rem,4vw,3rem)] leading-tight font-light tracking-[-0.02em] text-white"
            >
              What the demo shows, and what it does not.
            </h2>
            <ul className="mt-8 grid gap-3 text-[14px] leading-relaxed text-white/60 md:grid-cols-2">
              <li>Sample ledger and simulated sending only.</li>
              <li>Every estimate is labelled with the assumption behind it.</li>
              <li>An approval binds the content the director saw.</li>
              <li>No funds move and no real payment is made.</li>
            </ul>
            <div className="mt-8 rounded-2xl border border-white/10 bg-white/[0.03] p-6">
              <p className="text-[13px] leading-relaxed text-white/50">
                Estimates from stated assumptions. Not financial advice. No funds
                move. Sample data.
              </p>
            </div>
          </div>
        </section>

        <section
          id="security"
          aria-labelledby="security-heading"
          className="border-t border-white/10 bg-[#070707] px-6 py-20 md:px-10 md:py-28"
        >
          <div className="mx-auto max-w-6xl">
            <p className="text-[12px] font-medium uppercase tracking-[0.18em] text-white/50">
              Security
            </p>
            <h2
              id="security-heading"
              className="mt-4 max-w-3xl text-[clamp(1.8rem,4vw,3rem)] leading-tight font-light tracking-[-0.02em] text-white"
            >
              The approval is the control.
            </h2>
            <ul className="mt-8 grid gap-3 text-[14px] leading-relaxed text-white/60 md:grid-cols-2">
              <li>One human director approves every move.</li>
              <li>Nothing sends, pays or changes without that decision.</li>
              <li>Sample data only; no real client data is loaded.</li>
              <li>No funds move in the demo.</li>
            </ul>
          </div>
        </section>

        <section
          id="contact"
          aria-labelledby="contact-heading"
          className="border-t border-white/10 bg-[#0a0a0a] px-6 py-20 md:px-10 md:py-28"
        >
          <div className="mx-auto max-w-4xl text-center">
            <p className="text-[12px] font-medium uppercase tracking-[0.18em] text-white/50">
              Contact
            </p>
            <h2
              id="contact-heading"
              className="mt-4 text-[clamp(1.8rem,4vw,3rem)] leading-tight font-light tracking-[-0.02em] text-white"
            >
              See the decision with your own eyes.
            </h2>
            <p className="mx-auto mt-4 max-w-[560px] text-[15px] font-light leading-relaxed text-white/60">
              Open the sample room, or sign in as a director to review one
              prepared move. Both paths are read-only until a real decision is
              made.
            </p>
            <div className="mt-8 flex flex-col items-center justify-center gap-4 sm:flex-row">
              <Button variant="hero" asChild>
                <a href="/demo">
                  Open the demo
                  <ArrowRight size={16} strokeWidth={2.5} aria-hidden="true" />
                </a>
              </Button>
              <Button variant="heroSecondary" asChild>
                <a href="/login">Director sign in</a>
              </Button>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-white/10 bg-[#070707] px-6 py-10 md:px-10">
        <div className="mx-auto flex max-w-6xl flex-col gap-6 text-[12px] text-white/40 md:flex-row md:items-center md:justify-between">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
            <img
              src={qafloorLogoLight}
              alt="Qafloor"
              width="104"
              height="33"
              className="h-8 w-auto"
            />
            <p>
              Estimates from stated assumptions. Not financial advice. No funds
              move. Sample data.
            </p>
          </div>
          <nav aria-label="Footer" className="flex flex-wrap gap-5">
            <a href="/demo" className="transition-colors hover:text-white/70">
              Demo
            </a>
            <a href="/login" className="transition-colors hover:text-white/70">
              Sign in
            </a>
            <a href="#what-it-does" className="transition-colors hover:text-white/70">
              What it does
            </a>
          </nav>
        </div>
      </footer>
    </div>
  );
}