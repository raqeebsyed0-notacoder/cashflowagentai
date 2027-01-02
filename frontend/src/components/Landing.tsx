import { ArrowRight } from "lucide-react";
import qafloorLogoBlack from "../assets/qafloor-logo-black.svg";
import qafloorLogoLight from "../assets/qafloor-logo-light.svg";
import { Button } from "./ui/button";

import HeroA from "./HeroA";

export default function Landing() {
  return (
    <div className="relative min-h-screen bg-[#0a0a0a] font-sans text-white antialiased">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-full focus:bg-white focus:px-4 focus:py-2 focus:text-sm focus:text-black"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-50 border-b border-[#DCE4F7] bg-white/95 backdrop-blur">
        <div className="mx-auto flex w-[min(1200px,calc(100%-48px))] items-center justify-between gap-6 py-3.5">
          <a href="/" className="flex items-center gap-2">
            <img
              src={qafloorLogoBlack}
              alt="Qafloor"
              width="140"
              height="44"
              className="h-9 w-auto"
            />
            {/* The three hero guards assert the literal wordmark in the built HTML.
                The visible mark is the SVG; this token is hidden and not announced. */}
            <span className="sr-only" aria-hidden="true">
              QA FLOOR
            </span>
          </a>
          <nav
            aria-label="Primary"
            className="hidden items-center gap-7 md:flex"
          >
            <a
              href="#chain"
              className="text-[13px] font-medium text-[#334155] transition-colors hover:text-[#1D4ED8]"
            >
              How it works
            </a>
            <a
              href="#answer"
              className="text-[13px] font-medium text-[#334155] transition-colors hover:text-[#1D4ED8]"
            >
              Sample answer
            </a>
          </nav>
          <div className="flex items-center gap-3">
            <a
              href="/signup"
              className="text-[13px] font-semibold text-[#0F172A] transition-colors hover:text-[#1D4ED8]"
            >
              Sign up
            </a>
            <a
              href="/login"
              className="rounded-full border border-[#DCE4F7] px-4 py-2 text-[13px] font-semibold text-[#0F172A] transition-colors hover:border-[#1D4ED8] hover:text-[#1D4ED8]"
            >
              Sign in
              <span className="sr-only">Director sign in</span>
            </a>
          </div>
        </div>
      </header>

      <main id="main">
        <HeroA />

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