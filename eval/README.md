# Qafloor eval set: 20 finance scenarios

This set gives a runner 20 labelled sample finance cases. Each scenario carries
the input book and the expected answer produced by the existing CashFlow
engine. Every expected value is computed by that engine, never typed by hand.
The data is sample data. It is not a real company's books and it is not a
forecast of a real outcome.

The four expected blocks are the same four fields a runner must answer:
cash position, runway months, risk flag and the decision approval point. A
runner that returns one wrong block does not get the scenario; a runner that
gets three of four still shows a field-level failure the scorer reports.

## Files

| File | What it is |
|---|---|
| `eval/scenarios.json` | The deliverable. A top-level JSON array of 20 objects, each with `id`, `title`, `note`, `input`, `expected`, `commands` and `judging`. |
| `eval/runner.py` | The engine-backed runner. `python3 eval/runner.py QF-001 cash_position` prints one block; `--self-check` re-reads the file and compares every expected value with a fresh engine run. |
| `eval/build_scenarios.py` | Writes `scenarios.json` from the labelled inputs. It calls the runner for every expected value, so the file cannot drift from the engine while the builder is the source. |
| `eval/score.py` | Scores a submission. It reports accuracy, time per task and cost per task. `--self-test` scores a submission built from the expected values and labels the report `self_test`. |
| `eval/report.json` | Produced by `score.py` when it scores a submission. It is generated, not hand-written. A self-test report is not a model result; a committed report should only come from a real scored run. |

## Input schema

Each `input` object is a small, labelled book in SAR:

| Field | Type | Meaning |
|---|---|---|
| `as_of` | ISO date | The position date. Overdue and coverage are measured from this date. |
| `currency` | string | `SAR` for every scenario in this set. |
| `cash_balance` | decimal string | Opening cash. |
| `receivables` | array | Each row has `id`, `client`, `amount`, `due_date`, optional `invoice_id` and `line_items`. |
| `payables` | array | Each row has `id`, `supplier`, `category`, `amount`, `due_date`. |
| `invoices` | array | Each row has `invoice_id`, `receivable_id`, `total`, `due_date`, `line_items` and `proposed_early_payment_date`. |
| `costs` | object | `monthly_revenue`, `cost_of_sales` and `operating_expenses` in SAR. The sum of cost of sales and operating expenses is the monthly operating outflow used by runway and margin risk. |

`proposed_early_payment_date` is the customer's proposed early date. The
engine prices a 2 percent offer against it. Without it, the decision point is
"no engine-priced action". An invoice whose date falls outside the 90 day
timeline cannot move the projected low point, so it has no approval point
inside the horizon.

## Expected schema and how each block is computed

### `cash_position`

Computed by `cashflow.analysis.cash_position.cash_position` with a 30 day
horizon. The expected object carries `as_of`, `available_cash`,
`coverage_ratio`, `currency`, `due_outflows`, `expected_inflows`,
`horizon_days`, `monthly_operating_outflow`, `months_covered` and
`net_position`.

The scorer checks the seven numbers: `available_cash`, `expected_inflows`,
`due_outflows`, `net_position`, `coverage_ratio`,
`monthly_operating_outflow` and `months_covered`. Money is compared within
0.01 SAR; ratios and months are compared within 0.01. `as_of`, `currency` and
`horizon_days` are metadata and are not scored as numbers.

Command:

```
python3 eval/runner.py QF-001 cash_position
```

### `runway_months`

`months_covered` is the engine's cash position value: opening cash divided by
monthly operating outflow. The projected low point, its date and the shortfall
date come from `cashflow.timeline.build_timeline` over 90 days. The `basis`
field names both sources.

Command:

```
python3 eval/runner.py QF-001 runway_months
```

The scorer checks `months_covered` within 0.01. The low point and shortfall
date are diagnostic: they explain the runway, and a runner that reports the
right month count but a different low point still passes the runway field.

### `risk_flag`

Computed by `cashflow.analysis.risk.risk_summary`. The five signals are
reported in fixed order: `overdue_receivables`, `overdue_payables`,
`customer_concentration`, `cash_coverage` and `gross_margin`. Each carries
`evidence_ids`, `measure` and `severity`. The object also carries
`max_severity`, `total_severity` and `highest_code`, the first signal at the
maximum severity (`""` when all are zero).

Command:

```
python3 eval/runner.py QF-001 risk_flag
```

The scorer checks `max_severity` and `highest_code` exactly. `total_severity`
and the signal list are diagnostic: they show why the flag is what it is, but
one signal list difference does not fail the risk field if the maximum and
highest code match.

### `decision_approval_point`

Computed from the dated timeline and the director cap:

1. The on-time case is the invoice at its due date.
2. The late case moves the same invoice 30 days later, the engine's
   `LATE_DAYS`.
3. The early case pays the invoice on the customer's proposed early date at
   the 2 percent director cap, `cashflow.timeline.early_collection`.
4. The decision deadline is 7 days before that date, the engine's
   `CONFIRM_WINDOW_DAYS`. If that window would fall before the position date,
   the deadline is the position date.
5. If the early payment still leaves a shortfall, the engine prices no action:
   `action_id` is `none`, `required` is true, and the deadline is the day
   before the earliest shortfall in the on-time or late case.
6. If there is no invoice that matches a receivable, `required` is false and
   the reason says the engine prices no approval point.

The expected object carries `required`, `invoice_id`, `action_id`,
`decision_deadline`, `effective_date`, `cost`, `receipt`,
`low_point_without_offer`, `low_point_with_offer`,
`first_negative_date_without_offer`, `first_negative_date_with_offer`,
`confirmation_window_days`, `proposed_early_payment_date`, `reason` and
`basis`.

Command:

```
python3 eval/runner.py QF-001 decision_approval_point
```

The scorer checks `required` exactly. When the expected answer is required,
it checks `action_id`, `decision_deadline` and `effective_date` exactly, and
`cost` within 0.01 when the expected cost is a priced offer. When the expected
answer is not required, `decision_deadline` must be null. A runner that
invents an offer the engine never prices fails on the action or the deadline.

## How a runner scores accuracy

A submission is a JSON object with `model`, optional `run_at`, optional
`self_test`, and a `results` object keyed by scenario id. Each result carries
`answer` (the four expected blocks), `elapsed_seconds`, `cost_usd`, and
optional `tokens`.

A minimal manifest looks like this:

```json
{
  "model": "example",
  "run_at": "2026-12-29T10:00:00+03:00",
  "results": {
    "QF-002": {
      "answer": {
        "cash_position": { "the same keys the runner prints": "value" },
        "runway_months": { "the same keys the runner prints": "value" },
        "risk_flag": { "the same keys the runner prints": "value" },
        "decision_approval_point": { "the same keys the runner prints": "value" }
      },
      "elapsed_seconds": 12.5,
      "cost_usd": 0.0042
    }
  }
}
```

The `answer` object is the same four-block shape `eval/runner.py` prints. A
runner that returns a different key set fails the missing-key check.

The scorer compares each field with the engine-computed expected block:

| Field | Check | Tolerance |
|---|---|---|
| `cash_position` | Seven numeric fields present and equal | 0.01 SAR for money, 0.01 for ratios and months |
| `runway_months` | `months_covered` equal | 0.01 |
| `risk_flag` | `max_severity` and `highest_code` equal | exact |
| `decision_approval_point` | `required` equal; when required, `action_id`, `decision_deadline`, `effective_date` equal and `cost` within 0.01 when priced | exact for IDs and dates, 0.01 for cost |

A scenario passes when all four fields pass. Missing keys fail the field.
The reported numbers are:

- `field_accuracy`: field passes divided by 80 (20 scenarios times 4 fields).
  This is the headline number because one bad field does not have to fail the
  whole scenario.
- `scenario_accuracy`: scenarios with all four fields correct divided by 20.
- `missing_results`: scenarios with no submission entry. They are counted as
  missing, not as correct.

A wrong action ID, a wrong deadline or a wrong effective date is a fail. There
is no partial credit for a close date or a near offer.

## How a runner scores time per task

Time is harness-measured from the start of the submission to the answer for
that scenario. It is not the model's self-report and it is not the engine's
compute time. The runner reports:

- `measured` and `missing` counts. A missing time is missing, not zero.
- `mean_seconds`, `median_seconds`, `p90_seconds` and `max_seconds`.
- `over_budget`: results above the 120 second budget.

The 120 second budget is a flag, not an accuracy penalty. A slow correct
answer still scores accurate; the time block tells the reader how slow. Engine
compute is local and separate: the runner reads the scenario and calls the
engine, so the model's time includes reading the book and returning four
blocks.

## How a runner scores cost per task

Cost is the model cost recorded by the provider usage ledger, in USD, not an
estimate. The scorer reports:

- `measured` and `missing` counts. A missing cost is missing, not zero.
- `total_usd`, `mean_usd` and `median_usd`.
- `cost_per_correct_task_usd`: total cost divided by the number of correct
  scenarios. It is null when there are no correct scenarios.

A cost of `0.00` means the manifest recorded zero. That is legitimate for an
engine-only run or a free lane, and the manifest should say which. A blank
cost is not a zero; it is missing. Engine compute is local and free, so an
engine-only run should carry `engine_only: true` and a recorded zero, not an
assumed model price.

## Scenario index

| ID | Scenario | What it tests | Risk flag | Decision approval point |
|---|---|---|---|---|
| QF-001 | Comfortable cash with aged receivables | The base book: 400,000 cash, two overdue receivables, a 180,000 invoice already 40 days late. Tests the 30 day position against the 90 day timeline. | 3/overdue_receivables | not required |
| QF-002 | Tight cash, invoice at risk | 120,000 cash against 160,000 of due payables and a 90,000 invoice due in 19 days. The on-time case is thin; the early offer is the decision point. | 2/overdue_receivables | offer 2% by 2026-11-03, effective 2026-11-10, cost 1800.00 |
| QF-003 | Shortfall on time, early payment prevents it | 80,000 cash, with 150,000 payroll and 90,000 rent due before the 200,000 invoice lands. The invoice arrives 30 days late in the stress case; the 2 percent offer on 2026-11-20 prevents the shortfall. | 2/customer_concentration | offer 2% by 2026-11-15, effective 2026-11-20, cost 4000.00 |
| QF-004 | No invoice, no approval point | 300,000 cash and a current book with no invoice attached. The decision field is not required because there is no invoice to approve; the risk answer still stands. | 2/customer_concentration | not required |
| QF-005 | High overdue receivables | 300,000 is 75 days overdue and 100,000 is five days late, so 80 percent of receivables is past due. The 300,000 invoice is the overdue item. | 3/overdue_receivables | not required |
| QF-006 | Customer concentration | One client holds 500,000 of 650,000 receivables, an 83 percent share. The invoice is the concentrated item and is offered early on 2026-11-05. | 2/customer_concentration | not required |
| QF-007 | Low gross margin | Revenue 400,000 against cost of sales 340,000 leaves a 15 percent gross margin, the worst risk band. Cash is 350,000 and the invoice is current. | 3/gross_margin | not required |
| QF-008 | Overdue payables against thin cash | 200,000 of payroll is overdue against 100,000 cash, an overdue payables measure of 2.0. The book is in breach before the 80,000 invoice arrives. | 3/overdue_payables | offer 2% by 2026-10-18, effective 2026-10-25, cost 1600.00 |
| QF-009 | Healthy current book | 500,000 cash, five equal 80,000 receivables, a 40 percent gross margin and no overdue item. The invoice is offered early but no shortfall is projected. | 0/none | not required |
| QF-010 | Invoice due after the horizon | A 300,000 invoice is due 2027-04-01, outside the 90 day timeline. It cannot move the projected low point, so there is no approval point inside the horizon. | 2/customer_concentration | not required |
| QF-011 | Two invoices, one at risk | 150,000 is due 2026-11-10 and 120,000 on 2026-12-01. The near invoice is offered early on 2026-11-05, but that payment does not prevent the shortfall; the engine prices no action and the decision point is the day before the first shortfall. | 2/customer_concentration | required, no engine-priced action, deadline 2026-11-09 |
| QF-012 | Zero cash opening | The account starts at zero. Payroll is due the day before the only receivable lands, so the on-time case is negative; the early offer on 2026-10-25 does not prevent it, so the engine prices no action and the decision point is the day before the first shortfall. | 3/cash_coverage | required, no engine-priced action, deadline 2026-10-30 |
| QF-013 | No payables | 200,000 receivable, no payables. The cash position coverage is zero because there are no due outflows, which the engine scores as its own signal. | 2/customer_concentration | not required |
| QF-014 | No receivables and no invoice | The book has payables only. Receivables and invoices are empty, so concentration and overdue receivables are zero and there is no invoice to approve. | 3/cash_coverage | not required |
| QF-015 | Overdue payables at the 10 percent boundary | 20,000 overdue against 200,000 cash is exactly 0.1000, the threshold where the severity becomes 3. The boundary is deliberate. | 3/overdue_payables | not required |
| QF-016 | Overdue receivables at the 30 percent boundary | 300,000 overdue against 1,000,000 total is exactly 0.3000, the threshold where severity becomes 2. The invoice is the overdue item. | 2/overdue_receivables | not required |
| QF-017 | Coverage at the 1.5 boundary | Cash plus one 200,000 receivable due inside 30 days over 200,000 due is exactly 1.5000, just above the 1.5 line where severity becomes 1. Four further 200,000 receivables fall outside the 30 day window and keep concentration at zero. The boundary is deliberate. | 1/cash_coverage | offer 2% by 2026-10-15, effective 2026-10-18, cost 4000.00 |
| QF-018 | Gross margin just below 30 | Revenue 500,000 less cost of sales 350,050 leaves 29.99 percent, one basis point under the 30 line where severity becomes 2. Four further 200,000 receivables fall outside the 30 day window, so concentration stays at zero. | 2/gross_margin | not required |
| QF-019 | Runway exactly one month | Cash of 265,000 equals monthly operating outflow of 265,000, so months_covered is exactly 1.0000. Four further 100,000 receivables fall outside the 30 day window, so concentration stays at zero and no shortfall is projected. | 0/none | not required |
| QF-020 | Stress: no early date prevents the shortfall | 50,000 cash, 300,000 payroll and 150,000 rent land before any receipt. Even the 2 percent offer on 2026-11-10 leaves the account negative, so the engine prices no action and the decision point is the day before the first shortfall. | 3/cash_coverage | required, no engine-priced action, deadline 2026-11-09 |

The set covers five risk families: overdue receivables, overdue payables,
customer concentration, cash coverage and gross margin. It covers five
decision shapes: a priced 2 percent offer with a deadline, a required decision
with no engine-priced action, no invoice so no decision, an invoice outside
the horizon so no decision inside it, and a healthy book with a priced offer
but no shortfall. It also covers the zero-payables, zero-receivables and
zero-cash cases.

## Verification

From the repository root, the task's own check:

```
python3 -c "import json;d=json.load(open('work/qf-prod/eval/scenarios.json'));print(len(d));assert len(d)==20; assert all('input' in x and 'expected' in x for x in d)"
```

From the Qafloor repo root, the engine check:

```
cd work/qf-prod
python3 eval/runner.py --self-check
```

The scorer check, which verifies the scorer and not a model:

```
python3 eval/score.py --self-test
```

To regenerate the deliverable after an input change:

```
python3 eval/build_scenarios.py
python3 eval/runner.py --self-check
```

## Limits

- Sample data only. Every figure is labelled sample data. The set is not a
  real company, a real customer or a real forecast.
- The engine's cash position uses a 30 day horizon; the timeline uses 90 days.
  The set does not claim a 12 month view, tax treatment, legal advice, payment
  execution or bank contact.
- The director cap is 2 percent, the late case is 30 days, and the confirmation
  window is 7 days. Those are engine constants, not policy decisions.
- A scenario with no invoice is expected to be `not required` for the decision,
  even if the runway shows a shortfall. QF-014 is that case. The shortfall is
  in `runway_months`; there is simply no invoice to approve.
- If the engine changes, `--self-check` fails. Regenerate with
  `build_scenarios.py` and re-run the check rather than editing expected
  numbers by hand.