# The expansion decision scenario

This folder is the primary demonstration of the repository: one Director
question, answered end to end by the recorded CFO fleet, with every number
recomputed in code and the decision left open until he answers.

## The question

`question.json` holds it:

> Can we afford to open a second branch in Riyadh this quarter without creating
> a cash crisis?

The same file states the plan the lead follows (six analysis areas, one fleet
node each), the verification line (the six per area verify nodes) and the
reporting line (`financial-strategy`, `verification-recompute`,
`verification-gate`, `operations-plan`). `verify_scenario.py` checks that the
recorded run matches all three, so the wiring is verified rather than asserted.

## The sample data

`sample/expansion_request.json` carries the expansion plan as labelled sample
records. Nothing here is a real company.

| Record | What it holds | Amount |
|---|---|---|
| EXP-001 | one off fit out and launch spend | 180000.00 SAR |
| EXP-002 | monthly incremental total cost from month one | 40000.00 SAR |
| EXP-003 | monthly revenue once the branch is at full ramp | 90000.00 SAR |
| EXP-004 | months of revenue ramp before full run rate | 2 |
| EXP-005 | lowest cash balance the Director allows after the spend | 250000.00 SAR |

The rest of the figures come from the base sample dataset at
`src/demo/samples/financials/sample_company.json`.

## The one command

```bash
python3 fleet/scenarios/expansion/run.py --run-id inspect-20261217T0644Z
python3 fleet/scenarios/expansion/run.py            # newest collected run
python3 fleet/scenarios/expansion/run.py --json     # the artefact instead of the transcript
```

It reads one recorded run directory, builds the decision artefact, writes it
with the transcript and the validation report under `fleet/scenarios/expansion/out/<scenario id>/`,
prints the transcript, and exits 0 only when every check passes.

The dispatch half is the lead's and is documented in `fleet/README.md`: the
graph in `fleet/expansion-dag.json` is dispatched with `delegate_task`, then
collected with `fleet/collect_delegation.py`. This command is what turns that
recorded run into the Director's decision, and it accepts any collected run.

## What the artefact holds

The schema is `schema.json` (JSON Schema 2020-12). One object with:

- `question`: the Director's words, who asked and when,
- `source_run`: the run id, node and dispatch counts, blocked nodes, the graph,
- `plan`: the six areas, the node that answers each, and that it ran,
- `findings`: one per specialist, with its statement, its `node:sha256` evidence
  handles and the figure keys under it,
- `trade_offs`: the options the strategy specialist weighed and their risk,
- `assumptions`: what the recommendation rests on, with the figures it names,
- `figures`: every number, its unit, and the labelled sample records it came
  from (a record id such as `EXP-001`, or a labelled block path such as
  `forecast_assumptions.scenarios.conservative`),
- `forecasts`: conservative, expected and optimistic, each with the base close,
  the close with the plan, the lowest cash, the policy buffer, the headroom and
  the month by month rows,
- `expansion_result`: the one line answer, the rule behind it, and the tightest
  scenario,
- `verification`: every verify node's verdict, the aggregate recomputation and
  the gate,
- `recommendation`: the strategy specialist's option, and whether the gate
  verified it before it reached reporting,
- `reporting`: the workflows operations prepared and the proof that none ran,
- `decision_point`: `awaiting_director`, the choices, and the audit facts,
- `provenance`: which code computed what.

## The arithmetic

Two implementations, on purpose:

1. `figures.py` takes the base figures from `src/cashflow/verification.py`
   (the same `recompute()` the fleet's verify nodes use) and applies the plan
   with `expansion.py`, all in `Decimal`.
2. `recompute.py` imports nothing from `cashflow`, reads the two json files with
   the standard library and recomputes every key from the raw records.

`verify_scenario.py` compares them figure by figure. A model never produces a
number here, and a number that the second implementation does not reproduce
stops the run.

The expansion rule is stated in the artefact: the plan is affordable only when
the lowest opening or closing cash in every scenario stays at or above the
policy buffer. Measured on the sample data, the tightest case is conservative
with a lowest balance of 365000.00, which leaves 115000.00 above the 250000.00
buffer.

## What is checked

`verify_scenario.py` runs nine checks and prints `RESULT PASS` only when all of
them hold:

1. the artefact matches `schema.json`,
2. every figure source id resolves to a labelled sample record,
3. every finding carries an evidence id that exists in the recorded run,
4. every cited figure key exists in the figure table,
5. the declared wiring matches the run (six areas once, every verifier
   accepted, the reporting line ran),
6. every figure equals the independent recomputation,
7. the artefact stops at the decision point, nothing is marked executed, and
   the audit trail did not grow while the scenario ran,
8. the audit trail re-read now still verifies and names no workflow,
9. no string carries an em dash or an en dash.

The audit facts come from the audit trail itself (`data/audit.jsonl`, the L11
record), not from the scenario's own narration: the run snapshots the trail
before and after, and an appended record fails the run.

## Limits worth stating

- The scenario proves that the figures and the halt hold; it does not judge the
  strategy specialist's judgement, only that the figures under it were
  recomputed and that the gate verified the recommendation.
- `run.py` answers from a collected run. If no run directory exists it exits 2
  and says what is missing rather than inventing a result.
- The generated `out/` folder is ignored by git; the artefact is rebuilt from
  the run directory on demand, and the evidence report for the lane records the
  artefact digest.
