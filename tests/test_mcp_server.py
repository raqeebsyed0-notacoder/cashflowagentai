"""MCP server tests, calling the server as a real MCP client over stdio.

Sample data only. State and audit files live in a temp directory.
Expected figures are fixed by the brief. Do not change them to pass.
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
AED = 100


def server_params(tmp_path):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["CASHFLOW_MCP_STATE_FILE"] = str(tmp_path / "mcp_state.json")
    env["CASHFLOW_AUDIT_FILE"] = str(tmp_path / "audit.jsonl")
    # The CLI always requires a typed confirmation. Tests feed it one.
    env["CASHFLOW_TEST_MODE"] = "1"
    return StdioServerParameters(
        command=sys.executable, args=["-m", "cashflow.mcp_server"], env=env
    ), env


def approve_cli(pack_id, env, typed="yes", check=False):
    """Run the director approval CLI with a typed confirmation."""
    return subprocess.run(
        [sys.executable, "-m", "cashflow.director_approve", pack_id],
        env=env, input=typed + "\n", capture_output=True, text=True,
        check=check,
    )


def payload(result):
    structured = getattr(result, "structured_content", None) or getattr(
        result, "structuredContent", None
    )
    if structured:
        return structured.get("result", structured) if isinstance(structured, dict) else structured
    return json.loads(result.content[0].text)


async def call(tmp_path, fn):
    params, env = server_params(tmp_path)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await fn(session, env)


def test_five_tools_no_approve(tmp_path):
    async def run(session, env):
        tools = await session.list_tools()
        return [t.name for t in tools.tools]

    names = asyncio.run(call(tmp_path, run))
    assert sorted(names) == [
        "list_actions",
        "prepare_pack",
        "qfloor_recompute",
        "run_forecast",
        "simulate_send",
    ]
    assert not any("approve" in n for n in names)


def test_forecast_scenarios(tmp_path):
    async def run(session, env):
        out = {}
        for scenario in ("base", "late_30", "early_2pct", "nonsense"):
            out[scenario] = payload(
                await session.call_tool("run_forecast", {"scenario": scenario})
            )
        return out

    out = asyncio.run(call(tmp_path, run))
    assert out["base"]["lowest_fils"] == 14_000 * AED
    assert out["base"]["lowest_date"] == "2027-03-05"
    assert out["base"]["first_negative_date"] is None
    assert out["base"]["source_rows"]
    assert out["late_30"]["first_negative_date"] == "2027-02-15"
    assert out["late_30"]["lowest_fils"] == -82_000 * AED
    assert out["early_2pct"]["lowest_fils"] == 12_080 * AED
    assert out["nonsense"]["ok"] is False


def test_actions_within_cap(tmp_path):
    async def run(session, env):
        return payload(await session.call_tool("list_actions", {}))

    out = asyncio.run(call(tmp_path, run))
    actions = {a["action_id"]: a for a in out["actions"]}
    assert set(actions) == {"confirm_payment_date", "offer_early_payment_2pct"}
    assert actions["confirm_payment_date"]["cost_fils"] == 0
    confirm = actions["confirm_payment_date"]
    assert "early warning only" in confirm["effect"]
    assert "prevents no shortfall by itself" in confirm["effect"]
    assert "2027-01-08" in confirm["effect"]
    assert "2027-01-15" in confirm["effect"]
    assert "2027-01-08" in confirm["depends_on"]
    assert "2027-01-15" in confirm["depends_on"]
    offer = actions["offer_early_payment_2pct"]
    assert offer["cost_fils"] == 1_920 * AED
    assert offer["receipt_fils"] == 94_080 * AED
    assert offer["lowest_fils"] == 12_080 * AED


def test_pack_figures_carry_vat_breakdown(tmp_path):
    pack, _ = _prepare_pack(tmp_path, "confirm_payment_date")
    figures = pack["figures"]
    assert float(figures["invoice_vat_rate"]) == 5
    assert float(figures["invoice_gross_fils"]) == 9_600_000
    # 96,000 AED VAT-inclusive at 5 percent: net 91,428.57, VAT 4,571.43.
    assert float(figures["invoice_net_fils"]) == 9_142_857
    assert float(figures["invoice_vat_fils"]) == 457_143
    assert (float(figures["invoice_net_fils"])
            + float(figures["invoice_vat_fils"])) == 9_600_000


def test_send_refused_before_approval_then_once_then_refused(tmp_path):
    async def run(session, env):
        pack = payload(
            await session.call_tool(
                "prepare_pack", {"action_id": "offer_early_payment_2pct"}
            )
        )
        before = payload(
            await session.call_tool("simulate_send", {"pack_id": pack["pack_id"]})
        )
        approve = approve_cli(pack["pack_id"], env)
        first = payload(
            await session.call_tool("simulate_send", {"pack_id": pack["pack_id"]})
        )
        second = payload(
            await session.call_tool("simulate_send", {"pack_id": pack["pack_id"]})
        )
        return pack, before, approve, first, second

    pack, before, approve, first, second = asyncio.run(call(tmp_path, run))
    assert pack["content_hash"]
    assert "94,080" in pack["draft"]
    assert before["ok"] is False and before["refused"] is True
    assert approve.returncode == 0, approve.stderr
    assert "stand-in" in approve.stdout.lower()
    assert first["ok"] is True
    assert "simulated" in first["receipt"].lower()
    assert second["ok"] is False and second["refused"] is True


def test_tampered_pack_after_approval_refused_and_audit_chain(tmp_path):
    async def run(session, env):
        pack = payload(
            await session.call_tool(
                "prepare_pack", {"action_id": "confirm_payment_date"}
            )
        )
        approve = approve_cli(pack["pack_id"], env)
        assert approve.returncode == 0, approve.stderr
        state_path = Path(env["CASHFLOW_MCP_STATE_FILE"])
        state = json.loads(state_path.read_text())
        state["packs"][pack["pack_id"]]["draft"] = "tampered draft"
        state_path.write_text(json.dumps(state))
        return payload(
            await session.call_tool("simulate_send", {"pack_id": pack["pack_id"]})
        )

    out = asyncio.run(call(tmp_path, run))
    assert out["ok"] is False and out["refused"] is True

    sys.path.insert(0, str(SRC))
    from cashflow.audit import AuditTrail

    trail = AuditTrail(str(tmp_path / "audit.jsonl"))
    entries = trail.read()
    assert trail.verify() == len(entries) > 0
    tools = [e.get("tool") for e in entries]
    assert "prepare_pack" in tools
    assert "simulate_send" in tools
    assert "director_approve" in tools


def _prepare_pack(tmp_path, action_id="offer_early_payment_2pct"):
    async def run(session, env):
        return payload(await session.call_tool("prepare_pack", {"action_id": action_id}))

    _, env = server_params(tmp_path)
    return asyncio.run(call(tmp_path, run)), env


def test_director_approve_shows_pack_and_requires_confirmation(tmp_path):
    pack, env = _prepare_pack(tmp_path)
    cmd = [sys.executable, "-m", "cashflow.director_approve", pack["pack_id"]]
    refused = subprocess.run(cmd, env=env, input="no\n", capture_output=True, text=True)
    assert refused.returncode != 0
    # Director sees what they are approving, not a blind pack_id.
    assert pack["draft"] in refused.stdout
    assert pack["content_hash"] in refused.stdout
    assert "94,080" in refused.stdout
    assert "unsigned" in refused.stdout.lower()
    # No approval was written, so send still refuses.
    async def run(session, env2):
        return payload(await session.call_tool("simulate_send", {"pack_id": pack["pack_id"]}))
    assert asyncio.run(call(tmp_path, run))["ok"] is False
    # Typed pack_id confirmation works.
    approved = subprocess.run(cmd, env=env, input=pack["pack_id"] + "\n",
                              capture_output=True, text=True)
    assert approved.returncode == 0, approved.stderr


def test_director_approve_has_no_non_interactive_bypass(tmp_path):
    pack, env = _prepare_pack(tmp_path, "confirm_payment_date")
    state_path = Path(env["CASHFLOW_MCP_STATE_FILE"])

    # --yes is not a flag at all: a shell cannot approve without typing.
    out = subprocess.run(
        [sys.executable, "-m", "cashflow.director_approve", "--yes", pack["pack_id"]],
        env=env, capture_output=True, text=True)
    assert out.returncode != 0
    assert "unrecognized arguments: --yes" in out.stderr
    state = json.loads(state_path.read_text())
    assert pack["pack_id"] not in state["approvals"]

    # Empty input refuses and writes nothing.
    empty = subprocess.run(
        [sys.executable, "-m", "cashflow.director_approve", pack["pack_id"]],
        env=env, input="\n", capture_output=True, text=True)
    assert empty.returncode != 0
    assert "Aborted" in empty.stdout
    state = json.loads(state_path.read_text())
    assert pack["pack_id"] not in state["approvals"]

    # A typed confirmation still approves and records that a human typed it.
    ok = approve_cli(pack["pack_id"], env)
    assert ok.returncode == 0, ok.stderr
    state = json.loads(state_path.read_text())
    assert state["approvals"][pack["pack_id"]]["confirmed"] is True


def test_corrupt_state_send_refused_and_audit_logged(tmp_path):
    pack, env = _prepare_pack(tmp_path)
    state_path = Path(env["CASHFLOW_MCP_STATE_FILE"])
    state_path.write_text("{not json", encoding="utf-8")
    sys.path.insert(0, str(SRC))
    from cashflow.audit import AuditTrail
    before = len(AuditTrail(str(tmp_path / "audit.jsonl")).read())

    async def run(session, env2):
        return payload(await session.call_tool("simulate_send", {"pack_id": pack["pack_id"]}))

    out = asyncio.run(call(tmp_path, run))
    assert out["ok"] is False and out["refused"] is True
    trail = AuditTrail(str(tmp_path / "audit.jsonl"))
    entries = trail.read()
    assert trail.verify() == len(entries) > before
    assert entries[-1]["tool"] == "simulate_send"


def test_concurrent_sends_exactly_one_succeeds(tmp_path):
    pack, env = _prepare_pack(tmp_path)
    approve_cli(pack["pack_id"], env, check=True)
    script = (
        "import json,sys; from cashflow.mcp_server import simulate_send;"
        "print(json.dumps(simulate_send(sys.argv[1])))"
    )
    procs = [subprocess.Popen([sys.executable, "-c", script, pack["pack_id"]],
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True) for _ in range(2)]
    results = []
    for proc in procs:
        stdout, stderr = proc.communicate()
        assert proc.returncode == 0, stderr
        results.append(json.loads(stdout))
    assert sorted(r["ok"] for r in results) == [False, True]


def test_state_file_permissions_0600(tmp_path):
    pack, env = _prepare_pack(tmp_path)
    mode = Path(env["CASHFLOW_MCP_STATE_FILE"]).stat().st_mode & 0o777
    assert mode == 0o600


def test_content_hash_covers_pack_id_and_label():
    sys.path.insert(0, str(SRC))
    from cashflow.mcp_server import _content_hash
    pack = {"pack_id": "pack-a", "action_id": "x", "figures": {}, "draft": "d",
            "assumptions": [], "label": "Sample data, simulated sending"}
    assert _content_hash(pack) != _content_hash({**pack, "pack_id": "pack-b"})
    assert _content_hash(pack) != _content_hash({**pack, "label": "other"})
