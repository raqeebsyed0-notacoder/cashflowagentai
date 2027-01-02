"""The book-aware Qafloor tool, through the MCP server the five agents use.

Proves:
1. recompute_book takes a customer book path, calls verification.recompute and
   returns the same figure plus the rows it came from (not sample data).
2. The MCP server exposes qfloor_recompute and returns that same figure.
3. A book missing an input is refused with the reason, never answered with a
   default or a sample figure.
4. The template attaches the same Qafloor MCP server to all five profiles, and
   build_team verify passes with it attached.

Free models only. No live port, no live DB, no email.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
TEMPLATE = REPO / "qa-sandbox-template"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(TEMPLATE))

from cashflow import verification  # noqa: E402
from cashflow.qfloor_book import (  # noqa: E402
    book_dataset,
    load_book,
    recompute_book,
)
from build_team import build, qafloor_mcp_server  # noqa: E402
from team_spec import AGENTS, BOOK_RECOMPUTE_TOOL  # noqa: E402

# A small customer book, built for this test. It is not sample data and not an
# eval scenario: the fixture is a customer's own rows.
BOOK = {
    "label": "Customer book: Northwind Trading (test fixture)",
    "as_of": "2026-10-15",
    "currency": "SAR",
    "cash_balance": "250000.00",
    "receivables": [
        {"id": "AR-001", "client": "Al Noor Retail", "amount": "180000.00",
         "due_date": "2026-09-05", "invoice_id": "INV-001"},
        {"id": "AR-002", "client": "Gulf Build Co", "amount": "120000.00",
         "due_date": "2026-10-10"},
        {"id": "AR-003", "client": "Marina Foods", "amount": "90000.00",
         "due_date": "2026-11-04"},
    ],
    "payables": [
        {"id": "AP-001", "supplier": "National Rent", "category": "rent",
         "amount": "45000.00", "due_date": "2026-10-01"},
        {"id": "AP-002", "supplier": "Staff Payroll", "category": "payroll",
         "amount": "120000.00", "due_date": "2026-10-28"},
    ],
    "invoices": [
        {"invoice_id": "INV-001", "receivable_id": "AR-001",
         "total": "180000.00", "due_date": "2026-09-05",
         "proposed_early_payment_date": "2026-10-20"},
    ],
    "costs": {
        "monthly_revenue": "300000.00",
        "cost_of_sales": "180000.00",
        "operating_expenses": "85000.00",
    },
}


def write_book(tmp_path: Path, book: dict | None = None) -> Path:
    path = tmp_path / "customer-book.json"
    path.write_text(json.dumps(book if book is not None else BOOK), encoding="utf-8")
    return path


def direct(book_path: Path, area: str) -> dict:
    """verification.recompute over the dataset built from the same book."""
    return verification.recompute(area, book_dataset(load_book(book_path)))


# =====================================================================
# 1. The tool equals verification.recompute directly
# =====================================================================

def test_recompute_book_matches_verification_recompute_for_cash_position(tmp_path):
    book_path = write_book(tmp_path)
    out = recompute_book(book_path, "cash_position")

    assert out["ok"] is True
    assert out["tool"] == "qfloor_recompute"
    assert out["area"] == "cash_position"
    assert out["figure"] == direct(book_path, "cash_position")
    assert out["figure"]["available_cash"] == "250000.00"
    assert out["figure"]["months_covered"] == direct(book_path, "cash_position")["months_covered"]


def test_recompute_book_matches_verification_recompute_for_risk(tmp_path):
    book_path = write_book(tmp_path)
    out = recompute_book(book_path, "risk")

    assert out["ok"] is True
    assert out["figure"] == verification.encode(direct(book_path, "risk"))
    assert out["figure"]["max_severity"] == direct(book_path, "risk")["max_severity"]
    assert out["figure"]["highest_code"] == direct(book_path, "risk")["highest_code"]


def test_recompute_book_returns_the_rows_the_figure_came_from(tmp_path):
    book_path = write_book(tmp_path)
    out = recompute_book(book_path, "cash_position")

    rows = out["source_rows"]
    assert [row["id"] for row in rows["receivables"]] == ["AR-001", "AR-002", "AR-003"]
    assert [row["id"] for row in rows["payables"]] == ["AP-001", "AP-002"]
    assert rows["cash_accounts"][0]["balance"] == "250000.00"
    assert rows["costs"]["cost_of_sales"] == "180000.00"
    # invoices are metadata for the decision block, which is outside recompute
    assert "invoices" not in rows


def test_recompute_book_reports_the_book_and_row_counts(tmp_path):
    book_path = write_book(tmp_path)
    out = recompute_book(book_path, "cash_position")

    assert out["book"]["label"] == BOOK["label"]
    assert out["book"]["as_of"] == "2026-10-15"
    assert out["book"]["currency"] == "SAR"
    assert out["book"]["rows"] == {"cash_accounts": 1, "receivables": 3, "payables": 2}


# =====================================================================
# 2. Refusals, never a default figure
# =====================================================================

def test_book_missing_a_cost_is_refused_with_the_missing_key(tmp_path):
    broken = json.loads(json.dumps(BOOK))
    del broken["costs"]["operating_expenses"]
    book_path = write_book(tmp_path, broken)

    out = recompute_book(book_path, "cash_position")

    assert out["ok"] is False
    assert out["refused"] is True
    assert "operating_expenses" in out["reason"]
    assert "figure" not in out


def test_unknown_area_is_refused(tmp_path):
    book_path = write_book(tmp_path)

    out = recompute_book(book_path, "not_an_area")

    assert out["ok"] is False
    assert "unknown area" in out["reason"]
    assert "cash_position, receivables, payables, margin, risk, forecast, decision_approval_point" in out["reason"]


def test_forecast_is_refused_without_forecast_assumptions(tmp_path):
    """The book has no forecast assumptions, so the tool says so instead of inventing."""
    book_path = write_book(tmp_path)

    out = recompute_book(book_path, "forecast")

    assert out["ok"] is False
    assert "forecast_assumptions" in out["reason"]


def test_missing_book_file_is_refused(tmp_path):
    out = recompute_book(tmp_path / "does-not-exist.json", "cash_position")

    assert out["ok"] is False
    assert "cannot read book" in out["reason"]


# =====================================================================
# 3. The MCP server exposes the tool and returns the same figure
# =====================================================================

def _server_params(tmp_path: Path):
    from mcp import StdioServerParameters

    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["CASHFLOW_MCP_STATE_FILE"] = str(tmp_path / "mcp_state.json")
    env["CASHFLOW_AUDIT_FILE"] = str(tmp_path / "audit.jsonl")
    env["CASHFLOW_TEST_MODE"] = "1"
    return StdioServerParameters(
        command=sys.executable, args=["-m", "cashflow.mcp_server"], env=env
    ), env


def _call(tmp_path: Path, fn):
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    params, _env = _server_params(tmp_path)
    async def run():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await fn(session)

    return asyncio.run(run())


def _call_tool(tmp_path: Path, name: str, args: dict) -> dict:
    """Call one tool on the server and return its structured content."""
    return _payload(_call(tmp_path, lambda session: session.call_tool(name, args)))


def _payload(result):
    structured = getattr(result, "structured_content", None) or getattr(
        result, "structuredContent", None
    )
    if structured:
        return structured.get("result", structured) if isinstance(structured, dict) else structured
    return json.loads(result.content[0].text)


def test_mcp_server_exposes_qfloor_recompute_and_returns_the_figure(tmp_path):
    book_path = write_book(tmp_path)

    out = _call_tool(tmp_path, "qfloor_recompute", {"book_path": str(book_path), "area": "cash_position"})

    assert out["ok"] is True
    assert out["tool"] == "qfloor_recompute"
    assert out["figure"] == direct(book_path, "cash_position")
    assert out["figure"]["available_cash"] == "250000.00"
    assert [row["id"] for row in out["source_rows"]["receivables"]] == [
        "AR-001", "AR-002", "AR-003",
    ]


def test_mcp_server_lists_qfloor_recompute_as_a_tool(tmp_path):
    async def list_tools(session):
        return [tool.name for tool in (await session.list_tools()).tools]

    names = _call(tmp_path, list_tools)

    assert "qfloor_recompute" in names
    # no approval tool is exposed
    assert not any("approve" in name for name in names)


def test_mcp_server_refuses_a_book_missing_a_cost(tmp_path):
    broken = json.loads(json.dumps(BOOK))
    del broken["costs"]["operating_expenses"]
    book_path = write_book(tmp_path, broken)

    out = _call_tool(tmp_path, "qfloor_recompute", {"book_path": str(book_path), "area": "cash_position"})

    assert out["ok"] is False
    assert "operating_expenses" in out["reason"]


# =====================================================================
# 4. The template attaches the server to all five profiles
# =====================================================================

def _plugin_parent() -> Path:
    override = os.environ.get("QF_PLUGIN_PARENT")
    if override:
        return Path(override)
    for candidate in list(REPO.parents)[:7]:
        plugins = candidate / ".hermes" / "plugins"
        if (plugins / "advanced-delegation").is_dir():
            return plugins
    vendored = TEMPLATE / "vendor" / "advanced-delegation"
    if vendored.is_dir():
        return vendored.parent
    raise RuntimeError("advanced-delegation plugin not found")


PLUGIN_PARENT = _plugin_parent()
BASE_URL = "http://127.0.0.1:1/v1"
SKILLS = REPO / "skills" / "cfo"


def test_template_attaches_the_same_qafloor_server_to_all_five_profiles(tmp_path):
    home = tmp_path / "home-mcp"
    manifest = build(
        home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT,
        tenant_id="tenant-mcp", app_root=str(SRC),
    )
    expected = qafloor_mcp_server(SRC)

    assert manifest["qafloor_mcp_server"] == expected
    assert manifest["tool_allowlist"]["book_recompute_tool"] == BOOK_RECOMPUTE_TOOL
    assert BOOK_RECOMPUTE_TOOL in manifest["qafloor_tools"]
    assert BOOK_RECOMPUTE_TOOL in manifest["profiles"]["lead"]["qafloor_tools"]

    for name in ("lead", *AGENTS):
        cfg = json.loads((home / "profiles" / name / "config.yaml").read_text(encoding="utf-8"))
        assert cfg["mcp_servers"] == {"qafloor": expected}, name
        assert manifest["profiles"][name]["mcp_server"] == "qafloor", name
        assert BOOK_RECOMPUTE_TOOL in manifest["profiles"][name]["qafloor_tools"], name


def test_built_controller_skill_names_the_book_path_and_area(tmp_path):
    home = tmp_path / "home-skill"
    build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id="tenant-skill",
          app_root=str(SRC))

    skill = (home / "profiles" / "controller" / "skills" / "cfo-verification" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    flat = " ".join(skill.split())

    assert "book path and one area" in flat
    assert (
        "cash_position, receivables, payables, margin, risk, forecast or "
        "decision_approval_point" in flat
    )
    assert "do not substitute a default" in flat


def test_build_verify_passes_with_the_book_tool_attached(tmp_path):
    home = tmp_path / "home-verify"
    manifest = build(
        home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT,
        tenant_id="tenant-verify", check=True, app_root=str(SRC),
    )

    assert manifest["qafloor_mcp_server"]["env"]["PYTHONPATH"] == str(SRC / "src")
    assert manifest["tool_allowlist"]["book_recompute_tool"] == "qfloor_recompute"


# =====================================================================
# 5. The decision approval point
# =====================================================================

# The QF-002 book: 120,000 cash, payroll and rent before the invoice, and an
# invoice that states a proposed early payment date. The early payment at the
# director cap prevents the shortfall, so the decision is required.
DECISION_BOOK = {
    "label": "Customer book: Northwind Trading (test fixture)",
    "as_of": "2026-11-01",
    "currency": "SAR",
    "cash_balance": "120000.00",
    "receivables": [
        {"id": "AR-001", "client": "Al Noor Retail", "amount": "90000.00",
         "due_date": "2026-10-15"},
        {"id": "AR-002", "client": "Gulf Build Co", "amount": "90000.00",
         "due_date": "2026-11-20", "invoice_id": "INV-002"},
        {"id": "AR-003", "client": "Marina Foods", "amount": "40000.00",
         "due_date": "2026-12-15"},
    ],
    "payables": [
        {"id": "AP-001", "supplier": "Staff Payroll", "category": "payroll",
         "amount": "80000.00", "due_date": "2026-11-05"},
        {"id": "AP-002", "supplier": "National Rent", "category": "rent",
         "amount": "50000.00", "due_date": "2026-11-10"},
        {"id": "AP-003", "supplier": "Utilities Co", "category": "utilities",
         "amount": "30000.00", "due_date": "2026-11-15"},
    ],
    "invoices": [
        {"invoice_id": "INV-002", "receivable_id": "AR-002",
         "total": "90000.00", "due_date": "2026-11-20",
         "line_items": ["90000.00"],
         "proposed_early_payment_date": "2026-11-10"},
    ],
    "costs": {
        "monthly_revenue": "250000.00",
        "cost_of_sales": "160000.00",
        "operating_expenses": "60000.00",
    },
}

RECORDED_CASES = json.loads(
    (REPO / "eval" / "scenarios.json").read_text(encoding="utf-8")
)


def test_decision_approval_point_on_a_book_that_states_an_approval_rule(tmp_path):
    book_path = write_book(tmp_path, DECISION_BOOK)
    out = recompute_book(book_path, "decision_approval_point")

    assert out["ok"] is True
    assert out["area"] == "decision_approval_point"
    block = out["figure"]
    assert block["required"] is True
    assert block["invoice_id"] == "INV-002"
    assert block["action_id"] == "offer_early_payment_2pct"
    assert block["decision_deadline"] == "2026-11-03"
    assert block["effective_date"] == "2026-11-10"
    assert block["cost"] == "1800.00"
    assert block["receipt"] == "88200.00"
    assert block["low_point_without_offer"] == "-40000.00"
    assert block["low_point_with_offer"] == "40000.00"
    assert block["first_negative_date_without_offer"] == "2026-11-10"
    assert block["first_negative_date_with_offer"] is None
    assert block["confirmation_window_days"] == 7
    assert block["proposed_early_payment_date"] == "2026-11-10"


@pytest.mark.parametrize(
    "scenario", RECORDED_CASES, ids=[case["id"] for case in RECORDED_CASES]
)
def test_decision_approval_point_matches_the_recorded_case(tmp_path, scenario):
    book_path = write_book(tmp_path, scenario["input"])
    out = recompute_book(book_path, "decision_approval_point")

    assert out["ok"] is True, out.get("reason")
    assert out["figure"] == scenario["expected"]["decision_approval_point"]


def test_decision_approval_point_without_an_invoice_list_is_refused(tmp_path):
    broken = json.loads(json.dumps(DECISION_BOOK))
    del broken["invoices"]

    out = recompute_book(write_book(tmp_path, broken), "decision_approval_point")

    assert out["ok"] is False
    assert out["refused"] is True
    assert "invoices" in out["reason"]
    assert "figure" not in out


def test_decision_approval_point_without_receivables_or_payables_is_refused(tmp_path):
    for key in ("receivables", "payables"):
        broken = json.loads(json.dumps(DECISION_BOOK))
        del broken[key]

        out = recompute_book(write_book(tmp_path, broken), "decision_approval_point")

        assert out["ok"] is False
        assert out["refused"] is True
        assert key in out["reason"]
        assert "figure" not in out


def test_decision_approval_point_without_invoices_is_not_required(tmp_path):
    book = json.loads(json.dumps(DECISION_BOOK))
    book["invoices"] = []

    out = recompute_book(write_book(tmp_path, book), "decision_approval_point")

    assert out["ok"] is True
    block = out["figure"]
    assert block["required"] is False
    assert block["invoice_id"] is None
    assert block["decision_deadline"] is None
    assert block["reason"] == (
        "No invoice matches a receivable, so the engine prices no approval point."
    )


def test_decision_approval_point_without_a_proposed_date_prices_no_action(tmp_path):
    book = json.loads(json.dumps(DECISION_BOOK))
    del book["invoices"][0]["proposed_early_payment_date"]

    out = recompute_book(write_book(tmp_path, book), "decision_approval_point")

    assert out["ok"] is True
    block = out["figure"]
    assert block["required"] is True
    assert block["action_id"] == "none"
    assert block["effective_date"] is None
    assert block["cost"] == "0.00"
    assert block["first_negative_date_without_offer"] == "2026-11-10"
    assert block["decision_deadline"] == (
        date.fromisoformat(block["first_negative_date_without_offer"]) - timedelta(days=1)
    ).isoformat()


def test_decision_approval_point_source_rows_include_the_invoice(tmp_path):
    out = recompute_book(write_book(tmp_path, DECISION_BOOK), "decision_approval_point")

    assert [row["invoice_id"] for row in out["source_rows"]["invoices"]] == ["INV-002"]
    assert [row["id"] for row in out["source_rows"]["receivables"]] == [
        "AR-001",
        "AR-002",
        "AR-003",
    ]


def test_mcp_server_returns_the_decision_approval_point(tmp_path):
    book_path = write_book(tmp_path, DECISION_BOOK)

    out = _call_tool(
        tmp_path,
        "qfloor_recompute",
        {"book_path": str(book_path), "area": "decision_approval_point"},
    )

    assert out["ok"] is True
    assert out["figure"]["required"] is True
    assert out["figure"]["decision_deadline"] == "2026-11-03"
    assert out["figure"]["cost"] == "1800.00"


def test_eval_runner_decision_still_matches_the_recorded_expected():
    """The recorded expected blocks are the oracle before this change."""
    sys.path.insert(0, str(REPO / "eval"))
    import runner

    for scenario in RECORDED_CASES:
        assert runner.compute_decision(scenario) == scenario[
            "expected"
        ]["decision_approval_point"], scenario["id"]