#!/usr/bin/env python3
"""Build the Qafloor championship deck v2 as a 14-page, text-based HTML deck.

Source of every number: docs/EVIDENCE.md, docs/CHAMPIONSHIP_CANVAS.md,
docs/AGENT_CARD.md, docs/BUSINESS_MODEL.md. Estimates are labelled.
"""
from pathlib import Path

OUT = Path(__file__).with_name("deck.html")

CSS = """
@font-face{font-family:'Playfair Display';src:url('fonts/PlayfairDisplay-Regular.ttf') format('truetype');font-weight:400;font-style:normal;font-display:block}
@font-face{font-family:'Playfair Display';src:url('fonts/PlayfairDisplay-Bold.ttf') format('truetype');font-weight:700;font-style:normal;font-display:block}
@font-face{font-family:'Playfair Display';src:url('fonts/PlayfairDisplay-Italic.ttf') format('truetype');font-weight:400;font-style:italic;font-display:block}
@font-face{font-family:'Inter';src:url('fonts/Inter-Regular.ttf') format('truetype');font-weight:400;font-style:normal;font-display:block}
@font-face{font-family:'Inter';src:url('fonts/Inter-Bold.ttf') format('truetype');font-weight:700;font-style:normal;font-display:block}
@font-face{font-family:'IBM Plex Mono';src:url('fonts/IBMPlexMono-Regular.ttf') format('truetype');font-weight:400;font-display:block}

:root{
  --cream:#F5F3EF; --ink:#0A0A0A; --blue:#3290ED; --paper:#FFFFFF;
  --line:#E3DFD5; --muted:#6E6759; --body:#3A3630; --soft:#F6F2EA;
}
*,*::before,*::after{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:var(--cream);color:var(--ink);font-family:'Inter',system-ui,sans-serif;
  -webkit-font-smoothing:antialiased;text-rendering:geometricPrecision}
@page{size:13.333in 7.5in;margin:0}
.slide{width:1280px;height:720px;position:relative;overflow:hidden;background:var(--cream);
  color:var(--ink);page-break-after:always;break-after:page;
  -webkit-print-color-adjust:exact;print-color-adjust:exact}
.slide:last-child{page-break-after:auto;break-after:auto}
.slide.dark{background:var(--ink);color:var(--cream)}
.pad{position:absolute;inset:0;padding:40px 58px 52px;display:flex;flex-direction:column}
.top{display:flex;align-items:flex-start;justify-content:space-between;gap:24px}
.logo{width:170px;height:auto;display:block}
.dark .logo{width:182px}
.brandright{text-align:right;font-family:'IBM Plex Mono',monospace;font-size:9.5px;
  letter-spacing:.14em;text-transform:uppercase;line-height:1.75;color:var(--muted)}
.brandright b{color:var(--ink);font-weight:400}
.dark .brandright{color:#9D968A}
.dark .brandright b{color:var(--cream)}
.content{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:center;padding:14px 0 8px}
.kicker{font-family:'IBM Plex Mono',monospace;font-size:10.5px;letter-spacing:.19em;
  text-transform:uppercase;color:var(--blue);display:flex;align-items:center;gap:12px;margin:0 0 11px}
.kicker:before{content:"";width:34px;height:2px;background:var(--blue);display:inline-block;flex:0 0 auto}
.dark .kicker{color:#7FB4F0}
h1.title{font-family:'Playfair Display',Georgia,serif;font-weight:700;font-size:44px;
  line-height:1.06;letter-spacing:-.012em;margin:0 0 11px;max-width:1040px}
.dark h1.title{color:var(--cream)}
.lead{font-size:16px;line-height:1.42;color:var(--body);margin:0 0 16px;max-width:980px}
.dark .lead{color:#CFCBC4}
.lead b{color:var(--ink);font-weight:600}
.dark .lead b{color:var(--cream)}
.grid{display:grid;gap:13px}
.g2{grid-template-columns:1fr 1fr}
.g3{grid-template-columns:repeat(3,1fr)}
.g4{grid-template-columns:repeat(4,1fr)}
.g5{grid-template-columns:repeat(5,1fr)}
.card{background:var(--paper);border:1px solid var(--line);border-radius:13px;padding:16px 18px}
.card h3{font-family:'Playfair Display',Georgia,serif;font-size:18px;line-height:1.15;
  margin:0 0 7px;font-weight:700}
.card p,.card li{font-size:12.5px;line-height:1.42;color:var(--body);margin:0 0 7px}
.card p:last-child,li:last-child{margin-bottom:0}
.card ul{margin:0;padding-left:15px}
.card li{margin:0 0 4px}
.card .label{font-family:'IBM Plex Mono',monospace;font-size:9px;letter-spacing:.14em;
  text-transform:uppercase;color:var(--muted);margin:0 0 6px}
.dark .card{background:#141414;border-color:#2B2B2B}
.dark .card h3{color:var(--cream)}
.dark .card p,.dark .card li{color:#CFCBC4}
.dark .card .label{color:#9D968A}
.callout{background:var(--soft);border-left:3px solid var(--blue);border-radius:0 10px 10px 0;
  padding:12px 16px;font-size:12.5px;line-height:1.45;color:var(--body)}
.callout b{color:var(--ink)}
.dark .callout{background:#171717;border-left-color:var(--blue);color:#CFCBC4}
.dark .callout b{color:var(--cream)}
.note{font-size:11px;line-height:1.45;color:var(--muted);margin:9px 0 0}
.dark .note{color:#9D968A}
.pill{display:inline-block;font-family:'IBM Plex Mono',monospace;font-size:8.5px;
  letter-spacing:.1em;text-transform:uppercase;border-radius:999px;padding:3px 8px;
  border:1px solid transparent;white-space:nowrap;vertical-align:1px}
.pill.est{color:#8A5A00;border-color:#DFC08A;background:#FBF1DF}
.pill.meas{color:#14532D;border-color:#9DC7A6;background:#EAF5EC}
.pill.gap{color:#7A2A22;border-color:#D9A9A2;background:#FBECEA}
.pill.plain{color:#4A443A;border-color:#CFC7B8;background:#F6F2EA}
.dark .pill.est{color:#F0C987;border-color:#8A6A35;background:#241D12}
.dark .pill.meas{color:#A8E0B4;border-color:#3F6B48;background:#142418}
.dark .pill.gap{color:#F0A89E;border-color:#7A3A33;background:#2A1614}
.dark .pill.plain{color:#CFCBC4;border-color:#4A443A;background:#1B1B1B}
table.tbl{width:100%;border-collapse:collapse;font-size:12px}
table.tbl th{font-family:'IBM Plex Mono',monospace;font-size:9px;letter-spacing:.12em;
  text-transform:uppercase;color:var(--muted);text-align:left;font-weight:400;
  border-bottom:1.5px solid var(--ink);padding:0 10px 7px 0}
table.tbl td{padding:8px 10px 8px 0;border-bottom:1px solid var(--line);
  vertical-align:top;line-height:1.38;color:var(--body)}
table.tbl tr:last-child td{border-bottom:0}
table.tbl td.mono{font-family:'IBM Plex Mono',monospace;font-size:10.5px}
table.tbl td.num{font-family:'Playfair Display',Georgia,serif;font-size:15px;font-weight:700;white-space:nowrap}
table.tbl.compact td{padding:6px 10px 6px 0;font-size:11.5px}
table.tbl.compact td.mono{font-size:9.5px}
table.tbl.metrics td{padding:4px 10px 4px 0;font-size:11px;line-height:1.32}
table.tbl.metrics th{padding-bottom:5px}
.dark table.tbl th{color:#9D968A;border-bottom-color:#5A5A5A}
.dark table.tbl td{border-bottom-color:#2B2B2B;color:#CFCBC4}
.foot{position:absolute;left:58px;right:58px;bottom:20px;display:flex;justify-content:space-between;
  align-items:center;gap:18px;font-family:'IBM Plex Mono',monospace;font-size:8.5px;
  letter-spacing:.12em;text-transform:uppercase;color:var(--muted);
  border-top:1px solid var(--line);padding-top:9px}
.dark .foot{border-top-color:#2B2B2B;color:#8F897D}
.foot .mid{color:#8A8375}
.dark .foot .mid{color:#6F695E}
/* demo slot */
.demo{border:2px dashed var(--blue);border-radius:15px;background:var(--paper);
  padding:18px 20px;position:relative}
.demo .tagline{font-family:'IBM Plex Mono',monospace;font-size:9px;letter-spacing:.16em;
  text-transform:uppercase;color:var(--blue);margin:0 0 4px}
.demo h3{font-family:'Playfair Display',Georgia,serif;font-size:24px;margin:0 0 6px;font-weight:700}
.demo p{font-size:12px;line-height:1.4;color:var(--body);margin:0 0 10px}
.story{display:grid;grid-template-columns:repeat(3,1fr);gap:7px}
.story div{background:var(--soft);border:1px solid var(--line);border-radius:9px;
  padding:7px 9px;font-size:10px;line-height:1.32;color:var(--body)}
.story b{display:block;font-family:'IBM Plex Mono',monospace;font-size:8px;
  letter-spacing:.09em;color:var(--blue);text-transform:uppercase;margin-bottom:2px}
.wf{display:flex;flex-direction:column;gap:0}
.wf .node{background:var(--paper);border:1px solid var(--line);border-radius:9px;
  padding:8px 12px;font-size:11px;line-height:1.32;color:var(--body);position:relative}
.wf .node b{font-weight:600;color:var(--ink)}
.wf .node.hl{border-color:var(--blue);background:#F2F8FE}
.wf .node.approval{border:1.5px solid var(--ink);background:var(--ink);color:var(--cream)}
.wf .node.approval b{color:var(--cream)}
.wf .arrow{height:13px;position:relative;margin-left:18px}
.wf .arrow:before{content:"";position:absolute;left:0;top:0;border-left:5px solid var(--blue);
  border-top:5px solid transparent;border-bottom:5px solid transparent;width:0;height:0}
.arch{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;align-items:stretch}
.arch .box{background:var(--paper);border:1px solid var(--line);border-radius:10px;
  padding:10px 11px;font-size:10.5px;line-height:1.32;color:var(--body)}
.arch .box b{display:block;font-family:'IBM Plex Mono',monospace;font-size:8px;
  letter-spacing:.1em;text-transform:uppercase;color:var(--blue);margin-bottom:3px}
.arch .box.hl{border-color:var(--blue);background:#F2F8FE}
.arch .box.darkbox{background:var(--ink);color:var(--cream);border-color:var(--ink)}
.arch .box.darkbox b{color:#7FB4F0}
.arrowrow{grid-column:1/-1;height:12px;position:relative;margin:0 2px}
.arrowrow:before{content:"";position:absolute;left:0;top:4px;border-top:6px solid transparent;
  border-bottom:6px solid transparent;border-left:8px solid var(--blue)}
.big{font-family:'Playfair Display',Georgia,serif;font-size:34px;line-height:1.05;font-weight:700}
.small{font-size:11px;line-height:1.4;color:var(--body)}
.dark .small{color:#CFCBC4}
.kv{display:grid;grid-template-columns:92px 1fr;gap:6px 12px;font-size:11.5px;line-height:1.4}
.kv dt{font-family:'IBM Plex Mono',monospace;font-size:8.5px;letter-spacing:.1em;
  text-transform:uppercase;color:var(--muted);padding-top:2px}
.kv dd{margin:0;color:var(--body)}
.dark .kv dt{color:#9D968A}
.dark .kv dd{color:#CFCBC4}
.two{ display:grid;grid-template-columns:1fr 1fr;gap:16px}
.center{text-align:center}
.mono{font-family:'IBM Plex Mono',monospace}
"""


def header(dark, top, page):
    logo = "euphoria-logo-final-dark-bg.png" if dark else "euphoria-logo-final-light-bg.png"
    return f"""
    <div class="top">
      <img class="logo" src="logo/{logo}" alt="Euphoria Experiences">
      <div class="brandright"><b>{top}</b><br>{page}</div>
    </div>"""


def footer(dark, page, mid="Prototype. Sample data. No money moves."):
    return f"""
    <div class="foot">
      <span>Euphoria Experiences</span>
      <span class="mid">{mid}</span>
      <span>{page}</span>
    </div>"""


def slide(number, total, kicker, title, lead, body, dark=False, page_label=None, mid=None):
    label = page_label or f"Slide {number} of {total}"
    page = label if number else "Cover"
    return f"""
<section class="slide{' dark' if dark else ''}">
  <div class="pad">
    {header(dark, "QAFloor / Championship deck v2", label)}
    <div class="content">
      <div class="kicker">{kicker}</div>
      <h1 class="title">{title}</h1>
      {f'<p class="lead">{lead}</p>' if lead else ''}
      {body}
    </div>
    {footer(dark, page, mid or "Prototype. Sample data. No money moves.")}
  </div>
</section>"""


slides = []

# 1. Cover
slides.append(f"""
<section class="slide dark">
  <div class="pad">
    {header(True, "QAFloor / Championship deck v2", "Cover")}
    <div class="content">
      <div class="kicker">Create AI Agents Championship 2026</div>
      <h1 class="title" style="font-size:76px;max-width:1080px">Qafloor</h1>
      <p class="lead" style="font-size:24px;max-width:900px;margin-top:6px">The verified answer to the Director's cash question.</p>
      <p class="lead" style="font-size:16px;max-width:760px;margin-top:14px">An AI agent that answers one question, checks every figure in code, and stops for a human decision.</p>
      <div style="display:flex;gap:10px;margin-top:26px;flex-wrap:wrap">
        <span class="pill plain">Prototype</span>
        <span class="pill plain">Sample data</span>
        <span class="pill plain">No money moves</span>
        <span class="pill plain">Submission due 4 January 2027</span>
      </div>
    </div>
    {footer(True, "Cover", "Prepared by Euphoria Experiences / 29 December 2026")}
  </div>
</section>""")

# 2. Problem
slides.append(slide(
    1, 12,
    "01 / The problem",
    "One question, five reports, none of them together",
    "The Director cannot hold cash, receivables, payables, risk and a future scenario in one head at once. The question \u201ccan we expand without a cash crisis?\u201d gets answered from separate reports at different times.",
    """
    <div class="grid g3">
      <div class="card">
        <div class="label">What is missing</div>
        <h3>A dated answer</h3>
        <p>The tightest month, the buffer against a threshold, and the checks behind both.</p>
      </div>
      <div class="card">
        <div class="label">What happens today</div>
        <h3>Reports, not decisions</h3>
        <p>Spreadsheets, accounting reports and a bookkeeper, often mixed, assembled before a commitment.</p>
      </div>
      <div class="card">
        <div class="label">What it costs</div>
        <h3>Not measured yet</h3>
        <p>No time study, cost-of-error estimate or interview notes exist in the repo. We claim no figure.</p>
      </div>
    </div>
    <div class="callout" style="margin-top:16px"><b>Demo basis:</b> one labelled sample company. The expansion answer is produced by code, and no model supplies a number. <span class="pill meas">measured</span></div>
    """))

# 3. Solution
slides.append(slide(
    2, 12,
    "02 / The solution",
    "One dated answer, checked before it is recommended",
    "Qafloor takes the Director's question, plans six analysis areas, sends each to a specialist, recomputes every figure independently, weighs three options, and verifies the recommendation. Then it stops for a decision.",
    """
    <div class="grid g3">
      <div class="card">
        <div class="label">What it answers</div>
        <h3>The decision, not a report</h3>
        <p>Affordable or not, in all three scenarios, the tightest month, the buffer remaining, and the checks that ran.</p>
      </div>
      <div class="card">
        <div class="label">The recorded result</div>
        <h3>Affordable in all three</h3>
        <p class="mono" style="font-size:11.5px;line-height:1.55">Tightest month: conservative.<br>Lowest balance: 365,000.00.<br>Buffer above the 250,000.00 threshold: 115,000.00.</p>
      </div>
      <div class="card">
        <div class="label">What it does not do</div>
        <h3>It executes nothing</h3>
        <p>Three workflows are prepared and zero are run. The Director decides before anything is permitted to run.</p>
      </div>
    </div>
    <div class="callout" style="margin-top:16px"><b>Before / after:</b> today, separate reports at different times. Qafloor, one dated answer, arithmetic-checked, with a human approval gate. <span class="pill meas">measured</span></div>
    """))

# 4. Market and customers
slides.append(slide(
    3, 12,
    "03 / Market and customers",
    "A beachhead we can name, not a market we cannot size",
    "The user is usually the finance lead; the payer is usually the owner or managing director. The first segment is chosen, not validated.",
    """
    <div class="two" style="align-items:start">
      <div>
        <div class="card" style="margin-bottom:12px">
          <div class="label">Who uses it / who pays</div>
          <dl class="kv" style="margin-top:6px">
            <dt>User</dt><dd>Owner or finance lead who reviews invoices, receivables and payables daily and checks cash before any commitment.</dd>
            <dt>Payer</dt><dd>The business owner or managing director. The bookkeeper is an optional channel partner.</dd>
            <dt>First segment</dt><dd>UAE trading, retail and wholesale SMEs with 5 to 50 staff and a bookkeeper. English first; Arabic is a roadmap item.</dd>
          </dl>
        </div>
        <div class="callout"><b>Demand status:</b> no interviews, survey, pilot or waitlist exists. Demand is asserted, not measured. <span class="pill gap">not measured yet</span></div>
      </div>
      <div>
        <div class="label" style="margin-bottom:7px">TAM / SAM / SOM, annual AED, bottom-up</div>
        <table class="tbl compact">
          <thead><tr><th>Measure</th><th style="text-align:right">Value</th><th>Arithmetic and label</th></tr></thead>
          <tbody>
            <tr><td>TAM</td><td class="num">about 346M</td><td>300,000 establishments x 40% x AED 240 (30-day hire) x 12. <span class="pill est">estimate</span></td></tr>
            <tr><td>SAM</td><td class="num">about 69M</td><td>60,000 such firms x 40% x AED 240 x 12. <span class="pill est">estimate</span></td></tr>
            <tr><td>SOM</td><td class="num">about 0.35M</td><td>0.5% of SAM, roughly 120 clients at AED 240 x 12. <span class="pill est">estimate</span></td></tr>
          </tbody>
        </table>
        <p class="note">All three are arithmetic from stated assumptions. No establishment count or willingness-to-pay figure was verified. The numbers are for sizing conversation, not a filing.</p>
      </div>
    </div>
    """))

# 5. How the agent works + demo slot (content slide 4 / PDF page 5)
slides.append(slide(
    4, 12,
    "04 / How the agent works",
    "The agent works, then waits for a decision",
    "One meaningful use case: the Director's expansion question. The workflow runs to the decision point. The demo shows the real agent, not a mockup.",
    """
    <div class="two" style="align-items:stretch;gap:18px">
      <div style="min-width:0">
        <div class="label" style="margin-bottom:7px">Workflow, trigger to decision</div>
        <div class="wf">
          <div class="node"><b>Director question</b> or scenario request</div>
          <div class="arrow"></div>
          <div class="node"><b>Hermes lead</b> plans six analysis areas</div>
          <div class="arrow"></div>
          <div class="node"><b>Six specialists</b> investigate, one file each with a sha256</div>
          <div class="arrow"></div>
          <div class="node hl"><b>Verification</b> recomputes every figure in independent code</div>
          <div class="arrow"></div>
          <div class="node"><b>Strategy</b> weighs three options</div>
          <div class="arrow"></div>
          <div class="node"><b>Gate</b> verifies the recommendation</div>
          <div class="arrow"></div>
          <div class="node approval"><b>Director decision</b> approve or reject, then prepared workflows stay unexecuted</div>
        </div>
      </div>
      <div class="demo" style="min-width:0">
        <p class="tagline">Demo slot / slide 4 of 12</p>
        <h3>2-minute demo video</h3>
        <p>Embed the recorded demo here when the founder records it. Play the same video during the 6-minute pitch. The demo runs the real agent, with sample data and any sped-up wait labelled.</p>
        <div class="story">
          <div><b>0:00-0:22</b>User and problem, one real input that goes wrong</div>
          <div><b>0:22-0:46</b>Agent at work, the approval moment, one before and after number</div>
          <div><b>0:46-1:16</b>How it works, a case it will not handle, data safety</div>
          <div><b>1:16-1:40</b>Evidence, one thing that broke and the fix, cost and tests</div>
          <div><b>1:40-1:52</b>Why it wins, today's alternative, a price marked as an estimate</div>
          <div><b>1:52-2:00</b>Next and try it, link or QR for judges</div>
        </div>
        <p class="note" style="margin-top:10px"><b>Built and working:</b> scenario to decision point, deterministic arithmetic, independent recomputation, approval gate. <b>Not working:</b> execution after approval, live tenant sign-in, accuracy and cost per task.</p>
      </div>
    </div>
    """))

# 6. Architecture and safety
slides.append(slide(
    5, 12,
    "05 / Architecture and safety",
    "One path: input, model, code, gate, person",
    "One diagram for all three areas: how the agent is built, where data goes, and when a person steps in.",
    """
    <div class="two" style="align-items:stretch;gap:16px">
      <div style="min-width:0">
        <div class="label" style="margin-bottom:7px">Request to result</div>
        <div class="arch">
          <div class="box"><b>Input</b>Director question or scenario, with the approval threshold</div>
          <div class="box"><b>Model and plan</b>Hermes lead writes prose and plans; it does not compute</div>
          <div class="box"><b>Tools</b>Six specialist children, each writing its own output with a sha256</div>
          <div class="box hl"><b>Code</b>CashFlowEngine and analysis modules compute the figures in Python</div>
          <div class="arrowrow"></div>
          <div class="box"><b>Recompute</b>Verification checks every quoted figure independently</div>
          <div class="box"><b>Strategy</b>Weighs three options before the gate</div>
          <div class="box darkbox"><b>Gate</b>Authenticated, CSRF-protected, tenant-scoped</div>
          <div class="arrowrow"></div>
          <div class="box"><b>Director</b>Approves or rejects; nothing executes before that</div>
          <div class="box"><b>Workflows</b>Prepared, unexecuted until approval, then permitted only</div>
        </div>
        <p class="note"><b>Tools and integrations:</b> Hermes and the OMH runtime for the fleet; exactly four MCP tools, no approval tool. No banking, payment or accounting integration is connected. Sending is simulated.</p>
      </div>
      <div style="min-width:0">
        <div class="card" style="margin-bottom:10px">
          <div class="label">Data and privacy</div>
          <p style="margin-top:4px">The labelled sample company and scenario only in the demo. The tenant's imported sample or real data when that path is live, with the sample or real label validated. No bank, tax or accounting system access.</p>
        </div>
        <div class="card" style="margin-bottom:10px">
          <div class="label">Access and oversight</div>
          <p style="margin-top:4px">Invite-only tenancy, hashed single-use invite and session tokens, tenant scoping, HttpOnly and SameSite cookies, security headers, CSRF on room and approval POSTs. Approval is required for anything that commits, moves money or contacts an outside party.</p>
        </div>
        <div class="card">
          <div class="label">Limits, stated openly</div>
          <p style="margin-top:4px">One shared director credential per instance. The MCP approval state is unsigned, so approval binds content, not identity, and must not be called tamper proof. No DPA, no data-residency statement, no /terms or /privacy at this commit. /health is liveness only.</p>
        </div>
      </div>
    </div>
    """))

# 7. Metrics
slides.append(slide(
    6, 12,
    "06 / Metrics",
    "What we measured, and what we have not",
    "The platform suite is green. It is not an agent accuracy test. Measured, estimated and unmeasured are kept apart.",
    """
    <table class="tbl compact metrics">
      <thead><tr><th style="width:24%">Measure</th><th style="width:44%">Result</th><th style="width:16%">Status</th><th>What it does and does not show</th></tr></thead>
      <tbody>
        <tr><td>Platform tests</td><td>425 passed, 2 skipped, 0 failed in 169.76 s at commit c293e9f</td><td><span class="pill meas">measured</span></td><td>Tenancy, import, audit, verification gate and portal behaviour. Not task accuracy.</td></tr>
        <tr><td>Recorded 17-node run</td><td>17 of 17 dispatches, nine verification verdicts, five crossings PASS, 73 figures reproduced by independent recomputation</td><td><span class="pill meas">measured</span></td><td>The recorded run, not re-run here. Shows arithmetic and verification wiring, not judgement quality.</td></tr>
        <tr><td>Run cost and tokens</td><td>0.107467 USD per README for one 17-node run; 1,059,762 input and 256,463 output tokens (not re-verified)</td><td><span class="pill plain">document claim</span></td><td>A fleet run with zero workflows executed. Not a cost per task. Run directory absent on the 2026-12-29 forensic read.</td></tr>
        <tr><td>Repeatability</td><td>Three consecutive runs wrote byte-identical artefacts and transcripts</td><td><span class="pill meas">measured</span></td><td>The arithmetic is code, not model output. Prose may differ.</td></tr>
        <tr><td>Load</td><td>15-tenant concurrent load test, isolation pass, 0 errors</td><td><span class="pill meas">recorded</span></td><td>Recorded earlier, not re-run in this session.</td></tr>
        <tr><td>Agent task accuracy</td><td>No end-to-end case run with standard and challenging cases</td><td><span class="pill gap">not measured yet</span></td><td>No accuracy percentage, sample size or pass rate exists.</td></tr>
        <tr><td>Time per task</td><td>No completed task, so no wall clock and no before-and-after manual time</td><td><span class="pill gap">not measured yet</span></td><td>The 20 to 30 case run is planned for 30 Dec 2026, owner Techie.</td></tr>
        <tr><td>Cost per task</td><td>No completed task, so no model, tool or hosting cost per task</td><td><span class="pill gap">not measured yet</span></td><td>The 0.107467 USD run cost is not a per-task cost.</td></tr>
        <tr><td>Human input share</td><td>No approval wait or edit rate recorded</td><td><span class="pill gap">not measured yet</span></td><td>The gate exists; how often a person steps in is unmeasured.</td></tr>
      </tbody>
    </table>
    <div class="callout" style="margin-top:7px"><b>One failure and fix:</b> the suite would not start on the system Python (mcp 1.30.0 against the pinned 2.4.1). A scratch virtualenv with the pinned requirements produced 425 passed, 2 skipped. A suite that cannot start is not a suite.</div>
    """))

# 8. Validation
slides.append(slide(
    7, 12,
    "07 / Validation",
    "Demand is asserted, not validated",
    "No customer interviews, survey, pilot or willingness-to-pay record exists at this commit. The problem is asserted from the product's purpose.",
    """
    <div class="grid g2" style="margin-bottom:12px">
      <div class="card">
        <div class="label">What we have</div>
        <ul style="margin:6px 0 0;padding-left:15px">
          <li>A working sample-data workflow through the decision point.</li>
          <li>A deterministic expansion answer with independent recomputation.</li>
          <li>An approval gate, an audit chain and a recorded run.</li>
          <li>An internal design review. That shows the product can run, not that anyone wants it.</li>
        </ul>
      </div>
      <div class="card">
        <div class="label">What we do not have</div>
        <ul style="margin:6px 0 0;padding-left:15px">
          <li>Any user interview, observation or survey.</li>
          <li>Any pilot, waitlist, signed interest or willingness-to-pay record.</li>
          <li>Any pricing test or repeat-use data.</li>
          <li>Any before-and-after time or cost comparison against a manual routine.</li>
        </ul>
      </div>
    </div>
    <div class="callout"><b>What would change it:</b> 20 to 30 standard and challenging cases with expected versus actual, sample size, failures and fixes. Then a small pilot with invited SMEs on labelled sample data, with a time and cost comparison against the same task done manually.</div>
    <p class="note">The readiness plan sets the 20 to 30 case run for 30 Dec 2026, owner Techie. It had not been run at the time of this document.</p>
    """))

# 9. Differentiation
slides.append(slide(
    8, 12,
    "08 / Differentiation",
    "The checking is the product, not the chat",
    "Most tools produce records and reports. Qafloor's value is a dated, arithmetic-checked decision with an approval record. That is a design claim; no competitor was queried or scored.",
    """
    <table class="tbl compact">
      <thead><tr><th style="width:15%">Alternative</th><th style="width:22%">What it is strong at</th><th style="width:27%">Where it stops short, as generally positioned</th><th style="width:36%">How Qafloor differs</th></tr></thead>
      <tbody>
        <tr><td><b>Wafeq</b></td><td>Local invoicing, tax and compliance, accountant familiarity.</td><td>Reports and records more than a decision-grade cash answer; the user still consolidates and judges.</td><td>One dated answer with the tightest month and a recomputation gate, plus approval before action.</td></tr>
        <tr><td><b>Zoho Books</b></td><td>Broad feature set, integrations, established base.</td><td>Accounting software plus automations; the CFO question sits around it, not inside a verified decision flow.</td><td>Agent workflow with independent recomputation and an audit trail. Not a general ledger replacement.</td></tr>
        <tr><td><b>Sage Business Cloud Accounting</b></td><td>Mounting installed base, accounting depth, accountant channel.</td><td>Record-keeping and reporting; the decision-grade scenario and approval gate are not its centre.</td><td>CFO decision framing plus a prepared-but-unexecuted workflow set and a named approval record.</td></tr>
      </tbody>
    </table>
    <div class="grid g3" style="margin-top:12px">
      <div class="card"><div class="label">Deterministic arithmetic</div><p>The figures come from code, not model prose.</p></div>
      <div class="card"><div class="label">Independent recomputation</div><p>A figure no recomputed value explains stops the lane.</p></div>
      <div class="card"><div class="label">Approval record</div><p>Content, checks and decision, with the gate before execution.</p></div>
    </div>
    <p class="note">No competitor price or outcome was checked, and we make no price or outcome claim about any competitor. The defensible comparison is our measured arithmetic and verification results against an untested manual routine. Whether this edge is defensible against incumbents is an open risk, not a proven moat. <span class="pill est">estimate</span></p>
    """))

# 10. Revenue model
slides.append(slide(
    9, 12,
    "09 / Revenue model",
    "A price we have chosen, not a price we have sold",
    "AED 8 per hire day is the founder's price from 2026-12-29. It has not been offered, tested or seen by a buyer.",
    """
    <table class="tbl compact">
      <thead><tr><th style="width:26%">Item</th><th style="width:30%">Value</th><th style="width:18%">Label</th><th>Note</th></tr></thead>
      <tbody>
        <tr><td>Price</td><td>AED 8 per hire day: 3 days 24, 7 days 56, 30 days 240</td><td><span class="pill plain">decided</span></td><td>Founder ruling 2026-12-29. Flat, no discount. Not yet tested.</td></tr>
        <tr><td>Unit</td><td>One tenant, one calendar day; daily allowance 20 Qa questions default</td><td><span class="pill plain">decided</span></td><td>No unlimited use; top-up by another day at the same rate.</td></tr>
        <tr><td>Add-ons</td><td>Per-run or per-task heavy use, not priced</td><td><span class="pill gap">not measured yet</span></td><td>A per-task price would be invented while cost per task is unmeasured.</td></tr>
        <tr><td>VAT</td><td>Price quoted excluding UAE VAT 5%; not implemented</td><td><span class="pill plain">decided</span></td><td>No VAT logic in the import or analysis path.</td></tr>
        <tr><td>Hosting cost</td><td>USD 0 real bill 29 Nov to 29 Dec 2026; list USD 3.60 a month = AED 0.435 a day whole service</td><td><span class="pill meas">measured</span></td><td>Inside the $20 managed-resources allowance.</td></tr>
        <tr><td>Token cost, recorded session</td><td>USD 0.0213 (AED 0.08): 10 turns, 58 calls, 40 minutes</td><td><span class="pill est">estimate</span></td><td>Catalog arithmetic, not provider billing.</td></tr>
        <tr><td>Recorded fleet run</td><td>0.107467 USD for one 17-node run per README</td><td><span class="pill plain">document claim</span></td><td>Not re-verified; run directory absent 2026-12-29.</td></tr>
        <tr><td>Cost per task / margin</td><td>Task cost not measured; hosting plus tokens under about 0.5 AED per tenant-day against 8 AED</td><td><span class="pill est">estimate</span></td><td>Database list price and support minutes still unknown.</td></tr>
      </tbody>
    </table>
    <div class="callout" style="margin-top:11px"><b>Unit arithmetic:</b> AED 8 a day is AED 240 per 30-day hire and AED 2,880 a year if hired all year. The SOM of about 120 clients assumes that base, so the segment and the capture rate are the real risks, not the market size. <span class="pill est">estimate</span></div>
    """))

# 11. Go to market
slides.append(slide(
    10, 12,
    "10 / Go to market",
    "Start with a small direct pilot, then a reference case",
    "A small pilot with invited SMEs on sample data, reached through their bookkeepers, then a reference case from the first few users.",
    """
    <div class="two" style="align-items:stretch;gap:16px">
      <div style="min-width:0">
        <div class="card" style="margin-bottom:10px">
          <div class="label">Beachhead and first users</div>
          <p style="margin-top:4px">UAE trading, retail and wholesale SMEs with 5 to 50 staff and a bookkeeper. English first. A small direct pilot with invited SMEs on sample data, at a fixed price and a defined success test: a decision-grade answer and a measured time and cost comparison.</p>
        </div>
        <div class="card">
          <div class="label">Channels</div>
          <ul style="margin:6px 0 0;padding-left:15px">
            <li>Direct outreach to owners and finance leads.</li>
            <li>Accounting firms and bookkeepers as channel partners. None signed.</li>
            <li>The public /demo sample room for a self-serve trial.</li>
            <li>Referral from the first pilot users.</li>
          </ul>
        </div>
      </div>
      <div style="min-width:0">
        <div class="label" style="margin-bottom:7px">First 90 days, estimate</div>
        <table class="tbl compact">
          <thead><tr><th style="width:22%">Window</th><th>Step</th></tr></thead>
          <tbody>
            <tr><td>Days 0-30</td><td>Submission ready: live judge access, evidence pack, 20 to 30 case results.</td></tr>
            <tr><td>Days 31-60</td><td>Pilot with 3 to 5 invited SMEs on sample data, first completed tasks.</td></tr>
            <tr><td>Days 61-90</td><td>First paid conversion at a tested price, one reference case.</td></tr>
          </tbody>
        </table>
        <div class="callout" style="margin-top:10px"><b>Launch budget estimate:</b> AED 25,000 to 40,000 for the first 90 days (hosting, model credit, content and outreach). It is an estimate, not quoted from a vendor or a budget. Any paid backup or hosting spend needs founder approval.</div>
        <p class="note"><b>Adoption metrics:</b> sign-ups, first task run, repeat use within a week, approval decisions taken, paid conversion if a price is tested, active accounts per month. No baseline or target is claimed.</p>
      </div>
    </div>
    """))

# 12. Roadmap
slides.append(slide(
    11, 12,
    "11 / Roadmap",
    "Four phases, one measurable next step",
    "Submission readiness first, then a pilot, then paid pilots, then UAE rollout. No external raise is planned or committed.",
    """
    <div class="grid g4">
      <div class="card">
        <div class="label">Phase 1 / now to 4 Jan 2027</div>
        <h3>Submission readiness</h3>
        <p>Live judge access, 20 to 30 case results with accuracy, time and cost, pip-audit, a pinned lockfile and a clean restore drill. Owner: Techie / Phobia.</p>
      </div>
      <div class="card">
        <div class="label">Phase 2 / Q1 2027</div>
        <h3>Pilot</h3>
        <p>3 to 5 invited SMEs on sample data, first completed tasks and a time and cost comparison. Owner: founder + Techie.</p>
      </div>
      <div class="card">
        <div class="label">Phase 3 / Q2 2027</div>
        <h3>Paid pilots</h3>
        <p>First paid conversion at a tested price, one reference case. Owner: founder.</p>
      </div>
      <div class="card">
        <div class="label">Phase 4 / H2 2027</div>
        <h3>UAE rollout</h3>
        <p>Repeatable onboarding, retention baseline and a MENA plan. Owner: founder + team.</p>
      </div>
    </div>
    <div class="grid g2" style="margin-top:12px">
      <div class="card">
        <div class="label">Funding and spend status</div>
        <p style="margin-top:4px">Founder-funded on existing infrastructure. No external raise is planned or committed, and no funding amount is recorded. A paid Northflank backup needs a card signup and is not done, with no spend. Any host, backup or model spend above the free tier is a founder decision.</p>
      </div>
      <div class="card">
        <div class="label">Risks named from the repo</div>
        <p style="margin-top:4px">Model cost and availability; one shared director credential; no migration runner, no uptime monitor and no restore rehearsal on live data; no real-data legal review for PDPL, VAT/ZATCA or a DPA.</p>
      </div>
    </div>
    <p class="note"><b>What would change these numbers:</b> a verified establishment count and a pricing test; one completed task with real retries and hosting; a pilot with signed users; a second tenant and a measured restore.</p>
    """))

# 13. Founder story and team
slides.append(slide(
    12, 12,
    "12 / Founder story and team",
    "The story in the founder's own words",
    "I have no verified biography for Raqeeb, so this slide is the frame, not a fiction. The founder replaces it with his own words before submission.",
    """
    <div class="grid g2" style="margin-bottom:11px">
      <div class="card">
        <div class="label">Five prompts the story must answer</div>
        <ol style="margin:7px 0 0;padding-left:17px;font-size:11.5px;line-height:1.42;color:var(--body)">
          <li><b>The moment:</b> what specific cash or decision situation made the problem real.</li>
          <li><b>Why now:</b> why an agent with verified arithmetic is useful now, not five years ago.</li>
          <li><b>Why this team:</b> the skills that build it, the industry or operational knowledge, and who owns AI development, product delivery and customer learning.</li>
          <li><b>The vision:</b> from one Director's decision tool to a wider finance workforce, and what it must not become: autonomous money movement without approval.</li>
          <li><b>The gap:</b> what the team cannot yet do alone, such as design, growth or legal review, and which partner or hire covers it.</li>
        </ol>
      </div>
      <div style="display:flex;flex-direction:column;gap:11px">
        <div class="card">
          <div class="label">Suggested shape</div>
          <p>60 to 90 seconds. One concrete situation, one decision it changed, one thing the team built because of it, and one limit stated openly. No lengthy personal history and no unrelated career list.</p>
        </div>
        <div class="card">
          <div class="label">Team and gaps</div>
          <p><b>Raqeeb</b>, founder and final authority. Engineering. Growth and content. Gaps to cover before scale: design and brand, growth, and legal review for PDPL, VAT/ZATCA and a DPA.</p>
        </div>
        <div class="callout"><b>Before submission:</b> Raqeeb replaces this frame with his own words. No biography is invented on this slide.</div>
      </div>
    </div>
    """))

# 14. Closing
slides.append(f"""
<section class="slide dark">
  <div class="pad">
    {header(True, "QAFloor / Championship deck v2", "Closing")}
    <div class="content" style="justify-content:center">
      <div class="kicker">Closing / one next step</div>
      <h1 class="title" style="font-size:52px;max-width:1080px">Clear problem. Working agent. Evidence that it delivers value.</h1>
      <p class="lead" style="font-size:19px;max-width:900px;margin-top:14px">One next step: submit through the official portal before 4 January 2027. The deck, the 2-minute demo to be embedded on slide 4, and the 6-minute pitch video go in together. Portal instructions outrank this deck on technical and eligibility points.</p>
      <div class="grid g3" style="margin-top:22px;max-width:1120px">
        <div class="card">
          <div class="label">Deck</div>
          <p style="margin-top:4px">This file, 14 pages, text based. Slide 4 carries the demo slot and the 2-minute storyboard.</p>
        </div>
        <div class="card">
          <div class="label">Demo</div>
          <p style="margin-top:4px">2 minutes maximum, the real agent from trigger to outcome. Sample data and any sped-up wait labelled.</p>
        </div>
        <div class="card">
          <div class="label">Pitch video</div>
          <p style="margin-top:4px">6 minutes maximum: 2-minute demo plus 4-minute continuous deck presentation, face visible, English, 1080p 16:9.</p>
        </div>
      </div>
      <div class="callout" style="margin-top:20px;max-width:1120px"><b>Judge access:</b> /demo on the Qafloor portal, sample data, read-only, nothing can be approved, sent or changed. <b>Contact:</b> through the submission portal; the founder is available for the 6-minute pitch.</div>
    </div>
    {footer(True, "Closing", "Prepared by Euphoria Experiences / 29 December 2026")}
  </div>
</section>""")


HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Qafloor - Championship deck v2</title>
<meta name="description" content="Qafloor pitch deck for the Create AI Agents Championship. 14 pages, text based, demo slot on slide 4.">
<style>{CSS}</style>
</head>
<body>
{''.join(slides)}
</body>
</html>
"""

OUT.write_text(HTML, encoding="utf-8")
print(f"wrote {OUT} ({len(HTML)} chars, {len(slides)} slides)")

for dash in ("\u2014", "\u2013"):
    if dash in HTML:
        raise SystemExit(f"REFUSED: document contains {dash!r}")
print("no em dash or en dash present")
