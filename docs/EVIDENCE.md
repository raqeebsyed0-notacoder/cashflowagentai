# EVIDENCE — Qafloor wave 1 (championship submission evidence)

Written: 2026-12-29, Asia/Riyadh. Repo: `work/qf-prod`, branch `qafloor-prod-2026-12-29`,
commit `c293e9f` (`docs: production audit with honest verdict and rollback drill record`).
This file records what was actually run or read on that commit. Anything not run or not
read is marked **not measured yet** or **not observed**. No figure in this file is a
guess presented as a result.

Status of the wave-1 scope at this commit: the judge front door, invite/password sign-up,
session hardening, the named approver, the import path, legal pages and the ops safety
items are owned by other nodes in this run. This document records the code state and the
measurements I could make myself; it does not claim those features are live.

---

## 1. Test counts

### 1.1 Full suite — measured in this session

Command (from the repository root, with the pinned runtime dependencies):

```bash
PYTHONPATH=src /path/to/venv/bin/python -m pytest tests -q
```

Result on commit `c293e9f`:

| Item | Value |
|---|---|
| Passed | 425 |
| Skipped | 2 |
| Failed | 0 |
| Duration | 169.76 s (0:02:49) |
| Exit code | 0 |

Environment note: the system `python3` on this machine had `mcp 1.30.0` (the repo pins
`mcp==2.4.1`) and no `pytest`, so the first full run stopped at 24 collection errors
(`ModuleNotFoundError: No module named 'mcp.server.mcpserver'`). Installing the pinned
`requirements.txt` into a scratch virtualenv and rerunning produced the 425/2 result above.
That environment failure and its fix are recorded in section 5.

The suite covers the platform and workflow tests (`tests/test_*.py`, including tenancy,
import/notify, audit, verification gate, portal, tenant dashboard, expansion scenario and
inspect tests). It is a platform/infrastructure suite; it does not measure agent task
accuracy, time per task or cost per task (sections 2–4).

### 1.2 Other recorded counts in this repository (older commits — not re-run here)

| Commit / source | Recorded result | Why it is not the headline number |
|---|---|---|
| `97c09a9` — `docs/PRODUCTION_AUDIT.md` | 453 passed, 2 skipped, 0 failed, 171 s | earlier commit; current tree is `c293e9f` |
| `fa0e4e7` — `docs/PRODUCTION.md` | 264 passed, 2 skipped, 3 failed | much older commit; the 3 failures were pre-existing and later fixed |
| `13a2e64` — `README.md` status line | 228 passed, 2 skipped | oldest recorded line |

Counts change when test files are added or removed. The only count this document stands
behind is section 1.1, measured on `c293e9f`. The verify node must re-run the suite on the
final code and replace this number if it differs.

### 1.3 Recorded demo run (not re-run in this session)

From `README.md` (recorded run `inspect-20261217T0644Z`, 17-node graph):

- 17 of 17 dispatches mapped to real child sessions at spawn depth 1; 17 routes recorded;
  17 artefacts present; nine verification verdicts; four checks C1–C4 all passing; no
  blocked node; three workflows prepared and none executed.
- 1,059,762 input tokens, 256,463 output tokens, 0.107467 USD estimated cost (README figure; document claim, not re-verified 2026-12-29).
- 73 figures reproduced exactly by an independent recomputation; three consecutive runs
  write byte-identical artefacts and transcripts.

I did not re-run the demo here: it needs live model calls and a configured Hermes profile,
and it was outside what I was asked to execute.

### 1.4 Load test recorded (not re-run here)

`docs/PRODUCTION.md`: a 15-tenant concurrent load test, isolation pass, 0 errors. That is a
recorded result from an earlier session, not a measurement I repeated.

---

## 2. Accuracy

**Agent task accuracy: not measured yet.**

There is no end-to-end agent task run with a fixed set of standard and challenging cases
on this commit. The green suite proves the code, the tenancy boundaries and the guards; it
is not evidence that the agent gets a real task right. No accuracy percentage, sample size
or pass rate is reported here because none exists.

What is measured, and what it does and does not show:

- Arithmetic fidelity on the recorded 17-node run: six analysis areas recomputed with zero
  mismatches, nine verification verdicts, five crossings `PASS`, gate `verified` true for
  `revenue-expansion`, one reporting dispatch, 73 figures reproduced by an independent
  recomputation (`README.md`). This shows the arithmetic and the verification wiring, not
  the quality of a model's judgement on a task.
- Platform tests: 425 passed, 2 skipped (section 1.1).

To produce a real number: 20–30 standard and challenging cases, expected versus actual,
sample size stated, failures and fixes listed, retests recorded. The readiness plan sets
that run for 30 Dec 2026 (owner Techie). It had not been run at the time of this writing.

---

## 3. Cost per task

**Cost per completed agent task: not measured yet.**

No task in the current demo is executed to completion. The recorded run prepares three
workflows and executes none; the decision point is the Director's approval, and nothing
moves. There is therefore no completed task to cost.

What is measured:

- README figure for a 17-node fleet run, **document claim, not re-verified** (the run directory was absent on the 2026-12-29 forensic read): **0.107467 USD** estimated total cost, 1,059,762 input tokens
  and 256,463 output tokens (`README.md`, from the run's `cost.json`). This is the cost of
  one fleet run with a lead and seventeen children, including model usage. It is **not** a
  cost per task and must not be divided by seventeen to claim a per-task price.
- The scenario half is pure Python and costs nothing; `./scripts/demo.sh --check` dispatches
  nothing and costs nothing.
- One-time inference: no cost figure was obtained for this session's work.

To produce a real number: run one completed task (trigger → decision → approval → simulated
execution), record model, hosting and tool cost plus retries, and report it with the task
count and the retry count.

---

## 4. Time per task

**Time per completed agent task: not measured yet.**

No task timing is recorded. Measured instead:

- Full test suite: 169.76 s for 425 passed + 2 skipped (section 1.1).
- Build/cold start: 80–120 s (`docs/ROLLBACK.md`; recorded, not re-measured here).
- No per-task wall clock, no before/after manual time, no human-in-the-loop wait time.

To produce a real number: time one task with the agent and the same task done manually by
the Director, with the number of steps and any approval wait stated.

---

## 5. One failure and fix

**Failure:** the full suite would not run at all on this machine.

- Symptom: 24 collection errors, exit before any test ran. Cause: system `python3` had
  `mcp 1.30.0`, while `requirements.txt` pins `mcp==2.4.1`, and had no `pytest`.
  Error: `ModuleNotFoundError: No module named 'mcp.server.mcpserver'`.
- Fix: created a scratch virtualenv, installed the pinned `requirements.txt` into it, and
  ran the suite with that interpreter and `PYTHONPATH=src`. No repository file was changed
  and no dependency was downgraded in the system environment.
- Retest: `425 passed, 2 skipped` in 169.76 s, exit 0 (section 1.1).
- Why it matters to the jury: a suite that cannot start is not a suite. The fix is a clean
  environment, not a skipped test, and it is reproducible from `requirements.txt`.

Separate product failure recorded elsewhere, not fixed by this work: the backup restore drill
reports `ok=false` when `data/audit.jsonl` is absent, even though the restore itself succeeds
and both tenants can log in after it (`docs/research/ops-reliability.md`). That is a real
product gap and belongs to the ops-safety owner.

For history, `docs/PRODUCTION_AUDIT.md` records an earlier CI failure: the first CI run failed
because a shallow clone broke a `git show` test, and it was fixed in `.github/workflows/ci.yml`;
three later runs (52529603869, 52530353517, 52531844052) succeeded.

---

## 6. Judge test access — steps

What exists at commit `c293e9f` on the live host
`https://web--qafloor-beta-portal--7kbbg2g652k6.code.run` (Northflank, per
`docs/PRODUCTION_AUDIT.md`):

| Route | Access | What a judge sees |
|---|---|---|
| `GET /` | redirect to `/room` | no public branded front door at this commit |
| `GET /demo` | public, no login | sample-data read-only room; nothing can approve, send or change anything |
| `GET /room` | 401 without a session; 200 with a director session | director approval room over the prepared pack |
| `GET /health` | 200 `ok` | liveness only (it does not open the tenant DB or audit trail) |
| `GET /terms`, `GET /privacy` | **not present at this commit** | owned by the judge-frontdoor/legal nodes; confirm before submitting |

Steps for a judge, in order:

1. Open the live URL. Confirm the page loads with HTTP 200 and the sample-data caveat is
   visible.
2. Open `/demo` (no login). Run the read-only walk-through; nothing is sent, approved or
   changed.
3. For the approval flow, sign in at `/login` with the per-instance director credential
   (issued to the judge instance, not a public password). Only the Director may approve;
   a second send after an approval is refused.
4. Confirm `/health` answers 200 while the tenant DB and audit trail are up; treat a 200 as
   liveness only, not readiness (it does not probe the DB).
5. Confirm the same URL from a private window with the same credentials, so a judge is not
   dependent on a seeded browser session.

Commands used to check the live host earlier (recorded in `docs/PRODUCTION_AUDIT.md`, not
re-run here):

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/
curl -s -o /dev/null -w "%{http_code}\n" https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/room
```

Observed at that audit: `/` → 302 `/room`; `/room` → 401 without a session; unauth
`/room`, `/portal`, `/chat` → 401. The front door and `/terms` / `/privacy` were **not**
present at this commit, so the link to send a judge is `/demo` until the front-door node
lands and that page is re-checked.

Judge access limits, to be stated to judges verbatim: sample data only; simulated sending,
no money moves; one shared director credential per judge instance; unsigned state that a
writer could forge; approval hash binds content, not identity; no uptime monitor; `/health`
is liveness only.

---

## 7. Disclosed limits

1. Sample data only; no real company, bank or payment data; simulated send; no money moves.
2. One shared director credential per judge instance; the credential is not per-person and
   the audit trail binds content, not identity.
3. The MCP approval state file is director territory and unsigned; a writer can forge it.
   The portal approval gate is authenticated and CSRF-protected, but approval here must not
   be described as tamper proof.
4. `/health` is a readiness probe: it opens the tenant DB, checks the audit
   file is present and requires the expiry sweep to be running with a fresh
   tick, returning 503 and naming the missing component when one fails. A
   healthy instance returns 200 "ok". The sweep logs its start and a summary
   per tick and records the last tick error.
5. No uptime monitor or alert channel is configured; a failure is found only when someone looks.
6. Dashboard assets are served under /static/qafloor-dashboard/v<build>/<asset>
   with immutable caching and a sha256 ETag; the unversioned URL returns the
   same bytes with no-store, so a deploy reaches returning clients. An old
   build URL still serves the old bytes but is not pinned.
7. SQLite is the only live store; there is no migration runner, and `db/schema_postgres.sql`
   is an unapplied design sketch. No point-in-time recovery.
8. Requirements are not fully pinned: `pytest>=8.0` is unpinned in runtime requirements,
   there is no lockfile, and no `pip-audit` report is filed in the repository at this commit.
9. Backup restore reports `ok=false` when `data/audit.jsonl` is absent; the restore itself
   succeeds. No live-data restore rehearsal is recorded.
10. No user interviews, survey, pilot or willingness-to-pay evidence was found; demand is
    asserted, not validated.
11. Agent accuracy, time per task and cost per task are not measured (sections 2–4).
12. The championship brief gives the deadline as a date only (4 January 2027) with no time
    or timezone; a portal may add one. Portal instructions outrank the PDF on technical and
    eligibility points.
13. This document was written before the wave-1 front-door, auth, approver, import and legal
    nodes were finished; their live behaviour is not claimed here.

---

## 8. What I did and did not check

Checked: repository state and commit; the full suite with pinned dependencies (425 passed,
2 skipped); the recorded counts and figures in `README.md`, `DEMO.md`, `PRODUCTION.md`,
`docs/PRODUCTION_AUDIT.md` and `docs/research/*.md`; the route table in the web app.

Not checked: the live host in this session (no curl run here); the demo run (needs model
calls); any wave-1 feature owned by another node; user interviews or willingness to pay;
`pip-audit`; the backup drill on live data. No code was changed by this document; the 2026-12-29 P8 changes are recorded in section 9.

---

## 9. P8 readiness, asset cache-busting and data paths (2026-12-29, phobia)

Changed in commits 812d5b8, bc2ddd7 and 7b1d0b1 on qafloor-prod-2026-12-29:

- `/health` is the platform liveness probe: it always answers 200 while the
  process answers, with body `ok` when every component is ready and
  `degraded: <component> <reason>` when one is not, so a failing component
  never takes the whole site offline. `/ready` is the readiness probe: 200
  `ok` when the tenant DB, audit file and expiry sweep all pass, 503 naming
  the failing component(s) (`tenant_db missing`, `audit missing`,
  `sweep stopped`, `sweep stale`, `sweep last_tick_error`) otherwise. The
  sweep logs its start and a summary line per tick and records the last tick
  error.
- Dashboard assets are served under `/static/qafloor-dashboard/v<build>/<asset>`
  with `Cache-Control: public, max-age=31536000, immutable` and an ETag equal
  to the sha256 of the bytes; a repeat with that ETag is 304 with an empty
  body, and a wrong ETag is 200 with the full body. The unversioned URL serves
  the same bytes with `no-store`, so a deploy reaches returning clients, and a
  stale version URL is not pinned.
- Review decisions and the workflow outbox default to `<data root>/
  review-decisions.json` and `<data root>/outbox`. The resolver tries `/data`
  (live host), then `/app/data` (compose image), and falls back to the
  repository `data/` when neither volume is writable. `deploy/env.example`
  documents `QAFLOOR_DATA_DIR`, `CASHFLOW_REVIEW_STORE`,
  `CASHFLOW_REVIEW_OUTBOX` and `QAFLOOR_OUTBOX_FILE`.
- Evidence: `tests/test_health.py` (10 tests: 200 ok; 503 for each missing or
  stopped component; no tenant data in the body; HEAD mirrors GET; the report
  lists every failed component; `prepare_storage` creates the files),
  `tests/test_config_paths.py` (4 tests) and the updated dashboard tests
  (`tests/test_dashboard_perf.py`, `tests/test_dashboard_render.py`). Live
  check on a scratch instance on port 8141: `/health` 200 "ok" with the DB and
  audit present; with the DB renamed, 503 "tenant_db missing"; with the audit
  renamed, 503 "audit missing"; versioned fonts.css immutable with an ETag;
  unversioned fonts.css 200 no-store; stale v000.../fonts.css 200 no-store.

Not checked: the live production host in this session (no curl against it); the
live `/data` path (this container is not root, so the fallback to the repo
`data/` was exercised); whether a live restart carries the new build.