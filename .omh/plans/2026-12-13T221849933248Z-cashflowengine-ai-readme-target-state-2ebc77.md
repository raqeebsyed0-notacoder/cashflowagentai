---
schema_version: hermes_plan/v1
status: accepted
source: generic
plan_body: reviewed
body_nonce: a18543f32a6b5da8de18b9edcc8a2d17
body_sha256: b0b12b410f93e14893edf96fd5e9f34a530be6058d77c00b1fcce0c8197e25d7
review_gate:
  architect: not_observed
  critic: not_observed
accepted_at: 2026-12-13T22:19:45Z
status_note: "Director accepted 2026-12-14; DECISION-1 yes; DECISION-2 yes; Path 1 full scope."
---

# Hermes Plan: CashFlowEngine AI — README target state

Artifact: `2026-12-13T221849933248Z-cashflowengine-ai-readme-target-state-2ebc77.md`

## Task Statement

CashFlowEngine AI — README target state

## Reviewed Plan

<!-- omh-reviewed-body-begin:a18543f32a6b5da8de18b9edcc8a2d17 -->
# Reviewed Implementation Plan — CashFlowEngine AI

**Repository:** `raqeebsyed0-notacoder/cashflowagentai` @ `6248002`
**Plan date:** 2026-12-11 · **Deadline:** 2026-01-01 (21 days)
**Approved spec:** `README.md` as it stands at `6248002`. The Human Director confirmed that everything written in README.md is the approved target.
**Executor:** Hermes agent harness. The Director's Hermes agent is the orchestrator; the ten specialist roles run as Hermes agents.
**Planner:** this document. No code was written and no repository file was changed while producing it.
**Review:** an independent agent that did not write this plan checked it against the repository and against the `ulw-plan` quality bar. It confirmed every DEF-1..DEF-12 behavioural claim by reproduction, and found eleven defects in the plan itself — a lane that contradicted the plan's own regression bar, a defect-pinning scheme that would have turned every later fix red, four unordered write-scope collisions, a documentation check that would have gone permanently red, several verification steps that were really the agent marking its own work, two lanes no agent can perform, and five wrong line citations. All eleven are fixed in this revision; §8.2 records what remains irreducibly human.

---

## 0. How to read this plan

Each unit of work below is a **lane** in node-prompt shape — `TASK`, `DELIVERABLE`, `SCOPE`, `VERIFY`, `STOP WHEN`, `depends_on` — so lanes can be loaded as execution nodes without re-planning.

Three rules carried from the approved spec into every lane:

- **README rule 6** — nothing may be claimed as implemented unless it exists and has been verified in the repository. Every lane's `VERIFY` therefore names an **outside judge**: a test, an exit code, a file diff, or a named human reviewer. No lane is verified by the executing agent's own reading of its own output.
- **README rule 3** — the invoice state machine and data model may not change without explicit Director instruction. Lanes that need such a change are gated on **DECISION-1** and **DECISION-2** below and must not start until the Director answers.
- **README rule 2** — the existing invoice models, lifecycle and the 8 passing tests are functionality to preserve. `PYTHONPATH=src python3 -m pytest tests/ -q` must report **8 passed** or better at the end of every lane; a lane that reduces it has failed.

---

## 1. Observed repository facts

Everything in this section was reproduced by running the code on 2026-12-11. Nothing is inferred.

### 1.1 What exists and works

| Fact | Evidence |
|---|---|
| `PYTHONPATH=src python3 -m pytest tests/ -q` → **8 passed** | run; 8 tests collected, all in `tests/test_flow.py` |
| `PYTHONPATH=src python3 src/demo/demo.py` → exit 0, 2/2 samples reach RECONCILED | run |
| Engine is stdlib-only; `requirements.txt` pins `pytest>=8.0` only | every import in `src/` and `tests/` is stdlib or local |
| Forward-only transition table, enforced in `_transition` | `models.py:48-59`, `engine.py:114-126` |
| Discount caps at 20% and never exceeds it | `discount.py:49-51`; checked at days = 179 / 180 / 181 / 200 |
| Gulf Arabic draft keeps `{{PAYMENT_LINK}}` and never fabricates a URL | `gulf.py:36`; `test_flow.py:72,152` |
| Approval web screen serves GET 200, POST 200, writes a receipt | probed with curl on port 8123 |
| Repo size: 24 tracked files, 1,274 lines of Python (967 under `src/`), one commit | `git ls-files`, `git log` |

### 1.2 Defects observed by execution

Ordered by risk. Each was reproduced.

**DEF-1 — The human approval gate is bypassable.** `engine.ingest()` (`engine.py:33-45`) writes its audit row directly and never calls `_transition`, so it never checks that the incoming invoice is actually `INGESTED`. An `Invoice` constructed with `status=APPROVED` and `approved_by=""` was driven through `ingest → dispatch → pay` successfully, reaching `PARTIALLY_PAID` with `payments=[500]` having never been approved by anyone. The guard in `pay()` checks only `.status`, never `approved_by`. This contradicts README line 61, *"Actions that commit the business, move money or contact external parties require explicit human approval."* Any future ERP loader that constructs `Invoice` objects inherits the hole.

**DEF-2 — The approval screen cannot restart after any saved decision.** `AppraisalSession.__init__` calls `_restore_saved_decision()` (`app.py:141-145`), which sets `invoice.status = "APPROVED"` on a fresh, un-ingested invoice; `_ensure_base_state()` (`app.py:128-139`) then finds the new in-memory engine empty and runs the full `ingest → risk_score → …` sequence against it. Restarting after one approval crashed at startup with exit 1 and `InvariantError: illegal transition APPROVED -> RISK_SCORED`, before binding the port. Recovery requires deleting `data/approvals.json` by hand. The "decision saved and shown back" feature works only within a single process.

**DEF-3 — Live stored and reflected XSS, no CSRF protection, no authentication.** No `html.escape` call exists anywhere in the repository. `POST decision=approve&by=<img src=x onerror=alert(1)>` returned 200, rendered the tag raw into the approval page (`app.py:290,294,197`), and persisted it to `data/approvals.json`. `decision=<script>…</script>` is reflected raw into the 400 page (`app.py:312`). The POST that changes approval state has no CSRF token, no authentication and no Origin or Host check, so any web page can cross-site submit an approval; `--host 0.0.0.0` is accepted. The approver name is client-asserted (`app.py:308`). The page carrying the injected script is the same page that carries the approve button.

**DEF-4 — `RECONCILED` is financially meaningless.** `engine.pay()` (`engine.py:99`) appends a hardcoded `Decimal("500")` regardless of invoice size, currency or caller; there is no payment-amount parameter. No code anywhere compares `sum(payments)` to `net_amount`. A 120,000 SAR invoice reaches `RECONCILED` after a 500 payment. The transition table also has no `PARTIALLY_PAID → PARTIALLY_PAID` edge, so more than one partial payment is impossible.

**DEF-5 — The approval form's own action URL is never substituted.** `render_template` (`app.py:177-183`) substitutes context keys in order, and `DECISION_BODY` is injected *after* `INVOICE_ID`, so the `@INVOICE_ID@` inside `DECISION_FORM_HTML` (`app.py:52`) survives into the served HTML. A browser therefore posts to `/approval/@INVOICE_ID@` — which **applies and persists the decision** and then returns `404 unknown invoice '@INVOICE_ID@'`. `handle_approval_post` never checks the id before calling `decide`, so a POST to any path under `/approval/` mutates the sample invoice.

**DEF-6 — `pay()` from `APPROVED` is unreachable, and the failure escapes as the wrong type.** The guard at `engine.py:94` admits `APPROVED`, but `TRANSITIONS[APPROVED]` is `{DISPATCHED, CANCELLED}`, so `_transition` raises `InvariantError` — a `RuntimeError`, not a `PaymentGuardError`. Callers that catch only `PaymentGuardError` (`demo.py:176`) miss it. The `APPROVED` branch of the guard is dead code and its docstring is misleading.

**DEF-7 — A second decision kills the connection with no HTTP response.** `handle_approval_post` catches `(PaymentGuardError, ValueError)` (`app.py:320`), but `approve`/`reject` raise `InvariantError`. A second approve, or a reject after an approve, produced **no HTTP response at all** (curl exit 52) with the traceback going to server stderr. The 409 branch is unreachable for the only routes that mutate state.

**DEF-8 — Shared mutable state across threads with no lock.** `ThreadingHTTPServer` with `daemon_threads = True` shares one `AppraisalSession`, one `Invoice` and one `ApprovalStore` across request threads. `_transition` is check-then-set, so concurrent approve and reject can both pass the `PENDING_APPROVAL` check; the last write wins and the audit records both. `ApprovalStore.save` mutates `_records` while another thread may be serialising it.

**DEF-9 — Demo CLI flags are broken.** `--samples` is parsed but never passed to `run_demo` (`demo.py:199`), so custom sample directories are silently ignored. `--yes` does not exist, yet `src/demo/README.md:50` documents it; running the documented command exits 2 with `unrecognized arguments: --yes`.

**DEF-10 — Sample data drifts and is internally wrong.** `src/demo/samples/*.json` carry hardcoded due dates against a `date.today()` calculation, so every printed figure changes daily: the Dubai sample is **71** days overdue today (documented as 10, and as 35 elsewhere), the Riyadh sample **330** (documented as 294). The per-sample `base_rate` fields (5.0, 8.0) are **never read** — `discount.py:20` always uses `BASE_RATE = 2.0`. `saudi_enterprise.json` has `issue_date` 2026-07-01 falling 167 days *after* its `due_date` of 2026-01-15.

**DEF-11 — Smaller defects.** A failed `approve()` still writes `approved_by` before transitioning (`engine.py:72-76`), so a rejected invoice retains the name of whoever tried. `cancel()` never stores its `reason` into `invoice.cancelled_reason` and is called from nowhere. `paid_without_approval()` (`models.py:87-89`) has no callers and is inverted — it returns `True` for `DISPATCHED`, the one state in which paying is legitimate. `_read_form` (`app.py:217-225`) never percent-decodes, so `by=Ali%20Khan` is stored literally and Arabic names arrive as raw `%D8%A7…`; a non-integer `Content-Length` raises an unhandled `ValueError`. The Gulf draft interpolates **days overdue** into a sentence that reads "pay within N days" (`gulf.py:30-31`), rendering as *"early discount for paying within 200 days"*, and prints the rate with no `%` sign.

**DEF-12 — The repository's own path checker fails.** `python3 tests/check_readme_paths.py` exits **1**, reporting 7 of 19 quoted paths missing (`src/src`, `artifacts/artifacts`, `tests/tests`, …). These are false positives: lines 103-106 append the directory token to `dir_stack` and then re-join it, duplicating the final component. The checker is not named `test_*.py`, so pytest does not collect it and the red result is invisible to the documented test command.

### 1.3 Documentation claims vs reality

111 discrete factual claims were checked across `README.md`, `technical.md`, `artifacts/README.md`, `src/demo/README.md` and `src/cashflow/web/README.md`:

| Status | Count |
|---|---|
| TRUE | 35 |
| **FALSE** | **44** |
| PARTLY TRUE | 22 |
| ASPIRATIONAL (clearly marked as intended, not claimed as present) | 6 |
| UNVERIFIABLE from the repository | 4 |

The false claims cluster in four places:

1. **`technical.md` describes a product that does not exist in any form.** FastAPI, Celery, PostgreSQL with `pgvector`, Redis, six named microservice agents, a six-table SQL schema, three `/api/v1` endpoints, an LLM client with zero-retention headers, Paymob/STC Pay webhooks, AES-256-GCM encryption of phone numbers and ERP tokens, and AWS `me-central-1` routing for Saudi tenants. Greps for `celery`, `psycopg`, `redis`, `pgvector`, `aes`, `encrypt` and `me-central` return nothing outside that document; `fastapi` occurs elsewhere only in prose that denies it (`requirements.txt`, `src/cashflow/__init__.py`, `artifacts/README.md`) and never as an import. `find . -name '*.sql'` is empty. **The compliance claims are the most serious**: a document in the repository states that personal data is encrypted and kept in-country when no such code exists.
2. **`src/demo/README.md` is wrong about the code it documents.** It claims the demo runs "on in-process SQLite … just Python 3.12 + `sqlite3`" — the string `sqlite` occurs in exactly one file in the repository, this README itself, and never in code. It names `settle_payment()`, which does not exist (the method is `pay()`). It says rejection leads to `CANCELLED`; it leads to `REJECTED`. It documents a `--yes` flag that errors, and a test path `repo/tests/test_flow.py` that does not exist. Of the six tests named in its "Acceptance criteria" table, **five do not exist** under those names. It contains a stray absolute path from another machine (`cd /home/euphoria/euphoria-v2/...`) and an unbalanced code fence, and shows the same approval screen twice with contradictory numbers.
3. **`artifacts/README.md` describes files that are not there.** It states that `artifacts/` "holds the two championship submission artifacts"; `artifacts/` contains only its own README, and both the 12.6 MB PDF and the 4.1 MB PNG sit at the repository root.
4. **`Technical Implementation Blueprint`** (extensionless, spaces in the name, 13,135 bytes, git-tracked) is **byte-identical** to `technical.md`.

README.md itself is the most honest document in the repository: its agent-fleet sections are written as intent, and all six CFO milestones are correctly left unchecked. Its one real inaccuracy is the structure tree, which omits 12 tracked files.

**Why this matters for execution, not just tidiness.** README rule 1 instructs every AI agent working on this repository to read `README.md` and then `technical.md` before making changes. Under the Hermes fleet, that is ten agents reading a document that contradicts both the code and README rule 6 on its first page. `technical.md` is currently a specification for a *different product*, and it will steer the fleet wrong on contact.

---

## 2. Target state

Written before options were compared, as the approved spec requires.

### 2.1 Consumers of the result

| Consumer | Workflow today | Workflow when this plan is done |
|---|---|---|
| **The Human Director** | Runs `demo.py`, sees one invoice's approval screen, types `a`/`r`/`q`. Receivables only. | Poses *"Can this business afford to expand without creating a cash crisis?"* to the CFO lead agent; receives a consolidated recommendation carrying findings, trade-offs, assumptions and traceable evidence; decides; sees the approved workflow executed and recorded. |
| **Championship judges** | Nothing to watch. | A repeatable live run and a three-minute video in which delegation, tool use, verification, human control and execution are all visible. |
| **The ten Hermes specialist agents** | No agent definitions exist. Rule 1 points them at a `technical.md` that describes a different product. | Each has a defined role, instructions, tools and permissions, and reads documentation that matches the repository. |
| **A maintainer re-running the repo** | README commands work; `src/demo/README.md` commands fail; the path checker exits 1. | Every documented command runs as written; the checker is green and collected by pytest. |

### 2.2 Differences between current and target

Each difference is numbered; §6 maps every one to an owning task and a verification scenario.

| # | Difference | Why it matters |
|---|---|---|
| **D1** | No Hermes integration exists; Hermes appears only as prose in README.md | README line 68 makes Hermes mandatory; line 70 forbids inventing a separate orchestration framework |
| **D2** | 0 of the 10 specialist roles exist as agents | README's fleet table is the product |
| **D3** | No orchestrator: no planning, no delegation, no reconciliation of findings | README line 22-32 — the lead agent plans and delegates |
| **D4** | Only receivables analysis exists. No cash position, payables, risk, forecasting or strategy capability | README's fleet covers all six financial areas |
| **D5** | Nothing checks any calculation; no verification role | README line 60 — the verification role checks important calculations and conclusions |
| **D6** | The expansion-decision scenario does not exist | README's primary demonstration |
| **D7** | The Director's approval experience covers one invoice, not a CFO recommendation | README line 181 milestone |
| **D8** | The approval gate is bypassable (DEF-1), unauthenticated and CSRF-open (DEF-3) | README line 61 is currently false |
| **D9** | The audit trail is an in-memory list, lost on exit | README line 62 — the system records what was proposed, approved, rejected and executed |
| **D10** | Agent work is not inspectable: no delegation, evidence or verification is surfaced | README rule 9 |
| **D11** | 44 documentation claims are false, including compliance claims; `technical.md` specifies a different product; a byte-identical duplicate file is tracked | README rule 6 forbids claiming unimplemented work |
| **D12** | The web app has zero tests and cannot restart (DEF-2); its form posts to a broken URL (DEF-5); a second decision drops the connection (DEF-7); state is shared across threads unlocked (DEF-8) | The approval screen is the Director's control surface |
| **D13** | Sample data drifts daily, ignores its own `base_rate`, and has an invoice due before it was issued (DEF-10) | README line 114 — samples exist to make the demonstration repeatable |
| **D14** | The demo CLI's documented flags do not work (DEF-9); the path checker is red (DEF-12) | Judges and maintainers run documented commands |
| **D15** | `RECONCILED` does not mean paid (DEF-4) | The demo tells the Director an invoice settled when 0.4% of it was paid |
| **D16** | No three-minute video exists | README milestone |
| **D17** | The submission has not been made | README milestone |

### 2.3 Scope statement

The Director approved README.md in full, so this plan covers the full README target state — all ten roles, the integrated CFO workflow, the Director approval experience, the repeatable demonstration, the video and the submission. **No phase, MVP or subset was planned on the planner's own initiative.**

The target state exceeds what the README literally lists in exactly one respect, stated here in one sentence as required: the README's promise that consequential actions require human approval is currently false in code (DEF-1, DEF-3), so making that promise true is planned as work even though the README presents it as already-existing behaviour.
---

## 3. Hermes: what the fleet can actually be built on

Researched against primary sources before any lane was written, because README rule 5 requires verifying actual Hermes interfaces and README line 70 forbids inventing a separate orchestration framework.

**Hermes is Nous Research's Hermes Agent** (`github.com/NousResearch/hermes-agent`, MIT) — an agent runtime and CLI, not the Hermes LLM series and not Meta's JavaScript engine. **oh-my-hermes (OMH)** (`github.com/rlaope/oh-my-hermes`, MIT) is an independent, unofficial layer on top of it; its own README states it never patches or replaces Hermes. The `ulw-plan` skill supplied for this work is from that repository. Hermes Agent is model-agnostic (Nous Portal, OpenRouter, OpenAI, custom endpoints), so it is not tied to the Nous models.

### 3.1 The finding that shapes the fleet design

**Hermes has no named subagent types, and OMH roles are not runtime agents.**

- Hermes delegation docs: there are no built-in named subagent types. Every child spawned by `delegate_task` is a fresh copy of the parent, and the only task information it receives is `goal` and `context`. There is no `role` or `toolsets` parameter.
- OMH `docs/ROLES.md`: roles are *"responsibility labels, not runtime agents"*; specialists are *"prepared guidance only"*, not worker dispatch.
- There is no agents directory and no per-agent manifest in Hermes core.

**This does not block the README — the README already anticipated it.** README line 36 reads: *"These are roles and capabilities coordinated through Hermes; they do not imply that every role must run as a separate model instance."* The ten roles are therefore implemented as **skills plus DAG nodes**, which is what Hermes and OMH actually provide:

| README concept | Real Hermes/OMH mechanism |
|---|---|
| A specialist agent's "profile, instructions, skills, tools" | A `SKILL.md` at `~/.hermes/skills/<category>/<skill>/`, with `metadata.hermes.{tags,category,requires_tools,requires_toolsets}` frontmatter, plus optional `references/`, `scripts/`, `templates/` |
| The CFO lead delegating to specialists | `omh_dag` `define` → nodes dispatched by the parent via `delegate_task`; each node carries `id`, `label`, `category`, `prompt`, `depends_on`, `write_scope`, `role` |
| The Verification Agent checking others' work | `omh_dag` nodes with `role: verify` and `role: review`, settled `accepted` / `failed` / `blocked`, with `repair` cycles |
| "Make agent work inspectable" (rule 9) | `.omh/runtime/runs/<run-id>/` — `run.json`, `events.jsonl`, `routing.json`, `delegation.json`, `evidence/`; plus `omh runtime observe` |
| Choosing a stronger model for hard reasoning | `omh_delegate_route` with an OMH category (`ultrabrain`, `deep`, `quick`), each mapped to a model chain and reasoning effort |

### 3.2 Constraints the lanes must respect

- `delegation.max_spawn_depth` defaults to **1** — the CFO lead can delegate to specialists, but specialists **cannot sub-delegate**. Any analysis needing a second fan-out must be a sibling node, not a child of a child.
- `delegation.max_concurrent_children` defaults to **10**. Ten specialist roles fit exactly, with no headroom; the lead itself is the parent, not one of the ten.
- Leaf subagents cannot call `delegate_task`, `clarify`, `memory` or `send_message`. A specialist cannot ask the Director a question directly — clarification must route back through the lead.
- `omh_dag` `repair` is capped at **2 cycles per node** and `extend` at **2 rounds**. A node that cannot be made to pass within that budget must be escalated, not retried indefinitely.
- The OMH bridge plugin requires **Hermes >= 0.21.1**.

### 3.3 Evidence gaps — resolved by lane L0 before any Hermes code is written

These could not be settled from public documentation and **must be read off the Director's own installation**. No lane downstream of L0 may assume a value for them. L0 resolves ten gaps: the seven below, plus the `SKILL.md` frontmatter schema, the existence of `hermes skills list`, and the existence of `skill_view` — the last three because L12 builds directly on them.

1. Installed Hermes and OMH versions (flags differ between versions; the plugin needs Hermes >= 0.21.1).
2. **Where plans are recorded.** The `ulw-plan` skill says `<repo>/.omh/plans/<slug>.md`; OMH's `ARCHITECTURE.md` says `.hermes/plans/`. This conflict is unresolved and decides where this very document gets recorded.
3. Full flag lists for `omh hermes plan`, `omh hermes plan-accept` (including whether `--allow-scaffold` exists on this version) and `omh runtime record`.
4. Whether `plan_body: reviewed` front matter is produced by this version.
5. Argument schemas for `omh_todo`, `omh_delegate_route` (whether `category: ultrabrain` and `action: clear` are accepted) and `omh_dag` in the installed plugin.
6. Contents of OMH's `roles/` and `agent-skills/` directories, and `docs/CAPABILITIES.md` — these may already supply role scaffolding that L12 would otherwise write from scratch.
7. Whether the `advanced-delegation` plugin is installed, and its `model_map` / `profile_routes` schema — the only documented route to per-child model variation.

---

## 4. Options compared

### Decision A — how the ten roles are realised

| Option | For | Against | Verdict |
|---|---|---|---|
| **A1. Role skills + `omh_dag` nodes** | Uses real, documented Hermes/OMH primitives. Satisfies README line 70 (no invented framework) and rule 9 (runs are evidence-backed under `.omh/runtime/runs/`). Verification is a first-class node role. | Roles are not separate processes; a judge expecting ten chat windows sees one orchestrated run. | **Chosen** |
| A2. Ten separately configured model instances | Visually matches "fleet". | Hermes exposes no named subagent types; `delegate_task` takes only `goal` and `context`. Would require the `advanced-delegation` plugin and per-child routing that is not confirmed installed. Risks inventing a parallel orchestration layer — forbidden by README line 70. | Rejected |
| A3. Plain Python agent classes with a Hermes seam | Fastest to write and test. | Directly violates README lines 68-70. Would reproduce `technical.md`'s error of documenting a framework the code does not use. | Rejected |

**Rejected-option note for A2:** if L0 finds `advanced-delegation` installed with a usable `profile_routes` schema, per-role model routing becomes available as an *enhancement* to A1 — different categories per specialist — without changing the architecture. L0 records this as a finding; it does not reopen the decision.

### Decision B — what the specialists analyse

| Option | For | Against | Verdict |
|---|---|---|---|
| **B1. Extend the existing engine with labelled sample financials** | Honours README rule 4 (build around the foundation, do not replace working functionality) and rule 2. Keeps the 8 tests green. Sample data is an intentional, approved part of the prototype (README line 112-116). | The CFO story rests on invented figures, which must be labelled everywhere they appear. | **Chosen** |
| B2. Build the `technical.md` ingestion stack (ERP webhooks, Postgres, Celery) | Would make the data real. | Nothing of it exists; README rule 10 forbids turning this into multi-tenant SaaS or adding real banking infrastructure without an explicit scope change from the Director. Not achievable by 1 January. | Rejected |
| B3. Connect real accounts | Most convincing. | Same rule-10 bar, plus PDPL exposure with no compliance code in existence. | Rejected |

### Decision C — what happens to `technical.md`

| Option | For | Against | Verdict |
|---|---|---|---|
| **C1. Replace it with a true technical document; move the unbuilt platform into a clearly-labelled "Future platform (not implemented)" appendix** | README rule 1 sends every agent to this file first. Satisfies rule 6. Preserves the Director's design thinking instead of discarding it. | An afternoon's writing. | **Chosen** |
| C2. Delete it | Fastest route to honesty. | Destroys design intent the Director may want for the submission; README.md links to it. | Rejected |
| C3. Leave it and add a disclaimer banner | Cheapest. | Ten agents still read a six-table schema and three endpoint specs as instructions. The compliance claims still sit in the repository. | Rejected |

---

## 5. Decision gates — the Director must answer these before the gated lanes start

README rule 3 forbids changing the invoice state machine or data model without explicit Director instruction. Two required fixes cross that line. **Lanes L6 and L9 must not start until these are answered.** They are not planner decisions.

> ### DECISION-1 — Close the approval bypass (DEF-1)?
> `ingest()` accepts an invoice in any state and never verifies `approved_by`, so an invoice constructed as `APPROVED` reaches payment with nobody having approved it.
>
> **Approving this authorises L6 to make all six of the following changes**, each of which touches the state machine or the model and so needs naming here rather than being smuggled in under a general "yes":
> 1. `ingest()` rejects an invoice that does not arrive as `INGESTED`.
> 2. `pay()` checks `approved_by` and not only `.status`.
> 3. The dead `APPROVED` branch of the `pay()` guard is **removed** (not replaced by a new transition edge — adding `APPROVED → PARTIALLY_PAID` would let an invoice be paid without ever being dispatched, which no README line asks for).
> 4. `approve()` writes `approved_by` only after the transition succeeds.
> 5. `cancel()` stores its `reason` into `invoice.cancelled_reason`.
> 6. `paid_without_approval()` is **deleted** — it is dead, inverted, and its name contradicts its logic; reviving it would mean inventing a semantic nobody specified.
> **Planner's recommendation: yes.** README line 61 currently describes behaviour the code does not have, and rule 6 forbids claiming it.
> *If the answer is no:* the gap is recorded as a Director-excluded non-goal, README line 61 must be amended to describe what the code actually enforces, and the demo must not claim an approval guarantee.

> ### DECISION-2 — Make settlement mean something (DEF-4)?
> `pay()` hardcodes a 500 payment and nothing compares payments to `net_amount`, so any invoice reconciles after 500. Fixing it means adding an `amount` parameter to `pay()` and a `PARTIALLY_PAID → PARTIALLY_PAID` edge so instalments are possible. **Both are data-model and transition-table changes.**
> **This decision cannot be honoured without amending two of the eight existing tests.** `tests/test_flow.py:56-57` pays the hardcoded 500 on a 40,000 SAR net invoice and then reconciles it; `test_sample_invoice_runs_ingested_to_reconciled` asserts the result. A `reconcile()` that refuses a shortfall makes both fail. README rule 2 names those tests as functionality to preserve, so **amending them is itself part of what DECISION-2 approves** — it is not a licence for L9 to rewrite tests at will, and L9 may touch only those two.
>
> **Planner's recommendation: yes.** The expansion scenario turns on cash arriving; a demo that reports a 120,000 SAR invoice settled by 500 misleads the Director it is meant to inform.
> *If the answer is no:* `RECONCILED` is renamed or relabelled in the UI and docs to say what it means ("settlement simulated"), the eight tests stay exactly as they are, and D15 is recorded as a Director-excluded non-goal.

Lanes that do **not** touch the state machine — the documentation lanes, the web-surface security lanes, the fleet lanes — are **not** gated and may start immediately.

---

## 6. Risk register

| # | Risk | Likelihood | Impact | Mitigation | Owner |
|---|---|---|---|---|---|
| **R1** | **The 21-day deadline does not fit the full README scope.** 22 lanes, including a ten-role fleet, an integrated CFO workflow, a Director approval experience, a repeatable demo, a video and a submission — from a base with zero agent code. | **High** | **Critical** | Lanes are ordered so that the submission-critical path (L0, L1, L12, L14, L17, L19, L20, L21) can run even if the hardening lanes slip. **The Director decides what slips — the planner did not cut scope.** See §6.1. | Director |
| R2 | L0 finds the installed Hermes older than 0.21.1, or OMH absent | Medium | High | L0 is the first lane and blocks all Hermes lanes. Fallback is an upgrade, which is a prerequisite task, not a redesign. | Executor |
| R3 | `.omh/plans/` vs `.hermes/plans/` conflict means `omh hermes plan --record` does not land where expected | Medium | Low | L0 resolves it by reading the installed CLI's help before this plan is recorded. | Executor |
| R4 | Judges read "fleet" as ten independent agents and mark down an orchestrated single-runtime implementation | Medium | Medium | Lean on README line 36, which already states roles do not imply separate model instances. L16 surfaces `.omh/runtime/runs/<run-id>/` evidence so delegation is visibly real rather than asserted. | Director |
| R5 | `max_spawn_depth: 1` blocks an analysis that needs a second fan-out | Medium | Medium | L14 designs the DAG flat: specialists are siblings under the lead, never children of children. | Executor |
| R6 | Security fixes (L7, L8) change the approval screen the video depends on | Medium | Medium | L19 (demo script) and L20 (video) depend on L8 completing, so the video is shot against the fixed surface. Do not shoot early. | Executor |
| R7 | The CFO analysis produces plausible-looking but unverified financial reasoning, and the fleet asserts it | Medium | High | L15 makes `role: verify` nodes mandatory in the DAG; a recommendation whose verify node settles `failed` or `blocked` must not reach the Director as accepted. | Executor |
| R8 | Sample data gets mistaken for real company data in the submission | Low | High | L4 pins and labels it; L13 requires a visible sample label on every figure surfaced to the Director (README line 114). | Executor |
| R9 | The compliance claims in `technical.md` reach judges unchanged | Medium | High | L1 is in the first phase and is a prerequisite for the submission lane. | Executor |
| R10 | Fixing the engine breaks the 8 passing tests | Low | Medium | Every lane's `STOP WHEN` requires 8 passed or better; L10 adds coverage before L6 and L9 land. | Executor |
| R11 | Model/API cost or rate limits during a ten-node fan-out | Medium | Low | `max_concurrent_children: 10` is the ceiling; L14 records observed run cost so the Director can route cheaper categories where reasoning demand is low. | Director |
| **R12** | **Two lanes cannot be executed by an agent at all.** L20 (recording and cutting a video) and L21 (submitting to an external portal with credentials) require the Director. A plan that dispatched them as agent lanes would stall silently at the deadline. | High | High | Both are marked **DIRECTOR-PERFORMED** in §7 with the agent's share limited to preparation. Schedule the Director's time for them explicitly. | Director |
| **R13** | Lanes sharing a file overwrite each other. L6, L9 and L11 all write `engine.py`; L4 and L5 both write `demo.py`; L2 depends on figures L4 and L5 produce. | Medium | High | Every such lane carries a **MUTEX** line and an explicit ordering (L6 → L9 → L11; L4 → L5 → L2). Convention C3 puts `README.md` in many scopes — those edits are append-only tree entries and must be rebased, not overwritten. | Executor |
| **R14** | Verification nodes are themselves language models, so "verified" could mean nothing. | Medium | Critical | L13 requires every figure to come from pure code with no model in the computation path, and L15 verifies by independent recomputation. The model decides *what* to check and explains mismatches; it is never the arithmetic. | Executor |

### 6.1 Unresolved trade-off, recorded not flattened

The full README scope and the 1 January deadline are **not obviously compatible**, and this plan does not pretend otherwise. The Director approved the README in full and explicitly did not ask for an MVP, so the full target state is planned. What the planner will not do is quietly drop lanes to make the calendar work.

Two honest paths exist, and **the choice is the Director's**:

- **Path 1 — full scope, accept schedule risk.** Run all lanes in the order given. If the date arrives with hardening incomplete, the submission ships with known gaps documented rather than hidden.
- **Path 2 — Director names a reduced scope.** The Director marks specific lanes as non-goals for the 1 January submission (L9 and L11 are the most deferrable without making a README claim false). The plan records them as Director-excluded, and they return after the deadline.

**Evidence gap:** the planner cannot estimate this reliably. No lane has been executed, the executor's throughput on this codebase is unobserved, and there is no historical velocity to extrapolate from. Any day-level schedule in this document would be invented. Sizes below are complexity bands, not durations.
---

## 7. Lanes

Every lane is given in node-prompt shape so it can be loaded as an `omh_dag` node without re-planning. `category` is the OMH routing category; `role` is the DAG node role; `write_scope` is what the node may modify.

Sizes are complexity bands, never durations: **XS** one small edit · **S** one file and its test · **M** several files in one module · **L** several modules or one contract change · **XL** crosses subsystems (must be split — none remain).

Four conventions apply to **every** lane:

- **C1 — Outside judge.** `VERIFY` names a command's exit code, a test, a diff, an external tool, or a named human reviewer. Never the executing agent's own reading of its own output. Where a step can only be judged by a person, it says so and names the Director.
- **C2 — Regression bar.** `STOP WHEN` always includes: `PYTHONPATH=src python3 -m pytest tests/ -q` reports **8 passed or better**. **One lane is exempt: L9**, which must amend two of the original eight under DECISION-2; it states its replacement bar explicitly.
- **C3 — Tree upkeep.** Any lane that adds or deletes a tracked file **must** update `README.md`'s structure tree in the same lane, and therefore carries `README.md` in its `write_scope`. Without this, L3's checker turns red on the first new file and stays red through L19 and L21, which both require it to exit 0.
- **C4 — Defect-pin ownership.** L10 pins each known defect with `xfail(strict=True)`. The lane that fixes a defect **owns flipping that marker** to a normal passing assertion, and therefore carries the relevant `tests/` file in its `write_scope`. A strict xfail left in place by a fix lane flips to a failure and breaks C2.

---

### Phase 0 — Ground truth

#### L0 — Read the installed Hermes and OMH surface
- **TASK** Establish, from the Director's own installation, every Hermes/OMH fact that §3.3 lists as an evidence gap. Read; do not install, upgrade or configure anything.
- **DELIVERABLE** `docs/hermes-surface.md` recording: `hermes --version`, `omh --version`, `omh doctor` output, `omh hermes --help`, `omh runtime --help`, the resolved plan directory (`.omh/plans/` vs `.hermes/plans/`), the argument schemas of `omh_todo` / `omh_delegate_route` / `omh_dag` as the installed plugin reports them, a listing of `~/.hermes/skills/` and `~/.hermes/plugins/omh`, the contents of OMH's `roles/` and `agent-skills/` directories, whether `advanced-delegation` is installed, **the exact `SKILL.md` frontmatter schema this Hermes version accepts**, and **whether `hermes skills list` and `skill_view` exist on it** (L12 depends on all three).
- **REDACTION** `~/.hermes/config.yaml` and `omh doctor` output may contain API keys, tokens and absolute home paths. This repository is public. Record **key names and presence only** — never values — and replace the home directory with `~`. A secret committed here is worse than a missing fact.
- **SCOPE** Read: the Hermes and OMH installations, `~/.hermes/config.yaml`. Write: `docs/hermes-surface.md`, `README.md` (per C3).
- **VERIFY** A script, not a reading: it parses the recorded `hermes --version` into integer components and asserts `(major, minor, patch) >= (0, 21, 1)`, exits 1 otherwise; it asserts each of the ten gap headings is present and followed by either a value or the literal `UNAVAILABLE`; and it greps the file for anything shaped like a credential (`sk-`, `ghp_`, `api_key:` followed by a non-empty value, a 32+ char base64 run) and exits 1 on a hit.
- **STOP WHEN** That script exits 0. If the Hermes version is below 0.21.1, stop and escalate to the Director rather than upgrading — an upgrade is a prerequisite task the Director authorises, not a step this lane takes.
- **depends_on** `[]` · **category** `quick` · **role** `baseline` · **write_scope** `docs/hermes-surface.md`, `README.md` · **size** `S`

---

### Phase 1 — Make the repository tell the truth

Runs before the fleet lanes because README rule 1 sends every agent to `technical.md` on contact, and it currently specifies a different product.

#### L1 — Replace `technical.md`
- **TASK** Rewrite `technical.md` to describe the system that exists plus the Hermes fleet this plan builds. **Every forward-looking statement must sit under a heading containing the word `PLANNED` or `NOT IMPLEMENTED`** — README rule 6 forbids describing the fleet as though it exists, and this lane runs before a single role is built. Move the unbuilt platform (FastAPI, Celery, PostgreSQL/`pgvector`, Redis, the six-table schema, the three `/api/v1` endpoints, Paymob/STC Pay, AES-256-GCM, AWS `me-central-1` routing, the six-agent microservice matrix) into a final appendix headed **"Future platform — NOT IMPLEMENTED"**. Delete the byte-identical duplicate file `Technical Implementation Blueprint`.
- **DELIVERABLE** Rewritten `technical.md`; `Technical Implementation Blueprint` removed from git.
- **SCOPE** Read: all source and docs. Write: `technical.md`; delete `Technical Implementation Blueprint`.
- **VERIFY** Script: `git ls-files | grep -c "Technical Implementation Blueprint"` returns 0; for each of `fastapi celery psycopg redis pgvector aes-256 me-central paymob`, every occurrence in `technical.md` has a line number greater than the `Future platform — NOT IMPLEMENTED` heading's; every heading introducing fleet content contains `PLANNED` or `NOT IMPLEMENTED`. Judgement that no remaining prose overclaims is **not scriptable and is not asserted as such** — it is the Director's review at STOP WHEN, and that is the judge.
- **STOP WHEN** The verify script exits 0, **and** the Director confirms in writing both that the appendix preserves the design intent and that nothing above it claims unbuilt work.
- **depends_on** `[]` · **category** `deep` · **role** `build` · **write_scope** `technical.md`, `Technical Implementation Blueprint`, `README.md` · **size** `M`
- **MUTEX** Must not run concurrently with any lane that writes `technical.md`. No other lane does.

#### L2 — Correct the remaining documentation
- **TASK** Fix every false claim found in the audit outside `technical.md`. In `src/demo/README.md`: remove the SQLite claims (no `sqlite3` is used anywhere in code), replace `settle_payment()` with `pay()`/`reconcile()`, correct "rejected → CANCELLED" to "rejected → REJECTED (terminal)", correct the six acceptance-criteria test names to the eight that exist, remove the `repo/tests/...` path, **align the `--yes` flag with whatever L5 decided** (this lane documents L5's decision; it does not make it), correct the stale day-count and discount figures (10, 35, 294) to whatever L4 pinned, delete the stray `cd /home/euphoria/...` line, repair the unbalanced code fence, and remove the two contradictory approval-screen blocks. In `artifacts/README.md`: state that the PDF and PNG are at the repository root, and remove the claim that a FastAPI MVP and a video are tracked in `src/` and `tests/`. In `src/cashflow/web/README.md`: correct the `.gitignore` contradiction and state that `data/approvals.json` is written to the repository root. In `README.md`: complete the structure tree — note the count is **not** 24 by the time this lane runs, since L1 deletes a file and L0/L3/L4/L5/L10 add several; take the list from `git ls-files` at execution time, never from this plan.
- **DELIVERABLE** Four corrected documents.
- **SCOPE** Read: all source. Write: `README.md`, `src/demo/README.md`, `artifacts/README.md`, `src/cashflow/web/README.md`.
- **VERIFY** Script: `grep -ril "sqlite\|settle_payment\|/home/euphoria\|repo/tests" --include="*.md" .` returns no hits; every test name quoted in `src/demo/README.md` matches a real `def test_` in `tests/`, extracted and diffed by script, exit 0 on equality. **Separately** — a second script extracts every fenced `bash`/`sh` command block from the four documents and **executes each one**, asserting exit 0; L3's path checker does not do this and must not be cited as if it did.
- **STOP WHEN** Both scripts exit 0 and `python3 tests/check_readme_paths.py` exits 0.
- **depends_on** `[L1, L3, L4, L5]` · **category** `deep` · **role** `build` · **write_scope** the four `.md` files · **size** `M`

#### L3 — Repair the README path checker and put it under pytest
- **TASK** Fix the duplication bug at `tests/check_readme_paths.py:103-106` (the directory token is appended to `dir_stack` and then re-joined, producing `src/src`, `artifacts/artifacts`, `tests/tests`). Extend it to also fail when a tracked file is **missing** from `README.md`'s structure tree, not only when a quoted path does not exist. **This is what makes convention C3 load-bearing**: from this lane onward, every lane that adds a tracked file must add it to the tree in the same lane or turn the checker red for everyone downstream. State that rule at the top of the checker as a comment so the next executor sees it. Rename it so pytest collects it, or add a thin `tests/test_readme_paths.py` that invokes it and asserts exit 0.
- **DELIVERABLE** A checker that exits 0 on the corrected tree, and a collected pytest test that fails when documentation drifts.
- **SCOPE** Read: all docs. Write: `tests/check_readme_paths.py`, `tests/test_readme_paths.py`.
- **VERIFY** `python3 tests/check_readme_paths.py` exits 0. `PYTHONPATH=src python3 -m pytest tests/ -q` collects **9 or more** tests, all passing. Negative control: add a path to `README.md`'s tree that does not exist, confirm the checker exits 1, then revert — the revert must be verified by `git diff --exit-code README.md`.
- **STOP WHEN** Both the positive and the negative control behave as specified.
- **depends_on** `[]` · **category** `quick` · **role** `build` · **write_scope** `tests/check_readme_paths.py`, `tests/test_readme_paths.py`, `README.md` · **size** `S`

#### L4 — Pin and correct the sample data
- **TASK** Make the samples repeatable. Either pin a reference date the demo computes against, or express due dates relative to the run date; the figures must stop drifting daily. Correct `saudi_enterprise.json`, whose `issue_date` (2026-07-01) falls 167 days **after** its `due_date` (2026-01-15). Resolve the `base_rate` fields (5.0, 8.0): either make `compute_dynamic_discount` read a per-invoice base rate, or remove the fields and every documentation claim that cites them — **do not leave data in the file that no code reads**. Keep every record visibly labelled as sample (README line 114).
- **DELIVERABLE** Corrected sample JSONs; a test asserting the demo's printed figures are stable across simulated run dates.
- **SCOPE** Read: `src/cashflow/discount.py`, `src/demo/`. Write: `src/demo/samples/*.json`, `src/demo/demo.py`, `tests/test_samples.py`, `README.md` (C3), and `src/cashflow/discount.py` **only if** the per-invoice base-rate route is taken. **Runs before L5**, which also writes `demo.py`.
- **VERIFY** A new test runs the demo against three distinct frozen dates spanning a year and asserts identical printed discount figures, exit 0. A test asserts `issue_date <= due_date` for every file in `src/demo/samples/`. `grep -r base_rate src/` either returns a real read in code, or returns nothing at all.
- **STOP WHEN** Those tests pass. This lane **cannot** also assert the figures match `src/demo/README.md`, because correcting that file is L2's job and this lane does not own it; L2's STOP WHEN carries that comparison instead.
- **depends_on** `[]` · **category** `deep` · **role** `build` · **write_scope** `src/demo/**`, `tests/test_samples.py`, `README.md` · **size** `M`

#### L5 — Fix the demo CLI
- **TASK** Pass `args.samples` through to `run_demo` (`demo.py:199` currently drops it, so `--samples` is silently ignored). Decide `--yes` deliberately — **this lane owns the decision and L2 then documents it**: either implement the flag or drop it; the documented command currently exits 2. Remove the dead `db_path` parameter. Fix the double-printed approval screen in interactive mode (`demo.py:157` and `demo.py:104`). Correct the summary denominator, which counts labels reached rather than samples loaded, and the exit code, which returns 0 when *any* invoice reconciles even if others were rejected.
- **DELIVERABLE** A CLI whose every documented flag works as written.
- **SCOPE** Read: `src/demo/README.md`. Write: `src/demo/demo.py`, `tests/test_demo_cli.py`.
- **VERIFY** A test runs `demo.py --samples <tmpdir>` against a temporary directory holding one known sample and asserts the output reflects **that** sample and not the bundled ones. A test asserts every flag this lane kept exits 0 (the README still quotes the old set until L2 runs, so assert against the argparse definition, not the README). A test asserts the summary denominator equals the number of sample files loaded.
- **STOP WHEN** Those tests pass. The README-command check belongs to L2, which runs after this lane.
- **depends_on** `[L4]` · **category** `quick` · **role** `build` · **write_scope** `src/demo/demo.py`, `tests/test_demo_cli.py`, `README.md` · **size** `S`

---

### Phase 2 — Make the approval gate real

#### L6 — Close the approval bypass · **GATED ON DECISION-1**
- **TASK** Make `ingest()` reject an invoice that does not arrive as `INGESTED`, routing it through `_transition` or an equivalent explicit check rather than writing its audit row directly (`engine.py:33-45`). Make `pay()` verify `approved_by` and not only `.status`. Remove the dead `APPROVED` branch from the `pay()` guard (DECISION-1 item 3 settles this as removal, not a new edge). Fix `approve()` so it does not write `approved_by` before the transition succeeds (`engine.py:72-76`), and `cancel()` so it stores its `reason` into `invoice.cancelled_reason`. Delete `paid_without_approval()` (DECISION-1 item 6). Make exactly the six changes DECISION-1 names and no more.
- **DELIVERABLE** An engine in which no construction of an `Invoice` reaches payment without a recorded approver.
- **SCOPE** Read: all of `src/cashflow/`. Write: `src/cashflow/engine.py`, `src/cashflow/models.py`, `tests/test_approval_guard.py`, and the DEF-1 / DEF-6 / DEF-11 `xfail(strict=True)` markers L10 placed (C4). **Must not touch** `tests/test_flow.py` — the original eight stay untouched by this lane.
- **VERIFY** A test constructs `Invoice(status=APPROVED, approved_by="")`, calls `ingest`, and asserts it raises. A test drives `ingest → dispatch → pay` on such an invoice and asserts payment never occurs. A test asserts a failed `approve()` leaves `approved_by` unchanged. A test asserts `cancel(reason="x")` stores `"x"`. The pre-existing 8 tests still pass.
- **STOP WHEN** The bypass reproduced in the audit (DEF-1) can no longer be reproduced, proven by a test that fails on the current `6248002` code and passes after the change — **both directions demonstrated**.
- **depends_on** `[L10, DECISION-1]` · **category** `ultrabrain` · **role** `build` · **write_scope** `src/cashflow/engine.py`, `src/cashflow/models.py`, `tests/test_approval_guard.py`, L10's DEF-1/DEF-6/DEF-11 markers · **size** `M`
- **MUTEX** Shares `engine.py` and `models.py` with L9 and L11. Order is L6 → L9 → L11; never concurrent.

#### L7 — Make the approval screen survive its own use
- **TASK** Fix the restart crash: `_restore_saved_decision` sets a status on an un-ingested invoice and `_ensure_base_state` then drives the full lifecycle against a fresh engine, raising `InvariantError: illegal transition APPROVED -> RISK_SCORED` at startup (`app.py:124-145`). Restore must replay through the engine, or run after the base state is established. Fix the unsubstituted `@INVOICE_ID@` in the form action (`app.py:52`, `app.py:177-183`), which makes a real browser POST to `/approval/@INVOICE_ID@`, apply the decision, and then receive a 404. Check the invoice id in `handle_approval_post` **before** calling `decide`. Catch `InvariantError` and return 409 instead of dropping the connection (`app.py:320`). Guard the double-submit before the engine is touched. Add a lock around the shared `AppraisalSession`, `Invoice` and `ApprovalStore` (`app.py:351-357`). Handle a non-integer `Content-Length` and cap the request body.
- **DELIVERABLE** An approval screen that restarts, rejects double submission with a real status code, and is safe under concurrent requests.
- **SCOPE** Read: `src/cashflow/engine.py`. Write: `src/cashflow/web/app.py`, `src/cashflow/web/templates/approval.html`, `tests/test_web_approval.py`, L10's DEF-2/DEF-5/DEF-7/DEF-8 markers (C4). **The approvals path must become injectable** — it is hardcoded to `REPO_ROOT/data/approvals.json` (`app.py:366`), so tests cannot isolate it and would write into the working tree. Add a constructor argument or environment override; every test uses `tmp_path`.
- **VERIFY** A test starts the server, POSTs an approval, stops it, starts it again, and asserts GET returns 200 showing the saved decision — this currently crashes with exit 1 before binding. A test asserts the served HTML contains no literal `@` token: `grep -c '@[A-Z_]*@'` on the response body returns 0. A test asserts a second approve returns **409**, not a dropped connection. A test fires 20 concurrent approve and reject requests and asserts the persisted receipt and the live invoice status agree.
- **STOP WHEN** All four tests pass and the restart crash (DEF-2) cannot be reproduced.
- **depends_on** `[L10]` · **category** `ultrabrain` · **role** `build` · **write_scope** `src/cashflow/web/**`, `tests/test_web_approval.py`, L10's DEF-2/5/7/8 markers · **size** `L`

#### L8 — Make the approval gate a gate
- **TASK** Escape every value that reaches HTML. No `html.escape` call exists anywhere in the repository today; `draft_list_html` (`app.py:188`), `audit_list_html` (`app.py:197`), the saved-decision note (`app.py:290-295`), the 400 page (`app.py:312`) and `render_template`'s raw replacement (`app.py:182`) are all injection sinks, and the `by` field proved exploitable and persisted. Percent-decode form input (`app.py:217-225`) so Arabic approver names are not stored as raw `%D8%A7…`. Add a synchroniser-token CSRF defence: a per-session token minted on GET, embedded in the form, and required on POST. **Authentication mechanism — specified here so no conversation is needed:** a single shared Director credential read from an environment variable (`CASHFLOW_DIRECTOR_TOKEN`), checked with `hmac.compare_digest`, carried in an HTTP-only, `SameSite=Strict` session cookie set after a login POST. This is a championship prototype with one human director (README line 53), so a single-operator credential is the right size; it is **not** a multi-user identity system, and `technical.md`'s appendix should say so. The recorded approver becomes the authenticated session's identity, never the client-supplied `by` field (`app.py:308`), which is deleted. Add an `Origin`/`Host` check, and refuse to bind a non-loopback address without an explicit opt-in flag. Add `Content-Type` correctness and `X-Content-Type-Options` to `serve_static`, and tighten its prefix check to include a trailing separator.
- **DELIVERABLE** An approval surface on which the recorded approver is authenticated and no submitted value can execute in the Director's browser.
- **SCOPE** Write: `src/cashflow/web/**`, `tests/test_web_security.py`, `requirements-dev.txt`, `README.md` (C3), L10's DEF-3 markers (C4).
- **VERIFY** A test POSTs `by=<img src=x onerror=alert(1)>` and asserts the rendered body contains the escaped form and **no raw `<img`** — this currently fails. A test POSTs `decision=<script>` and asserts the 400 body contains no raw `<script`. A test asserts a POST without a valid CSRF token is rejected. A test asserts an unauthenticated POST is rejected. A test asserts `by=Ali%20Khan` is stored as `Ali Khan`. Run **both** of these, declared in `requirements-dev.txt` so the executor does not have to guess: `bandit -r src/ -ll` (catches unsafe primitives but **not** template XSS or missing CSRF — it is a floor, not the test) and a scripted black-box probe suite that replays the exact payloads reproduced in the audit (DEF-3's stored `<img onerror>`, the reflected `<script>` on the 400 page, a cross-origin POST with no token, an unauthenticated POST). The probe suite is the real judge; bandit is a secondary floor. If Docker is available, add an OWASP ZAP baseline scan; if not, record its absence as an evidence gap rather than claiming coverage it does not have.
- **STOP WHEN** The probe suite passes, `bandit -r src/ -ll` reports no high-severity finding, and each payload reproduced in the audit fails to reproduce. If ZAP could not run, the evidence gap is recorded in the lane's output.
- **depends_on** `[L7]` · **category** `ultrabrain` · **role** `build` · **write_scope** `src/cashflow/web/**`, `tests/test_web_security.py`, `requirements-dev.txt`, `README.md`, L10's DEF-3 markers · **size** `L`

#### L9 — Make settlement mean something · **GATED ON DECISION-2**
- **TASK** Give `pay()` an `amount` parameter in place of the hardcoded `Decimal("500")` (`engine.py:99`). **Keep the signature backward-compatible** — `amount` is keyword-with-default, so no existing caller breaks on arity. Add a `PARTIALLY_PAID → PARTIALLY_PAID` edge so instalments are possible. Make `reconcile()` refuse unless `sum(payments) >= net_amount`, or record the shortfall it is accepting explicitly. Decide what `CANCELLED` means for an invoice that already carries payments — the table permits `PARTIALLY_PAID → CANCELLED` and nothing reverses the payments.
- **THIS LANE BREAKS TWO OF THE ORIGINAL EIGHT TESTS, BY DESIGN.** `tests/test_flow.py:56-57` pays 500 on a 40,000 SAR net invoice and reconciles it; `test_sample_invoice_runs_ingested_to_reconciled` asserts the outcome. Once `reconcile()` refuses a shortfall, both fail. DECISION-2 explicitly authorises amending **those two and only those two** so the fixture pays the full net amount. `src/demo/demo.py:175` has the same problem and is in scope. Any other test in `test_flow.py` that this lane touches is a scope violation.
- **DELIVERABLE** A lifecycle in which `RECONCILED` means the invoice was paid.
- **SCOPE** Write: `src/cashflow/engine.py`, `src/cashflow/models.py`, `tests/test_settlement.py`, `src/demo/demo.py`, **the two named tests in `tests/test_flow.py`**, L10's DEF-4 markers (C4).
- **VERIFY** A test asserts a 120,000 SAR invoice does **not** reach `RECONCILED` after a 500 payment — this fails on `6248002`, so both directions are demonstrated. A test asserts two instalments summing to the net amount do reach `RECONCILED`. A test asserts `reconcile()` on a shortfall either raises or records the shortfall explicitly. A test asserts `pay(inv, by="x")` with no `amount` still works, proving the signature stayed compatible. `git diff tests/test_flow.py` touches **only** the two authorised tests — asserted by a script that counts changed test functions and exits 1 above 1.
- **STOP WHEN** `PYTHONPATH=src python3 -m pytest tests/ -q` is green with the amended fixture, the demo runs end to end, and DEF-4 cannot be reproduced. **This lane is the C2 exemption**: its bar is "all tests green after exactly two authorised amendments", not "the original eight unchanged".
- **depends_on** `[L6, L10, DECISION-2]` · **category** `ultrabrain` · **role** `build` · **write_scope** `src/cashflow/engine.py`, `src/cashflow/models.py`, `tests/test_settlement.py`, `src/demo/demo.py`, two tests in `tests/test_flow.py`, L10's DEF-4 markers · **size** `M`
- **MUTEX** Shares `engine.py` and `models.py` with L6 and L11. Order is L6 → L9 → L11.

#### L10 — Cover what is currently untested
- **TASK** The 380-line web application has **zero** tests; no test imports `app.py` or `demo.py`. Add a baseline suite before the Phase 2 fixes land, so each fix is demonstrated against a failing test. Cover: every route and status code, `ApprovalStore` persistence and restore, template substitution, `cancel()`, `reconcile()`'s guard, `pay()` from `APPROVED`, `ingest()` of a duplicate id, illegal-transition behaviour, `render_draft`'s three `today` input forms, and the demo runner.
- **DELIVERABLE** A characterisation suite that pins today's behaviour, including the defects, so the fixes are provably changes.
- **DEFECT PINS AND WHO OWNS THEM.** Tests that pin a known defect are marked `xfail(strict=True)` with the DEF number in the reason, so they flip to a **failure** the moment that defect is fixed. That is deliberate — it is how a fix proves itself — but it only works if the fixing lane may edit the marker. Convention **C4** assigns each pin to its fix lane: DEF-1/6/11 → L6, DEF-2/5/7/8 → L7, DEF-3 → L8, DEF-4 → L9. Group the pins into one file per owning lane (`tests/pins/test_def_l6.py` and so on) so no two lanes ever edit the same pin file. A pin with no owning lane must be plain `xfail` (non-strict), never strict.
- **SCOPE** Write: `tests/**`, `requirements-dev.txt` (coverage is not currently declared anywhere), `README.md` (C3). **Do not modify `src/` in this lane.**
- **VERIFY** `PYTHONPATH=src python3 -m pytest tests/ -q` passes with the new tests included. `coverage run -m pytest && coverage report --fail-under=70 --include='src/cashflow/web/*'` exits 0 — the coverage tool is the judge, and `--fail-under` makes it a gate rather than a number someone reads. A script asserts every `xfail(strict=True)` marker's reason names a DEF number that appears in the C4 ownership table, exit 1 otherwise.
- **STOP WHEN** Coverage gate passes, every strict pin has a named owner, and `git diff --exit-code src/` is clean.
- **depends_on** `[]` · **category** `deep` · **role** `baseline` · **write_scope** `tests/**`, `requirements-dev.txt`, `README.md` · **size** `L`

### Phase 3 — Durable record

#### L11 — Persist the audit trail
- **TASK** README line 62 promises the system records what was proposed, approved, rejected and executed. Today the audit is an in-memory list (`engine.py:29`) lost on exit, and restore bypasses it entirely so a restored decision leaves no engine audit record. Persist it, including agent delegation and verification events from Phase 4.
- **DELIVERABLE** A durable, append-only audit record covering both invoice decisions and fleet actions.
- **SCOPE** Write: `src/cashflow/audit.py`, `src/cashflow/engine.py`, `tests/test_audit.py`.
- **VERIFY** A test drives a full lifecycle, restarts the process, and asserts every transition is still readable in order. A test asserts the record is append-only — a prior entry cannot be rewritten. A test asserts a restored decision appears in the audit, which it does not today.
- **STOP WHEN** Those tests pass and the audit survives a process restart.
- **depends_on** `[L6, L7, L9]` · **category** `deep` · **role** `build` · **write_scope** `src/cashflow/audit.py`, `src/cashflow/engine.py`, `tests/test_audit.py`, `README.md` (C3) · **size** `M`
- **MUTEX** Shares `engine.py` with L6 and L9. Runs last of the three.

---

### Phase 4 — The Hermes CFO fleet

#### L12 — Define the ten specialist roles as Hermes skills
- **TASK** Write one `SKILL.md` per README role — CFO Lead/Orchestrator, Financial Analyst, Cash Flow Analyst, Receivables, Payables, Risk Analyst, Forecasting, Financial Strategy, Verification, Operations — using **the schema L0 recorded from the installed version** — the fields listed in §3.1 (`name`, `description`, `version`, `platforms`, `metadata.hermes.{tags,category,requires_tools,requires_toolsets}`) come from public documentation and must be re-confirmed against `docs/hermes-surface.md` before use, not trusted from this plan. Each carries that role's responsibility, financial knowledge, the tools it may call, and its permission boundary. The Operations role must carry the approval constraint explicitly: it prepares and carries out permitted workflows **only after** approval (README line 49). If L0 found usable scaffolding in OMH's `roles/` or `agent-skills/`, extend it rather than writing from scratch.
- **DELIVERABLE** Ten skills installed and listable by Hermes.
- **SCOPE** Write: `skills/cfo/**` in the repository (the source of truth, version-controlled), `README.md` (C3). Installation copies them to `~/.hermes/skills/`, which is **outside the repository** — the install step is a command the lane runs, not a tracked artefact.
- **VERIFY** `hermes skills list` names all ten — the Hermes CLI is the judge, not the file listing. **If L0 recorded `hermes skills list` as `UNAVAILABLE` on this version, substitute the listing command L0 did find and say so; do not silently fall back to `ls`.** A schema script validates every `SKILL.md`'s frontmatter against the fields recorded in `docs/hermes-surface.md`, exit 1 on any missing or unknown key. A script asserts the Operations skill's text contains its approval constraint.
- **STOP WHEN** All ten load in Hermes, and a **named human reviewer (the Director)** confirms each role's responsibility matches its README row.
- **depends_on** `[L0]` · **category** `deep` · **role** `build` · **write_scope** `skills/cfo/**`, `README.md` · **size** `L`

#### L13 — Build the financial capabilities the specialists analyse
- **TASK** The repository today holds receivables only. The expansion question needs a cash position, payables with due dates and priorities, cost and margin data, risk signals, and a forecasting basis. Extend the sample dataset and add the analysis functions each specialist calls. Every figure must be visibly labelled sample (README line 114). Reuse the existing engine and models (README rule 4) rather than replacing them.
- **DELIVERABLE** Labelled sample financials plus a tested analysis module per financial area.
- **SCOPE** Read: all of `src/cashflow/`. Write: `src/cashflow/analysis/**`, `src/demo/samples/**`, `tests/test_analysis.py`, `README.md` (C3). **Do not modify** `engine.py` or `models.py` in this lane.
- **DETERMINISM REQUIREMENT** Every analysis function must be **pure Python over the sample data, with no LLM call in the computation path**. The specialists *interpret* these numbers; they do not produce them. This is what makes L15's independent recomputation possible — if a figure can only be produced by asking a model, it cannot be verified by anything except another model, and README line 60 is then unenforceable.
- **VERIFY** Each analysis function has a test with a hand-computed expected value — arithmetic checked by assertion, not by the agent's reading. A test asserts every sample record carries a sample label. `git diff --exit-code src/cashflow/engine.py src/cashflow/models.py` is clean, proving rule 2 was honoured.
- **STOP WHEN** Every analysis function is covered and the 8 original tests still pass.
- **depends_on** `[L4]` · **category** `deep` · **role** `build` · **write_scope** `src/cashflow/analysis/**`, `src/demo/samples/**`, `tests/test_analysis.py` · **size** `L`

#### L14 — Orchestrate the fleet as a DAG
- **TASK** Define the expansion-decision run as an `omh_dag` graph: the CFO lead decomposes the Director's objective and dispatches specialist nodes via `delegate_task`. Keep the graph **flat** — `max_spawn_depth` is 1, so specialists are siblings under the lead and can never sub-delegate (§3.2). Respect `max_concurrent_children: 10`. Give each node `id`, `label`, `category`, `prompt`, `depends_on`, `write_scope` and `role`. Use `omh_delegate_route` to route reasoning-heavy nodes to a stronger category, clearing the route after dispatch.
- **DELIVERABLE** A DAG definition that runs the fleet end to end and settles every node.
- **SCOPE** Write: `fleet/expansion-dag.json` (or the installed plugin's format, per L0), `fleet/README.md`.
- **VERIFY** The judge is **the run directory on disk, not the orchestrator's own status report**: a script reads `.omh/runtime/runs/<run-id>/delegation.json` and asserts one real child dispatch per specialist node, and reads `events.jsonl` to confirm each node emitted tool calls. `omh_dag status` is recorded as corroboration, never as the sole judge — it is written by the agent being judged. A script asserts **spawn depth**, which is the nesting of `delegate_task` calls in `delegation.json`, never exceeds 1; this is *not* the length of a `depends_on` chain, which may legitimately be longer (L15's verify nodes depend on analysis nodes, and that is depth 1 with an ordering, not depth 2).
- **STOP WHEN** A full run settles with no node left `blocked`, the run directory contains one dispatch record per specialist, and the spawn-depth script exits 0. A node that exhausts its 2 repair cycles is escalated to the Director, never retried further.
- **depends_on** `[L0, L12, L13]` · **category** `ultrabrain` · **role** `build` · **write_scope** `fleet/**` · **size** `L`

#### L15 — Wire verification so unchecked conclusions cannot reach the Director
- **TASK** README line 60 requires the verification role to check important calculations and conclusions. Make this structural, not advisory: every analysis node gains a downstream `role: verify` node, and a recommendation whose verify node did not settle `accepted` must not reach the Director marked as verified. **Verification of numbers is a deterministic recomputation in code, not a model re-reading its own work.** The verify node calls an independent recomputation routine over the same L13 inputs and compares results exactly; the model's role is to decide what to check and to explain a mismatch, never to be the arithmetic itself. Respect the `repair` budget of 2 cycles per node — escalate beyond it rather than looping.
- **DELIVERABLE** Verification nodes covering every analysis node, with a hard rule blocking unverified conclusions.
- **SCOPE** Write: `fleet/**`, `skills/cfo/verification/**`, `tests/test_verification_gate.py`.
- **VERIFY** Fault injection against the **deterministic recomputation**, which makes the test repeatable: a script corrupts a figure in an analysis node's output and asserts the comparison fails and the recommendation is not marked verified. Because the recomputation is pure code (L13's determinism requirement), this test is not subject to model variance. A script asserts every analysis node id appears in some verify node's `depends_on`; a count mismatch exits 1. Run the fault injection across all analysis nodes, not one sample.
- **STOP WHEN** The fault-injection test passes and no analysis node lacks a verifier.
- **depends_on** `[L14]` · **category** `ultrabrain` · **role** `verify` · **write_scope** `fleet/**`, `skills/cfo/verification/**` · **size** `M`

#### L16 — Make the fleet's work inspectable
- **TASK** README rule 9 requires delegation, tool use, evidence, verification, decisions and execution results to be visible. Surface what `.omh/runtime/runs/<run-id>/` already records — `run.json`, `events.jsonl`, `routing.json`, `delegation.json`, `evidence/` — as something the Director and a judge can read during a live demonstration.
- **DELIVERABLE** An inspection view over a completed run.
- **SCOPE** Write: `fleet/inspect.py` and `tests/test_inspect.py`, plus `README.md` (C3). **Pick the standalone module, not a web route** — a new route would re-enter L8's hardened surface and need its own auth and escaping review; a read-only CLI that renders a completed run avoids that entirely. If the Director prefers it in the web UI, that is a scope change routed through L18, which already owns that surface.
- **VERIFY** A test runs the fleet, then asserts the view lists every delegated node, its tool calls, its evidence and its verification outcome, cross-checked **against the run directory on disk** rather than against anything the fleet reported about itself. A test asserts a node absent from `delegation.json` is absent from the view.
- **STOP WHEN** Every item required by rule 9 is visible and cross-checks against the run directory.
- **depends_on** `[L14, L15]` · **category** `deep` · **role** `build` · **write_scope** `fleet/inspect.py` or `src/cashflow/web/**`, `tests/test_inspect.py` · **size** `M`

---

### Phase 5 — The scenario and the Director's experience

#### L17 — The expansion-decision scenario end to end
- **TASK** Implement README's primary demonstration: the Director asks whether the business can afford to expand without creating a cash crisis; the lead receives it; financial, cash flow, receivables and payables specialists examine their areas; the risk specialist identifies pressure points; forecasting compares conservative, expected and optimistic scenarios; strategy evaluates the options; verification checks the calculations; the lead presents a consolidated recommendation and requests the Director's decision.
- **DELIVERABLE** A single command that runs the whole scenario and ends awaiting the Director's decision.
- **SCOPE** Write: `fleet/scenarios/expansion/**`, `tests/test_expansion_scenario.py`.
- **OUTPUT CONTRACT** The scenario must emit a **structured artefact** (JSON) alongside its prose: findings, trade-offs, assumptions, evidence ids, the three forecast scenarios, and each figure with the sample record id it came from. Asserting on model prose is not repeatable; asserting on this contract is. Define the schema in this lane.
- **VERIFY** A script validates the emitted artefact against the schema: all three forecast scenarios present, every claimed figure carrying a `source_id` that resolves to a real labelled sample record, every finding carrying evidence ids. A script asserts the run halts at the decision point and that **no workflow side effect exists** before it — checked against the L11 audit record, not against the run's own narration. These are run as a scripted integration check with live model calls, **not** as part of the `pytest tests/ -q` unit suite, which must stay deterministic and offline.
- **STOP WHEN** The artefact validates, the run stops at the decision point, and three consecutive runs produce artefacts that are **structurally identical and numerically identical** (prose will differ; figures must not, because they come from L13's deterministic code).
- **depends_on** `[L15, L16]` · **category** `ultrabrain` · **role** `build` · **write_scope** `fleet/scenarios/**`, `tests/test_expansion_scenario.py` · **size** `L`

#### L18 — The Director's review and approval experience
- **TASK** Extend the approval surface from one invoice to a CFO recommendation: findings, trade-offs, assumptions, evidence, verification outcomes, and approve/reject. On approval the Operations role carries out the permitted simulated workflow and records the outcome; on rejection nothing executes. Reuse the hardened surface from L8 — do not build a second, unprotected one.
- **DELIVERABLE** A Director-facing review and approval screen for the end-to-end CFO scenario.
- **SCOPE** Write: `src/cashflow/web/**`, `tests/test_director_review.py`.
- **VERIFY** A test asserts rejection executes nothing — no workflow side effect, asserted against the audit record from L11. A test asserts approval executes the permitted workflow and records it. A test asserts the screen displays each verification outcome from L15. The L8 security tests still pass against this new surface.
- **STOP WHEN** Those tests pass and a **named human reviewer (the Director)** completes one approval and one rejection by hand.
- **depends_on** `[L8, L11, L17]` · **category** `deep` · **role** `build` · **write_scope** `src/cashflow/web/**`, `tests/test_director_review.py` · **size** `L`

---

### Phase 6 — Submission

#### L19 — The repeatable demonstration
- **TASK** Produce a scripted run of the scenario that a judge can reproduce from a clean clone, with setup documented and its figures stable (L4 removed the date drift). **`DEMO.md` must state what the reproducer has to supply and what it costs**: a container or clean machine, a Hermes install at the version L0 recorded, the OMH plugin, and a model API key with enough credit for a ten-node run. A judge who cannot satisfy those cannot reproduce it, and the document must not imply otherwise.
- **DELIVERABLE** `DEMO.md` plus a runner script.
- **SCOPE** Write: `DEMO.md`, `scripts/demo.sh`, `README.md` (C3).
- **VERIFY** Run the documented steps in a **fresh clone in a clean container** and assert the full scenario completes — a clean-room reproduction is the judge, not a run in the development tree. Run it twice and diff the two structured artefacts from L17: **the figures and structure must be identical; the prose will not be, and the check must not require it to be.**
- **STOP WHEN** Two clean-room runs produce identical figures, and `python3 tests/check_readme_paths.py` exits 0 inside the clean clone.
- **depends_on** `[L18]` · **category** `deep` · **role** `verify` · **write_scope** `DEMO.md`, `scripts/demo.sh`, `README.md` · **size** `M`

#### L20 — The three-minute video · **DIRECTOR-PERFORMED**
- **WHO** The Director. Screen recording, narration and editing are not things a Hermes shell agent can do. The agent's part is to prepare the run and the shot list; the Director records, cuts and approves.
- **TASK** Record the demonstration: the Director's objective, the lead's delegation, specialists working, verification, the recommendation, the Director's decision, approved execution. Shoot against the **hardened** surface, after L8 — not before (risk R6).
- **DELIVERABLE** A video of three minutes or less.
- **SCOPE** Write: `artifacts/` (or wherever L2 established the artifacts live).
- **VERIFY** `ffprobe -v error -show_entries format=duration` returns `<= 180`. The Director confirms all seven beats are visible — a human judge, stated as such, because nothing else can judge a video's content. The figures on screen come from L17's structured artefact, so they are already machine-verified upstream; the Director checks only that the right artefact was filmed.
- **STOP WHEN** The Director accepts the cut.
- **depends_on** `[L19]` · **category** `quick` · **role** `build` · **write_scope** `artifacts/**`, `README.md` (C3) · **size** `S`

#### L21 — Final submission · **DIRECTOR-PERFORMED**
- **WHO** The Director. Submitting to an external championship portal requires credentials and acceptance of terms; an agent must not do it. The agent's part is the pre-submission audit; the Director submits.
- **TASK** Tick the README milestones that are now genuinely done, confirm no false claim has re-entered the repository, and submit.
- **DELIVERABLE** A submitted entry and a README whose checkboxes are all true.
- **SCOPE** Write: `README.md`.
- **VERIFY** A **milestone-evidence script** — written in this lane, not improvised — maps each checked `- [x]` box in `README.md` to either a file path that exists or a test id that passes, and exits 1 on any box with neither. This replaces the earlier "re-run the claims audit" wording, which was agent judgement with nothing behind it. Plus: `python3 tests/check_readme_paths.py` exits 0, `PYTHONPATH=src python3 -m pytest tests/ -q` passes, and the L2 command-block script still exits 0 (no false claim has crept back). The Director confirms submission.
- **STOP WHEN** Submitted, and the milestone-evidence script exits 0.
- **depends_on** `[L20]` · **category** `quick` · **role** `review` · **write_scope** `README.md`, `scripts/check_milestones.py` · **size** `XS`

---

## 8. Success criteria

One row per target-state difference from §2.2. These are the acceptance criteria, extended to the target state.

| Criterion | Task | Verification scenario |
|---|---|---|
| **D1** Fleet runs on real Hermes interfaces, none invented | L0, L12, L14 | `hermes skills list` names the ten roles; `.omh/runtime/runs/<run-id>/delegation.json` records real child dispatches |
| **D2** All ten README roles exist | L12 | `skill_view` returns each of the ten without error; schema test passes; Director confirms each against its README row |
| **D3** The lead plans, delegates and reconciles | L14 | A script reads `delegation.json` and `events.jsonl` **on disk** and asserts one real dispatch per specialist; `omh_dag status` corroborates but is never the sole judge |
| **D4** Cash, payables, risk, forecasting and strategy capabilities exist | L13 | Each analysis function has a test with a hand-computed expected value |
| **D5** Calculations and conclusions are independently checked | L13, L15 | Fault injection against a **deterministic recomputation** (not a model re-reading itself): a corrupted figure fails the comparison and the recommendation is not marked verified |
| **D6** The expansion scenario runs end to end | L17 | One command completes the scenario with every node accepted, halting at the Director's decision |
| **D7** The Director reviews and approves a CFO recommendation | L18 | Automated: rejection executes nothing, approval executes and records. Manual: the Director completes one of each |
| **D8** The approval gate cannot be bypassed | L6, L8 | An invoice constructed as `APPROVED` is rejected at ingest; CSRF-less and unauthenticated POSTs are refused; external scanner reports no high-severity finding |
| **D9** The audit record survives the process | L11 | Full lifecycle, restart, every transition still readable in order; append-only enforced |
| **D10** Agent work is inspectable | L16 | The inspection view cross-checks against the run directory on disk; a node absent from `delegation.json` is absent from the view |
| **D11** No false documentation claim remains | L1, L2 | Platform terms appear only under `NOT IMPLEMENTED`; quoted test names diff clean against real tests; duplicate file gone |
| **D12** The web surface is stable and tested | L7, L10 | Restart after a saved decision serves 200; no `@TOKEN@` in output; second approve returns 409; 20 concurrent requests leave receipt and status agreeing; coverage above 70% |
| **D13** Sample data is stable, correct and labelled | L4 | Identical figures across three frozen dates a year apart; `issue_date <= due_date`; `base_rate` is either read by code or absent |
| **D14** Every documented command runs as written | L3, L5 | Checker exits 0 and is collected by pytest; `--samples` honoured against a temp directory; flag tests pass |
| **D15** `RECONCILED` means paid | L9 | A 120,000 SAR invoice does not reconcile after 500; instalments summing to net do |
| **D16** A three-minute video exists | L20 | `ffprobe` duration `<= 180s`; Director confirms all seven beats visible |
| **D17** The submission is made | L21 | A milestone-evidence script maps every `- [x]` box to an existing file or a passing test id and exits 1 otherwise; Director submits |

### 8.1 Target-state coverage check

**Target-state differences: 17. `Success criteria` rows: 17. Unmapped: 0.**

Every difference in §2.2 has an owning task and a verification scenario. No difference is recorded as a Director-excluded non-goal at this time. Two differences — **D8** and **D15** — depend on DECISION-1 and DECISION-2 respectively; if the Director answers *no* to either, that row converts to a recorded non-goal with the Director's reason, and the corresponding README line must be amended so the repository stops claiming behaviour it does not have.

### 8.2 Goal beyond the request, raw material, and outside judges

Required because this plan describes code changes.

**The goal beyond the request.** What should be true once the ten roles exist is not that ten skills load, but that **a Director who does not read the code can trust a recommendation the fleet produced**. This plan aims at that outcome, not at the request as asked. Three lanes exist only because of it: L15 (verification is structural, so an unchecked conclusion cannot reach the Director), L16 (the Director can inspect what each agent actually did), and L11 (the record survives the session). An executor working at that level unattended needs access this plan therefore allocates: the run directories under `.omh/runtime/runs/`, the fault-injection harness in L15, and the clean-room reproduction environment in L19.

**The raw material.** Lanes start from primary artefacts, never from a digest: the failing command output and tracebacks recorded in §1.2 rather than their summaries; `.omh/runtime/runs/<run-id>/events.jsonl` rather than an agent's account of its own run; the installed CLI's own `--help` output rather than public documentation (§3.3); `git ls-files` rather than README's structure tree.

**Deliverable restated as verbs.** This work must *refuse* an unapproved payment, *escape* every rendered value, *recompute* every figure independently, *survive* a restart, and *reproduce* identically in a clean clone. Two of those verbs belong to other fields, and each is planned as a task rather than as a style instruction: **L8** has a security practitioner's task — run an external scanner and attach its report as evidence — and **L10** has a test engineer's task — pin current behaviour with `xfail(strict=True)` so defects flip to failures the moment they are fixed.

**Outside judges.** Every `VERIFY` above names one: a test, an exit code, a coverage gate, `ffprobe`, `bandit` plus a scripted black-box probe suite, a clean-room reproduction, the run directory on disk, a schema validator, or the Director as a named human reviewer.

An earlier draft of this plan claimed that **no** step rests on human judgement. That was false, and an independent review caught it. Three things here genuinely cannot be judged by a command, and they are named rather than dressed up:

1. **L1** — whether the rewritten `technical.md` still overclaims anywhere in its prose. A script can prove keyword placement; only a reader can prove the absence of a misleading sentence. **Judge: the Director.**
2. **L12** — whether each role skill's responsibility actually matches its README row. **Judge: the Director.**
3. **L20** — whether the video shows the seven beats. **Judge: the Director.**

Everything else is a command. Where a lane produces model output, the assertion is on a **structured artefact** (L17) or a **deterministic recomputation** (L13, L15), never on prose — because asserting on prose is not repeatable, and a model checking a model is not an outside judge at all.

**Recorded evidence gaps.** Three remain and are not flattened: the seven Hermes installation unknowns in §3.3, resolved by L0 before any Hermes code is written; the schedule feasibility in §6.1, which cannot be estimated without observed executor throughput; and the question of whether championship judges will accept skills-plus-DAG as a "fleet" (R4), which is a judgement about an external party that no command can settle.

---

## 9. Handoff

**Status: awaiting Director acceptance. No handoff is prepared and no execution path has been started.**

Nothing in this plan may be dispatched until the Director accepts it. Plan acceptance approves the plan's *content*, not its execution — starting the work is a separate, explicit go-ahead.

**Recording this plan.** Write this document to a file and record it with `omh hermes plan --record --plan-file <file> "CashFlowEngine AI — README target state"`, then mark acceptance with `omh hermes plan-accept <path>`. **Resolve the plan directory first**: the `ulw-plan` skill says `<repo>/.omh/plans/<slug>.md` while OMH's `ARCHITECTURE.md` says `.hermes/plans/` — L0 settles which applies to the installed version. Without `--plan-file`, the recorded file holds only a generated scaffold.

**Recommended follow-on path, for the Director's go-ahead — not started.**

`dag-ulw` fits this work. The accepted lanes already form a graph: 22 nodes with declared `depends_on`, largely disjoint `write_scope`s, work handed on through files, and separate verification nodes (L15, L19) rather than self-assessment. That is the shape `dag-ulw` is for, and it is the same primitive L14 uses for the CFO fleet itself — so the build and the product run on one mechanism.

Dispatch order once started, respecting the MUTEX lines in §7:

1. **L0 alone.** It resolves the ten evidence gaps every Hermes lane depends on, and it gates on the Hermes version.
2. **L3, L1, L10 in parallel** — disjoint scopes. L4 may start here too.
3. **L5** after L4 (both write `demo.py`), then **L2** after L1, L3, L4 and L5 (it documents what they decided).
4. **Phase 2 in strict order: L6 → L9 → L11**, once DECISION-1 and DECISION-2 are answered. **L7 → L8** runs alongside, since the web surface shares no file with the engine.
5. **L12 and L13 in parallel**, then **L14 → L15 → L16**.
6. **L17 → L18 → L19**, then the two Director-performed lanes **L20 → L21**.

**Three things the Director must do before anything runs:**

1. Accept or amend this plan.
2. Answer **DECISION-1** and **DECISION-2** (§5). L6 and L9 cannot start without them.
3. Choose **Path 1 or Path 2** on the deadline trade-off (§6.1). The planner did not cut scope and will not.
<!-- omh-reviewed-body-end:a18543f32a6b5da8de18b9edcc8a2d17 -->

## Execution Handoff

Use the selected Hermes workflow only after the plan is accepted and the user confirms the recommended follow-on path.

## Review Status

- Architect: `not_observed`
- Critic: `not_observed`

## Stop Condition

The plan is accepted or a reviewer requests concrete changes.
