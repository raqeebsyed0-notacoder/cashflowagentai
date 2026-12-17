# The expansion-decision fleet graph

This folder holds the expansion-decision run of the CFO fleet as a real DAG, the
deterministic recomputation every node and the verification node share, and the
scripts that judge a finished run from what is on disk.

Everything here is sample-only: every figure comes from the labelled sample
dataset at `src/demo/samples/financials/sample_company.json`, and no number in
this run is a real business figure.

## What the graph is

`expansion-dag.json` is the source of truth. Its shape:

- one lead (the CFO Lead) runs in the calling session and dispatches the nodes,
- eleven nodes are siblings under that lead, never children of children,
- `max_spawn_depth` is 1 and `max_concurrent_children` is 10,
- a node that exhausts its 2 repair cycles is escalated to the Director and is
  never retried again.

Every node carries `id`, `label`, `category`, `prompt`, `depends_on`,
`write_scope` and `role`. Dependency order is not spawning depth: a node may
wait on four upstream nodes and still be a direct child of the lead.

| node | role | depends on | what it produces |
| --- | --- | --- | --- |
| financial-analyst | build | none | margin and cost position |
| cash-flow-analyst | build | none | cash position and 30 day coverage |
| receivables | build | none | aging buckets and overdue share |
| payables | build | none | payables schedule with priority score |
| risk-analyst | build | cash-flow-analyst | five risk signals and pressure points |
| forecasting | build | cash-flow-analyst, payables | conservative, expected and optimistic close |
| financial-strategy | build | financial-analyst, cash-flow-analyst, risk-analyst, forecasting | three expansion options and one recommendation |
| verification-recompute | verify | every analysis node | independent recomputation and a mismatch list |
| verification-gate | verify | financial-strategy, verification-recompute | verified or blocked, with the reason |
| operations-plan | build | verification-gate | three permitted workflows, nothing executed |
| run-verification | verify | every producer | the four goal checks run by command, with a verdict |

Each node writes one file under `fleet/outbox/` and one handoff under the dag
run folder. The gate is the only node allowed to mark a recommendation as
verified, and it may do so only when the recomputation verdict is accepted and a
recommendation exists.

## Deterministic recomputation

`fleet/nodes/dump.py` is the only place a figure can come from:

```
PYTHONPATH=src python3 fleet/nodes/dump.py cash_position
PYTHONPATH=src python3 fleet/nodes/dump.py receivables
PYTHONPATH=src python3 fleet/nodes/dump.py payables
PYTHONPATH=src python3 fleet/nodes/dump.py margin
PYTHONPATH=src python3 fleet/nodes/dump.py risk
PYTHONPATH=src python3 fleet/nodes/dump.py forecast
```

It reads the labelled sample dataset and prints JSON with Decimal values as
strings and dates as ISO dates, so the output is stable across runs. A
specialist copies that JSON into its `figures` object; the verification node
recomputes with the same command and compares the objects exactly. No model is
in the arithmetic, which is what makes the comparison repeatable.

## Running the graph

1. Validate the graph:

   ```
   python3 fleet/validate_dag.py
   ```

   It prints `OK 11 nodes` and exits 0, or prints one `PROBLEM:` line per
   violation and exits 1. It refuses a cycle, a self edge, an unknown
   dependency, a missing node field, an unknown role or category, a prompt that
   misses any of the five markers, a prompt that names `delegate_task`, shared
   write scopes without a dependency edge, and a limit other than spawn depth 1,
   1 to 10 concurrent children and a repair budget of 2.

2. Define the run with the omh_dag tool and dispatch every task the tool offers
   with `delegate_task` unchanged. Nodes become ready as their dependencies are
   settled accepted.

3. Settle each node by reading its handoff and its outbox file, not its summary.
   A child that leaves a broken deliverable is settled failed and repaired, once
   per repair cycle.

4. Collect the run into a run directory, then judge it from disk:

   ```
   python3 fleet/collect_delegation.py --run-id expansion-20261217T0544Z --run expansion
   python3 fleet/verify_run.py .omh/runtime/runs/expansion-20261217T0544Z
   ```

## What the verifier reads, and why it is not self report

The judge is the run directory, never the orchestrator's own status line.

`collect_delegation.py` joins two platform written records:

- the Hermes session store (`state.db`, table `messages`): the lead's
  `delegate_task` tool calls, which carry each task goal and the
  `[dag:<run>/<node>]` marker,
- the OMH delegation ledger
  (`.omh/runtime/delegation/<lead-session>.json`, schema
  `delegation_ledger/v1`): the child session id, exit reason and per child tool
  counts for the same `call_id` and `task_index`.

It writes `run.json`, `delegation.json` and `events.jsonl` under
`.omh/runtime/runs/<run-id>/`. `delegation.json` carries one record per node:
node id, call id, task index, child session id, parent session id, role, spawn
depth, exit reason and tool call counts. `events.jsonl` carries one dispatch, one
tool call summary and one finish event per node. No prompt text and no model
output is copied into either file.

`verify_run.py` reads only those files plus the graph and checks:

- `one_dispatch_per_specialist`: every node in the graph has exactly one record,
  and no record names a node outside the graph,
- `real_child_session`: the child session id is present and differs from the
  parent session id,
- `tool_calls_present`: every node has at least one tool call in `events.jsonl`,
- `spawn_depth_flat`: no record has a spawn depth above 1,
- `events_cover_nodes`: every node has a dispatch and a finish event.

It prints `PASS` or `FAIL` per check and a final `RESULT PASS` or `RESULT FAIL`,
and exits 0 only when all five pass.

`omh_dag action=status` is recorded beside this as corroboration only. It is
written by the process being judged, so it never decides the verdict alone.

## What was measured on this machine

- The run `expansion` settled 11 of 11 nodes accepted with no node blocked and
  no node escalated. Run directory: `.omh/runtime/runs/expansion-20261217T0544Z`.
- Every one of the ten specialist figures was recomputed by the verification
  node and again by the lead with the same command: zero mismatches.
- Real spawn depth 1: fifteen distinct children were dispatched from this
  session across two runs, every one a leaf whose parent was the lead session.
- Concurrency is capped by the host, not by the graph. The graph declares 10
  concurrent children; this profile sets `delegation.max_concurrent_children: 2`
  and `max_spawn_depth: 1`, so the observed run dispatched two children at a
  time in five waves and stayed within the declared ceiling.

## Two findings about the installed surface

1. `delegation.json` is not written into a run directory by this Hermes version.
   Only the eval postmortem forensics module writes such a file, for a database
   copy, not for a live run. The run directory here is therefore produced by
   `collect_delegation.py` from the session store and the delegation ledger, and
   `run.json` names both sources so the join can be rechecked. `verify_run.py`
   rereads them only through the files it is given, so tampering with
   `delegation.json` is caught by its own checks (missing, duplicated, or depth
   raised records all fail).

2. An omh_dag run that declares goal `criteria` requires every `role: verify`
   node to attest every criterion with a `CRITERION` line, and refuses to accept
   a verify node while any criterion is `unobserved`. This graph has two verify
   nodes and a criterion that only a later node could observe, so the run is
   defined without omh criteria; the goal's checks live in `goal_checks` in the
   graph file and are enforced by the node prompts, the gate and
   `verify_run.py`. The first attempt was cancelled for this reason and is
   recorded in the evidence report for this lane.

## Limits worth stating

- The verifier proves dispatch shape, not judgement quality: it cannot tell
  whether an interpretation is wise, only that the figures under it were
  recomputed and that every specialist was really dispatched once.
- `operations-plan` is a build node with no verifier between it and the Director,
  so the first settle of the run left omh_dag reporting the goal `unverified`
  for exactly one reason: verification_misses:operations-plan. The run was then
  extended with one `role: verify` node, `run-verification`, that depends on
  every producer and checks the four goal outcomes by command. It settled
  accepted and omh_dag now reports the run verdict `verified`. Extending
  verification to a per analysis node seam is L15's work; this node is the
  end of run check, not a replacement for that.
- Two child outputs use wording nits that were recorded rather than hidden: one
  forecast bullet printed a dollar sign against a SAR dataset, and one risk
  bullet was delivered with an em dash, which the lead replaced with a plain
  hyphen. Figures were never touched by either fix.
