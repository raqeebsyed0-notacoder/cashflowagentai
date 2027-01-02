# CashFlowEngine AI, verified finance brain for Hermes agent

> **Global AI Championship / Create AI Agents Competition prototype**
> **Focus:** CFO intelligence · **Deployment:** Standalone · **Required agent framework:** Hermes

CashFlowEngine AI is a standalone prototype for an autonomous AI Chief Financial Officer. It is being developed for the Global AI Championship to demonstrate how a human director can guide a coordinated fleet of AI agents to understand a business's finances, investigate problems, evaluate decisions and carry out approved workflows.

**The product is the agent fleet—not a conventional finance dashboard or a single chatbot.**

A human director sets the objective and remains responsible for direction and approvals. The Hermes agent framework provides the required agent environment and coordination foundation. Specialist agents contribute focused financial analysis, share findings, check one another's work and bring a joined-up recommendation back to the director.

This repository is an evolving championship prototype. The sections below distinguish the intended CFO experience from the financial workflow that is already present in the code.

---

> **Status blocks dated 2026-12-24 are superseded by the section below. The blueprint is `/home/euphoria/reports/QAFLOOR-BLUEPRINT.md`; where this page disagrees with it, the blueprint wins.**

## Status 2026-12-24, championship prototype
Sample data only, simulated send, no money moves. Hermes runtime chooses MCP tool calls. CashFlow code computes figures. MCP exposes run_forecast, list_actions, prepare_pack, simulate_send, no approval tool. Director approves in portal room over same pack hash. Per judge instance session key and token. Tests 228 passed 2 skipped at commit 13a2e64. Not production for real customer data.
UAE first then MENA. English only, Arabic roadmap. Pure portal, no WhatsApp card. AED 8 per hire day decided 2026-12-29, not yet tested, owner interviews missing, payment last. Host on Raqeeb server, hosted run target 29 Dec 2026, access to May 2027, freeze 1 Jan, rehearse 2 to 3 Jan, submission 4 Jan 2027 23:59 GST.
Demo lanes, do not mix figures: expansion scenario below, and late payment timeline opening AED 145,000, AED 96,000 arriving 30 days late, first negative 2027-02-15, low minus AED 82,000 on 2027-03-05, approval pack hash, simulated send once, second refused.
Limits: shared token per judge instance, unsigned state forgeable by write access, approval hash binds content not identity, PDPL review before real data. Qafloor is chosen product name, CashFlow is internal repo and championship working name until rename scope directed.

---

## What is true now, and what is not, 2027-01-02

This section replaces the 2026-12-24 status above for anything about the built system. It is written from the code in this tree and from a live probe, not from memory. The blueprint is `/home/euphoria/reports/QAFLOOR-BLUEPRINT.md`; where they differ, the blueprint wins.

### The team: five agents in one chain

The sandbox team is five agents, not ten separate instances and not one chatbot:

| Agent | Its job | Its two role skills |
|---|---|---|
| CFO Lead | Plans, gives the work, brings one answer | cfo-lead, cfo-financial-strategy |
| Cash | Money we have, profit and costs | cfo-cash-flow-analyst, cfo-financial-analyst |
| Invoices | Who owes us, whom we owe | cfo-receivables, cfo-payables |
| Forecast | What happens next, what can go wrong | cfo-forecasting, cfo-risk-analyst |
| Controller | Checks every number, then carries out | cfo-verification, cfo-operations |

That is the ten role skills, shared out five ways. Each agent gets its own `SOUL.md`, its own two skills, and one `AGENTS.md` that all five read. The chain is fixed in code, not only in words: Lead, then Cash, Invoices and Forecast side by side, then Controller, then Lead. Only the Lead delegates, and only to those four. An answer without the Controller's pass is blocked. A figure the Controller rejects goes back to the agent that made it once, then the Lead says what is uncertain. A small question may use fewer agents but never skips the Controller.

Built in `qa-sandbox-template/` (`team_spec.py`, `build_team.py`, `chain.py`) and proven by `tests/qa_sandbox/test_chain.py`: 38 passed on the merged tree at `b4ac0e2`, every test mapped, no unmapped test. The proof is `work/ops/qafloor-finish-2027-01-01/evidence/lane-a/CHAIN-PROOF.json`.

**What is not true yet about the team:** no Qafloor tool is attached to it. The build manifest names six `qfloor_*` tools, but no profile carries an `mcp_servers` entry, the specialists get only `read_file`, `write_file` and `skill_view`, and the toolset named `qafloor` resolves to no tool. The repo MCP server exposes four different names (`run_forecast`, `list_actions`, `prepare_pack`, `simulate_send`) and is not attached to any profile. So the chain is proven in code and in tests, but a live agent today cannot read a number from Qafloor.

**And those four tools cannot answer a customer book.** `run_forecast` takes only a scenario name and returns invented sample data (opening AED 145,000.00 for the base scenario). `prepare_pack` takes an action id, `simulate_send` a pack id, `list_actions` nothing. The book-aware recompute exists in `cashflow.verification.recompute(area, dataset)` but no tool exposes it. The 20 recorded cases are customer books with engine-computed expected values, so no tool can produce a code-derived answer for them today.

### The 20 recorded cases

0 of 20 run. Each row in `work/ops/qafloor-finish-2027-01-01/evidence/lane-i2/cases.json` and `cases.md` carries its question, and records the answer as none returned, accuracy not measured, wall time not run and cost 0, with the reason and the live probe. No answer, accuracy, time or cost is invented for a row that did not run.

Live probe: `work/ops/qafloor-finish-2027-01-01/evidence/lane-i2/probe_tool_wiring_merged.py`, raw output `probe-tool-wiring-merged.txt`. It builds the team in a temporary home, prints each profile's tools and toolsets, lists the MCP server's registered tools, calls `run_forecast('base')` and shows the recompute signature. It changes nothing in the repository.

### What the product does today

- **Sign up.** `/signup` creates the tenant, the owner and the hire without an invite, then the plan choice and the test checkout.
- **Plans and checkout.** Seven days AED 56, fifteen days AED 120, thirty days AED 240, and the three day plan at AED 24. Checkout is clearly labelled test mode, with no card and no charge, and one place to plug a payment company in.
- **File upload.** Any file up to 20 MB, including CSV, Excel, Word, PDF and a photo, and up to 20,000 rows and 200,000 cells in a table. It is read and shown as a table, the Lead says what it understood, and the owner confirms it before it becomes the basis for the thread. The file is not written to this server's disk; it dies with the hire. A file over either cap, or unreadable, gets a plain refusal with what to try instead, before it is read.
- **Dashboard.** `/demo/chain` draws the chain from a recorded run of the chain contract: who did what, which tool, what was found, what was checked or sent back. No animation without an event behind it.
- **The hire and the wipe.** Day 6 warns that the hire is ending. Paying continues the same team and the same memory with the end date moved. Not paying deletes the sandbox, disk, memory, files, chat, packs, model key and bot token, and writes a deletion receipt.
- **Telegram.** Each customer's own bot, created with a QR code or a pasted token, with the allowed user ids. The Lead answers there with the same memory. Voice notes work. Approval is a link to the portal.
- **Voice.** A Call button in the browser: speech to text, then the team, then text to speech, so no voice model can invent a number. No audio is kept.

### What is not built

Real money movement, a bank feed, a VAT register, a mobile app, Arabic, real tenant data on the dashboard, and a book-aware Qafloor tool that an agent can call. Each is a named gap, not a done item.

## The problem we are exploring

Business owners and finance leaders need more than isolated reports. They need to understand what is happening across cash, receivables, payables, risk and future commitments—and decide what to do next.

Answering a question such as **"Can this business afford to expand without creating a cash crisis?"** requires several kinds of financial work to come together. CashFlowEngine AI aims to coordinate that work through specialist agents, verify the resulting analysis and keep consequential decisions under human control.

## How it works

1. **The director sets an objective.** For example: assess whether the business can afford a planned expansion.
2. **The CFO lead agent plans the work.** It breaks the objective into tasks and delegates them to relevant specialists.
3. **Specialist agents investigate.** They analyse the available financial records, cash position, receivables, payables, risks and possible future scenarios.
4. **Agents compare and verify findings.** Calculations, assumptions and supporting evidence are checked before conclusions are presented.
5. **The CFO lead agent prepares a recommendation.** The director receives the findings, trade-offs, assumptions and proposed next steps.
6. **The director decides.** Actions with financial or operational consequences require human approval.
7. **Approved work is carried out and recorded.** In the championship prototype, execution can use clearly labelled simulated workflows and sample data.

The aim is to demonstrate real agent delegation, tool use, collaboration and verification—not to present a scripted sequence as autonomous behaviour.

## Specialist agent roles

The fleet is organised around financial responsibilities. These are roles and capabilities coordinated through Hermes; they do not imply that every role must run as a separate model instance.

| Agent role | Responsibility |
|---|---|
| **CFO Lead / Orchestrator** | Understands the director's objective, plans work, delegates tasks, reconciles findings and presents the recommendation. |
| **Financial Analyst** | Reviews revenue, costs, margins and financial performance. |
| **Cash Flow Analyst** | Examines available cash, expected inflows and outflows, and liquidity. |
| **Receivables Agent** | Reviews unpaid invoices, overdue balances and collection opportunities. |
| **Payables Agent** | Reviews supplier obligations, due dates and payment priorities. |
| **Risk Analyst** | Identifies financial exposure, anomalies and potential cash constraints. |
| **Forecasting Agent** | Builds and compares future financial scenarios. |
| **Financial Strategy Agent** | Evaluates choices such as expansion, hiring, investment and cost reduction. |
| **Verification Agent** | Checks calculations, evidence, assumptions and policy constraints. |
| **Operations Agent** | Prepares and carries out permitted workflows only after the required approval. |

The director should have one clear point of interaction with the CFO lead agent. The specialist agents work behind that point of contact and return coordinated results.

## Human direction and control

CashFlowEngine AI is designed around one human director guiding the AI workforce.

- The director defines goals, priorities and constraints.
- Agents can analyse, plan, delegate and prepare work within their assigned permissions.
- Findings should be traceable to the data and assumptions used.
- The verification role checks important calculations and conclusions.
- Actions that commit the business, move money or contact external parties require explicit human approval.
- The system records what was proposed, approved, rejected and executed **in a durable append-only audit trail** (JSONL, monotonic sequence, survives process restart).

### Audit trail

Every invoice transition and every restored decision is written to an
append-only JSONL file (`src/cashflow/audit.py`). Each record carries the
invoice, the from/to status, the actor, a detail, a monotonic `seq`, and a
`prev` + `hash` pair that chains it to the previous record, so a rewritten,
deleted or reordered line is detected by `AuditTrail.verify()` instead of
being silently accepted. Records are flushed and fsynced on append; the store
exposes no edit or delete API.

- Path: `CashFlowEngine(audit_path=...)`, else the `CASHFLOW_AUDIT_FILE`
  environment variable, else the repository's runtime file `data/audit.jsonl`
  (resolved from `src/cashflow/audit.py`, so no `$HOME` fallback remains).
  Tests always inject `tmp_path`.
- Reading: `engine.audit` iterates this session's records in order;
  `engine.audit.read()` returns the verified full history across restarts.
- Phase 4 hooks are reserved, not implemented: `engine.record_event()` accepts
  only `agent_delegation` and `verification` kinds and stores their fields
  without acting on them.


Autonomy does not mean removing human accountability.

## Hermes is a core requirement

The project must be built on the **Hermes agent framework**. Hermes is the agent environment for the specialist workforce, including its agent profiles, instructions, skills, tools, memory and coordination.

CashFlowEngine AI supplies the CFO-specific roles, financial knowledge, workflows, tools and approval rules. The implementation should use actual Hermes capabilities and interfaces rather than inventing a separate orchestration framework or claiming integrations that have not been implemented.

The intended operating model is:

**Human Director → CFO Lead Agent → Specialist Agents → Verification → Human Approval → Approved Execution**

## Championship demonstration scenario

The primary demonstration is:

> **"Can this business afford to expand without creating a cash crisis?"**

Using a clearly identified sample business and financial records:

- The CFO lead agent receives the expansion question.
- Financial, cash flow, receivables and payables agents examine their respective areas.
- The risk agent identifies potential pressure points.
- The forecasting agent compares conservative, expected and optimistic scenarios.
- The strategy agent evaluates the available options.
- The verification agent checks the calculations and assumptions.
- The CFO lead agent presents a consolidated recommendation and requests the director's decision.
- Following approval, the operations agent runs the permitted simulated workflow and records the outcome.

This scenario is intended to make delegation, collaboration, verification, human control and execution visible in a repeatable live demonstration.

## Existing prototype foundation

The repository already contains a working financial workflow prototype. It is the foundation for the broader CFO experience and should be extended rather than discarded.

| Existing component | Current purpose |
|---|---|
| `CashFlowEngine` | Runs the in-memory invoice workflow and its state transitions. |
| Invoice models | Represent invoice data and lifecycle state. |
| Discount calculator | Calculates early-settlement discounts. |
| Gulf Arabic drafting | Produces localized collection-message text. |
| Approval and rejection | Demonstrates a human decision gate. |
| Dispatch and reconciliation demo | Demonstrates the later stages of the invoice workflow. |
| Sample datasets | Provide repeatable GCC SME and Saudi enterprise demo scenarios. |
| Tests | Check the existing workflow and its key rules. |

The receivables workflow is an initial financial operations capability within the CFO concept. It is not the entire product vision.

### Sample data and simulated execution

Sample companies, invoices, payment events and simulated integrations are intentional parts of this championship prototype. They make the demonstration repeatable without requiring access to real company accounts, banking systems or payment providers.

They must be labelled as sample or simulated wherever they appear. The prototype should demonstrate sound agent behaviour and financial reasoning; it is not required to operate as a commercial payment product.

### MCP approval boundary

`cashflow.mcp_server` exposes exactly five tools: `run_forecast`, `list_actions`, `qfloor_recompute`, `prepare_pack`, `simulate_send`. `qfloor_recompute` recomputes one figure from a customer book and an area and writes nothing. The agent has no approval tool and cannot approve anything. Approval is written outside the agent by the director-only command `python -m cashflow.director_approve <pack_id>`, a labelled stand-in for the portal. It shows the pack figures, draft, assumptions and content hash, and requires the director to type the pack_id or yes. A `--yes` flag exists for tests and scripted demo only and is labelled in its output. `simulate_send` refuses without a matching approval, refuses if the pack changed after approval, and works once. Sending is simulated, sample data only.

Limit, stated plainly: the MCP state file is director territory and unsigned. Anyone with write access to it can forge an approval. That is accepted for this sample data prototype only. It is not production, and approval here must not be described as tamper proof. A portal with authenticated director identity replaces the stand-in command before any real data. The state file is saved with 0600 permissions where the OS allows, and state writes hold a file lock.

Tool calls that reach tool code, including refusals and unhandled errors turned into refusals, are appended to the hash chained audit trail. Argument validation failures raised by the MCP SDK happen before tool code runs, so those malformed calls are not audit logged. Do not claim literally every malformed call is logged.

### Portal approval room

`GET /room` in the existing web layer is the director approval room over the same MCP pack, content hash and state file. The director signs in with the existing credential, sees the prepared pack figures, draft, assumptions, hash and status, and approves or rejects by click. Simulated send then works once through the same code as the MCP tool, a second send is refused, rejection executes nothing, and a pack changed after approval is refused. `POST /room/reset` clears sample state, director only. `GET /demo` is the public SAMPLE READ ONLY room for mobile viewing: no login, no forms, nothing can approve or send, default sample session only. `GET /health` returns 200 with `ok` when the tenant DB, audit file and expiry sweep are healthy, and 200 with `degraded: <component> <reason>` when one is not; it stays 200 while the process answers, so a degraded sweep never restarts the platform. `GET /ready` returns 200 `ok` when the tenant DB and audit file are usable and 503 `unhealthy: <component> <reason>` naming every failed serving component; it never gates on the sweep, whose state `/health` carries. If no pack exists the room says so plainly. No agent runs in the room and no fixed script pretends to be one. Sample data, simulated sending, no money has moved.

## Current repository structure

**Notes:** `technical.md` has been rewritten to describe the existing system plus the Hermes fleet, with unbuilt platform content moved to the `NOT IMPLEMENTED` appendix. `Technical Implementation Blueprint` has been removed via `git rm`.

```text
.
├── .gitignore
├── .omh/plans/2026-12-13T221849933248Z-cashflowengine-ai-readme-target-state-2ebc77.md
├── .omh/plans/cashflowengine-ai-readme-target-state.md
├── CashFlowEngine_AI.pdf
├── DEMO.md
├── Dockerfile
├── GLOSSARY.md
├── HOSTING.md
├── Global_AI_Championship_Roadmap.png
├── README.md
├── PRODUCTION.md
├── pytest.ini
├── api/index.py
├── db/schema_postgres.sql
├── deploy/README.md
├── deploy/compose.yaml
├── deploy/env.example
├── deploy/traefik/qafloor.yml
├── qa-template/QA-RULES.md
├── qa-template/qafloor_bridge.py
├── scripts/qafloor_backup_restore.py
├── scripts/qafloor_e2e.py
├── scripts/qafloor_hire.py
├── scripts/qafloor_ops.py
├── scripts/e2e_invite_auth.py
├── src/cashflow/expiry_sweep.py
├── src/cashflow/import_csv.py
├── src/cashflow/notify.py
├── src/cashflow/preflight.py
├── src/cashflow/qa_chat.py
├── src/cashflow/qa_fleet.py
├── src/cashflow/qa_model.py
├── src/cashflow/qa_worker.py
├── src/cashflow/tenant_brain.py
├── src/cashflow/tenancy.py
├── tests/test_agent_bridge.py
├── tests/test_import_notify.py
├── tests/test_tenancy.py
├── tests/test_tenant_portal.py
├── tests/test_invite_auth.py
├── vercel.json
├── artifacts/README.md
├── docs/hermes-surface.md
├── docs/security-floor.md
├── docs/CI.md
├── docs/PRODUCTION_AUDIT.md
├── docs/DECISION-RIGHTS.md
├── docs/DEPLOY-LOG-2026-12-31.md
├── docs/championship-decisions-2026-12-31.md
├── docs/MONITORING.md
├── docs/DATA-TRUTH-2026-12-31.md
├── docs/FINANCE-FIXES-2026-12-31.md
├── docs/QA-LIVE-SCREENS-2026-12-31.md
├── docs/ROLLBACK.md
├── docs/landing-page-spec.md
├── .github/workflows/ci.yml
├── fleet/README.md
├── fleet/collect_delegation.py
├── fleet/dag_lib.py
├── fleet/demo_gate.py
├── fleet/expansion-dag-l14.json
├── fleet/expansion-dag.json
├── fleet/inspect_run.py
├── fleet/nodes/dump.py
├── fleet/nodes/verify_area.py
├── fleet/outbox/cash-flow-analyst.json
├── fleet/outbox/financial-analyst.json
├── fleet/outbox/financial-strategy.json
├── fleet/outbox/forecasting.json
├── fleet/outbox/operations-plan.json
├── fleet/outbox/payables.json
├── fleet/outbox/receivables.json
├── fleet/outbox/risk-analyst.json
├── fleet/outbox/verification-gate.json
├── fleet/outbox/verification-recompute.json
├── fleet/outbox/verification-run.json
├── fleet/outbox/verify-cash-position.json
├── fleet/outbox/verify-forecast.json
├── fleet/outbox/verify-margin.json
├── fleet/outbox/verify-payables.json
├── fleet/outbox/verify-receivables.json
├── fleet/outbox/verify-risk.json
├── fleet/scenarios/expansion/README.md
├── fleet/scenarios/expansion/artefact.py
├── fleet/scenarios/expansion/expansion.py
├── fleet/scenarios/expansion/figures.py
├── fleet/scenarios/expansion/question.json
├── fleet/scenarios/expansion/recompute.py
├── fleet/scenarios/expansion/run.py
├── fleet/scenarios/expansion/sample/expansion_request.json
├── fleet/scenarios/expansion/schema.json
├── fleet/scenarios/expansion/sources.py
├── fleet/scenarios/expansion/verify_scenario.py
├── fleet/tests/test_validate_dag.py
├── fleet/tests/test_verify_run.py
├── fleet/validate_dag.py
├── fleet/verify_crossings.py
├── fleet/verify_run.py
├── requirements-dev.txt
├── requirements.txt
├── eval/README.md
├── eval/build_scenarios.py
├── eval/runner.py
├── eval/scenarios.json
├── eval/score.py
├── scripts/check_hermes_surface.py
├── scripts/check_skills.py
├── scripts/demo.sh
├── tools/doc-freshness/doc-map.ci.json
├── tools/doc-freshness/doc_freshness.py
├── skills/cfo/cfo-cash-flow-analyst/SKILL.md
├── skills/cfo/cfo-financial-analyst/SKILL.md
├── skills/cfo/cfo-financial-strategy/SKILL.md
├── skills/cfo/cfo-forecasting/SKILL.md
├── skills/cfo/cfo-lead/SKILL.md
├── skills/cfo/cfo-operations/SKILL.md
├── skills/cfo/cfo-payables/SKILL.md
├── skills/cfo/cfo-receivables/SKILL.md
├── skills/cfo/cfo-risk-analyst/SKILL.md
├── skills/cfo/cfo-verification/SKILL.md
├── skills/cfo/install.sh
├── skills/cfo/scripts/check_operations_approval.py
├── skills/cfo/scripts/check_readme_role_mapping.py
├── skills/cfo/scripts/validate_skills.py
├── src/cashflow/__init__.py
├── src/cashflow/analysis/__init__.py
├── src/cashflow/analysis/cash_position.py
├── src/cashflow/analysis/cost_margin.py
├── src/cashflow/analysis/dataset.py
├── src/cashflow/analysis/forecast.py
├── src/cashflow/analysis/payables.py
├── src/cashflow/analysis/risk.py
├── src/cashflow/analysis/reconciliation.py
├── src/cashflow/analysis/vat.py
├── src/cashflow/audit.py
├── src/cashflow/demo_case.py
├── src/cashflow/director_approve.py
├── src/cashflow/discount.py
├── src/cashflow/engine.py
├── src/cashflow/files/__init__.py
├── src/cashflow/files/csv_reader.py
├── src/cashflow/files/files_basis.py
├── src/cashflow/files/image_reader.py
├── src/cashflow/files/pdf_reader.py
├── src/cashflow/files/reader.py
├── src/cashflow/files/safexml.py
├── src/cashflow/files/spreadsheet_reader.py
├── src/cashflow/files/word_reader.py
├── src/cashflow/gulf.py
├── src/cashflow/inspect.py
├── src/cashflow/mcp_server.py
├── src/cashflow/models.py
├── src/cashflow/sample.py
├── src/cashflow/telegram.py
├── src/cashflow/timeline.py
├── src/cashflow/preflight.py
├── src/cashflow/verification.py
├── src/cashflow/web/README.md
├── src/cashflow/web/app.py
├── src/cashflow/web/admin_invites.py
├── src/cashflow/web/agent.py
├── src/cashflow/web/chat.py
├── src/cashflow/web/dashboard.py
├── src/cashflow/web/qf_demo.py
├── src/cashflow/web/checks_ui.py
├── src/cashflow/web/hire.py
├── src/cashflow/web/login.py
├── src/cashflow/web/settings.py
├── src/cashflow/web/review.py
├── src/cashflow/web/room.py
├── src/cashflow/web/static/euphoria-logo.svg
├── src/cashflow/web/static/qafloor-selected-logo-05.png
├── src/cashflow/web/static/qafloor-selected-logo-05.png.b64
├── src/cashflow/web/static/qafloor-dashboard/agent/agent.css
├── src/cashflow/web/static/qafloor-dashboard/agent/index.html
├── src/cashflow/web/static/qafloor-dashboard/app.js
├── src/cashflow/web/static/qafloor-dashboard/fonts.css
├── src/cashflow/web/static/qafloor-dashboard/index.html
├── src/cashflow/web/static/qafloor-dashboard/aurora-demo/index.html
├── src/cashflow/web/static/qafloor-dashboard/aurora-demo/assets/storm-background.jpg
├── src/cashflow/web/static/qafloor-dashboard/aurora-demo/qafloor-logo-black.svg
├── src/cashflow/web/static/qafloor-dashboard/aurora-demo/qafloor-logo-light.svg
├── src/cashflow/web/static/qafloor-dashboard/login/index.html
├── src/cashflow/web/static/qafloor-dashboard/assets/qafloor-bg.mp4
├── src/cashflow/web/static/qafloor-dashboard/assets/qafloor-bg-poster.jpg
├── src/cashflow/web/static/qafloor-dashboard/fonts/UcCO3FwrK3iLTeHuS_nVMrMxCp50SjIw2boKoduKmMEVuFuYMZg.ttf
├── src/cashflow/web/static/qafloor-dashboard/fonts/UcCO3FwrK3iLTeHuS_nVMrMxCp50SjIw2boKoduKmMEVuGKYMZg.ttf
├── src/cashflow/web/static/qafloor-dashboard/fonts/UcCO3FwrK3iLTeHuS_nVMrMxCp50SjIw2boKoduKmMEVuI6fMZg.ttf
├── src/cashflow/web/static/qafloor-dashboard/fonts/UcCO3FwrK3iLTeHuS_nVMrMxCp50SjIw2boKoduKmMEVuLyfMZg.ttf
├── src/cashflow/web/static/fonts/PlayfairDisplay-Bold.ttf
├── src/cashflow/web/static/fonts/PlayfairDisplay-Regular.ttf
├── src/cashflow/web/static/fonts/Questrial-Regular.ttf
├── src/cashflow/web/static/review.css
├── src/cashflow/web/static/room.css
├── src/cashflow/web/static/legal.css
├── src/cashflow/web/static/style.css
├── src/cashflow/web/static/theme-init.js
├── src/cashflow/web/static/theme.css
├── src/cashflow/web/static/theme.js
├── src/cashflow/web/technical.md
├── src/cashflow/web/templates/approval.html
├── src/cashflow/web/templates/chat.html
├── src/cashflow/web/templates/hire.html
├── src/cashflow/web/templates/history.html
├── src/cashflow/web/templates/settings.html
├── src/cashflow/web/templates/review.html
├── src/cashflow/web/templates/room.html
├── src/cashflow/web/templates/dashboard_hub.html
├── src/cashflow/web/templates/legal.html
├── src/demo/README.md
├── src/demo/demo.py
├── src/demo/samples/gcc_sme.json
├── src/demo/samples/financials/sample_company.json
├── src/demo/samples/saudi_enterprise.json
├── technical.md
├── tests/check_readme_paths.py
├── tests/conftest.py
├── tests/qa_files/_fixtures.py
├── tests/qa_files/conftest.py
├── tests/qa_files/fixtures/championship-deck.pdf
├── tests/qa_files/fixtures/invoice-exif.jpg
├── tests/qa_files/fixtures/invoice.jpg
├── tests/qa_files/fixtures/invoice.png
├── tests/qa_files/test_files.py
├── tests/qa_files/test_files_reader.py
├── tests/pins/test_def_l6.py
├── tests/pins/test_def_l7.py
├── tests/pins/test_def_l8.py
├── tests/pins/test_def_l9.py
├── tests/preflight_helpers.py
├── tests/test_agent_page.py
├── tests/test_agent_status_auth.py
├── tests/test_approval_guard.py
├── tests/test_analysis.py
├── tests/test_aurora_demo.py
├── tests/test_audit.py
├── tests/test_demo_case.py
├── tests/test_demo_cli.py
├── tests/test_demo_gate.py
├── tests/test_csv_import_route.py
├── tests/test_config_paths.py
├── tests/test_dashboard_perf.py
├── tests/test_dashboard_render.py
├── tests/test_director_review.py
├── tests/test_decision_rights.py
├── tests/test_finance_correctness.py
├── tests/test_expansion_scenario.py
├── tests/test_expiry_sweep.py
├── tests/test_flow.py
├── tests/test_head_requests.py
├── tests/test_health.py
├── tests/test_hire_emails.py
├── tests/test_hire_ui.py
├── tests/test_hire_web.py
├── tests/test_hiring.py
├── tests/test_legal_and_nav.py
├── tests/test_inspect.py
├── tests/test_login_throttle.py
├── tests/test_mcp_server.py
├── tests/test_portal_audit_actor.py
├── tests/test_portal_room.py
├── tests/test_preflight.py
├── tests/test_qa_chat.py
├── tests/test_qa_chat_brain.py
├── tests/test_qa_fleet_checks.py
├── tests/test_qa_model_lane.py
├── tests/test_qa_screen_shell.py
├── tests/test_qa_worker.py
├── tests/test_qafloor_logo_asset.py
├── tests/test_qafloor_logo_mark.py
├── tests/test_readme_paths.py
├── tests/test_samples.py
├── tests/test_session_and_history.py
├── tests/test_telegram_panel.py
├── tests/test_tenant_brain.py
├── tests/test_tenant_dashboard.py
├── tests/test_timeline_acceptance.py
├── tests/test_session_env_wiring.py
├── tests/test_settlement.py
├── tests/test_verification_gate.py
├── tests/test_web_app_coverage.py
├── tests/test_web_approval.py
├── tests/test_web_probe.py
├── tests/test_web_server_lifecycle.py
├── .githooks/pre-commit
├── scripts/install-git-hooks.sh
├── DESIGN.md
├── PRODUCT.md
├── verify_dashboard.py
├── src/cashflow/web/static/qafloor-dashboard/aurora-demo/dashboard.js
├── tests/test_csrf_session_binding.py
├── tests/invite_flow.py
├── tests/test_access_control_f02_f03.py
├── src/cashflow/web/static/fonts/Inter-Variable.ttf
├── src/cashflow/web/static/fonts/Sora-Variable.ttf
├── src/cashflow/web/templates/401.html
├── src/cashflow/web/templates/_footer.html
├── fleet/tests/fixtures/expansion-20261217T0544Z/cost.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/delegation.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/events.jsonl
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/cash-flow-analyst.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/financial-analyst.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/financial-strategy.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/forecasting.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/index.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/operations-plan.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/payables.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/receivables.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/risk-analyst.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/run-verification.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/verification-gate.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/evidence/verification-recompute.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/routing.json
├── fleet/tests/fixtures/expansion-20261217T0544Z/run.json
├── DECISIONS.md
├── qa-sandbox-template/SANDBOX-RULES.md
├── qa-sandbox-template/build_team.py
├── qa-sandbox-template/chain.py
├── qa-sandbox-template/stub_model.py
├── qa-sandbox-template/team_spec.py
├── qa-sandbox-template/tools/fake_model_stub.py
├── qa-sandbox-template/tools/patch_role_text.py
├── qa-sandbox-template/tools/patch_skills.py
├── qa-sandbox-template/tools/patch_skills2.py
├── qa-sandbox-template/tools/spike_one.py
├── qa-sandbox-template/tools/spike_verbose.py
├── qa-sandbox-template/vendor/advanced-delegation/.gitignore
├── qa-sandbox-template/vendor/advanced-delegation/.hermes-catalog.json
├── qa-sandbox-template/vendor/advanced-delegation/LICENSE
├── qa-sandbox-template/vendor/advanced-delegation/README.md
├── qa-sandbox-template/vendor/advanced-delegation/__init__.py
├── qa-sandbox-template/vendor/advanced-delegation/cli.py
├── qa-sandbox-template/vendor/advanced-delegation/dashboard/api.py
├── qa-sandbox-template/vendor/advanced-delegation/dashboard/dist/index.js
├── qa-sandbox-template/vendor/advanced-delegation/dashboard/manifest.json
├── qa-sandbox-template/vendor/advanced-delegation/model_map.py
├── qa-sandbox-template/vendor/advanced-delegation/plugin.yaml
├── qa-sandbox-template/vendor/advanced-delegation/profile_routes.py
├── qa-sandbox-template/vendor/advanced-delegation/pytest.ini
├── qa-sandbox-template/vendor/advanced-delegation/slash.py
├── qa-sandbox-template/vendor/advanced-delegation/store.py
├── qa-sandbox-template/vendor/advanced-delegation/skills/model-routing/SKILL.md
├── qa-sandbox-template/vendor/advanced-delegation/skills/model-routing/references/workflow.md
├── qa-sandbox-template/vendor/advanced-delegation/skills/model-routing/scripts/route_ledger.py
├── scripts/qf_sandbox_evidence.py
├── src/cashflow/chain_contract.py
├── src/cashflow/chain_demo.py
├── src/cashflow/web/chain_demo.py
├── src/cashflow/web/sandbox.py
├── src/cashflow/web/static/qafloor-dashboard/chain-demo.css
├── src/cashflow/web/static/qafloor-dashboard/chain-demo.js
├── src/cashflow/web/templates/chain_demo.html
├── tests/qa_dashboard/test_dashboard.py
├── tests/qa_sandbox/test_sandbox.py
├── src/cashflow/qfloor_book.py
├── tests/qa_sandbox/test_book_tool.py
├── frontend/src/components/HeroA.tsx
├── frontend/src/hero-run.json
├── tests/qa_web/test_hero.py
├── src/cashflow/plans.py
├── tests/qa_hire/test_hire_core.py
├── src/cashflow/telegram_bot.py
├── tests/qa_telegram/test_telegram.py
├── src/cashflow/web/static/qafloor-voice/voice.css
├── src/cashflow/web/static/qafloor-voice/voice.js
├── src/cashflow/web/voice.py
├── tests/qa_sandbox/test_chain.py
├── tests/qa_voice/test_voice.py
├── src/cashflow/web/voice_usage.py
├── tests/qa_voice/test_fx1_voice.py
├── qa-sandbox-template/TEAM-RULES.md
├── qa-template/confined_read.py
├── src/cashflow/qa_scope.py
├── src/cashflow/web/static/settings.css
```

2026-12-29 additions, listed for Convention C3 (tree upkeep) when those files landed:

```text
├── Qafloor_Championship_Deck_v2.pdf
├── artifacts/Qafloor_Championship_Deck_v2.pdf
├── deck/QA-REPORT.md
├── deck/build_deck.py
├── deck/deck.html
├── deck/fonts/IBMPlexMono-Regular.ttf
├── deck/fonts/Inter-Bold.ttf
├── deck/fonts/Inter-Regular.ttf
├── deck/fonts/Inter.ttf
├── deck/fonts/PlayfairDisplay-Bold.ttf
├── deck/fonts/PlayfairDisplay-Italic.ttf
├── deck/fonts/PlayfairDisplay-Regular.ttf
├── deck/logo/euphoria-logo-final-dark-bg.png
├── deck/logo/euphoria-logo-final-light-bg.png
├── docs/cost-per-day-2026-12-29.md
├── docs/hosting-direction-2026-12-29.md
├── docs/pricing-considerations-2026-12-29.md
├── docs/pricing-decision-2026-12-29.md
├── docs/pricing-proposal-2026-12-29.md
├── src/cashflow/health.py
├── src/cashflow/paths.py
└── src/cashflow/web/asset_version.py
```

```text
├── frontend/ (source and the prebuilt front-door build)
├── frontend/components.json
├── frontend/dist/assets/app.js
├── frontend/dist/assets/index.css
├── frontend/dist/assets/qafloor-logo-light-S4PV7Y65.svg
├── frontend/dist/apple-touch-icon.png
├── frontend/dist/apple-touch-icon.svg
├── frontend/dist/favicon.svg
├── frontend/dist/index.html
├── frontend/dist/hero-loop.mp4
├── frontend/dist/hero-poster.webp
├── frontend/dist/scene.splinecode
├── frontend/index.html
├── frontend/package-lock.json
├── frontend/package.json
├── frontend/postcss.config.js
├── frontend/public/apple-touch-icon.png
├── frontend/public/apple-touch-icon.svg
├── frontend/public/favicon.svg
├── frontend/public/hero-loop.mp4
├── frontend/public/hero-poster.webp
├── frontend/public/scene.splinecode
├── frontend/scripts/prerender.mjs
├── frontend/src/App.tsx
├── frontend/src/assets/qafloor-logo-black.svg
├── frontend/src/assets/qafloor-logo-light.svg
├── frontend/src/components/BakeRecorder.tsx
├── frontend/src/components/HeroBackdrop.tsx
├── frontend/src/components/Landing.tsx
├── frontend/src/components/SplineScene.tsx
├── frontend/src/components/ui/badge.tsx
├── frontend/src/components/ui/button.tsx
├── frontend/src/entry-server.tsx
├── frontend/src/index.css
├── frontend/src/lib/utils.ts
├── frontend/src/main.tsx
├── frontend/src/vite-env.d.ts
├── frontend/tailwind.config.js
├── frontend/tsconfig.json
├── frontend/vite.config.ts
```

## Deterministic analysis modules (L13)

`src/cashflow/analysis` holds the financial analysis the specialist agents read. Every function is pure Python over the labelled sample dataset: no model call, no network and no clock read in the computation path. Each figure can therefore be recomputed independently by a verifier instead of being taken on trust.

The input is `src/demo/samples/financials/sample_company.json`. Every record in it carries `"sample": true` and a `label` that starts with `SAMPLE`, and `validate_sample_labels()` returns the ids of any record that is missing either, so an unlabelled figure cannot slip through.

| Module | Function | Returns |
|---|---|---|
| `cash_position.py` | `cash_position(dataset, as_of, horizon_days)` | available cash, expected inflows, due outflows, net position, coverage ratio, months of operating cost covered |
| `payables.py` | `payables_schedule(dataset, as_of)` | payables ordered by priority score then due date, with a running total |
| `cost_margin.py` | `margin_report(dataset)` | gross margin, operating profit, margin percentages, break-even revenue |
| `risk.py` | `risk_summary(dataset, as_of)` | five scored risk signals with the record ids behind each one |
| `forecast.py` | `forecast_scenarios(dataset, as_of)` | conservative, expected and optimistic closing cash, month by month |

The sample business is invented and labelled as such: cash 400,000.00, receivables 450,000.00, payables 285,000.00, monthly revenue 300,000.00, cost of sales 180,000.00 and operating expenses 85,000.00, as of 2026-10-15. `tests/test_analysis.py` asserts a hand-computed value for each area, including every scenario's closing cash.

## Verification at every layer crossing (L15)

`src/cashflow/verification.py` makes the verification role structural rather than advisory. The CFO lead's sequence is **lead, specialists, verification, reporting**, and each crossing between those layers has a guard that either passes or stops the lane before the next layer spends anything.

| Crossing | Guard |
|---|---|
| lead to specialists | the plan names every analysis area once and no area twice |
| specialists to verification | each claim is read inside the fleet folder and every figure is recomputed |
| verification to strategy | the aggregate recomputation verdict is accepted before strategy may run |
| strategy to gate | every decimal the recommendation quotes is explained by a recomputed value |
| gate to reporting | reporting and any workflow plan run only on a verified recommendation |

Three loop exits are hard stops, not advice: **the engine computes** (every figure comes from `recompute()`, no model is in the arithmetic), **the fleet reads nothing outside its folder** (a claim path or symlink that escapes is refused unread), and **a submitted workback is never edited** (create once, then checked against its sha256 digest). A fourth keeps narration honest: a decimal in a narrative that no recomputed value explains is reported and the lane stops.

In the graph, every analysis node has its own `role: verify` node between it and the nodes that read it, and the gate sits between the recommendation and reporting. `fleet/verify_crossings.py` checks that wiring and then runs the verification layer for real over the claims on disk:

```bash
python3 fleet/validate_dag.py
python3 fleet/verify_crossings.py --dry-run
PYTHONPATH=src python3 fleet/nodes/verify_area.py payables
PYTHONPATH=src python3 -m pytest tests/test_verification_gate.py -q
```

Measured on the sample claims: six areas recomputed with zero mismatches, all five crossings `PASS`, the gate `verified` true for recommendation `revenue-expansion`, and one reporting dispatch. Fault injection corrupts one figure in each of the six areas in turn; the comparison fails and the lane stops at the specialists to verification crossing with no downstream dispatch. Removing or emptying a verify node makes `fleet/verify_crossings.py` exit 1, so an analysis figure cannot reach the Director with nothing between the two.

The archived run at `.omh/runtime/runs/expansion-20261217T0544Z` was executed against `fleet/expansion-dag-l14.json`, the eleven node graph of that lane. The current graph adds the six per area verify nodes, and a run is always judged against the graph it ran under.



## Inspecting a recorded run (L16)

Rule 9 asks that agent work be inspectable. `src/cashflow/inspect.py` reads one recorded run directory and prints a transcript in seven blocks: the run facts, the routing decision for every node, the child session and tool calls behind each node, the artefact each node left with its sha256, every verification verdict and every check that fired, what was blocked or left for the Director, and the tokens and cost spent.

```bash
PYTHONPATH=src python3 -m cashflow.inspect --list
PYTHONPATH=src python3 -m cashflow.inspect inspect-20261217T0644Z
PYTHONPATH=src python3 fleet/inspect_run.py inspect-20261217T0644Z --json
```

The view is read only and offline: it calls no model and recomputes no figure. A node absent from `delegation.json` is absent from every block, even when `routing.json`, `cost.json` or `evidence/` still name it, and the header counts those records instead of showing them. Where a file is missing the transcript says so rather than filling the gap, so a run with no `routing.json` prints `route not recorded` against every node instead of an invented route.

`fleet/collect_delegation.py` writes the run directory from the Hermes store and the OMH delegation ledger:

| File | Holds |
|---|---|
| `run.json` | run id, graph path, goal, node and dispatch counts, provenance paths, declared repairs |
| `delegation.json` | one record per dispatched node: child session, spawn depth, exit reason, tool calls, attempts |
| `events.jsonl` | dispatched, tool calls and finished per node, plus `child_repaired` for a declared repair cycle |
| `routing.json` | the route each node was observed on, from the ledger's `observed_route` |
| `cost.json` | tokens and estimated cost per node session, for the lead session, and in total |
| `evidence/` | each node's declared output copied in with its sha256, plus `index.json` |

Measured on the seventeen node run `inspect-20261217T0644Z`, executed against the current graph: 17 of 17 dispatches mapped to real child sessions at spawn depth 1, 17 routes recorded, 17 artefacts present, nine verification verdicts (six per area accepted, the aggregate recomputation accepted, the gate approved for `revenue-expansion`, and the whole run accepted) with four checks C1 to C4 all passing, no blocked node, three workflows prepared and none executed, and 1,059,762 input tokens, 256,463 output tokens and 0.107467 USD estimated cost.

A node that is re-dispatched inside the declared repair budget is recorded as an attempt, not silently as a second dispatch: `--repair NODE` must name it, the superseded session is kept in `repairs`, and the transcript prints the attempt count. Repeating a node without that flag still fails collection, so an accidental duplicate stays visible.

`tests/test_inspect.py` writes a run directory on disk and asserts each block, that a node which only appears in routing, cost or evidence never reaches the view, that every verdict and every check is printed, that a missing file is reported instead of invented, and that the transcript carries no em dash and no en dash.



## The expansion decision end to end (L17)

The primary demonstration is a question, not a script. The Director asks whether the business can afford to expand without creating a cash crisis, the lead repeats the question to six specialists as six analysis areas, the verify nodes recompute every figure, the strategy specialist weighs three options, verification marks the recommendation verified, operations prepares the permitted workflows and executes none of them, and the run stops and waits for the Director.

`fleet/scenarios/expansion/` holds that scenario: the question and the plan, the labelled expansion sample records, the deterministic expansion arithmetic, an independent recomputation, the artefact assembler, the schema and the validator.

```bash
python3 fleet/scenarios/expansion/run.py --run-id inspect-20261217T0644Z
python3 fleet/scenarios/expansion/run.py
```

The command reads one recorded run directory and writes the decision artefact, the transcript and the validation report under `fleet/scenarios/expansion/out/<scenario id>/`, then prints the transcript and exits 0 only when all nine checks pass.

| Check | What it holds |
|---|---|
| schema | the artefact matches `schema.json`, all three forecast scenarios present |
| sample sources | every figure carries a `source_id` that resolves to a labelled sample record |
| evidence ids | every finding carries a `node:sha256` handle that exists in the recorded run |
| citations | every cited figure key exists in the figure table |
| wiring | six areas once, every verifier accepted, the reporting line ran |
| independent recomputation | every figure equals a second implementation that imports nothing from `cashflow` |
| decision point | `awaiting_director`, nothing executed, the audit trail unchanged |
| audit record | the trail still verifies and names no workflow |
| dashes | no em dash and no en dash in the artefact |

Measured on the seventeen node run `inspect-20261217T0644Z`: the answer is `affordable` in all three scenarios, the tightest is conservative where the lowest balance of 365000.00 leaves 115000.00 above the 250000.00 buffer the Director set, the recommendation `revenue-expansion` arrives verified, operations prepared three workflows and executed none, and the 73 figures are reproduced exactly by the independent recomputation. Three consecutive runs of the command write byte identical artefacts and transcripts.

## The Director review screen (L18)

The scenario ends by asking the Director to decide. L18 is the screen where he does it: one page that shows the recommendation, the three scenario comparison, the reasons, every exact figure with the sample record it came from, every check that ran, and both costs (what the plan spends and what the run used). It is served by the same stdlib surface as the approval screen, so it keeps the L8 authentication, CSRF and validation gates and one response header set.

```bash
python3 src/cashflow/web/app.py --port 8123
```

Sign in at the login route with the Director credential, then open the review route for the scenario. The decision form posts `decision=approve` or `decision=reject` with the session CSRF token.

| Decision | What runs | What is recorded |
|---|---|---|
| approve | the three workflows the recorded run prepared (`wf-01`, `wf-02`, `wf-03`) in their permitted simulated mode | one `director_decision` record plus one `workflow_execution` record per workflow in the audit trail, and one output record per workflow under `fleet/outbox/expansion-director/` |
| reject | nothing | one `director_decision` record, and no workflow execution record for the scenario |

A workflow that would quote a figure the recomputation did not produce is refused before the approval record and before any output record. The decision is persisted, so a restart shows the outcome and a second submission is refused with `409`.

The page is built on the Euphoria brand identity: the approved logo lockup, Questrial body text and Playfair Display headings, the black hero and cream paper palette with the `#3290ED` accent, all linked from local files rather than a CDN. It is readable at phone, tablet and desktop width; `tests/test_director_review.py` renders it from a run built out of the tracked node outputs, asserts that all 73 figures, all nine verification verdicts and all nine scenario checks reach the page, and asserts against the audit trail that rejection executes nothing and approval executes the prepared workflows.

## The repeatable demonstration (L19)

`scripts/demo.sh` is the run a judge can repeat. One command starts a real Hermes session as the CFO lead, the lead defines the seventeen node graph in `fleet/expansion-dag.json` with `omh_dag`, dispatches every specialist with `delegate_task`, settles each node from the output file that node wrote, and the deterministic scenario code then answers the expansion question from the recorded run and stops at the Director's decision. No model writes a financial figure: every number on the review screen comes from code.

### What the machine has to supply

- a clean clone, or the same checkout with a clean `git status`: a run writes only under `.omh/runtime/`, `fleet/scenarios/expansion/out/` and the run's own audit trail, never into tracked files
- Python 3.11 or newer with `requirements.txt` and `requirements-dev.txt` installed: `python3 -c "import jsonschema, yaml"` answers
- Hermes Agent and the OMH plugin: `hermes --version` answers and `omh status --json` answers
- a model provider with credit for one lead session and seventeen child sessions: every node is a live model call and there is no offline answer path
- `delegation.oneshot_max_children: 0`, or at least 17, in the profile config the demo runs under: a headless lead is a one-shot session and Hermes caps how many children one session may spawn

`./scripts/demo.sh --check` tests that list except model credit, validates the graph and the README tree, and dispatches nothing.

### The command

```bash
./scripts/demo.sh --check                     # preflight only, no model call
./scripts/demo.sh --run-id demo-a             # the run itself, seventeen live children
./scripts/demo.sh --run-id demo-a --serve     # the run, then serve the review screen
./scripts/demo.sh --compare demo-a demo-b     # two recorded runs, figure by figure
```

The run id defaults to `demo-<UTC stamp>`; `--port N` moves the review screen off its default 8123; `--model` and `--provider` pin the lead session; `DEMO_TIMEOUT` in seconds caps the lead. A run lasts as long as its seventeen children take.

### What a run writes

| Path | What it holds |
|---|---|
| `.omh/runtime/demo/<run-id>/` | the run record: `lead.log`, `collect.txt`, `verify-run.txt`, `transcript.txt`, `verify-scenario.txt`, `nodes.txt`, `gate.txt`, the run's own `audit.jsonl`, `run.json` with the artefact sha256, the review link and the leader session, and `server.log` and `server.pid` when served |
| `.omh/runtime/runs/<run-id>/` | the collected run: `run.json`, `delegation.json`, `events.jsonl`, `routing.json`, `cost.json`, `evidence/` with each node output and its sha256, plus the scenario `artefact.json`, `transcript.txt` and `scenario-validation.txt` |
| `fleet/scenarios/expansion/out/<run-id>/` | the decision the screen reads: `artefact.json`, `transcript.txt`, `validation.txt` |

Each run sets `CASHFLOW_AUDIT_FILE` to its own trail. The decision point check asserts that no workflow ran before the Director decided, and a shared trail would carry the decisions of earlier runs and fail a run that executed nothing.

### Opening the review link

The command prints the link at the end, and `run.json` records it. With `--serve` the screen is already running at `http://127.0.0.1:8123/review/expansion-director`.

Without `--serve`, start the same surface yourself with `python3 src/cashflow/web/app.py --port 8123`, sign in at `/login` with the Director credential, then open the route. The screen reads the newest artefact under `fleet/scenarios/expansion/out/`, so after a run it shows that run's decision. Measured on this machine: `/login` answers 200 and the review route answers 401 until the Director session exists.

### Reading a clean run

A clean run prints its node counts in this shape, with the numbers its own status call returned:

- `DEMO_LEAD_RUN run=expansion-demo-a settled=17 accepted=17 failed=0 blocked=0 escalated=0`
- `nodes     settled=17 accepted=17 failed=0 blocked=0 escalated=0`

It then prints a closing block: the run id, the run directory under `.omh/runtime/runs/`, the transcript at `fleet/scenarios/expansion/out/<run-id>/transcript.txt`, the artefact path with its 73 figures and sha256, the review link, and the record directory under `.omh/runtime/demo/`.

On disk, `collect.txt` reports the collection and `run.json` records 17 of 17 dispatches against real child sessions, `verify-run.txt` confirms them at spawn depth 1, `verify-scenario.txt` ends in nine checks `PASS` and `RESULT PASS`, and `gate.txt` holds the demo gate, which exits 0 only when the recorded run explains its own answer: one delegation record per node, every node accepted, every evidence file carrying the sha256 the index recorded, a non-empty transcript and the scenario `RESULT PASS`. A node that fails once is repaired once; a node that fails twice, a missing delegation ledger, a child that commits, a gate fault, or a scenario check that fails all end the run with a non-zero exit instead of printing a decision the run did not support.

### The L19 evidence

The lane's evidence is the same graph run twice and compared, then reproduced by the judge in a clean container:

```bash
./scripts/demo.sh --run-id demo-a
./scripts/demo.sh --run-id demo-b
./scripts/demo.sh --compare demo-a demo-b     # must print RESULT PASS
python3 tests/check_readme_paths.py           # must exit 0
```

`--compare` asserts identical figures, identical forecast numbers, identical verification verdicts and identical structure paths, and it does not compare the prose, because a model writes it. The comparison is the check that the arithmetic is stable, not that two model sessions wrote the same words. What the run cost is measured, not estimated: `cost.json` holds the tokens and the cost per node, for the lead and in total.

`DEMO.md` carries the longer version of this list, including the recorded Hermes surface the demo was built against.


## Running the tests and the demo

The current invoice workflow is Python-based and its engine uses the Python standard library. From the repository root, install the test dependency if needed and run:

```bash
python -m pip install -r requirements.txt
PYTHONPATH=src /usr/bin/python3 -m pytest tests/ -q
```

Run the existing demo with:

```bash
PYTHONPATH=src python src/demo/demo.py
```

The exact available demo options and any additional setup are documented in `src/demo/README.md` and `src/cashflow/web/README.md`.

## Guidance for AI agents working on this repository

1. Read this README and then read `technical.md` before making implementation changes.
2. Treat the existing invoice models, lifecycle and working tests as functionality to preserve.
3. Do not change the existing invoice state machine or data model without an explicit instruction from the Human Director.
4. Build the CFO capabilities around the existing foundation; do not replace working functionality merely to fit a new architecture.
5. Use the Hermes agent framework as the required agent environment. Verify actual Hermes interfaces and installed capabilities before implementing integrations.
6. Do not claim an agent, integration, workflow or test is implemented unless it exists and has been verified in the repository.
7. Keep sample records and simulated integrations clearly labelled. They are valid prototype fixtures, not production data.
8. Keep consequential actions behind explicit human approval.
9. Make agent work inspectable: show delegation, tool use, evidence, verification, decisions and execution results.
10. Keep the scope focused on a standalone CFO championship demonstration. Do not turn the project into a multi-tenant SaaS or add real banking/payment infrastructure unless the Human Director explicitly changes the scope.

## Championship milestones

- [x] Pitch deck: `CashFlowEngine_AI.pdf`
- [x] Championship roadmap infographic: `Global_AI_Championship_Roadmap.png`
- [x] Existing invoice workflow prototype and sample fixtures
- [x] Existing invoice workflow tests (8 tests documented in the current repository snapshot)
- [ ] Hermes-based CFO agent fleet and observable delegation
- [x] DEF-3: authenticated, CSRF-protected, escaped approval gate (L8)
- [ ] Integrated CFO analysis, forecasting, risk and strategy workflow
- [ ] Human Director review and approval experience for the end-to-end CFO scenario
- [ ] Repeatable live demonstration of the expansion decision scenario
- [ ] Three-minute video demonstration
- [ ] Final championship submission

C3: This tree follows append-only entries; rebase or overwrite is never performed.

## Project principle

**One human director. One coordinated AI CFO workforce. Clear evidence. Verified recommendations. Human-approved action.**


## Tracked files recorded with the front door

```text
├── docs/AGENT_CARD.md
├── docs/BUSINESS_MODEL.md
├── docs/CHAMPIONSHIP_CANVAS.md
├── docs/EVIDENCE.md
├── docs/research/pip-audit.txt
├── docs/research/qafloor-drill-output.txt
├── requirements.lock
├── tests/test_landing_page.py
├── tests/test_login_aurora.py
```

## 2027-01-01 lane F additions (the hire)

C3 append-only entries for the hire lane, recorded when the files landed. The
tree above stays as it was.

```text
├── src/cashflow/billing.py
├── src/cashflow/web/birth.py
├── src/cashflow/web/onboarding.py
├── src/cashflow/web/templates/birth.html
├── src/cashflow/web/templates/checkout.html
├── src/cashflow/web/templates/hiring.html
├── src/cashflow/web/templates/signup.html
├── tests/qa_hire/test_hire.py
```
