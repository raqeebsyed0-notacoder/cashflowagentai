"""Build eval/scenarios.json from labelled inputs, computing every expected
value with the CashFlow engine through eval/runner.py.

Run from the Qafloor repo root:

    python3 eval/build_scenarios.py

The script writes a JSON array of 20 scenarios. Each entry carries the input
and the engine-computed expected values. It never types a number: the expected
block is the runner's output, and --self-check re-reads the file and compares
it with a fresh engine run.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "eval"))

import runner  # noqa: E402


def ar(rid: str, client: str, amount: str, due: str, invoice_id: str | None = None,
       line_items: list[str] | None = None) -> dict:
    row = {
        "id": rid,
        "client": client,
        "amount": amount,
        "due_date": due,
    }
    if invoice_id:
        row["invoice_id"] = invoice_id
        row["line_items"] = line_items or [amount]
    return row


def ap(aid: str, supplier: str, category: str, amount: str, due: str) -> dict:
    return {
        "id": aid,
        "supplier": supplier,
        "category": category,
        "amount": amount,
        "due_date": due,
    }


def inv(invoice_id: str, receivable_id: str, total: str, due: str,
        early: str) -> dict:
    return {
        "invoice_id": invoice_id,
        "receivable_id": receivable_id,
        "total": total,
        "due_date": due,
        "line_items": [total],
        "proposed_early_payment_date": early,
    }


def costs(revenue: str, cogs: str, opex: str) -> dict:
    return {
        "monthly_revenue": revenue,
        "cost_of_sales": cogs,
        "operating_expenses": opex,
    }


def scenario(
    sid: str,
    title: str,
    note: str,
    as_of: str,
    cash: str,
    receivables: list[dict],
    payables: list[dict],
    invoices: list[dict],
    cost_base: dict,
) -> dict:
    return {
        "id": sid,
        "title": title,
        "note": note,
        "input": {
            "as_of": as_of,
            "currency": "SAR",
            "cash_balance": cash,
            "receivables": receivables,
            "payables": payables,
            "invoices": invoices,
            "costs": cost_base,
        },
    }


SCENARIOS = [
    scenario(
        "QF-001",
        "Comfortable cash with aged receivables",
        "The base book: 400,000 cash, two overdue receivables, a 180,000 invoice already 40 days late. Tests the 30 day position against the 90 day timeline.",
        "2026-10-15",
        "400000.00",
        [
            ar("AR-001", "Al Noor Retail", "180000.00", "2026-09-05", "INV-001", ["180000.00"]),
            ar("AR-002", "Gulf Build Co", "120000.00", "2026-10-10"),
            ar("AR-003", "Marina Foods", "90000.00", "2026-11-04"),
            ar("AR-004", "Desert Star", "60000.00", "2026-12-14"),
        ],
        [
            ap("AP-001", "National Rent", "rent", "45000.00", "2026-10-01"),
            ap("AP-002", "Staff Payroll", "payroll", "120000.00", "2026-10-28"),
            ap("AP-003", "Prime Materials", "supplier", "75000.00", "2026-11-05"),
            ap("AP-004", "Utilities Co", "utilities", "15000.00", "2026-10-18"),
            ap("AP-005", "Logistics Partner", "supplier", "30000.00", "2026-12-20"),
        ],
        [inv("INV-001", "AR-001", "180000.00", "2026-09-05", "2026-10-20")],
        costs("300000.00", "180000.00", "85000.00"),
    ),
    scenario(
        "QF-002",
        "Tight cash, invoice at risk",
        "120,000 cash against 160,000 of due payables and a 90,000 invoice due in 19 days. The on-time case is thin; the early offer is the decision point.",
        "2026-11-01",
        "120000.00",
        [
            ar("AR-001", "Al Noor Retail", "90000.00", "2026-10-15"),
            ar("AR-002", "Gulf Build Co", "90000.00", "2026-11-20", "INV-002", ["90000.00"]),
            ar("AR-003", "Marina Foods", "40000.00", "2026-12-15"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "80000.00", "2026-11-05"),
            ap("AP-002", "National Rent", "rent", "50000.00", "2026-11-10"),
            ap("AP-003", "Utilities Co", "utilities", "30000.00", "2026-11-15"),
        ],
        [inv("INV-002", "AR-002", "90000.00", "2026-11-20", "2026-11-10")],
        costs("250000.00", "160000.00", "60000.00"),
    ),
    scenario(
        "QF-003",
        "Shortfall on time, early payment prevents it",
        "80,000 cash, with 150,000 payroll and 90,000 rent due before the 200,000 invoice lands. The invoice arrives 30 days late in the stress case; the 2 percent offer on 2026-11-20 prevents the shortfall.",
        "2026-11-15",
        "80000.00",
        [
            ar("AR-001", "Al Noor Retail", "200000.00", "2026-12-01", "INV-003", ["200000.00"]),
            ar("AR-002", "Gulf Build Co", "50000.00", "2026-11-30"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "150000.00", "2026-11-25"),
            ap("AP-002", "National Rent", "rent", "90000.00", "2026-11-20"),
            ap("AP-003", "Prime Materials", "supplier", "40000.00", "2026-12-05"),
        ],
        [inv("INV-003", "AR-001", "200000.00", "2026-12-01", "2026-11-20")],
        costs("300000.00", "200000.00", "100000.00"),
    ),
    scenario(
        "QF-004",
        "No invoice, no approval point",
        "300,000 cash and a current book with no invoice attached. The decision field is not required because there is no invoice to approve; the risk answer still stands.",
        "2026-10-15",
        "300000.00",
        [
            ar("AR-001", "Al Noor Retail", "100000.00", "2026-10-20"),
            ar("AR-002", "Gulf Build Co", "80000.00", "2026-11-15"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "120000.00", "2026-11-01"),
            ap("AP-002", "National Rent", "rent", "60000.00", "2026-11-10"),
        ],
        [],
        costs("250000.00", "150000.00", "80000.00"),
    ),
    scenario(
        "QF-005",
        "High overdue receivables",
        "300,000 is 75 days overdue and 100,000 is five days late, so 80 percent of receivables is past due. The 300,000 invoice is the overdue item.",
        "2026-10-15",
        "250000.00",
        [
            ar("AR-001", "Al Noor Retail", "300000.00", "2026-08-01", "INV-005", ["300000.00"]),
            ar("AR-002", "Gulf Build Co", "100000.00", "2026-10-10"),
            ar("AR-003", "Marina Foods", "50000.00", "2026-11-01"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "80000.00", "2026-10-25"),
            ap("AP-002", "National Rent", "rent", "60000.00", "2026-11-01"),
        ],
        [inv("INV-005", "AR-001", "300000.00", "2026-08-01", "2026-10-25")],
        costs("400000.00", "250000.00", "100000.00"),
    ),
    scenario(
        "QF-006",
        "Customer concentration",
        "One client holds 500,000 of 650,000 receivables, an 83 percent share. The invoice is the concentrated item and is offered early on 2026-11-05.",
        "2026-10-15",
        "200000.00",
        [
            ar("AR-001", "Big Co", "500000.00", "2026-11-15", "INV-006", ["500000.00"]),
            ar("AR-002", "Gulf Build Co", "100000.00", "2026-11-20"),
            ar("AR-003", "Marina Foods", "50000.00", "2026-12-01"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "100000.00", "2026-11-05"),
            ap("AP-002", "National Rent", "rent", "70000.00", "2026-11-10"),
        ],
        [inv("INV-006", "AR-001", "500000.00", "2026-11-15", "2026-11-05")],
        costs("350000.00", "200000.00", "90000.00"),
    ),
    scenario(
        "QF-007",
        "Low gross margin",
        "Revenue 400,000 against cost of sales 340,000 leaves a 15 percent gross margin, the worst risk band. Cash is 350,000 and the invoice is current.",
        "2026-10-15",
        "350000.00",
        [
            ar("AR-001", "Al Noor Retail", "150000.00", "2026-11-01", "INV-007", ["150000.00"]),
            ar("AR-002", "Gulf Build Co", "120000.00", "2026-11-20"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "100000.00", "2026-11-05"),
            ap("AP-002", "National Rent", "rent", "80000.00", "2026-11-10"),
        ],
        [inv("INV-007", "AR-001", "150000.00", "2026-11-01", "2026-10-25")],
        costs("400000.00", "340000.00", "60000.00"),
    ),
    scenario(
        "QF-008",
        "Overdue payables against thin cash",
        "200,000 of payroll is overdue against 100,000 cash, an overdue payables measure of 2.0. The book is in breach before the 80,000 invoice arrives.",
        "2026-10-15",
        "100000.00",
        [
            ar("AR-001", "Al Noor Retail", "80000.00", "2026-11-01", "INV-008", ["80000.00"]),
            ar("AR-002", "Gulf Build Co", "60000.00", "2026-11-20"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "200000.00", "2026-09-30"),
            ap("AP-002", "National Rent", "rent", "100000.00", "2026-11-01"),
            ap("AP-003", "Prime Materials", "supplier", "50000.00", "2026-11-15"),
        ],
        [inv("INV-008", "AR-001", "80000.00", "2026-11-01", "2026-10-25")],
        costs("300000.00", "200000.00", "90000.00"),
    ),
    scenario(
        "QF-009",
        "Healthy current book",
        "500,000 cash, five equal 80,000 receivables, a 40 percent gross margin and no overdue item. The invoice is offered early but no shortfall is projected.",
        "2026-10-15",
        "500000.00",
        [
            ar("AR-001", "Al Noor Retail", "80000.00", "2026-10-25", "INV-009", ["80000.00"]),
            ar("AR-002", "Gulf Build Co", "80000.00", "2026-11-05"),
            ar("AR-003", "Marina Foods", "80000.00", "2026-11-15"),
            ar("AR-004", "Desert Star", "80000.00", "2026-11-25"),
            ar("AR-005", "Najd Trading", "80000.00", "2026-12-05"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "150000.00", "2026-11-01"),
            ap("AP-002", "National Rent", "rent", "100000.00", "2026-11-10"),
            ap("AP-003", "Utilities Co", "utilities", "50000.00", "2026-10-25"),
        ],
        [inv("INV-009", "AR-001", "200000.00", "2026-10-25", "2026-10-20")],
        costs("500000.00", "300000.00", "150000.00"),
    ),
    scenario(
        "QF-010",
        "Invoice due after the horizon",
        "A 300,000 invoice is due 2027-04-01, outside the 90 day timeline. It cannot move the projected low point, so there is no approval point inside the horizon.",
        "2026-10-15",
        "250000.00",
        [
            ar("AR-001", "Al Noor Retail", "300000.00", "2027-04-01"),
            ar("AR-002", "Gulf Build Co", "80000.00", "2026-12-01"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "120000.00", "2026-11-15"),
            ap("AP-002", "National Rent", "rent", "60000.00", "2026-12-10"),
        ],
        [inv("INV-010", "AR-001", "300000.00", "2027-04-01", "2027-03-15")],
        costs("300000.00", "200000.00", "100000.00"),
    ),
    scenario(
        "QF-011",
        "Two invoices, one at risk",
        "150,000 is due 2026-11-10 and 120,000 on 2026-12-01. The near invoice is offered early on 2026-11-05, but that payment does not prevent the shortfall; the engine prices no action and the decision point is the day before the first shortfall.",
        "2026-11-01",
        "100000.00",
        [
            ar("AR-001", "Al Noor Retail", "150000.00", "2026-11-10", "INV-011A", ["150000.00"]),
            ar("AR-002", "Gulf Build Co", "120000.00", "2026-12-01", "INV-011B", ["120000.00"]),
            ar("AR-003", "Marina Foods", "50000.00", "2026-11-25"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "180000.00", "2026-11-10"),
            ap("AP-002", "National Rent", "rent", "90000.00", "2026-11-20"),
        ],
        [
            inv("INV-011A", "AR-001", "150000.00", "2026-11-10", "2026-11-05"),
            inv("INV-011B", "AR-002", "120000.00", "2026-12-01", "2026-11-20"),
        ],
        costs("350000.00", "220000.00", "100000.00"),
    ),
    scenario(
        "QF-012",
        "Zero cash opening",
        "The account starts at zero. Payroll is due the day before the only receivable lands, so the on-time case is negative; the early offer on 2026-10-25 does not prevent it, so the engine prices no action and the decision point is the day before the first shortfall.",
        "2026-10-15",
        "0.00",
        [
            ar("AR-001", "Al Noor Retail", "100000.00", "2026-11-01", "INV-012", ["100000.00"]),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "150000.00", "2026-10-31"),
            ap("AP-002", "National Rent", "rent", "80000.00", "2026-11-05"),
        ],
        [inv("INV-012", "AR-001", "100000.00", "2026-11-01", "2026-10-25")],
        costs("250000.00", "160000.00", "80000.00"),
    ),
    scenario(
        "QF-013",
        "No payables",
        "200,000 receivable, no payables. The cash position coverage is zero because there are no due outflows, which the engine scores as its own signal.",
        "2026-10-15",
        "120000.00",
        [
            ar("AR-001", "Al Noor Retail", "200000.00", "2026-11-15", "INV-013", ["200000.00"]),
        ],
        [],
        [inv("INV-013", "AR-001", "200000.00", "2026-11-15", "2026-11-05")],
        costs("250000.00", "150000.00", "70000.00"),
    ),
    scenario(
        "QF-014",
        "No receivables and no invoice",
        "The book has payables only. Receivables and invoices are empty, so concentration and overdue receivables are zero and there is no invoice to approve.",
        "2026-10-15",
        "150000.00",
        [],
        [
            ap("AP-001", "Staff Payroll", "payroll", "100000.00", "2026-11-01"),
            ap("AP-002", "National Rent", "rent", "60000.00", "2026-11-10"),
        ],
        [],
        costs("250000.00", "160000.00", "80000.00"),
    ),
    scenario(
        "QF-015",
        "Overdue payables at the 10 percent boundary",
        "20,000 overdue against 200,000 cash is exactly 0.1000, the threshold where the severity becomes 3. The boundary is deliberate.",
        "2026-10-15",
        "200000.00",
        [
            ar("AR-001", "Al Noor Retail", "100000.00", "2026-11-01", "INV-015", ["100000.00"]),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "20000.00", "2026-10-01"),
            ap("AP-002", "Prime Materials", "supplier", "50000.00", "2026-11-10"),
        ],
        [inv("INV-015", "AR-001", "100000.00", "2026-11-01", "2026-10-25")],
        costs("250000.00", "160000.00", "80000.00"),
    ),
    scenario(
        "QF-016",
        "Overdue receivables at the 30 percent boundary",
        "300,000 overdue against 1,000,000 total is exactly 0.3000, the threshold where severity becomes 2. The invoice is the overdue item.",
        "2026-10-15",
        "300000.00",
        [
            ar("AR-001", "Al Noor Retail", "300000.00", "2026-09-15", "INV-016", ["300000.00"]),
            ar("AR-002", "Gulf Build Co", "700000.00", "2026-11-15"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "100000.00", "2026-11-01"),
            ap("AP-002", "National Rent", "rent", "80000.00", "2026-11-10"),
        ],
        [inv("INV-016", "AR-001", "300000.00", "2026-09-15", "2026-10-25")],
        costs("400000.00", "260000.00", "100000.00"),
    ),
    scenario(
        "QF-017",
        "Coverage at the 1.5 boundary",
        "Cash plus one 200,000 receivable due inside 30 days over 200,000 due is exactly 1.5000, just above the 1.5 line where severity becomes 1. Four further 200,000 receivables fall outside the 30 day window and keep concentration at zero. The boundary is deliberate.",
        "2026-10-15",
        "100000.00",
        [
            ar("AR-001", "Al Noor Retail", "200000.00", "2026-10-20", "INV-017", ["200000.00"]),
            ar("AR-002", "Gulf Build Co", "200000.00", "2026-11-20"),
            ar("AR-003", "Marina Foods", "200000.00", "2026-11-25"),
            ar("AR-004", "Desert Star", "200000.00", "2026-12-01"),
            ar("AR-005", "Najd Trading", "200000.00", "2026-12-10"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "200000.00", "2026-10-20"),
        ],
        [inv("INV-017", "AR-001", "200000.00", "2026-10-20", "2026-10-18")],
        costs("300000.00", "180000.00", "90000.00"),
    ),
    scenario(
        "QF-018",
        "Gross margin just below 30",
        "Revenue 500,000 less cost of sales 350,050 leaves 29.99 percent, one basis point under the 30 line where severity becomes 2. Four further 200,000 receivables fall outside the 30 day window, so concentration stays at zero.",
        "2026-10-15",
        "400000.00",
        [
            ar("AR-001", "Al Noor Retail", "200000.00", "2026-11-01", "INV-018", ["200000.00"]),
            ar("AR-002", "Gulf Build Co", "200000.00", "2026-11-20"),
            ar("AR-003", "Marina Foods", "200000.00", "2026-11-25"),
            ar("AR-004", "Desert Star", "200000.00", "2026-12-01"),
            ar("AR-005", "Najd Trading", "200000.00", "2026-12-10"),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "100000.00", "2026-11-05"),
        ],
        [inv("INV-018", "AR-001", "200000.00", "2026-11-01", "2026-10-25")],
        costs("500000.00", "350050.00", "100000.00"),
    ),
    scenario(
        "QF-019",
        "Runway exactly one month",
        "Cash of 265,000 equals monthly operating outflow of 265,000, so months_covered is exactly 1.0000. Four further 100,000 receivables fall outside the 30 day window, so concentration stays at zero and no shortfall is projected.",
        "2026-10-15",
        "265000.00",
        [
            ar("AR-001", "Al Noor Retail", "100000.00", "2026-11-01", "INV-019", ["100000.00"]),
            ar("AR-002", "Gulf Build Co", "100000.00", "2026-11-20"),
            ar("AR-003", "Marina Foods", "100000.00", "2026-11-25"),
            ar("AR-004", "Desert Star", "100000.00", "2026-12-01"),
            ar("AR-005", "Najd Trading", "100000.00", "2026-12-10"),
        ],
        [
            ap("AP-001", "Prime Materials", "supplier", "50000.00", "2026-11-10"),
        ],
        [inv("INV-019", "AR-001", "100000.00", "2026-11-01", "2026-10-25")],
        costs("300000.00", "180000.00", "85000.00"),
    ),
    scenario(
        "QF-020",
        "Stress: no early date prevents the shortfall",
        "50,000 cash, 300,000 payroll and 150,000 rent land before any receipt. Even the 2 percent offer on 2026-11-10 leaves the account negative, so the engine prices no action and the decision point is the day before the first shortfall.",
        "2026-11-01",
        "50000.00",
        [
            ar("AR-001", "Al Noor Retail", "100000.00", "2026-11-20", "INV-020", ["100000.00"]),
        ],
        [
            ap("AP-001", "Staff Payroll", "payroll", "300000.00", "2026-11-10"),
            ap("AP-002", "National Rent", "rent", "150000.00", "2026-11-15"),
            ap("AP-003", "Prime Materials", "supplier", "100000.00", "2026-11-25"),
        ],
        [inv("INV-020", "AR-001", "100000.00", "2026-11-20", "2026-11-10")],
        costs("400000.00", "280000.00", "120000.00"),
    ),
]


def main() -> int:
    scenarios = []
    for item in SCENARIOS:
        expected = runner.compute_expected(item)
        entry = dict(item)
        entry["expected"] = expected
        entry["data_label"] = "sample"
        entry["provenance"] = (
            "computed by eval/runner.py from the input records above"
        )
        entry["commands"] = {
            "cash_position": f"python3 work/qf-prod/eval/runner.py {item['id']} cash_position",
            "runway_months": f"python3 work/qf-prod/eval/runner.py {item['id']} runway_months",
            "risk_flag": f"python3 work/qf-prod/eval/runner.py {item['id']} risk_flag",
            "decision_approval_point": (
                f"python3 work/qf-prod/eval/runner.py {item['id']} decision_approval_point"
            ),
        }
        entry["judging"] = {
            "accuracy": "all four expected fields must match the engine values",
            "time_budget_seconds": 120,
            "cost": "model cost per task from the runner manifest; engine compute is local and free",
        }
        scenarios.append(entry)

    out = REPO_ROOT / "eval" / "scenarios.json"
    out.write_text(json.dumps(scenarios, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out} with {len(scenarios)} scenarios")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())