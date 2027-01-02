import { useEffect, useState } from "react";
import savedRun from "../hero-run.json";

type RunEvent = {
  seq: number;
  phase: string;
  agent: string;
  title: string;
  detail: string;
  tool: string;
  figure: string;
  status: string;
};

type SavedRun = {
  run_id: string;
  question: string;
  events: RunEvent[];
  answer: string;
  controller_pass: { status: string; checked: string[] };
  approval: { state: string };
  created_at: string;
};

const run = savedRun as SavedRun;

const total = run.events.length;
const last = total - 1;

/**
 * Hero A: the chain drawn as a chain, with one saved run played through it.
 *
 * The events are not invented. They are the recorded output of the real
 * five-agent chain engine (cashflow.chain_demo.run_chain), saved as
 * hero-run.json. The page replays them in order and highlights the agent that
 * produced each one. The Controller's wrong-number catch and the one send-back
 * are part of the replay, so the page shows the control, not just the result.
 *
 * The answer block is the saved answer, condensed for the first screen. The
 * full answer belongs to the demo. Nothing here can approve: the landing page
 * has no approve action, and the status is a label.
 */
export default function HeroA() {
  const [step, setStep] = useState(0);

  useEffect(() => {
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let cancelled = false;
    let index = 0;
    const timers: number[] = [];

    const tick = () => {
      if (cancelled) return;
      index += 1;
      if (index >= total) {
        setStep(last);
        return;
      }
      setStep(index);
      timers.push(window.setTimeout(tick, index === last - 1 ? 900 : 320));
    };

    const apply = () => {
      timers.forEach((timer) => window.clearTimeout(timer));
      timers.length = 0;
      if (motion.matches) {
        setStep(last);
        return;
      }
      index = 0;
      setStep(0);
      timers.push(window.setTimeout(tick, 320));
    };

    apply();
    motion.addEventListener("change", apply);
    return () => {
      cancelled = true;
      timers.forEach((timer) => window.clearTimeout(timer));
      motion.removeEventListener("change", apply);
    };
  }, [last, total]);

  const event = run.events[step];
  const isComplete = step === last;
  const isCaught = event.seq === 6 || event.seq === 9;
  const isRedo = event.seq === 10;

  const active = (agent: string) => event.agent === agent;
  const leadActive = active("lead");
  const cashActive = active("cash");
  const invoicesActive = active("invoices");
  const forecastActive = active("forecast");
  const controllerActive = active("controller");

  return (
    <section className="hero-inter relative overflow-hidden py-9 md:py-16">
      <div className="mx-auto w-[min(1200px,calc(100%-48px))]">
        <div className="grid grid-cols-1 items-center gap-9 md:grid-cols-[1.02fr_0.98fr] md:gap-16">
          <div className="min-w-0">
            <p className="mb-3 inline-flex items-center gap-2.5 text-[12px] md:mb-5 font-semibold uppercase tracking-[0.12em] text-[#93C5FD]">
              <span className="h-[2px] w-6 shrink-0 bg-[#93C5FD]" aria-hidden="true" />
              An AI finance team, in one chain
            </p>
            <h1 className="max-w-[15ch] mb-3 hero-display md:mb-5 text-[clamp(38px,4.6vw,64px)] leading-[1.04] tracking-[-0.025em] text-white">
              Can this business afford to grow without a cash crisis?
            </h1>
            <p className="mb-5 max-w-[520px] text-[clamp(16px,1.35vw,19px)] md:mb-7 leading-[1.55] text-white/80">
              Five agents work one chain, then bring you one answer. You approve
              it before anything moves.
            </p>
            <div className="mb-3 flex flex-wrap gap-3 md:mb-5">
              <a
                href="#chain"
                className="inline-flex min-h-[48px] items-center justify-center rounded-xl bg-[#1D4ED8] px-5 text-[15px] font-semibold text-white no-underline transition-colors hover:bg-[#2563EB]"
              >
                See the chain run
              </a>
              <a
                href="/demo"
                className="inline-flex min-h-[48px] items-center justify-center rounded-xl border border-white/20 bg-white/10 px-5 text-[15px] font-semibold text-white no-underline transition-colors hover:border-[#93C5FD] hover:text-[#93C5FD]"
              >
                Open the demo
              </a>
            </div>
            <p className="text-[13px] leading-relaxed text-white/70">
              Sample data. Saved run replay, not a live run. No money moved.
            </p>
          </div>

          <div
            id="chain"
            className="flex w-full max-w-[640px] flex-col rounded-3xl border border-white/[0.16] bg-gradient-to-b from-white/[0.145] to-white/[0.075] p-4 shadow-[0_24px_70px_rgba(0,0,0,0.34),inset_0_1px_0_rgba(255,255,255,0.16)] backdrop-blur-[28px] backdrop-saturate-[1.18] md:block md:p-[18px]"
          >
            <div className="order-0 mb-2.5 flex flex-nowrap items-center justify-between gap-2 md:order-none">
              <p className="min-w-0 text-[13px] font-semibold text-white/80">
                The chain, one saved run
              </p>
              <div className="flex shrink-0 items-center gap-2">
                <span className="whitespace-nowrap rounded-full border border-[#93C5FD] px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.1em] text-[#93C5FD]">
                  Saved run
                </span>
                <span
                  data-testid="hero-status"
                  aria-live="polite"
                  className="whitespace-nowrap text-[10.5px] font-medium tabular-nums text-white/75"
                >
                  {isComplete ? "Complete" : `Step ${event.seq}/${total}`}
                </span>
              </div>
            </div>

            <div className={`order-3 ${leadActive ? "rounded-[14px] border border-white/[0.16] border-l-4 border-l-[#93C5FD] bg-[#1D4ED8]/40 p-2.5" : "rounded-[14px] border border-white/[0.16] border-l-4 border-l-[#93C5FD] bg-[#04121B]/40 p-2.5"} md:order-none`}>
              <div className="flex items-center gap-2.5">
                <span className="inline-flex h-6 min-w-[24px] items-center justify-center rounded-full bg-[#1D4ED8]/60 px-1.5 text-[12px] font-bold text-[#93C5FD]">
                  1
                </span>
                <span className="text-[14px] font-semibold leading-none text-white">
                  CFO Lead
                </span>
              </div>
              <div className="mt-1 text-[12.5px] leading-[1.4] text-white/75">
                Plans the work and brings one answer
              </div>
            </div>

            <svg
              className="order-3 mx-auto mt-1.5 block h-7 w-full md:order-none"
              viewBox="0 0 516 38"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <path
                d="M258 0V22M0 22H516M82 22V38M258 22V38M434 22V38"
                fill="none"
                stroke="#93C5FD"
                strokeWidth="1.6"
              />
              <path
                d="M258 38l-5-6M258 38l5-6"
                fill="none"
                stroke="#93C5FD"
                strokeWidth="1.6"
              />
            </svg>

            <div className="order-4 mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-3 md:order-none">
              <div
                className={`rounded-[14px] border border-white/[0.16] p-2.5 ${
                  cashActive || isCaught || isRedo
                    ? "bg-[#1D4ED8]/40 border-[#93C5FD]"
                    : "bg-[#04121B]/40"
                }`}
              >
                <div className="flex items-center gap-2.5">
                  <span className="inline-flex h-6 min-w-[24px] items-center justify-center rounded-full bg-[#1D4ED8]/60 px-1.5 text-[12px] font-bold text-[#93C5FD]">
                    2
                  </span>
                  <span className="text-[13.5px] font-semibold leading-none text-white">
                    Cash
                  </span>
                  {isCaught ? (
                    <span className="ml-auto rounded-full bg-[#1D4ED8] px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.08em] text-white">
                      Caught
                    </span>
                  ) : null}
                </div>
                <div className="mt-1 text-[11.5px] leading-[1.35] text-white/75">
                  Money in, money out
                </div>
              </div>

              <div
                className={`rounded-[14px] border border-white/[0.16] p-2.5 ${
                  invoicesActive ? "bg-[#1D4ED8]/40 border-[#93C5FD]" : "bg-[#04121B]/40"
                }`}
              >
                <div className="flex items-center gap-2.5">
                  <span className="inline-flex h-6 min-w-[24px] items-center justify-center rounded-full bg-[#1D4ED8]/60 px-1.5 text-[12px] font-bold text-[#93C5FD]">
                    3
                  </span>
                  <span className="text-[13.5px] font-semibold leading-none text-white">
                    Invoices
                  </span>
                </div>
                <div className="mt-1 text-[11.5px] leading-[1.35] text-white/75">
                  Who owes us, whom we owe
                </div>
              </div>

              <div
                className={`rounded-[14px] border border-white/[0.16] p-2.5 ${
                  forecastActive ? "bg-[#1D4ED8]/40 border-[#93C5FD]" : "bg-[#04121B]/40"
                }`}
              >
                <div className="flex items-center gap-2.5">
                  <span className="inline-flex h-6 min-w-[24px] items-center justify-center rounded-full bg-[#1D4ED8]/60 px-1.5 text-[12px] font-bold text-[#93C5FD]">
                    4
                  </span>
                  <span className="text-[13.5px] font-semibold leading-none text-white">
                    Forecast
                  </span>
                </div>
                <div className="mt-1 text-[11.5px] leading-[1.35] text-white/75">
                  What comes next
                </div>
              </div>
            </div>

            <svg
              className="order-4 mx-auto mt-1.5 block h-7 w-full md:order-none"
              viewBox="0 0 516 38"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <path
                d="M82 0V14H434V0M258 0V38"
                fill="none"
                stroke="#93C5FD"
                strokeWidth="1.6"
              />
              <path
                d="M258 38l-5-6M258 38l5-6"
                fill="none"
                stroke="#93C5FD"
                strokeWidth="1.6"
              />
            </svg>

            <div
              className={`order-5 mt-2.5 rounded-[14px] border border-white/[0.16] border-l-4 border-l-[#93C5FD] p-2.5 md:order-none ${
                controllerActive ? "bg-[#1D4ED8]/40" : "bg-[#04121B]/40"
              }`}
            >
              <div className="flex items-center gap-2.5">
                <span className="inline-flex h-6 min-w-[24px] items-center justify-center rounded-full bg-[#1D4ED8]/60 px-1.5 text-[12px] font-bold text-[#93C5FD]">
                  5
                </span>
                <span className="text-[14px] font-semibold leading-none text-white">
                  Controller
                </span>
              </div>
              <div className="mt-1 text-[12.5px] leading-[1.4] text-white/75">
                Checks every number, then carries it out
              </div>
            </div>

            <div className="order-6 mx-auto mt-2.5 flex w-fit items-center gap-2 rounded-full border border-[#93C5FD] px-3 py-1.5 text-[11.5px] font-semibold text-[#93C5FD] md:order-none">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                className="h-3.5 w-3.5 shrink-0"
                aria-hidden="true"
              >
                <path d="M12 5v14M6 13l6 6 6-6" />
              </svg>
              CFO Lead brings one answer
            </div>

            <div
              id="answer"
              className={`order-2 mt-3 rounded-2xl bg-[#1D4ED8] p-3.5 text-white md:order-none md:p-4 transition-shadow ${
                isComplete ? "shadow-[0_0_0_3px_rgba(147,197,253,0.55)]" : ""
              }`}
            >
              <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-white/90">
                Answer
              </div>
              <div className="mt-1.5 hero-display text-[20px] font-semibold leading-[1.2]">
                Yes, with a condition
              </div>
              <p className="mb-3 mt-2 text-[12px] leading-[1.45] text-[#EFF6FF] md:text-[12.5px] md:leading-[1.5]">
                Collect the AED 96,000 invoice by 6 February. If it pays 30 days
                late, cash goes negative on 15 February and bottoms at minus
                AED 82,000 on 5 March. Offer the 2 percent early payment.
              </p>
              <div className="inline-flex items-center gap-2 rounded-full bg-white px-2.5 py-1.5 text-[12px] font-semibold text-[#04121B]">
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  className="h-3.5 w-3.5 shrink-0 text-[#1D4ED8]"
                  aria-hidden="true"
                >
                  <rect x="5" y="10" width="14" height="11" rx="2" />
                  <path d="M8 10V7a4 4 0 0 1 8 0v3" />
                </svg>
                Awaiting your approval
              </div>
              <div className="mt-2 text-[11.5px] leading-[1.4] text-[#DBEAFE]">
                The director decides. Nothing sends before then.
              </div>
            </div>

            <p
              data-testid="hero-foot"
              className="order-7 mt-2.5 mx-0.5 text-[11px] leading-[1.4] text-white/70 md:order-none"
            >
              {isComplete
                ? "Saved run complete · Controller passed · Awaiting your approval · Sample data, no money moved."
                : `Step ${event.seq} of ${total} · ${event.figure || event.title} · Sample data, not a live run.`}
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}