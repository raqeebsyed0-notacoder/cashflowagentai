# Agent Card — Qafloor / CashFlowEngine AI (all 13 prompts)

Source: `Create AI Agents Championship` brief, p. 34 (13 prompts: task, workflow, tools,
human approval points, limitations).
Written: 2026-12-29, commit `c293e9f`, repo `work/qf-prod`.

Labels: **[measured]** observed in the repo or a recorded run; **[estimate]** our own
judgement or arithmetic with the assumption stated; **[not measured yet]** no data exists;
**[not observed]** not checked here.

The Card describes the agent as it is in this prototype: one human Director, a Hermes lead,
specialist children, deterministic code for arithmetic, and an approval gate before anything
is executed. The demo prepares workflows and executes none.

---

1. **Defined task.** What specific task does your agent complete?
Answer: The Director's question "can this business afford to expand without creating a cash
crisis?" is answered end to end: the lead plans six analysis areas, specialists investigate,
verification recomputes every figure, strategy weighs three options, the gate verifies the
recommendation, operations prepares the permitted workflows, and the Director decides.
The deliverable is a dated answer, the tightest month, the buffer against the Director's
threshold, the checks that ran, and a prepared-but-unexecuted workflow set. **[measured]**
The recorded scenario returns `affordable` in all three scenarios, tightest conservative,
365000.00 lowest balance and 115000.00 above the 250000.00 buffer.

2. **Trigger.** What event or user action starts your agent?
Answer: A Director question or scenario request, or a Director decision on the review page.
The demo is started by `./scripts/demo.sh`, which starts a real Hermes lead session; a
recorded run can be re-read with the scenario runner. There is no unattended trigger and no
scheduled job that acts on the business. **[measured]** The review route requires a Director
session; `/demo` is public read-only and starts nothing.

3. **Workflow.** List step by step what your agent does, from receiving a request to completing the task.
Answer:
- Receive the Director's objective and repeat it as six analysis areas (cash, receivables, payables, risk, forecast, strategy).
- Dispatch each area to a specialist child; each child writes its own output file with a sha256.
- Settle each node from its output and record routing, attempts and verification verdicts.
- Recompute every quoted figure in independent code; a figure no recomputed value explains stops the lane.
- Verify the aggregate, then let strategy weigh the three options and the gate verify the recommendation.
- Prepare the permitted workflows; execute none until the Director approves.
- On approval, run the prepared workflows in their permitted simulated mode and record one audit entry per decision and per execution.
- On rejection, record the decision and execute nothing.
- Stop at the decision point and leave the Director the evidence: figures, sources, checks, costs.
**[measured]** The scenario stops before execution; the review page records approve/reject and a second submission is refused with 409.

4. **Tools and integrations.** Which AI models, applications, APIs or external tools does your agent use?
Answer:
- Hermes runtime for the lead and specialist sessions, including `delegate_task` and the OMH DAG for the graph.
- The MCP server exposes exactly four tools: `run_forecast`, `list_actions`, `prepare_pack`, `simulate_send`; there is no approval tool.
- `CashFlowEngine`, the analysis modules (`cash_position`, `payables`, `cost_margin`, `risk`, `forecast`), the verification module and the scenario recomputation do the arithmetic in pure Python.
- The web layer serves the room, the review screen, the login, the tenant portal and the health route.
- No banking, payment or accounting-system integration is connected; sending is simulated.
**[measured]** The four-tool list and the no-approval-tool limit are documented in `README.md`.

5. **Data sources.** What information does your agent access to perform its tasks?
Answer:
- The labelled sample company (`sample_company.json`) and the labelled expansion scenario records, each carrying `"sample": true` and a `SAMPLE` label.
- The tenant's imported sample or real data when the import path is used, with the sample/real label validated.
- The Director's objective, the approval threshold and the prepared pack.
- The audit trail and the run record for provenance and recomputation.
- It does not read the tenant's bank, accounting or payment systems; no such integration exists.
**[measured]** `validate_sample_labels()` returns any record missing the sample flag or label, so an unlabelled figure cannot slip through.

6. **Shape.** How many agents are involved? Explain their individual roles.
Answer: One CFO lead orchestrator, six specialist children (one per analysis area), one verification lane, one strategy node, one gate, and an operations role that prepares and, only after approval, executes. The recorded graph has seventeen nodes: lead, six specialists, six per-area verify nodes, a strategy node, a verification gate, a reporting node and an operations node. **[measured]** Roles are defined in the README's specialist table; not every role needs a separate model instance, and the recorded run uses one lead plus seventeen children.

7. **Human approval points.** Which actions require human review or approval? List them in bullet points.
- Any approval decision on a prepared pack, in the portal or by the labelled director command.
- Any execution of a prepared workflow; the demo executes none.
- Any send to an outside party; sending is simulated and refused without a matching, unchanged approval.
- Any change to the pack after approval; it is refused.
- Any state write by a person with filesystem or environment access, which is why the MCP approval state is unsigned and must not be described as tamper proof.
**[measured]** The gate is authenticated, CSRF-protected and tenant-scoped; the MCP path is a stand-in and is labelled as such.

8. **When unsure or it fails.** What happens when your agent encounters an error, missing information or an unfamiliar request?
Answer: A failed node is settled failed and reported, not silently retried beyond the declared repair budget; a node that fails twice ends the run. A figure that no recomputation explains stops the lane before the recommendation. Missing information or an out-of-scope request is escalated to the Director rather than guessed; an approval that cannot be matched is refused. The review page shows what was blocked and what was left for the Director. **[measured]** A fault-injected figure makes the comparison fail and stops at the specialists-to-verification crossing with no downstream dispatch.

9. **Data handling.** How does your agent collect, store, protect and manage user data?
Answer: It collects only what the task supplies (the sample or imported data, the Director's objective) and writes outputs, run records and an append-only hash-chained audit trail to configured paths, with the audit file fsynced on append. Access is by invite-only tenancy with hashed single-use tokens, tenant scoping and HttpOnly/SameSite cookies. Retention and erasure: no retention schedule or DSAR route exists at this commit; chat transcripts default to a repo path and are not expired. **[measured]** Limits: one shared director credential per instance, unsigned state writable by a writer, no DPA, no data-residency statement, no `/terms` or `/privacy` route.

10. **Cost per task.** What is the estimated cost of completing one task, including model usage, tools and hosting? List in bullet points.
- Model usage: 0.107467 USD estimated total for the recorded 17-node fleet run (1,059,762 input tokens, 256,463 output tokens), a README figure and a document claim, not re-verified (run directory absent 2026-12-29). This is a run cost, not a per-task cost. **[document claim]**
- Tool and hosting: no separate figure was measured; the scenario half is pure Python and costs nothing, and `--check` dispatches nothing.
- Retries: not measured; no retry count exists for a completed task.
- Per completed task: **not measured yet**. No task in the demo is executed, so there is nothing to cost per task. Do not divide the run cost by seventeen.

11. **Built and planned.** What functionality currently works, and what remains under development? List it. Built, then planned.
Built:
- The expansion scenario through the decision point; deterministic arithmetic and independent recomputation; 73 figures reproduced exactly.
- The Director review page and the approval gate; audit chain; inspect view; demo command with run records and comparison.
- Invite-only tenancy, hashed single-use invite and session tokens, tenant scoping, CSRF on room and approval POSTs, security headers.
- CSV import with validation, dedupe and Decimal totals, and a sample/real label.
- Backup/restore script and a drill (with the caveat below).
Planned or not done:
- Executing a workflow after approval in a live end-to-end run; a real tenant sign-in on the host; end-to-end accuracy, time and cost per task.
- `/terms` and `/privacy`, a cookie/consent record, a DPA and sub-processor schedule, data residency and a DSAR route.
- Uptime monitoring and alerts, a migration runner, a lockfile and a `pip-audit` report, HTTP load testing, custom domain.
- Horizontal scaling, Arabic UI, VAT/ZATCA e-invoicing and multi-entity support.
**[measured]** for the built list; planned items are gaps recorded in `docs/research/*.md`.

12. **Limitations.** What can your agent not do? Include known restrictions and weaknesses, in bullet points.
- It does not execute real payments, bank transfers or accounting entries; sending is simulated.
- It does not access real bank, tax or accounting systems, and does not produce ZATCA/e-invoice or VAT filings.
- It is not multi-tenant SaaS in production: one shared director credential per instance, unsigned state, and object-level authorization gaps remain.
- It does not prove accuracy on real tasks; no case run has been measured, and the platform suite is not task accuracy.
- It does not monitor itself: `/health` is liveness only, no uptime monitor or alert channel is configured.
- It does not migrate schemas (no migration runner) and has no point-in-time recovery; SQLite is the only live store.
- It does not provide Arabic, RTL or localised dates/amounts; English only at first.
- It does not support multi-entity reporting, PDF/Excel client statements or a custom domain.
- Its approval record binds content, not identity; a writer can forge the MCP approval state.
**[measured]** these are the repo's own recorded limits.

13. **Links.** Provide access to your working prototype, demo, test logs or relevant technical documentation.
Answer:
- Live host (sample data, read-only demo): `https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/demo`
- Director room after sign-in: `/room` on the same host; `/login` for the per-instance director credential.
- Health: `/health` (liveness only).
- Recorded run and evidence: `README.md`, `DEMO.md`, `docs/EVIDENCE.md`, `docs/PRODUCTION_AUDIT.md`, `docs/ROLLBACK.md`.
- Scenario and commands: `fleet/scenarios/expansion/`, `scripts/demo.sh`, `fleet/verify_run.py`, `fleet/demo_gate.py`.
- Tests: `PYTHONPATH=src python -m pytest tests -q` (425 passed, 2 skipped at `c293e9f`).
- Note: the branded front door and `/terms` / `/privacy` were not present at this commit; the link to send a judge is `/demo` until that work lands and is re-checked.