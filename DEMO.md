# DEMO: what a judge sees, and the fleet reproducer

## What a judge sees in the product demo

The product demo is the sandbox team and the portal, not the reproducer below.

- The landing page shows the team working on a cash question and the answer arriving.
- A buyer picks a plan, signs up, and the sandbox opens with the five agents appearing one by one.
- Any file up to 20 MB, up to 20,000 rows and 200,000 cells can be uploaded. The team reads it, says what it understood, and the owner confirms it before it is used. Anything over those caps, or unreadable, is refused plainly before it is read.
- The question "Can this business expand without a cash crisis?" runs the chain: the Lead gives work, Cash, Invoices and Forecast work side by side, the Controller checks every number, and the answer goes back up.
- The answer carries three choices, one advice, and where each number came from.
- Approve is the only way to carry out work, and it is a simulation, labelled as one.

What is not true yet: no Qafloor tool is attached to the five agents, and the five tools the repo MCP server exposes are sample-data only. A live agent cannot read a number from a customer book today, so the 20 recorded cases are 0 of 20. See README.md and the lane I-2 evidence under `work/ops/qafloor-finish-2027-01-01/evidence/lane-i2/`. The pages that do render are the sample-data `/demo` page and `/demo/chain`; both are labelled sample.

## The fleet expansion reproducer

One command runs the CFO fleet on the Director's expansion question, records everything it did to disk, recomputes every figure in code, stops at the Director's decision and prints the review link. Run it twice and the figures are the same, because no model produces a number: the specialists carry prose and the arithmetic comes from `src/cashflow/verification.py` and `fleet/scenarios/expansion/recompute.py`.

The demo does not script the answer. A real Hermes session is the CFO lead: it defines `fleet/expansion-dag.json` with `omh_dag`, dispatches each specialist with `delegate_task`, settles every node from its own output file, and the scenario code then answers the question from what the run recorded.

## The command

```bash
./scripts/demo.sh                       # run the fleet, keep the run, print the link
./scripts/demo.sh --run-id my-demo      # name the run directory
./scripts/demo.sh --serve               # also serve the review screen on port 8123
./scripts/demo.sh --check               # preflight only, dispatch nothing
./scripts/demo.sh --compare demo-a demo-b
```

`--compare` reads two recorded runs and asserts that their figures and their
structure match. Prose is not compared, because a language model writes it and
it is allowed to differ between runs.

## What the reproducer must supply

The plan asks a judge to reproduce this from a clean clone, so the list is
explicit. A machine without these cannot run the demo, and this document does
not pretend otherwise.

| Item | Why | Check |
|---|---|---|
| a clean clone of this repository, or the same checkout at a clean commit | the demo writes run records under `.omh/` and `fleet/scenarios/expansion/out/`, never into tracked files | `git status` is clean before the run |
| Python 3.11 or newer with `requirements.txt` and `requirements-dev.txt` installed | the scenario, the schema check and the collector are Python | `python3 -c "import jsonschema, yaml"` |
| Hermes Agent, at a version at or above the one `docs/hermes-surface.md` records (1.0.0, measured here on 1.0.5) | the lead and the specialists are real Hermes sessions and real `delegate_task` children | `hermes --version` |
| the OMH plugin, installed and registered with Hermes | `omh_dag` keeps the graph and hands out the dispatch calls | `omh status --json` answers |
| a working model provider with credit for one lead session plus one child per graph node (17 children, at most 2 in flight on the measured profile) | every node is a live model call; there is no offline answer path | a test one-shot run answers |
| `delegation.oneshot_max_children` at 0 or at least 17 in the profile the demo runs under | a headless (`hermes -z`) session is a one-shot session, and Hermes caps how many children one may spawn (default 2) | `scripts/demo.sh --check` |

Cost: the measured runs on this machine used the free delegation pool for the
17 children and the profile's main model for the lead. The run record carries
the measured tokens and cost in `.omh/runtime/runs/<run-id>/cost.json`, so a
judge can read the cost of a run instead of trusting an estimate here. The
scenario half is pure Python and costs nothing.

A container or a clean machine is enough: the demo needs no external service,
no database server and no network beyond the model provider.

## What a run writes

| Path | What it holds |
|---|---|
| `.omh/runtime/runs/<run-id>/` | the collected run: `run.json`, `delegation.json` (one record per dispatched node), `events.jsonl`, `routing.json`, `cost.json`, `evidence/` with each node output and its sha256, plus the scenario transcript and validation copied in at the end |
| `.omh/runtime/demo/<run-id>/` | the demo record: the lead transcript (`lead.log`), the collector and verifier output, the node outcomes (`nodes.txt`), the gate verdict (`gate.txt`), the run's own audit trail (`audit.jsonl`) and `run.json` naming the ledger, the leader session, the artefact and the review link |
| `fleet/scenarios/expansion/out/<run-id>/` | the decision: `artefact.json`, `transcript.txt`, `validation.txt` |
| the OMH home, `runtime/dag/<session>/expansion.json` | the graph as the lead defined it, with every node's settle outcome |

Each run also keeps its own audit trail at `.omh/runtime/demo/<run-id>/audit.jsonl`,
set through `CASHFLOW_AUDIT_FILE` for the whole run. The decision point check
asserts that no workflow ran before the Director decided, and it must read this
run's trail only: a shared trail would carry the decisions of earlier runs and
of an earlier review test, and the check would then fail on a run that executed
nothing. The review screen started by `--serve` inherits the same variable, so
an approval taken while the demo is serving lands in that run's trail too.

## What the command checks, and what it refuses

The command is a guard, not a wrapper that hides failures:

1. the graph validates (`python3 fleet/validate_dag.py`),
2. the README path check passes (`python3 tests/check_readme_paths.py`),
3. the delegation budget can hold the graph, or it stops before spending,
4. the lead really dispatched children: a run with no delegation ledger fails,
5. `fleet/verify_run.py` finds one dispatch per graph node, real child sessions
   and flat spawn depth,
6. the scenario runs its nine checks, including the independent recomputation of
   every figure and the audit trail comparison,
7. `fleet/demo_gate.py` refuses the run when any node was not settled accepted,
   when a child did not complete, when a node output or a transcript is missing,
   or when the scenario's own validation is not `RESULT PASS`,
8. no commit moved while the demo ran: a child that commits fails the run.

## Running it twice, and reading the comparison

Each demo run gives its graph its own name (`expansion-<run-id>`), so two runs
on the same machine never share dispatch markers in the Hermes session store.
That is what makes the second run collectable at all: the collector would
otherwise see the first run's dispatches as unresolved.


```bash
./scripts/demo.sh --run-id demo-a
./scripts/demo.sh --run-id demo-b
./scripts/demo.sh --compare demo-a demo-b
```

The comparison prints the figures it compared, the forecast numbers, every
verification verdict and the structure paths, then `RESULT PASS` only when the
figures and the structure are identical. The evidence is the two recorded runs
themselves: keep both run directories, keep the comparison output beside them,
and state the command that produced it. A run that did not finish leaves its
`lead.log` and nothing to compare, and `--compare` says which run has no
artefact instead of inventing a result.

## The review link

The command prints the link to the Director's review screen:

```text
http://127.0.0.1:8123/review/expansion-director
```

`--serve` starts `src/cashflow/web/app.py` and waits for it, and the link is also
written to the demo record. The screen reads the newest artefact under
`fleet/scenarios/expansion/out/`, so after a demo run it shows that run's
decision. Sign in with the Director credential before opening the review route.

## Limits worth stating

- The demo needs live model calls. Two runs of the same graph produce the same
  figures because the arithmetic is code, not because the prose is the same.
- The `fleet/outbox/*.json` node outputs are tracked files and a run overwrites
  them with equivalent content. The run's own copies live under
  `.omh/runtime/runs/<run-id>/evidence/`, which is what the scenario reads.
- The clean-room reproduction is a judge action: run the four commands above in
  a fresh clone in a clean container, not in this development tree. The demo
  command is written so that nothing it needs lives outside the clone and the
  environment listed above.
- A blocked node is reported and settled blocked; the command then fails at the
  collector or the scenario rather than printing a decision the run did not
  support.
- A node that fails its own check once is repaired by the lead and settled
  again; a node that fails twice ends the run, and the command reports it
  instead of collecting a run the graph cannot explain.
