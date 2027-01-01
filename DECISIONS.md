# Qafloor finish 2027-01-01, lane A-2 decisions (template build close out)

Base: `1ed063658af04173487cb93948d89576ccafac3a`, the `qf-finish-20270101` commit lane A branched from. The lane A commits are 0c84031, c871619, 3b5524d, e5a47e2, f6b53d2, 956617f, 1f977ab, 2632980 and c9655fe. The merge into `qf-finish-20270101` is `bd5811626ed2b21ef13e41e8ebffd8e1490c99ee`, which is HEAD at close. Nothing pushed, nothing deployed. No `src/cashflow/web/app.py` change. No vault commit or pull. No secret appears in this file, CHAIN-PROOF.json, the logs or the card.

## What lane A is

The five-agent template in `qa-sandbox-template`, built into a temporary HERMES_HOME at run time: Lead, Cash, Invoices, Forecast and Controller. Each profile gets its own SOUL.md, two role skills from `skills/cfo`, one shared AGENTS.md and one config that fixes its place in the chain. The chain is fixed in code: Lead plans, Cash/Invoices/Forecast run side by side, Controller checks every figure, then Lead composes the answer. An answer without a Controller pass is blocked.

## Decisions

1. Base and delivery. Lane A was built on branch `qf-lane-a-1a` from `1ed0636`, then merged into `qf-finish-20270101` as `bd58116`. The merge brings the five-agent template, the lead config, the shared AGENTS.md, the four tool lists, the two fixes and `test_chain.py`. The worktree is clean at that merge and nothing is pushed or deployed.

2. The one shared AGENTS.md is generated from `TEAM-RULES.md` at build time, not written by a worker. `build_team.py` reads `qa-sandbox-template/TEAM-RULES.md` and writes `home/AGENTS.md` at the home level, mode 0640, and pins its sha256 in `team-manifest.json`; `verify` refuses if the file changed after the build. The founder's 2027-01-02 order put the single AGENTS.md in the folder the run starts from, not inside the profiles, so all five receive it. This also satisfies lane B's decision 4, which required the founder to write AGENTS.md or point the build at the rules file: the build now points at TEAM-RULES.md, so no worker wrote a founder instruction file.

3. The Lead config carries the exact keys the founder ordered on 2027-01-02: `plugins.enabled: ["advanced-delegation"]`, `delegation.backend: profile_routes` with cash, invoices, forecast and controller under `backends.profile_routes.profiles` and default cash, `max_concurrent_children: 4`, `oneshot_max_children: 20`, `max_spawn_depth: 1`, and `gateway.multiplex_profiles: true`. The built Lead config is read-only after the build (0444) and the route allowlist is pinned in `team-manifest.json`, so a profile cannot be added without a rebuild.

4. The four specialists carry `tools: ["read_file", "write_file", "skill_view"]` and `disabled_toolsets: ["delegation"]`; the Lead carries no `agent.tools` key and keeps delegation. `terminal` is deliberately absent from the specialist allowlist even though it is in the runtime toolsets: the manifest declares it forbidden, and listing it as allowed would make the record contradict itself. The runtime `FORBIDDEN_TOOLS` and the manifest's forbidden list are authoritative.

5. The Controller checks in both directions. Every figure an agent claims must exist in the recomputed tool output and match exactly, and every figure the tool output produces must be claimed by that agent, so the recompute cannot smuggle in a number the work never mentioned. The match is exact, no tolerance. A mismatch names the agent, the figure, the claimed value and the recomputed value.

6. A failed check goes back to the first failed specialist once. If it still fails, the Lead says what is uncertain and passes no number to the screen. The retry count and the step trail are preserved on the delivered answer, so the screen can show that a retry happened.

7. A small question may use one specialist instead of all three, but it never skips the Controller. It still requires at least one specialist, still blocks when the Controller rejects, and still composes the answer from figures only.

8. The answer is composed from figures only, never from a specialist's summary prose. A summary may claim a number the Controller has not verified, so the composer reads the verified figures and nothing else.

9. The Controller pass binds both the answer hash and the figures hash. `release()` blocks when there is no pass, when the pass is stale, when it covers different figures, or when it belongs to another answer. The gate is in code, not in a prompt.

10. `chain.py` keeps `retries` and `steps` on a successful delivery. An earlier build dropped them, so a corrected answer could look like a first attempt with no history. The fix is in `_finish` and `release`, and the test suite covers it.

11. `build_team.py verify` builds into a fresh empty home, runs the full check, prints `check: PASS` and exits 0 only when every assertion passes. It refuses a non-empty home, defaults the base URL and plugin source, and accepts an existing empty home. Negative controls run in the same turn: a tampered cash tool allowlist exits 1 naming the profile and both lists, and a verify into a non-empty home exits 1 naming the path.

12. Lane A changes no application code and no sandbox API. The template, its chain, its build tool and its tests are the deliverable. Lane B owns `src/cashflow/web/sandbox.py` and its three director routes; lane A does not touch them.

13. The proof suite is `tests/qa_sandbox/test_chain.py`, 38 tests in the merged tree. It runs in a temporary HERMES_HOME, never the live `/home/euphoria/euphoria-v2/.hermes`, with free models only and no secrets. The lane A-1b record says 33; the merged tree carries 38 because `1f977ab` added 198 lines including five more tests before the merge. This proof is of the merged tree at `bd58116` and the live run in this turn is 38 passed, exit 0.

## Measured by the live run, this turn

```
cd /home/euphoria/euphoria-v2/work/product/Qafloor/app-worktrees/qf-finish-20270101
/home/euphoria/euphoria-v2/.venv/bin/pytest -q -p no:warnings -p no:cacheprovider tests/qa_sandbox/test_chain.py
38 passed in 0.18s
EXIT_CODE=0
```

Raw output: `/home/euphoria/euphoria-v2/work/ops/qafloor-finish-2027-01-01/evidence/lane-a/pytest-lane-a-2.txt`. CHAIN-PROOF.json records the same run: 38 passed, 0 failed, exit 0, with the coverage groups and the test names behind them.

## Not done here

No push, no deploy, no app.py change, no vault commit or pull. The build is proven into a temporary HERMES_HOME, not inside a live Northflank sandbox and not against a real customer's Qafloor tools; the chain tests use a stub model and a stub recompute. That is the template's contract, not a claim about a customer run.

# Qafloor finish 2027-01-01, lane B decisions

Base: `qf-finish-20270101` at `1ed0636`, cut from the app repo main line plus the local FP commits. Nothing pushed, nothing deployed.

## What lane B adds
- `src/cashflow/web/sandbox.py`: the Northflank lifecycle for project `qafloor-sandboxes` only. One sandbox, one service, one ReadWriteOnce nvme volume, no published port, localhost-only inside. The pinned Hermes digest is the one the spike proved. The lane A template is loaded from `qa-sandbox-template/` and its allow-list is enforced before any create.
- `src/cashflow/web/app.py`: three director-only JSON routes, `/api/sandbox/status`, `/api/sandbox/create`, `/api/sandbox/wipe`. The hire flow (lane F) calls them; this card owns the file.
- `tests/qa_sandbox/test_sandbox.py`: 17 tests with a fake Northflank client. No real API call in unit tests.
- `scripts/qf_sandbox_evidence.py`: the real run. Two test copies, create, pause, prove, resume, prove, list, wipe, prove 404, project back to 0 services and 0 volumes.

## Decisions
1. The API body is the shape the spike proved: `POST /projects/{project}/volumes` with `spec.storageClassName=nvme`, `storageSize` in MB, `accessMode=ReadWriteOnce`, and `POST /projects/{project}/services/deployment`. The template is not a top-level API key; it is the manager record and the create options, so the platform does not reject unknown fields.
2. The cap counts sandboxes (services), not services plus volumes. The card says at most 12 sandboxes. Each sandbox carries one volume.
3. The wipe gate is in `SandboxManager.wipe`: a live hire is refused, a missing end date is refused, and only `is_demo` or an ended date proceeds. The app data wiper calls the tenant store's own expiry, which writes the deletion receipt.
4. The shared rules file is `qa-sandbox-template/SANDBOX-RULES.md`. `AGENTS.md` is a protected founder instruction file and was not written by a worker. Lane A must either have the founder write it in a live turn or point `build_team.py` at `SANDBOX-RULES.md`. Until then the template build refuses rather than invent a file.
5. The evidence run uses `sleep infinity` as the container command, the shape the spike proved reaches ready. The template travels in the manager record and the create options. The real team boot inside the sandbox is lane A/F; this card proves the lifecycle, the isolation and the wipe, not the agent boot.

## Measured by the real run (2027-01-01T19:18Z)
Create A birth 24.868 s (wall 25.195), B 19.928 s (20.225), pause 0.686 s, resume 8.235 s, list 2/2, wipe A receipt rcpt_606c4393beb84fd1 with service and volume 404, wipe B receipt rcpt_57f464d564b74e96 with 404/404, after wipe 0/0. Two test copies only; no customer hire. 1 GB reached ready and completed the cycle twice, so 1 GB is the choice for the lifecycle; 2 GB was not used. The agent team boot inside the sandbox is lane A/F and is not proven by this run. Raw output and the wipe proof are in work/ops/qafloor-finish-2027-01-01/evidence/lane-b/.

## Not done here
- The judge login flow and the 24-hour reaper are in the manager (`reserve`, `reap`) but the website screen that calls them is lane F.
- No push, no deploy, no Northflank change outside `qafloor-sandboxes`.